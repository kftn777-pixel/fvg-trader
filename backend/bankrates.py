"""Commercial bank buy/sell rates from open bank sources of the quote-currency country."""
import logging
import re
import time
import httpx
from core import db, now_iso

log = logging.getLogger("bankrates")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}
MAX_AGE = 2 * 3600


async def _get(url, enc=None):
    async with httpx.AsyncClient(timeout=20, headers=UA, follow_redirects=True) as cl:
        r = await cl.get(url)
        r.raise_for_status()
    return r.content.decode(enc, errors="ignore") if enc else r.text


async def _mufg():
    html = await _get("https://www.murc-kawasesouba.jp/fx/index.php", "shift_jis")
    rows = re.findall(r'<td class="t_center">([A-Z]{3})</td>\s*<td class="t_right">\s*([\d.]+)\s*</td>\s*<td class="t_right">\s*([\d.]+)', html)
    return {c: {"buy": float(ttb), "sell": float(tts)} for c, tts, ttb in rows}


async def _smbc():
    html = await _get("https://www.smbc.co.jp/ex/ExchangeServlet?ScreenID=real", "shift_jis")
    txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", html))
    rows = re.findall(r"（1\s*([A-Z]{3})）[|\s]*([\d.,]+)[|\s]*([\d.,]+)", txt)
    return {c: {"buy": float(ttb.replace(",", "")), "sell": float(tts.replace(",", ""))} for c, ttb, tts in rows}


async def _westpac():
    async with httpx.AsyncClient(timeout=20, headers=UA) as cl:
        r = await cl.get("https://www.westpac.com.au/bin/getJsonRates.wbc.fx.json")
        r.raise_for_status()
    prods = r.json()["data"]["Brands"]["WBC"]["Portfolios"]["FX"]["Products"]
    out = {}
    for c, p in prods.items():
        x = p["Rates"].get(c, {})
        try:
            out[c] = {"buy": 1 / float(x["buyTT"]), "sell": 1 / float(x["sellTT"])}
        except (KeyError, ValueError, ZeroDivisionError):
            continue
    return out


BANKS = {
    "JPY": [("MUFG", _mufg), ("SMBC", _smbc)],
    "AUD": [("Westpac", _westpac)],
}


def coverage():
    return {q: [b for b, _ in v] for q, v in BANKS.items()}


async def collect():
    """Takes one snapshot from every bank source; stores averages per pair."""
    stored = 0
    for quote, banks in BANKS.items():
        per_base = {}
        for name, fn in banks:
            try:
                for base, r in (await fn()).items():
                    if r["buy"] > 0 and r["sell"] > 0:
                        per_base.setdefault(base, []).append({"bank": name, **r})
            except Exception as e:  # noqa: BLE001
                log.warning("bank %s failed: %s", name, e)
        t = int(time.time())
        for base, quotes in per_base.items():
            buy = sum(q["buy"] for q in quotes) / len(quotes)
            sell = sum(q["sell"] for q in quotes) / len(quotes)
            await db.bank_rates.insert_one({"pair": base + quote, "t": t, "buy": buy, "sell": sell, "mid": (buy + sell) / 2,
                                            "banks": [q["bank"] for q in quotes], "detail": quotes, "at": now_iso()})
            stored += 1
    return stored


async def bank_series(sym):
    quote = sym[3:6]
    if quote not in BANKS:
        return None
    last = await db.bank_rates.find_one({"pair": sym}, {"_id": 0, "t": 1}, sort=[("t", -1)])
    if not last or last["t"] + MAX_AGE < time.time():
        await collect()
    docs = await db.bank_rates.find({"pair": sym}, {"_id": 0, "t": 1, "buy": 1, "sell": 1, "mid": 1, "banks": 1}).sort("t", 1).to_list(5000)
    if not docs:
        return None
    return {"banks": docs[-1]["banks"], "points": [(d["t"], d["buy"], d["sell"], d["mid"]) for d in docs]}


def align_bank(series, times):
    """Per candle: latest snapshot ≤ candle close (t + bar); None before first snapshot."""
    if not series:
        return []
    pts, out, j, last = series["points"], [], 0, None
    step = times[1] - times[0] if len(times) > 1 else 0
    for k, t in enumerate(times):
        lim = float("inf") if k == len(times) - 1 else t + step
        while j < len(pts) and pts[j][0] <= lim:
            last = pts[j]
            j += 1
        out.append(last)
    return out
