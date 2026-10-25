"""Admin cabinet: all users with subscription, balances and executors; orders and payments across users; billing settings."""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import auth
import billing
import tenant
from core import db, get_settings

router = APIRouter(prefix="/api/admin")
ACTIVE = ["queued", "confirm", "sent", "placed", "filled"]
ORDER_F = {"_id": 0, "oid": 1, "source": 1, "symbol": 1, "bybit_symbol": 1, "status": 1, "type": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1,
           "lots": 1, "qty": 1, "created_at": 1, "executor": 1, "profit": 1, "reason": 1, "env": 1, "events": {"$slice": -1}}


async def _snapshot():
    import autotrade
    c = await autotrade.config()
    s = await get_settings()
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "at": 1, "mode": 1, "balance": 1, "equity": 1, "currency": 1, "account": 1}) or {}
    bb = await db.ea_state.find_one({"_id": "bybit"}, {"_id": 0, "at": 1, "balance": 1, "equity": 1, "error": 1}) or {}
    return {"autotrade": {k: c.get(k) for k in ("enabled", "full_auto", "executor", "risk_pct", "halted")}, "mt5": ea, "bybit": bb,
            "open_orders": await db.ea_orders.count_documents({"status": {"$in": ACTIVE}}),
            "open_trades": await db.trades.count_documents({"source": "live", "status": {"$in": ["open", "pending"]}}),
            "telegram": bool(s.get("telegram_chat_id")), "paused": s.get("paused")}


@router.get("/users")
async def users():
    out = []
    for u in await tenant.users(active_only=False):
        with tenant.as_user(u):
            snap = await _snapshot()
        out.append(auth.public(u) | {"last_login": u.get("last_login"), **snap})
    return out


@router.get("/orders")
async def orders(status: Optional[str] = None, user_id: Optional[str] = None, limit: int = 300):
    q = {"status": {"$in": ACTIVE}} if status == "active" else ({"status": status} if status else {})
    rows = []
    for u in await tenant.users(active_only=False):
        if user_id and u["user_id"] != user_id:
            continue
        with tenant.as_user(u):
            async for o in db.ea_orders.find(q, ORDER_F).sort("created_at", -1).limit(limit):
                o["note"] = (o.pop("events", None) or [{}])[-1].get("note")
                rows.append(o | {"user_id": u["user_id"], "email": u["email"]})
    return sorted(rows, key=lambda r: r.get("created_at") or "", reverse=True)[:limit]


@router.get("/payments")
async def payments():
    emails = {u["user_id"]: u["email"] for u in await tenant.users(active_only=False)}
    rows = await db.payments.find({}, {"_id": 0}).sort("created_at", -1).limit(500).to_list(500)
    return [r | {"email": emails.get(r["user_id"], "—")} for r in rows]


class Extend(BaseModel):
    days: int = Field(ge=1, le=3650)


@router.post("/users/{uid}/extend")
async def extend(uid: str, body: Extend):
    from core import new_id
    until = await billing.extend(uid, body.days, "manual", f"manual-{new_id()}")
    if not until:
        raise HTTPException(404, "Пользователь не найден")
    return {"until": until}


class Flag(BaseModel):
    on: bool


@router.post("/users/{uid}/block")
async def block(uid: str, body: Flag):
    r = await db.users.update_one({"user_id": uid, "role": {"$ne": "admin"}}, {"$set": {"blocked": body.on}})
    if not r.matched_count:
        raise HTTPException(404, "Пользователь не найден или это администратор")
    auth.invalidate(uid)
    return {"ok": True}


class Pw(BaseModel):
    password: str = Field(min_length=6, max_length=200)


@router.post("/users/{uid}/password")
async def set_password(uid: str, body: Pw):
    r = await db.users.update_one({"user_id": uid}, {"$set": {"password_hash": auth.hash_pw(body.password), "has_password": True, "pw_changed": True}})
    if not r.matched_count:
        raise HTTPException(404, "Пользователь не найден")
    auth.invalidate(uid)
    return {"ok": True}


class BillingCfg(BaseModel):
    price_usd: Optional[float] = Field(None, ge=1, le=10000)
    stars: Optional[int] = Field(None, ge=1, le=10000)
    usdt_wallet: Optional[str] = Field(None, max_length=60)
    trial_days: Optional[int] = Field(None, ge=0, le=90)


@router.get("/stripe")
async def stripe_info():
    import os
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    return {"mode": "live" if key.startswith(("sk_live", "rk_live")) else "test", "onboarding_url": os.environ.get("STRIPE_ONBOARDING_URL", "")}


@router.get("/billing")
async def billing_get():
    return await billing.cfg()


@router.put("/billing")
async def billing_put(body: BillingCfg):
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    w = patch.get("usdt_wallet")
    if w and not (w.startswith("T") and len(w) == 34):
        raise HTTPException(422, "Адрес TRC20 должен начинаться с T и содержать 34 символа")
    return await billing.save_cfg(patch)
