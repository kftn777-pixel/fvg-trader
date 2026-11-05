"""Subscription: free trial, then monthly access paid via Stripe (auto-renew), Telegram Stars (auto-renew) or USDT TRC20 (checked on-chain)."""
import asyncio
import logging
import os
import random
from datetime import datetime, timedelta, timezone

import httpx
import stripe
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import tenant
from core import db, new_id, now_iso

log = logging.getLogger("billing")
router = APIRouter(prefix="/api")
stripe.api_key = os.environ.get("STRIPE_SECRET_KEY")
DEFAULT = {"price_usd": 29.0, "stars": 1500, "usdt_wallet": "", "trial_days": 7, "period_days": 30,
           "advisor_price_usd": 15.0, "advisor_stars": 750, "advisor_max_cost": 0.10}
PRODUCT, LOOKUP = "fvg_trader_access", "fvg_trader_monthly"
ADDON, ADDON_LOOKUP = "fvg_advisor_addon", "fvg_advisor_30d"
USDT_TRC20 = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TRONGRID = "https://api.trongrid.io"
STARS_PERIOD = 2592000
USDT_TTL = timedelta(hours=2)
METHOD_RU = {"stripe": "Карта / Stripe", "stars": "Telegram Stars", "usdt": "USDT TRC20", "manual": "Вручную (админ)", "trial": "Пробный период",
             "referral": "Бонус за друга", "referral_top": "Приз рейтинга"}
REF_DAYS = 7
TOP_DAYS = 30
BONUS_METHODS = ("referral", "referral_top")
PAID_METHODS = ("stripe", "stars", "usdt")


async def cfg():
    return {**DEFAULT, **(await db.platform.find_one({"_id": "billing"}, {"_id": 0}) or {})}


async def save_cfg(patch):
    old = await cfg()
    await db.platform.update_one({"_id": "billing"}, {"$set": patch}, upsert=True)
    new = await cfg()
    for key, fn in (("price_usd", _ensure_price), ("advisor_price_usd", _ensure_addon_price)):
        if new[key] != old[key]:
            try:
                await asyncio.to_thread(fn, new[key])
            except Exception:  # noqa: BLE001
                log.exception("stripe price update")
    return new


def _ensure_price(usd, product=PRODUCT, lookup=LOOKUP, name="FVG Trader — доступ на месяц", recurring=True):
    prod = next((p for p in stripe.Product.list(active=True).auto_paging_iter() if (p.metadata or {}).get("emergent_product_id") == product), None)
    if not prod:
        prod = stripe.Product.create(name=name, tax_code="txcd_10103001",
                                     metadata={"managed_by": "emergent", "emergent_product_id": product})
    cents = int(round(usd * 100))
    cur = stripe.Price.list(lookup_keys=[lookup], active=True, limit=1).data
    if cur and (cur[0].unit_amount != cents or cur[0].product != prod.id):
        stripe.Price.modify(cur[0].id, active=False)
        cur = []
    return cur[0] if cur else stripe.Price.create(product=prod.id, unit_amount=cents, currency="usd", lookup_key=lookup, transfer_lookup_key=True,
                                                  **({"recurring": {"interval": "month"}} if recurring else {}))


def _ensure_addon_price(usd):
    return _ensure_price(usd, ADDON, ADDON_LOOKUP, "FVG Trader — ИИ-советник на 30 дней", recurring=False)


async def _tell(user_id, text):
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not u:
        return
    from trades import notify
    with tenant.as_user(u):
        await notify(text)


async def extend(user_id, days, method, ref, amount=None, currency=None, pid=None, extra=None, product="sub"):
    """Adds `days` of paid access (or of the AI advisor add-on) after the later of now / current end. Idempotent by `ref`."""
    if ref and await db.payments.find_one({"ref": ref, "status": "paid"}):
        return None
    u = await db.users.find_one({"user_id": user_id})
    if not u:
        return None
    adv = product == "advisor"
    base = max(x for x in ((now_iso(), u.get("advisor_until")) if adv else (now_iso(), u.get("paid_until"), u.get("trial_until"))) if x)
    until = (datetime.fromisoformat(base) + timedelta(days=days)).isoformat()
    upd = {"advisor_until": until} if adv else {"paid_until": until, **({} if method in BONUS_METHODS else {"sub_method": method}), **(extra or {})}
    await db.users.update_one({"user_id": user_id}, {"$set": upd})
    doc = {"status": "paid", "ref": ref, "paid_at": now_iso(), "days": days, "until": until, "product": product}
    if pid:
        await db.payments.update_one({"id": pid}, {"$set": doc})
    else:
        await db.payments.insert_one({"id": new_id(), "user_id": user_id, "method": method, "amount": amount, "currency": currency,
                                      "created_at": now_iso(), **doc})
    import auth
    auth.invalidate(user_id)
    if adv:
        try:
            await _tell(user_id, f"🧠 <b>FVG Trader</b>: ИИ-советник подключён до {until[:10]} ({METHOD_RU.get(method, method)}). Включите его на странице «Советник».")
        except Exception:  # noqa: BLE001
            log.warning("payment notify failed")
        return until
    msg = {"referral": f"🎁 <b>FVG Trader</b>: ваш друг оплатил подписку по реферальной ссылке — +{days} дней. Доступ до {until[:10]}.",
           "referral_top": f"🏆 <b>FVG Trader</b>: вы заняли 1-е место в рейтинге пригласивших за месяц — +{days} дней. Доступ до {until[:10]}."}.get(
        method, f"✅ <b>FVG Trader</b>: оплата получена ({METHOD_RU.get(method, method)}). Доступ продлён до {until[:10]}.")
    try:
        await _tell(user_id, msg)
    except Exception:  # noqa: BLE001
        log.warning("payment notify failed")
    if method in PAID_METHODS and u.get("referred_by") and await db.users.find_one_and_update(
            {"user_id": user_id, "ref_rewarded": {"$ne": True}}, {"$set": {"ref_rewarded": True, "ref_rewarded_at": now_iso()}}):
        await extend(u["referred_by"], REF_DAYS, "referral", f"ref-{user_id}")
    return until


class Origin(BaseModel):
    origin_url: str = Field(min_length=8, max_length=300)


def _create_session(kwargs):
    for extra in ({"managed_payments": {"enabled": True}}, {"automatic_tax": {"enabled": True}, "billing_address_collection": "required"}, {}):
        try:
            return stripe.checkout.Session.create(**kwargs, **extra)
        except stripe.error.InvalidRequestError as e:
            log.warning("checkout variant %s failed: %s", list(extra), e.user_message)
    raise HTTPException(502, "Stripe не создал оплату — попробуйте позже")


@router.post("/billing/stripe/checkout")
async def stripe_checkout(body: Origin):
    u, c = tenant.me(), await cfg()
    price = await asyncio.to_thread(_ensure_price, c["price_usd"])
    origin = body.origin_url.rstrip("/")
    kwargs = dict(line_items=[{"price": price.id, "quantity": 1}], mode="subscription", customer_email=u["email"], client_reference_id=u["user_id"],
                  success_url=f"{origin}/payment/success?session_id={{CHECKOUT_SESSION_ID}}", cancel_url=f"{origin}/payment/cancel",
                  metadata={"user_id": u["user_id"]}, subscription_data={"metadata": {"user_id": u["user_id"]}})
    s = await asyncio.to_thread(_create_session, kwargs)
    await db.payments.insert_one({"id": new_id(), "session_id": s.id, "user_id": u["user_id"], "method": "stripe", "amount": c["price_usd"],
                                  "currency": "USD", "status": "pending", "created_at": now_iso()})
    return {"checkout_url": s.url, "session_id": s.id}


async def _stripe_paid(s):
    rec = await db.payments.find_one_and_update({"session_id": s["id"], "status": {"$ne": "paid"}, "claimed": {"$ne": True}}, {"$set": {"claimed": True}})
    if not rec:
        return
    c = await cfg()
    if rec.get("product") == "advisor":
        await extend(rec["user_id"], c["period_days"], "stripe", s["id"], pid=rec["id"], product="advisor")
        return
    await extend(rec["user_id"], c["period_days"], "stripe", s["id"], pid=rec["id"],
                 extra={"stripe_subscription_id": s.get("subscription"), "auto_renew": True})


@router.get("/billing/status/{session_id}")
async def stripe_status(session_id: str):
    rec = await db.payments.find_one({"session_id": session_id}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Платёж не найден")
    if rec["status"] != "paid":
        try:
            s = await asyncio.to_thread(stripe.checkout.Session.retrieve, session_id)
            if s.payment_status == "paid" or s.status == "complete":
                await _stripe_paid(s)
            elif s.status == "expired":
                await db.payments.update_one({"session_id": session_id}, {"$set": {"status": "expired"}})
        except stripe.error.StripeError:
            pass
        rec = await db.payments.find_one({"session_id": session_id}, {"_id": 0})
    return {"session_id": session_id, "status": rec["status"], "payment_status": "paid" if rec["status"] == "paid" else rec["status"]}


def _invoice_sub(obj):
    parent = (obj.get("parent") or {}).get("subscription_details") or {}
    return obj.get("subscription") or parent.get("subscription"), (parent.get("metadata") or obj.get("subscription_details", {}).get("metadata") or {})


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    try:
        ev = stripe.Webhook.construct_event(await request.body(), request.headers.get("stripe-signature", ""), os.environ.get("STRIPE_WEBHOOK_SECRET", ""))
    except (stripe.error.SignatureVerificationError, ValueError):
        raise HTTPException(400, "Invalid signature")
    obj, t = ev["data"]["object"], ev["type"]
    if t in ("checkout.session.completed", "checkout.session.async_payment_succeeded") and obj.get("payment_status") in ("paid", "no_payment_required"):
        await _stripe_paid(obj)
    elif t == "checkout.session.expired":
        await db.payments.update_one({"session_id": obj["id"], "status": "pending"}, {"$set": {"status": "expired"}})
    elif t in ("invoice.paid", "invoice.payment_succeeded") and obj.get("billing_reason") == "subscription_cycle":  # add-on is one-time, never here
        sub, meta = _invoice_sub(obj)
        u = await db.users.find_one({"stripe_subscription_id": sub}) if sub else None
        uid = (u or {}).get("user_id") or meta.get("user_id")
        if uid:
            await extend(uid, (await cfg())["period_days"], "stripe", obj["id"], (obj.get("amount_paid") or 0) / 100, "USD", extra={"auto_renew": True})
    elif t == "customer.subscription.deleted":
        await db.users.update_many({"stripe_subscription_id": obj["id"]}, {"$set": {"auto_renew": False}})
    return {"status": "ok"}


@router.post("/billing/stripe/cancel")
async def stripe_cancel():
    u = await db.users.find_one({"user_id": tenant.me()["user_id"]})
    sub = u.get("stripe_subscription_id")
    if not sub:
        raise HTTPException(409, "Автопродление через Stripe не подключено")
    try:
        await asyncio.to_thread(stripe.Subscription.modify, sub, cancel_at_period_end=True)
    except stripe.error.StripeError as e:
        raise HTTPException(502, e.user_message or "Stripe не ответил")
    await db.users.update_one({"user_id": u["user_id"]}, {"$set": {"auto_renew": False}})
    import auth
    auth.invalidate(u["user_id"])
    return {"ok": True}


@router.post("/billing/advisor/stripe/checkout")
async def advisor_checkout(body: Origin):
    u, c = tenant.me(), await cfg()
    price = await asyncio.to_thread(_ensure_addon_price, c["advisor_price_usd"])
    origin = body.origin_url.rstrip("/")
    kwargs = dict(line_items=[{"price": price.id, "quantity": 1}], mode="payment", customer_email=u["email"], client_reference_id=u["user_id"],
                  success_url=f"{origin}/payment/success?session_id={{CHECKOUT_SESSION_ID}}", cancel_url=f"{origin}/payment/cancel",
                  metadata={"user_id": u["user_id"], "product": "advisor"})
    s = await asyncio.to_thread(_create_session, kwargs)
    await db.payments.insert_one({"id": new_id(), "session_id": s.id, "user_id": u["user_id"], "method": "stripe", "amount": c["advisor_price_usd"],
                                  "currency": "USD", "status": "pending", "product": "advisor", "created_at": now_iso()})
    return {"checkout_url": s.url, "session_id": s.id}


def _platform_bot():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "")


async def _stars_invoice(user_id, stars):
    import telegram_client as tg
    return await tg._call("createInvoiceLink", {"title": "FVG Trader — доступ на 30 дней", "description": "Подписка на платформу FVG Trader с автопродлением каждые 30 дней",
                                                "payload": f"sub:{user_id}", "currency": "XTR", "prices": [{"label": "30 дней", "amount": int(stars)}],
                                                "subscription_period": STARS_PERIOD}, token=_platform_bot())


async def _stars_addon(user_id, stars):
    import telegram_client as tg
    return await tg._call("createInvoiceLink", {"title": "FVG Trader — ИИ-советник на 30 дней", "description": "Ежечасные ИИ-сводки по открытым сделкам MT5 со сценариями и новостями",
                                                "payload": f"adv:{user_id}", "currency": "XTR", "prices": [{"label": "30 дней", "amount": int(stars)}]}, token=_platform_bot())


@router.post("/billing/advisor/stars/link")
async def advisor_stars_link():
    if not _platform_bot():
        raise HTTPException(409, "Оплата звёздами не настроена")
    u, c = tenant.me(), await cfg()
    try:
        link = await _stars_addon(u["user_id"], c["advisor_stars"])
    except RuntimeError as e:
        raise HTTPException(502, f"Telegram: {e}")
    return {"link": link, "stars": c["advisor_stars"]}


@router.post("/billing/stars/link")
async def stars_link():
    if not _platform_bot():
        raise HTTPException(409, "Оплата звёздами не настроена")
    u, c = tenant.me(), await cfg()
    try:
        link = await _stars_invoice(u["user_id"], c["stars"])
    except RuntimeError as e:
        raise HTTPException(502, f"Telegram: {e}")
    return {"link": link, "stars": c["stars"]}


def _mask(email):
    name, _, dom = (email or "").partition("@")
    return f"{name[:2]}{'•' * max(len(name) - 2, 1)}@{dom}"


@router.get("/billing/referrals")
async def referrals():
    import auth
    me = await db.users.find_one({"user_id": tenant.me()["user_id"]}, {"_id": 0, "ref_code": 1})
    code = me.get("ref_code")
    if not code:
        code = await auth.ref_code()
        await db.users.update_one({"user_id": tenant.me()["user_id"]}, {"$set": {"ref_code": code}})
    rows = await db.users.find({"referred_by": tenant.me()["user_id"]}, {"_id": 0, "email": 1, "created_at": 1, "ref_rewarded": 1}).sort("created_at", -1).to_list(500)
    paid = sum(1 for r in rows if r.get("ref_rewarded"))
    return {"code": code, "days": REF_DAYS, "invited": len(rows), "paid": paid, "days_earned": paid * REF_DAYS,
            "friends": [{"email": _mask(r["email"]), "created_at": r["created_at"], "paid": bool(r.get("ref_rewarded"))} for r in rows]}


def _month(dt=None):
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m")


def _prev_month():
    first = datetime.now(timezone.utc).replace(day=1)
    return _month(first - timedelta(days=1))


async def ranking(month):
    """Inviters ordered by friends who first paid in `month`; ties go to whoever reached the count first."""
    rows = await db.users.aggregate([
        {"$match": {"ref_rewarded_at": {"$gte": month, "$lt": month + "~"}, "referred_by": {"$ne": None}}},
        {"$group": {"_id": "$referred_by", "paid": {"$sum": 1}, "last": {"$max": "$ref_rewarded_at"}}},
        {"$lookup": {"from": "users", "localField": "_id", "foreignField": "user_id", "as": "u"}},
        {"$unwind": "$u"}, {"$match": {"u.role": {"$ne": "admin"}}},
        {"$sort": {"paid": -1, "last": 1}}]).to_list(1000)
    return [{"user_id": r["_id"], "email": r["u"]["email"], "paid": r["paid"]} for r in rows]


@router.get("/billing/leaderboard")
async def leaderboard():
    uid, month = tenant.me()["user_id"], _month()
    rows = await ranking(month)
    out = [{"place": i + 1, "name": "Вы" if r["user_id"] == uid else _mask(r["email"]), "paid": r["paid"], "me": r["user_id"] == uid}
           for i, r in enumerate(rows)]
    mine = next((x for x in out if x["me"]), None)
    prev = await db.platform.find_one({"_id": f"award-{_prev_month()}"}, {"_id": 0})
    if prev and prev.get("user_id"):
        prev = {"month": prev["month"], "paid": prev["paid"], "name": "Вы" if prev["user_id"] == uid else _mask(prev["email"])}
    else:
        prev = None
    return {"month": month, "prize_days": TOP_DAYS, "rows": out[:10], "me": mine, "prev": prev}


async def award_top():
    """On the first cron run of a new month, gives the previous month's #1 inviter TOP_DAYS of access (once)."""
    month = _prev_month()
    if await db.platform.find_one({"_id": f"award-{month}"}):
        return
    rows = await ranking(month)
    doc = {"_id": f"award-{month}", "month": month, "at": now_iso(), **({"user_id": rows[0]["user_id"], "email": rows[0]["email"], "paid": rows[0]["paid"]}
                                                                         if rows else {"user_id": None, "email": "", "paid": 0})}
    try:
        await db.platform.insert_one(doc)
    except Exception:  # noqa: BLE001
        return
    if rows:
        await extend(rows[0]["user_id"], TOP_DAYS, "referral_top", f"top-{month}")


async def remind_all():
    """Telegram reminder ~2 days before access ends, once per access period, for users without auto-renew."""
    from core import get_settings
    from trades import notify
    soon = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    adm = await tenant.admin_user() or {}
    c = await cfg()
    for u in await tenant.users():
        until = tenant._until(u)
        if u.get("role") == "admin" or u.get("auto_renew") or not until or until > soon or u.get("reminded_for") == until:
            continue
        with tenant.as_user(u):
            if not (await get_settings()).get("telegram_chat_id"):
                continue
            url = (u.get("app_url") or adm.get("app_url") or "").rstrip("/")
            rows = [[{"text": "Продлить доступ", "url": f"{url}/billing"}]] if url else []
            if _platform_bot():
                try:
                    rows.append([{"text": f"Оплатить {c['stars']} ⭐ в Telegram", "url": await _stars_invoice(u["user_id"], c["stars"])}])
                except RuntimeError as e:
                    log.warning("stars link for reminder: %s", e)
            hours = max(int((datetime.fromisoformat(until) - datetime.now(timezone.utc)).total_seconds() // 3600), 0)
            mid = await notify(f"⏳ <b>FVG Trader</b>: доступ заканчивается {until[:10]} (через ~{hours} ч).\n"
                               "Продлите подписку, чтобы движок, сигналы и автоторговля не остановились. Данные сохранятся в любом случае.",
                               markup={"inline_keyboard": rows} if rows else None)
        await db.users.update_one({"user_id": u["user_id"]}, {"$set": {"reminded_for": until, "reminded_ok": bool(mid)}})


async def on_tg_update(upd):
    """Handles Stars payment updates arriving at the platform bot. Returns True when the update was a payment update."""
    import telegram_client as tg
    pcq = upd.get("pre_checkout_query")
    if pcq:
        uid = (pcq.get("invoice_payload") or "").split(":", 1)[-1]
        ok = bool(await db.users.find_one({"user_id": uid}))
        await tg._call("answerPreCheckoutQuery", {"pre_checkout_query_id": pcq["id"], "ok": ok, **({} if ok else {"error_message": "Аккаунт не найден"})},
                       token=_platform_bot())
        return True
    sp = (upd.get("message") or {}).get("successful_payment")
    if not sp:
        return False
    payload = sp.get("invoice_payload") or ""
    adv = payload.startswith("adv:")
    uid = payload.split(":", 1)[-1]
    until = await extend(uid, (await cfg())["period_days"], "stars", sp["telegram_payment_charge_id"], sp.get("total_amount"), "XTR",
                         extra=None if adv else {"auto_renew": bool(sp.get("subscription_expiration_date"))}, product="advisor" if adv else "sub")
    chat = upd["message"]["chat"]["id"]
    what = "ИИ-советник FVG Trader подключён" if adv else "Доступ к FVG Trader продлён"
    try:
        await tg._call("sendMessage", {"chat_id": chat, "text": f"Оплата получена. {what} до {(until or '')[:10]}."}, token=_platform_bot())
    except RuntimeError:
        pass
    return True


_usdt_lock = tenant.UserLock()


@router.post("/billing/usdt/invoice")
async def usdt_invoice(product: str = "sub"):
    async with _usdt_lock:
        return await _usdt_invoice("advisor" if product == "advisor" else "sub")


async def _usdt_invoice(product):
    u, c = tenant.me(), await cfg()
    if not c["usdt_wallet"]:
        raise HTTPException(409, "Оплата USDT пока не настроена администратором")
    now = now_iso()
    cur = await db.payments.find_one({"user_id": u["user_id"], "method": "usdt", "status": "pending", "expires_at": {"$gt": now},
                                      "address": c["usdt_wallet"], "product": product if product == "advisor" else {"$ne": "advisor"}}, {"_id": 0})
    if cur:
        return cur
    taken = {p["amount"] for p in await db.payments.find({"method": "usdt", "status": "pending"}, {"amount": 1}).to_list(5000)}
    price = c["advisor_price_usd"] if product == "advisor" else c["price_usd"]
    amount = next(a for a in (round(price + random.randint(1, 9999) / 10000, 4) for _ in range(100)) if a not in taken)
    doc = {"id": new_id(), "user_id": u["user_id"], "method": "usdt", "amount": amount, "currency": "USDT", "network": "TRC20", "product": product,
           "address": c["usdt_wallet"], "status": "pending", "created_at": now, "expires_at": (datetime.now(timezone.utc) + USDT_TTL).isoformat()}
    await db.payments.insert_one(dict(doc))
    return doc


async def check_usdt(doc):
    if doc["status"] != "pending":
        return doc
    since = int(datetime.fromisoformat(doc["created_at"]).timestamp() * 1000) - 60000
    want = int(round(doc["amount"] * 1_000_000))
    async with httpx.AsyncClient(timeout=15) as cl:
        r = await cl.get(f"{TRONGRID}/v1/accounts/{doc['address']}/transactions/trc20",
                         params={"only_to": "true", "limit": 100, "contract_address": USDT_TRC20, "min_timestamp": since})
    for tx in (r.json().get("data") or []) if r.status_code == 200 else []:
        if int(tx.get("value") or 0) == want and tx.get("to") == doc["address"]:
            await extend(doc["user_id"], (await cfg())["period_days"], "usdt", tx["transaction_id"], pid=doc["id"], product=doc.get("product") or "sub")
            await db.payments.update_one({"id": doc["id"]}, {"$set": {"tx": tx["transaction_id"], "from": tx.get("from")}})
            break
    else:
        if doc["created_at"] < (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat():
            await db.payments.update_one({"id": doc["id"]}, {"$set": {"status": "expired"}})
    await db.payments.update_one({"id": doc["id"]}, {"$set": {"checked_at": now_iso()}})
    return await db.payments.find_one({"id": doc["id"]}, {"_id": 0})


@router.get("/billing/usdt/{pid}")
async def usdt_status(pid: str):
    doc = await db.payments.find_one({"id": pid, "user_id": tenant.me()["user_id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Счёт не найден")
    if doc["status"] == "pending" and (doc.get("checked_at") or "") < (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat():
        try:
            doc = await check_usdt(doc)
        except Exception as e:  # noqa: BLE001
            log.warning("trongrid: %s", e)
    return doc


async def check_all_usdt():
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    for d in await db.payments.find({"method": "usdt", "status": "pending", "created_at": {"$gte": since}}, {"_id": 0}).to_list(500):
        try:
            await check_usdt(d)
        except Exception as e:  # noqa: BLE001
            log.warning("usdt check: %s", e)


@router.get("/billing/plan")
async def plan():
    import auth
    c, u = await cfg(), await auth.get_user(tenant.me()["user_id"])
    now = now_iso()
    pays = await db.payments.find({"user_id": u["user_id"], "$or": [{"status": "paid"}, {"method": "usdt", "status": "pending", "expires_at": {"$gt": now}}]},
                                  {"_id": 0}).sort("created_at", -1).limit(20).to_list(20)
    return {"price_usd": c["price_usd"], "stars": c["stars"], "period_days": c["period_days"], "trial_days": c["trial_days"],
            "advisor": {"price_usd": c["advisor_price_usd"], "stars": c["advisor_stars"], "until": u.get("advisor_until")},
            "methods": {"stripe": bool(stripe.api_key), "stars": bool(_platform_bot()), "usdt": bool(c["usdt_wallet"])},
            "user": auth.public(u), "payments": pays}
