"""Accounts: email/password (bcrypt + JWT cookies) and Emergent Google sign-in; ASGI middleware puts the user into tenant context."""
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

import bcrypt
import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

import tenant
from core import db, now_iso

log = logging.getLogger("auth")
router = APIRouter(prefix="/api/auth")
ALG = "HS256"
ACCESS_TTL = timedelta(hours=12)
REFRESH_TTL = timedelta(days=30)
LOCK_AFTER, LOCK_MIN = 5, 15
ON_NEW_USER = []
PUBLIC_EXACT = {"/api", "/api/", "/api/health"}
PUBLIC_PREFIX = ("/api/auth/", "/api/webhook/", "/api/telegram/update", "/api/cron/", "/api/ea/", "/api/sync/remote/", "/api/stripe/webhook",
                 "/api/billing/status/", "/api/showcase", "/api/twin/remote/")
INACTIVE_WRITE_OK = ("/api/auth/", "/api/billing/")
GUEST_DENY = ("/api/assistant/sessions", "/api/telegram/detect-chat", "/api/telegram/chats", "/api/sync/export", "/api/autotrade/ea.mq5", "/api/billing/",
              "/api/admin/", "/api/pine", "/api/advisor", "/api/datacheck")
SECRET_KEY = re.compile(r"token|secret|api_?key|password|chat_id|proxy|sync_key|install_id|account|login|email|phone", re.I)
GUEST_MSG = "Войдите или зарегистрируйтесь, чтобы вносить изменения — у вас будет свой кабинет"
_cache = {}
_admin = {"u": None, "at": 0}


def hash_pw(p):
    return bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()


def verify_pw(p, h):
    try:
        return bcrypt.checkpw(p.encode(), h.encode())
    except ValueError:
        return False


def _jwt(uid, kind, ttl):
    return jwt.encode({"sub": uid, "type": kind, "exp": datetime.now(timezone.utc) + ttl}, os.environ["JWT_SECRET"], algorithm=ALG)


def _decode(tok, kind):
    try:
        p = jwt.decode(tok, os.environ["JWT_SECRET"], algorithms=[ALG])
    except jwt.InvalidTokenError:
        return None
    return p["sub"] if p.get("type") == kind else None


def set_cookies(resp, uid):
    for name, kind, ttl in (("access_token", "access", ACCESS_TTL), ("refresh_token", "refresh", REFRESH_TTL)):
        resp.set_cookie(name, _jwt(uid, kind, ttl), httponly=True, secure=True, samesite="none", max_age=int(ttl.total_seconds()), path="/")


def invalidate(uid):
    _cache.pop(uid, None)


async def get_user(uid):
    hit = _cache.get(uid)
    if hit and time.time() - hit[1] < 10:
        return hit[0]
    u = await db.users.find_one({"user_id": uid}, {"_id": 0, "password_hash": 0})
    _cache[uid] = (u, time.time())
    return u


def _token(req):
    tok = req.cookies.get("access_token")
    if not tok:
        h = req.headers.get("authorization", "")
        tok = h[7:] if h.startswith("Bearer ") else ""
    return tok


async def resolve(req):
    uid = _decode(_token(req), "access") if _token(req) else None
    return await get_user(uid) if uid else None


def public(u):
    until = tenant._until(u)
    return {k: u.get(k) for k in ("user_id", "email", "name", "picture", "role", "created_at", "trial_until", "paid_until", "sub_method",
                                  "auto_renew", "blocked", "tg_bot_username", "advisor_until")} | {"active": tenant.is_active(u), "until": until,
                                                                                  "has_password": bool(u.get("has_password"))}


async def platform_cfg():
    import billing
    return await billing.cfg()


async def ref_code():
    while True:
        code = secrets.token_urlsafe(5).replace("-", "x").replace("_", "y")
        if not await db.users.find_one({"ref_code": code}):
            return code


async def create_user(email, name, password=None, picture=None, ref=None, app_url=None):
    import billing
    hexid = secrets.token_hex(6)
    days = (await platform_cfg())["trial_days"]
    referrer = await db.users.find_one({"ref_code": ref}, {"user_id": 1}) if ref else None
    days += billing.REF_DAYS if referrer else 0
    u = {"user_id": f"user_{hexid}", "slug": hexid, "email": email, "name": name or email.split("@")[0], "picture": picture, "role": "user",
         "created_at": now_iso(), "trial_until": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(), "paid_until": None,
         "has_password": bool(password), "webhook_secret": secrets.token_urlsafe(18), "ref_code": await ref_code(),
         "referred_by": referrer["user_id"] if referrer else None, "app_url": app_url}
    if password:
        u["password_hash"] = hash_pw(password)
    await db.users.insert_one(dict(u))
    u.pop("password_hash", None)
    with tenant.as_user(u):
        await init_user(u)
    return u


async def init_user(u):
    await tenant.ensure_indexes()
    if u.get("webhook_secret"):
        await tenant.register_token("webhook", u["webhook_secret"])
    for fn in ON_NEW_USER:
        try:
            await fn()
        except Exception:  # noqa: BLE001
            log.exception("init user hook")


async def seed_admin():
    email = os.environ["ADMIN_EMAIL"].lower()
    await db.users.create_index("email", unique=True)
    await db.users.create_index("user_id", unique=True)
    await db.login_attempts.create_index("identifier")
    cur = await db.users.find_one({"email": email})
    if not cur:
        await db.users.insert_one({"user_id": "user_admin", "slug": "", "email": email, "name": "Администратор", "role": "admin",
                                   "created_at": now_iso(), "password_hash": hash_pw(os.environ["ADMIN_PASSWORD"]), "has_password": True})
    else:
        patch = {"role": "admin", "slug": ""}
        if not cur.get("password_hash") or not verify_pw(os.environ["ADMIN_PASSWORD"], cur["password_hash"]):
            if not cur.get("pw_changed"):
                patch |= {"password_hash": hash_pw(os.environ["ADMIN_PASSWORD"]), "has_password": True}
        await db.users.update_one({"email": email}, {"$set": patch})


class Register(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=200)
    name: str = Field("", max_length=100)
    ref: str = Field("", max_length=40)


class Login(BaseModel):
    email: str
    password: str


class GoogleSession(BaseModel):
    session_id: str
    ref: str = Field("", max_length=40)


class PasswordChange(BaseModel):
    old: str = ""
    new: str = Field(min_length=6, max_length=200)


def _email(e):
    e = (e or "").strip().lower()
    if "@" not in e or "." not in e.split("@")[-1]:
        raise HTTPException(422, "Неверный email")
    return e


def _ip(req):
    f = req.headers.get("x-forwarded-for")
    return f.split(",")[0].strip() if f else (req.client.host if req.client else "")


def _origin(req):
    o = (req.headers.get("origin") or "").rstrip("/")
    return o if o.startswith("https://") else None


async def _seen(u, req):
    o = _origin(req)
    patch = {"last_login": now_iso(), **({"app_url": o} if o else {})}
    await db.users.update_one({"user_id": u["user_id"]}, {"$set": patch})
    invalidate(u["user_id"])


def _ok(u):
    r = JSONResponse(public(u))
    set_cookies(r, u["user_id"])
    return r


@router.post("/register")
async def register(body: Register, request: Request):
    email = _email(body.email)
    if await db.users.find_one({"email": email}):
        raise HTTPException(400, "Этот email уже зарегистрирован — войдите")
    return _ok(await create_user(email, body.name.strip(), body.password, ref=body.ref.strip(), app_url=_origin(request)))


@router.post("/login")
async def login(body: Login, request: Request):
    email = _email(body.email)
    ident = f"{_ip(request)}:{email}"
    att = await db.login_attempts.find_one({"identifier": ident}) or {}
    if att.get("count", 0) >= LOCK_AFTER and att.get("at", 0) > time.time() - LOCK_MIN * 60:
        raise HTTPException(429, f"Слишком много попыток — подождите {LOCK_MIN} минут")
    u = await db.users.find_one({"email": email}, {"_id": 0})
    if not u or not u.get("password_hash") or not verify_pw(body.password, u["password_hash"]):
        fresh = att.get("at", 0) > time.time() - LOCK_MIN * 60
        await db.login_attempts.update_one({"identifier": ident}, {"$set": {"count": att.get("count", 0) + 1 if fresh else 1, "at": time.time()}}, upsert=True)
        if u and not u.get("password_hash"):
            raise HTTPException(401, "Для этого аккаунта пароль не задан — войдите через Google")
        raise HTTPException(401, "Неверный email или пароль")
    await db.login_attempts.delete_many({"identifier": ident})
    await _seen(u, request)
    u.pop("password_hash", None)
    return _ok(u)


@router.post("/google")
async def google(body: GoogleSession, request: Request):
    async with httpx.AsyncClient(timeout=20) as cl:
        r = await cl.get("https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data", headers={"X-Session-ID": body.session_id})
    if r.status_code != 200:
        raise HTTPException(401, "Вход через Google не подтверждён — попробуйте ещё раз")
    d = r.json()
    email = _email(d.get("email"))
    u = await db.users.find_one({"email": email}, {"_id": 0, "password_hash": 0})
    if u:
        await db.users.update_one({"email": email}, {"$set": {"picture": d.get("picture") or u.get("picture"), "name": u.get("name") or d.get("name")}})
        await _seen(u, request)
    else:
        u = await create_user(email, d.get("name"), picture=d.get("picture"), ref=body.ref.strip(), app_url=_origin(request))
    return _ok(u)


@router.get("/me")
async def me(request: Request):
    u = await resolve(request)
    if not u:
        raise HTTPException(401, "Требуется вход")
    return public(u)


@router.post("/refresh")
async def refresh(request: Request):
    uid = _decode(request.cookies.get("refresh_token") or "", "refresh")
    u = await get_user(uid) if uid else None
    if not u:
        raise HTTPException(401, "Сессия истекла — войдите снова")
    return _ok(u)


@router.post("/logout")
async def logout():
    r = Response(status_code=204)
    for n in ("access_token", "refresh_token"):
        r.delete_cookie(n, path="/", secure=True, httponly=True, samesite="none")
    return r


@router.post("/password")
async def change_password(body: PasswordChange, request: Request):
    u = await resolve(request)
    if not u:
        raise HTTPException(401, "Требуется вход")
    full = await db.users.find_one({"user_id": u["user_id"]})
    if full.get("password_hash") and not verify_pw(body.old, full["password_hash"]):
        raise HTTPException(400, "Текущий пароль неверный")
    await db.users.update_one({"user_id": u["user_id"]}, {"$set": {"password_hash": hash_pw(body.new), "has_password": True, "pw_changed": True}})
    invalidate(u["user_id"])
    return {"ok": True}


async def _admin_user():
    if not _admin["u"] or time.time() - _admin["at"] > 30:
        _admin.update(u=await tenant.admin_user(), at=time.time())
    return _admin["u"]


SECRET_NEST = {"keys", "demo", "real"}


def _redact(v, parent=""):
    if isinstance(v, dict):
        return {k: ("" if (SECRET_KEY.search(k) or (k == "key" and parent in SECRET_NEST)) and isinstance(x, (str, int, float)) and not isinstance(x, bool)
                    else _redact(x, k)) for k, x in v.items()}
    if isinstance(v, list):
        return [_redact(x, parent) for x in v]
    return v


def _redacting(send):
    """Guests see the showcase (admin) cabinet read-only; secrets are blanked out of every JSON response."""
    st = {"start": None, "body": b""}

    async def wrapped(msg):
        if msg["type"] == "http.response.start":
            st["start"] = msg
            return
        if msg["type"] != "http.response.body":
            return await send(msg)
        start = st["start"]
        ctype = dict(start.get("headers") or []).get(b"content-type", b"")
        if not ctype.startswith(b"application/json"):
            if start:
                await send(start)
                st["start"] = None
            return await send(msg)
        st["body"] += msg.get("body", b"")
        if msg.get("more_body"):
            return
        try:
            body = json.dumps(_redact(json.loads(st["body"] or b"null")), ensure_ascii=False).encode()
        except ValueError:
            body = st["body"]
        headers = [(k, v) for k, v in start["headers"] if k != b"content-length"] + [(b"content-length", str(len(body)).encode())]
        await send({**start, "headers": headers})
        await send({"type": "http.response.body", "body": body})
    return wrapped


def _deny(status, detail):
    return JSONResponse({"detail": detail}, status_code=status)


class AuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api") or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        if path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX):
            tok = tenant.current.set(None)
            try:
                return await self.app(scope, receive, send)
            finally:
                tenant.current.reset(tok)
        u = await resolve(Request(scope))
        if not u:
            if scope["method"] not in ("GET", "HEAD") or path.startswith(GUEST_DENY):
                return await _deny(401, GUEST_MSG)(scope, receive, send)
            adm = await _admin_user()
            tok = tenant.current.set(tenant.ctx(adm) | {"guest": True, "active": False})
            try:
                return await self.app(scope, receive, _redacting(send))
            finally:
                tenant.current.reset(tok)
        if path.startswith(("/api/admin/", "/api/pine")) and u.get("role") != "admin":
            return await _deny(403, "Только для администратора")(scope, receive, send)
        if u.get("blocked") and u.get("role") != "admin":
            return await _deny(403, "Доступ заблокирован администратором")(scope, receive, send)
        if not tenant.is_active(u) and scope["method"] not in ("GET", "HEAD") and not path.startswith(INACTIVE_WRITE_OK):
            return await _deny(402, "Подписка закончилась — продлите доступ на странице «Подписка». Данные сохранены.")(scope, receive, send)
        tok = tenant.current.set(tenant.ctx(u))
        try:
            await self.app(scope, receive, send)
        finally:
            tenant.current.reset(tok)
