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
DEFAULT = {"price_usd": 29.0, "stars": 1500, "usdt_wallet": "", "trial_days": 7, "period_days": 30}
PRODUCT, LOOKUP = "fvg_trader_access", "fvg_trader_monthly"
USDT_TRC20 = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TRONGRID = "https://api.trongrid.io"
STARS_PERIOD = 2592000
USDT_TTL = timedelta(hours=2)
METHOD_RU = {"stripe": "Карта / Stripe", "stars": "Telegram Stars", "usdt": "USDT TRC20", "manual": "Вручную (админ)", "trial": "Пробный период"}


async def cfg():
    return {**DEFAULT, **(await db.platform.find_one({"_id": "billing"}, {"_id": 0}) or {})}


async def save_cfg(patch):
    old = await cfg()
    await db.platform.update_one({"_id": "billing"}, {"$set": patch}, upsert=True)
    new = await cfg()
    if new["price_usd"] != old["price_usd"]:
        try:
            await asyncio.to_thread(_ensure_price, new["price_usd"])
        except Exception:  # noqa: BLE001
            log.exception("stripe price update")
    return new


def _ensure_price(usd):
    prod = next((p for p in stripe.Product.list(active=True).auto_paging_iter() if (p.metadata or {}).get("emergent_product_id") == PRODUCT), None)
    if not prod:
        prod = stripe.Product.create(name="FVG Trader — доступ на месяц", tax_code="txcd_10103001",
                                     metadata={"managed_by": "emergent", "emergent_product_id": PRODUCT})
    cents = int(round(usd * 100))
    cur = stripe.Price.list(lookup_keys=[LOOKUP], active=True, limit=1).data
    if cur and (cur[0].unit_amount != cents or cur[0].product != prod.id):
        stripe.Price.modify(cur[0].id, active=False)
        cur = []
    return cur[0] if cur else stripe.Price.create(product=prod.id, unit_amount=cents, currency="usd", recurring={"interval": "month"},
                                                  lookup_key=LOOKUP, transfer_lookup_key=True)


async def _tell(user_id, text):
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not u:
        return
    from trades import notify
    with tenant.as_user(u):
        await notify(text)


async def extend(user_id, days, method, ref, amount=None, currency=None, pid=None, extra=None):
    """Adds `days` of paid access after the later of now / paid_until / trial_until. Idempotent by `ref`."""
    if ref and await db.payments.find_one({"ref": ref, "status": "paid"}):
        return None
    u = await db.users.find_one({"user_id": user_id})
    if not u:
        return None
    base = max(x for x in (now_iso(), u.get("paid_until"), u.get("trial_until")) if x)
    until = (datetime.fromisoformat(base) + timedelta(days=days)).isoformat()
    await db.users.update_one({"user_id": user_id}, {"$set": {"paid_until": until, "sub_method": method, **(extra or {})}})
    doc = {"status": "paid", "ref": ref, "paid_at": now_iso(), "days": days, "until": until}
    if pid:
        await db.payments.update_one({"id": pid}, {"$set": doc})
    else:
        await db.payments.insert_one({"id": new_id(), "user_id": user_id, "method": method, "amount": amount, "currency": currency,
                                      "created_at": now_iso(), **doc})
    import auth
    auth.invalidate(user_id)
    try:
        await _tell(user_id, f"✅ <b>FVG Trader</b>: оплата получена ({METHOD_RU.get(method, method)}). Доступ продлён до {until[:10]}.")
    except Exception:  # noqa: BLE001
        log.warning("payment notify failed")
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
    rec = await db.payments.find_one({"session_id": s["id"]})
    if not rec or rec.get("status") == "paid":
        return
    c = await cfg()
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
    elif t in ("invoice.paid", "invoice.payment_succeeded") and obj.get("billing_reason") == "subscription_cycle":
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


def _platform_bot():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "")


@router.post("/billing/stars/link")
async def stars_link():
    import telegram_client as tg
    if not _platform_bot():
        raise HTTPException(409, "Оплата звёздами не настроена")
    u, c = tenant.me(), await cfg()
    try:
        link = await tg._call("createInvoiceLink", {"title": "FVG Trader — доступ на 30 дней", "description": "Подписка на платформу FVG Trader с автопродлением каждые 30 дней",
                                                    "payload": f"sub:{u['user_id']}", "currency": "XTR", "prices": [{"label": "30 дней", "amount": int(c["stars"])}],
                                                    "subscription_period": STARS_PERIOD}, token=_platform_bot())
    except RuntimeError as e:
        raise HTTPException(502, f"Telegram: {e}")
    return {"link": link, "stars": c["stars"]}


async def on_tg_update(upd):
    """Handles Stars payment updates arriving at the platform bot. Returns True when the update was a payment update."""
    import telegram_client as tg
    pcq = upd.get("pre_checkout_query")
    if pcq:
        uid = (pcq.get("invoice_payload") or "").removeprefix("sub:")
        ok = bool(await db.users.find_one({"user_id": uid}))
        await tg._call("answerPreCheckoutQuery", {"pre_checkout_query_id": pcq["id"], "ok": ok, **({} if ok else {"error_message": "Аккаунт не найден"})},
                       token=_platform_bot())
        return True
    sp = (upd.get("message") or {}).get("successful_payment")
    if not sp:
        return False
    uid = (sp.get("invoice_payload") or "").removeprefix("sub:")
    until = await extend(uid, (await cfg())["period_days"], "stars", sp["telegram_payment_charge_id"], sp.get("total_amount"), "XTR",
                         extra={"auto_renew": bool(sp.get("subscription_expiration_date"))})
    chat = upd["message"]["chat"]["id"]
    try:
        await tg._call("sendMessage", {"chat_id": chat, "text": f"Оплата получена. Доступ к FVG Trader продлён до {(until or '')[:10]}."}, token=_platform_bot())
    except RuntimeError:
        pass
    return True


_usdt_lock = tenant.UserLock()


@router.post("/billing/usdt/invoice")
async def usdt_invoice():
    async with _usdt_lock:
        return await _usdt_invoice()


async def _usdt_invoice():
    u, c = tenant.me(), await cfg()
    if not c["usdt_wallet"]:
        raise HTTPException(409, "Оплата USDT пока не настроена администратором")
    now = now_iso()
    cur = await db.payments.find_one({"user_id": u["user_id"], "method": "usdt", "status": "pending", "expires_at": {"$gt": now},
                                      "address": c["usdt_wallet"]}, {"_id": 0})
    if cur:
        return cur
    taken = {p["amount"] for p in await db.payments.find({"method": "usdt", "status": "pending"}, {"amount": 1}).to_list(5000)}
    amount = next(a for a in (round(c["price_usd"] + random.randint(1, 9999) / 10000, 4) for _ in range(100)) if a not in taken)
    doc = {"id": new_id(), "user_id": u["user_id"], "method": "usdt", "amount": amount, "currency": "USDT", "network": "TRC20",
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
            await extend(doc["user_id"], (await cfg())["period_days"], "usdt", tx["transaction_id"], pid=doc["id"])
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
            "methods": {"stripe": bool(stripe.api_key), "stars": bool(_platform_bot()), "usdt": bool(c["usdt_wallet"])},
            "user": auth.public(u), "payments": pays}
