"""Preview ↔ live site: side-by-side table of settings / autotrade config / backtest totals, and one-click copy of the site's settings here.
Uses the existing key-protected data-transfer endpoints of the other install (manifest + pseudo settings pages)."""
import asyncio
import json

import datasync as ds
from core import get_settings, now_iso, save_settings

COLS = ("@settings", "@autotrade", "@vision")
GROUP = {"@settings": "Настройки", "@autotrade": "Автоторговля", "@vision": "Фото-фильтр"}
LABELS = {
    "risk_limit_pct": "Лимит суммарного риска, %", "default_risk_pct": "Риск на сделку, %", "limit_cancel_bars": "Отмена лимитки, баров H4",
    "candle_source": "Источник свечей", "tv_exchange": "Биржа TradingView", "signal_source": "Источник сигналов", "pairs": "Пары",
    "disabled_pairs": "Выключенные пары", "pruned_blocked": "Отсечённые связки", "groups": "Группы инструментов", "bt_deposit": "Депозит бэктеста",
    "bt_vision": "Фото-фильтр в бэктесте", "usd_compound": "Сложный процент $",
    "engine.arm_bars": "Движок · ожидание сетапа, баров", "engine.min_fvg_atr": "Движок · мин. FVG, ATR", "engine.sl_buf_atr": "Движок · буфер стопа, ATR",
    "engine.be_on": "Движок · безубыток вкл.", "engine.be_at_r": "Движок · безубыток при, R", "engine.dev_atr": "Движок · допуск, ATR", "engine.blocked": "Движок · заблокированные связки",
    "engine.enabled": "Движок · включённые стратегии", "engine.range_tp_cap": "Движок · потолок тейка боковика", "engine.lookback_w": "Движок · глубина W, недель",
    "engine.frac_period": "Движок · период фракталов", "engine.spread_pips": "Движок · спред, пипсы", "engine.range_len": "Движок · длина боковика",
    "risk_pct": "Риск на сделку, %", "max_open": "Макс. открытых позиций", "daily_loss_pct": "Дневной стоп-лосс, %", "sources": "Источники сигналов",
    "one_per_pair": "Одна позиция на пару", "broker_only": "Только инструменты брокера", "pair_mode": "Режим пары", "grid": "Сетка",
    "grid_rec": "Сетка по рекомендациям", "grid_cfg": "Параметры сетки", "grid_keys": "Связки с сеткой", "grid_oos": "Сетка: проверка на новых данных",
    "grid_auto": "Автоподбор сетки", "wtp": "Цель по W-фракталу", "wtp_strats": "W-цель: стратегии", "suffix": "Суффикс символов", "symbol_map": "Карта символов",
    "alerts": "Оповещения", "daily_summary": "Вечерняя сводка", "skip_alerts": "Оповещения о пропусках", "trail_map": "Трейлинг по связкам",
}


def _flat(d):
    out = {}
    for k, v in (d or {}).items():
        if isinstance(v, dict) and k in ("engine", "bt_margin", "exec_costs", "breakout"):
            for k2, v2 in v.items():
                out[f"{k}.{k2}"] = v2
        else:
            out[k] = v
    return out


def _show(v):
    if isinstance(v, list):
        return f"{len(v)} шт."
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, default=str)[:160]
    if isinstance(v, bool):
        return "да" if v else "нет"
    return v


def _same(a, b):
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def rows_of(group, here, site):
    fa, fb = _flat(here), _flat(site)
    out = []
    for k in sorted(set(fa) | set(fb)):
        a, b = fa.get(k), fb.get(k)
        row = {"group": group, "key": k, "label": LABELS.get(k) or k.replace(".", " · "), "here": _show(a), "site": _show(b), "diff": not _same(a, b)}
        if isinstance(a, list) or isinstance(b, list):
            sa, sb = {str(x) for x in a or []}, {str(x) for x in b or []}
            row["only_here"], row["only_site"] = sorted(sa - sb)[:80], sorted(sb - sa)[:80]
        out.append(row)
    return out


def bt_rows(here, site):
    def r(label, a, b):
        return {"label": label, "here": a, "site": b, "diff": a != b}
    out = [r("Сделок бэктеста", here["trades"], site["trades"]), r("Итог бэктеста, R", here["total_r"], site["total_r"])]
    for st in sorted(set(here["strategies"]) | set(site["strategies"])):
        a, b = here["strategies"].get(st) or {}, site["strategies"].get(st) or {}
        out.append(r(f"{st}: сделок / R", f"{a.get('n', 0)} / {a.get('total_r', 0)}", f"{b.get('n', 0)} / {b.get('total_r', 0)}"))
    hb, sb = here.get("breakouts") or {}, site.get("breakouts") or {}
    out.append(r("Пробои W: закрыто / R", f"{hb.get('closed', 0)} / {hb.get('total_r', 0)}", f"{sb.get('closed', 0)} / {sb.get('total_r', 0)}"))
    ha, sa = here.get("bt") or {}, site.get("bt") or {}
    for k, lbl in (("final", "Бэктест $: итоговый баланс"), ("max_dd_pct", "Бэктест $: макс. просадка, %"), ("taken", "Бэктест $: взято сделок"), ("signals", "Бэктест $: сигналов")):
        out.append(r(lbl, ha.get(k), sa.get(k)))
    return out


async def _remote_pseudo(url, key, col):
    docs = ds._unpack((await ds._remote(url, key, "data", {"col": col, "page": 0})).content)
    return docs[0] if docs else {}


async def saved():
    s = (await get_settings()).get("sync_remote") or {}
    return s.get("url") or "", s.get("key") or ""


async def remember(url, key):
    url, key = (url or "").strip().rstrip("/"), (key or "").strip()
    if not url or not key:
        u0, k0 = await saved()
        url, key = url or u0, key or k0
    if not url or not key:
        raise ValueError("укажите адрес сайта и ключ переноса данных (создаётся на сайте: Настройки → Перенос данных)")
    await save_settings({"sync_remote": {"url": url, "key": key}})
    return url, key


async def compare(url=None, key=None):
    url, key = await remember(url, key)
    m = await ds.remote_manifest(url, key)
    site = await asyncio.gather(*(_remote_pseudo(url, key, c) for c in COLS))
    here = [await ds._pseudo(c) for c in COLS]
    rows = [r for c, h, s in zip(COLS, here, site) for r in rows_of(GROUP[c], h, s)]
    return {"at": now_iso(), "url": url, "rows": rows, "bt": bt_rows(m["local"], m["fingerprint"]), "n_diff": sum(r["diff"] for r in rows),
            "settings_same": m["local"].get("settings_hash") == m["fingerprint"].get("settings_hash")}


async def copy_settings(url, key):
    """Settings, autotrade rules and the photo filter of the other install replace these (token/enabled/executor are kept)."""
    totals = {c: await ds.pull(url, key, c, 0) for c in COLS}
    site = dict(zip(COLS, await asyncio.gather(*(_remote_pseudo(url, key, c) for c in COLS))))
    for c, keys in (("@settings", ds.SETTINGS_KEYS), ("@vision", ds.VISION_KEYS)):
        gone = [k for k in keys if k not in site[c]]
        if gone:
            await ds.db.settings.update_one({"_id": "main"}, {"$unset": {k: "" for k in gone}})
    cur = (await ds._raw_settings()).get("autotrade") or {}
    await save_settings({"autotrade": {**{k: v for k, v in cur.items() if k in ds.AT_SKIP}, **{k: v for k, v in site["@autotrade"].items() if k not in ds.AT_SKIP}}})
    return totals


async def copy_from_site(url=None, key=None):
    """Backs up this install's settings, then overwrites them with the site's (autotrade stays off here: token/enabled/executor are kept)."""
    url, key = await remember(url, key)
    await ds.remote_manifest(url, key)
    parts = {c: [await ds._pseudo(c, local=True)] for c in COLS}
    await ds._store("backup", ds._pack({"version": ds.VERSION, "at": now_iso(), "sections": ["settings", "vision", "autotrade"], "parts": parts}),
                    sections=["settings", "vision", "autotrade"])
    totals = await copy_settings(url, key)
    await ds._log("pull", ["settings", "autotrade", "vision"], totals, now_iso(), url)
    return {"ok": True, "totals": totals, **await compare(url, key)}
