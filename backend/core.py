import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
import tenant

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")

client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = tenant.TenantDB(client[os.environ["DB_NAME"]])

PAIRS = [
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD",
    "EURGBP", "EURJPY", "EURCHF", "EURAUD", "EURNZD", "EURCAD",
    "GBPJPY", "GBPCHF", "GBPAUD", "GBPNZD", "GBPCAD",
    "AUDJPY", "AUDCHF", "AUDNZD", "AUDCAD",
    "NZDJPY", "NZDCHF", "NZDCAD", "CADJPY", "CADCHF", "CHFJPY", "XAUUSD",
]
STRATEGIES = ["S1", "S2", "S3", "R-C", "R-A"]
STRATEGY_NAMES = {
    "S1": "S1 Коррекция W→H4",
    "S2": "S2 Тренд (этап 2)",
    "S3": "S3 Тренд (этап 3)",
    "R-C": "R-C Боковик консерв.",
    "R-A": "R-A Боковик агрес.",
    "MAN": "Ручная позиция",
}
PHASE_NAMES = {"trend": "Тренд", "correction": "Коррекция", "range": "Боковик", "undefined": "Не определена"}
TV_IPS = ["52.89.214.238", "34.212.75.30", "54.218.53.128", "52.32.178.7"]
MIN_SAMPLE = 30

DEFAULT_SETTINGS = {
    "pairs": PAIRS,
    "risk_limit_pct": 3.0,
    "default_risk_pct": 1.0,
    "paused": False,
    "ip_allowlist": False,
    "telegram_chat_id": "",
    "telegram_enabled": True,
    "oanda_token": "",
    "oanda_account": "",
    "oanda_env": "practice",
    "limit_cancel_bars": 6,
    "candle_source": "tradingview",
    "signal_source": "backend",
    "engine": {},
    "tv_exchange": "OANDA",
}


def lift_mongod_fd_limit():
    """A local mongod (preview) starts with a 1024 open-files limit and WiredTiger panics past it; raise it to 65536."""
    import resource
    for p in Path("/proc").glob("[0-9]*/comm"):
        try:
            if p.read_text().strip() != "mongod":
                continue
            pid = int(p.parent.name)
            soft, hard = resource.prlimit(pid, resource.RLIMIT_NOFILE)
            want = 65536 if hard == resource.RLIM_INFINITY else min(hard, 65536)
            if soft < want:
                resource.prlimit(pid, resource.RLIMIT_NOFILE, (want, hard))
        except (OSError, ValueError):
            continue


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def new_id():
    return str(uuid.uuid4())


def norm_symbol(sym: str) -> str:
    if (sym or "")[:4].upper() == "MT5:":
        return "MT5:" + sym[4:].strip()
    s = (sym or "").upper().split(":")[-1].replace("_", "").replace("/", "")
    return s


def pip_size(sym: str) -> float:
    import instruments
    if sym in instruments.PIP:
        return instruments.PIP[sym]
    if sym in instruments.EXTRA:
        return instruments.EXTRA[sym]["pip"]
    if sym.startswith("XAU"):
        return 0.1
    return 0.01 if sym.endswith("JPY") else 0.0001


def currencies(sym: str):
    import instruments
    if sym in instruments.TV or ":" in sym:
        return [sym]
    return [sym[:3], sym[3:6]]


async def get_settings():
    doc = await db.settings.find_one({"_id": "main"}, {"_id": 0}) or {}
    s = {**DEFAULT_SETTINGS, **doc}
    s["telegram_chat_id"] = s["telegram_chat_id"] or (os.environ.get("TELEGRAM_CHAT_ID", "") if tenant.is_admin() else "")
    import instruments
    s["groups"] = {**instruments.MAIN_DEFAULT, **(s.get("groups") or {})}
    s["base_pairs"] = [p for p in s["pairs"] if p not in instruments.TV]
    s["mt5_extra"] = [x for x in s.get("mt5_extra") or [] if x.startswith("MT5:")]
    s["pairs"] = s["base_pairs"] + instruments.main_syms(s["groups"]) + s["mt5_extra"]
    return s


async def save_settings(patch: dict):
    await db.settings.update_one({"_id": "main"}, {"$set": patch}, upsert=True)
    return await get_settings()


def oanda_creds(s):
    adm = tenant.is_admin()
    token = (os.environ.get("OANDA_API_TOKEN") if adm else "") or s.get("oanda_token")
    acct = (os.environ.get("OANDA_ACCOUNT_ID") if adm else "") or s.get("oanda_account")
    return token, acct, s.get("oanda_env", "practice")
