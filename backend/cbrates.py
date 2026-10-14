import csv
import io
import logging
import time
from datetime import datetime, timedelta, timezone
import httpx
from core import db

log = logging.getLogger("cbrates")
UA = {"User-Agent": "Mozilla/5.0 (FVG Trader)"}
TTL = 6 * 3600
NAMES = {"BoC": "Банк Канады", "BoE": "Банк Англии", "RBA": "РБА", "ECB": "фиксинг ЕЦБ"}
ECB_CCY = ["USD", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD"]
_mem = {}


def _day(s, fmt="%Y-%m-%d"):
    return int(datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp())


def _start(days=800):
    return datetime.now(timezone.utc) - timedelta(days=days)


async def _get(url, params=None):
    async with httpx.AsyncClient(timeout=20, headers=UA, follow_redirects=True) as cl:
        r = await cl.get(url, params=params)
        r.raise_for_status()
        return r.text


async def _ecb():
    txt = await _get(f"https://data-api.ecb.europa.eu/service/data/EXR/D.{'+'.join(ECB_CCY)}.EUR.SP00.A",
                     {"format": "csvdata", "startPeriod": _start().strftime("%Y-%m-%d")})
    out = {}
    for r in csv.DictReader(io.StringIO(txt)):
        if r.get("OBS_VALUE"):
            out.setdefault(r["CURRENCY"], {})[_day(r["TIME_PERIOD"])] = float(r["OBS_VALUE"])
    return out


async def _boc():
    series = ",".join(f"FX{c}CAD" for c in ["USD", "EUR", "GBP", "AUD", "NZD"])
    import json
    data = json.loads(await _get(f"https://www.bankofcanada.ca/valet/observations/{series}/json",
                                 {"start_date": _start().strftime("%Y-%m-%d")}))
    out = {}
    for o in data["observations"]:
        for k, v in o.items():
            if k.startswith("FX") and v.get("v"):
                out.setdefault(k[2:5], {})[_day(o["d"])] = float(v["v"])
    return out


async def _boe():
    txt = await _get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp",
                     {"csv.x": "yes", "Datefrom": _start().strftime("%d/%b/%Y"), "Dateto": "now",
                      "SeriesCodes": "XUDLERS", "CSVF": "TN", "UsingCodes": "Y", "VPD": "Y", "VFD": "N"})
    out = {}
    for r in csv.DictReader(io.StringIO(txt)):
        if r.get("XUDLERS"):
            out[_day(r["DATE"], "%d %b %Y")] = 1 / float(r["XUDLERS"])
    return {"EUR": out}


async def _rba():
    txt = (await _get("https://www.rba.gov.au/statistics/tables/csv/f11.1-data.csv")).lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(txt)))
    hdr = next(r for r in rows if r and r[0] == "Units")
    idx = {c: hdr.index(c) for c in ("EUR", "GBP") if c in hdr}
    out = {c: {} for c in idx}
    for r in rows:
        try:
            t = _day(r[0], "%d-%b-%Y")
        except (ValueError, IndexError):
            continue
        for c, i in idx.items():
            if i < len(r) and r[i]:
                out[c][t] = 1 / float(r[i])
    return out


PROVIDERS = {"ECB": _ecb, "BoC": _boc, "BoE": _boe, "RBA": _rba}


async def _provider(name):
    m = _mem.get(name)
    if m and m[0] + TTL > time.time():
        return m[1]
    doc = await db.cb_cache.find_one({"_id": name})
    if doc and doc["fetched"] + TTL > time.time():
        data = {c: {int(k): v for k, v in s.items()} for c, s in doc["data"].items()}
        _mem[name] = (doc["fetched"], data)
        return data
    try:
        data = await PROVIDERS[name]()
    except Exception as e:  # noqa: BLE001
        log.warning("CB %s failed: %s", name, e)
        if doc:
            return {c: {int(k): v for k, v in s.items()} for c, s in doc["data"].items()}
        raise
    now = time.time()
    await db.cb_cache.replace_one({"_id": name}, {"_id": name, "fetched": now,
                                                   "data": {c: {str(k): v for k, v in s.items()} for c, s in data.items()}}, upsert=True)
    _mem[name] = (now, data)
    return data


def _native(base, quote):
    if quote == "CAD" and base in ("USD", "EUR", "GBP", "AUD", "NZD"):
        return "BoC"
    if quote == "GBP" and base == "EUR":
        return "BoE"
    if quote == "AUD" and base in ("EUR", "GBP"):
        return "RBA"
    return None


async def _ecb_cross(base, quote):
    e = await _provider("ECB")
    qs, bs = (e.get(quote) if quote != "EUR" else None), (e.get(base) if base != "EUR" else None)
    if (quote != "EUR" and not qs) or (base != "EUR" and not bs):
        return None
    days = sorted(set(qs or {}) & set(bs or {})) if qs and bs else sorted(qs or bs)
    return {d: (qs[d] if qs else 1) / (bs[d] if bs else 1) for d in days}


async def cb_series(sym):
    """Official rate of the pair from the quote currency's central bank, fallback ECB fixing."""
    base, quote = sym[:3], sym[3:6]
    if base == "XAU":
        return None
    src = _native(base, quote)
    pts = None
    if src:
        try:
            pts = (await _provider(src)).get(base)
        except Exception:  # noqa: BLE001
            pts = None
    if not pts:
        src = "ECB"
        try:
            pts = await _ecb_cross(base, quote)
        except Exception:  # noqa: BLE001
            return None
    if not pts:
        return None
    return {"source": src, "label": NAMES[src], "points": sorted(pts.items())}


def align(series, times):
    """Step-aligns daily CB points to candle times (value of the last published day ≤ candle)."""
    if not series:
        return []
    pts, out, j, last = series["points"], [], 0, None
    for t in times:
        while j < len(pts) and pts[j][0] <= t:
            last = pts[j][1]
            j += 1
        out.append(last)
    return out
