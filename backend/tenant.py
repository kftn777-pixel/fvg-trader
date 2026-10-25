"""Per-user data isolation. Each user's collections are prefixed with their slug (the admin keeps the original names),
so existing queries stay unchanged. The current user travels in a contextvar set by the auth middleware, crons and loops."""
import asyncio
import copy
import logging
import os
from collections.abc import MutableMapping
from contextlib import contextmanager
from datetime import datetime, timezone

import contextvars

log = logging.getLogger("tenant")
current = contextvars.ContextVar("tenant", default=None)
SHARED = {"users", "login_attempts", "payments", "platform", "tenant_tokens", "candle_cache", "bank_rates", "cb_cache", "cron_runs"}
TENANT_INDEXES = [("events", "key", True), ("trades", "key", True), ("trades", "id", True)]


def slug():
    return (current.get() or {}).get("slug") or ""


def coll_name(name):
    s = slug()
    return f"t{s}_{name}" if s and name not in SHARED else name


class TenantDB:
    def __init__(self, raw):
        object.__setattr__(self, "_raw", raw)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._raw[coll_name(name)]

    def __getitem__(self, name):
        return self._raw[coll_name(name)]

    @property
    def raw(self):
        return self._raw

    async def command(self, cmd, *a, **k):
        if cmd == "collStats" and a:
            a = (coll_name(a[0]),) + a[1:]
        return await self._raw.command(cmd, *a, **k)


class PerUser(MutableMapping):
    """Module-level state dict, kept separately for each user."""

    def __init__(self, init):
        self._init, self._by = init, {}

    def _d(self):
        k = slug()
        if k not in self._by:
            self._by[k] = copy.deepcopy(self._init)
        return self._by[k]

    def __getitem__(self, k):
        return self._d()[k]

    def __setitem__(self, k, v):
        self._d()[k] = v

    def __delitem__(self, k):
        del self._d()[k]

    def __iter__(self):
        return iter(self._d())

    def __len__(self):
        return len(self._d())

    def copy(self):
        return dict(self._d())


class UserLock:
    def __init__(self):
        self._by = {}

    def _l(self):
        return self._by.setdefault(slug(), asyncio.Lock())

    def locked(self):
        return self._l().locked()

    async def __aenter__(self):
        await self._l().acquire()

    async def __aexit__(self, *exc):
        self._l().release()


def _until(u):
    vals = [v for v in (u.get("trial_until"), u.get("paid_until")) if v]
    return max(vals) if vals else None


def is_active(u):
    if not u:
        return False
    if u.get("role") == "admin":
        return True
    if u.get("blocked"):
        return False
    t = _until(u)
    return bool(t) and t > datetime.now(timezone.utc).isoformat()


def ctx(u):
    return {"user_id": u["user_id"], "slug": u.get("slug") or "", "role": u.get("role", "user"), "email": u.get("email"),
            "tg_token": u.get("tg_token") or "", "active": is_active(u)}


def me():
    return current.get()


def is_admin():
    c = current.get()
    return c is None or c["role"] == "admin"


def tg_token():
    c = current.get()
    if c and c["tg_token"]:
        return c["tg_token"]
    return os.environ.get("TELEGRAM_BOT_TOKEN", "") if is_admin() else ""


@contextmanager
def as_user(u):
    tok = current.set(ctx(u))
    try:
        yield
    finally:
        current.reset(tok)


def _raw():
    from core import db
    return db.raw


async def users(active_only=True):
    out = await _raw().users.find({}, {"_id": 0, "password_hash": 0}).sort("created_at", 1).to_list(10000)
    return [u for u in out if is_active(u)] if active_only else out


async def admin_user():
    return await _raw().users.find_one({"role": "admin"}, {"_id": 0, "password_hash": 0})


async def each(fn, *a, active_only=True):
    """Runs fn(*a) once per user under that user's context, one after another."""
    for u in await users(active_only):
        with as_user(u):
            try:
                await fn(*a)
            except Exception:  # noqa: BLE001
                log.exception("%s failed for %s", getattr(fn, "__name__", fn), u.get("email"))


async def register_token(kind, token):
    c = current.get()
    uid = c["user_id"] if c else (await admin_user() or {}).get("user_id")
    if not uid:
        return
    await _raw().tenant_tokens.delete_many({"kind": kind, "user_id": uid})
    if token:
        await _raw().tenant_tokens.insert_one({"kind": kind, "token": token, "user_id": uid})


async def user_by_token(kind, token):
    if not token:
        return None
    t = await _raw().tenant_tokens.find_one({"kind": kind, "token": token})
    if not t:
        return None
    return await _raw().users.find_one({"user_id": t["user_id"]}, {"_id": 0, "password_hash": 0})


async def ensure_indexes():
    from core import db
    for col, field, unique in TENANT_INDEXES:
        await db[col].create_index(field, unique=unique)
    await db.trades.create_index([("setup_time", -1)])
