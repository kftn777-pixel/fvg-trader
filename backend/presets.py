"""Named sets («релизы») of the main-strategy settings: save current, apply in one click, overwrite, rename, compare any two or with current."""
from datetime import datetime
import atsim
import autotrade as at
import execcost
from core import db, get_settings, new_id, now_iso, save_settings, STRATEGY_NAMES
from engine import engine_params
from stats import metrics
import preset_hints as ph

KEYS = ["engine", "disabled_pairs", "pruned_blocked", "groups", "pairs", "limit_cancel_bars", "risk_limit_pct", "default_risk_pct", "exec_costs", "bt_deposit", "bt_vision", "bt_margin"]
AT_KEYS = ["risk_pct", "max_open", "daily_loss_pct", "one_per_pair", "pair_mode", "sources", "broker_only",
           "grid", "grid_rec", "grid_cfg", "grid_keys", "wtp", "wtp_strats", "cgrid", "cgrid_cfg"]
ORDER = ["engine", "autotrade", "pairs", "groups", "disabled_pairs", "pruned_blocked", "limit_cancel_bars", "risk_limit_pct", "default_risk_pct",
         "bt_deposit", "bt_vision", "bt_margin", "exec_costs"]
MAX = 100
LABELS = {
    "engine.lookback_w": "Глубина поиска W фракталов, недель", "engine.frac_period": "Фрактал Williams, period", "engine.min_fvg_atr": "Мин. размер FVG, ×ATR",
    "engine.dev_atr": "Мин. фитиль девиации, ×ATR H4", "engine.sl_buf_atr": "Буфер стопа, ×ATR H4", "engine.spread_pips": "Спред, пунктов",
    "engine.arm_bars": "Окно ожидания H4 FVG, свечей", "engine.range_len": "Длина боковика H4, свечей", "engine.be_on": "Безубыток включён", "engine.be_skip": "Стратегии без безубытка", "engine.skip": "Выключенные срезы (самоанализ)",
    "engine.target": "Цели по стратегиям (самоанализ)", "engine.hold_tp": "Держать за тейком (связки, +R)", "engine.be_at_r": "Безубыток при движении, R",
    "engine.blocked": "Отключённые связки пара × стратегия", "pairs": "Пары", "disabled_pairs": "Отключённые пары",
    "pruned_blocked": "Связки, отключённые по убыточности", "limit_cancel_bars": "Отмена лимитки через, свечей H4", "risk_limit_pct": "Лимит риска на валюту, %",
    "default_risk_pct": "Риск сигнала по умолчанию, %", "bt_deposit": "Депозит бэктеста «как в автоторговле»", "bt_vision": "Фото-фильтр ИИ в бэктесте", "bt_margin.on": "Бэктест: учитывать маржу", "bt_margin.lev": "Бэктест: плечо (вручную)", "bt_margin.mc": "Бэктест: Margin Call, % (вручную)",
    "bt_margin.manual": "Бэктест: плечо и Margin Call вручную, а не со счёта MT5", "bt_margin.guard": "Бэктест: защита от Margin Call",
    "bt_margin.guard_pct": "Бэктест: защита — запас до Margin Call не ниже, %", "bt_margin.guard_mode": "Бэктест: защита — режим",
    "autotrade.risk_pct": "Автоторговля: риск на сделку, %", "autotrade.max_open": "Автоторговля: макс. открытых",
    "autotrade.daily_loss_pct": "Автоторговля: дневной стоп, %", "autotrade.one_per_pair": "Автоторговля: одна сделка на пару",
    "autotrade.pair_mode": "Автоторговля: режим занятой пары", "autotrade.broker_only": "Автоторговля: только символы брокера",
    "autotrade.sources.main": "Автоторговля: сигналы движка", "autotrade.sources.bo": "Автоторговля: пробои W",
    "groups.indices": "Индексы в основной стратегии", "groups.stocks": "Акции в основной стратегии", "groups.commodities": "Товары в основной стратегии",
    "exec_costs.enabled": "Бэктест: исполнение как у брокера", "exec_costs.deposit": "Бэктест: депозит", "exec_costs.risk_pct": "Бэктест: риск, %",
    "exec_costs.delay_s": "Бэктест: задержка исполнения, с", "exec_costs.broker_only": "Бэктест: только символы брокера",
    "exec_costs.commission": "Бэктест: комиссия за лот", "exec_costs.swap": "Бэктест: учитывать своп",
}


def label(k):
    if k in LABELS or k in ph.LABELS:
        return LABELS.get(k) or ph.LABELS[k]
    p = k.split(".")
    if k.startswith("engine.enabled.") and len(p) == 3:
        return f"Стратегия {STRATEGY_NAMES.get(p[2], p[2])}"
    if k.startswith("engine.range_tp_cap."):
        return f"Ограничение тейка {p[-1]}"
    if k.startswith("engine.stop"):
        return "Стоп: " + " · ".join(p[1:])
    return k


async def snapshot():
    s = await get_settings()
    raw = await db.settings.find_one({"_id": "main"}, {"_id": 0, "pairs": 1, "autotrade": 1}) or {}
    a = {**at.DEFAULT, **(raw.get("autotrade") or {})}
    return {"engine": engine_params(s), "disabled_pairs": sorted(s.get("disabled_pairs") or []), "pruned_blocked": sorted(s.get("pruned_blocked") or []),
            "groups": s["groups"], "pairs": raw.get("pairs") or s["base_pairs"], "limit_cancel_bars": s.get("limit_cancel_bars"),
            "risk_limit_pct": s.get("risk_limit_pct"), "default_risk_pct": s.get("default_risk_pct"), "exec_costs": await execcost.config(),
            "bt_deposit": await atsim.deposit(), "bt_vision": bool(s.get("bt_vision")), "bt_margin": {**atsim.MARGIN_DEFAULT, **(s.get("bt_margin") or {})}, "autotrade": {k: a.get(k) for k in AT_KEYS}}


def _flat(d, pre=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and v:
            out.update(_flat(v, f"{pre}{k}."))
        else:
            out[f"{pre}{k}"] = v
    return out


def _common(a, b):
    """Autotrade keys saved by only one side (releases from before a key was added) are left out of the comparison."""
    ka, kb = set((a or {}).get("autotrade") or {}), set((b or {}).get("autotrade") or {})
    cut = lambda x, keep: {**x, "autotrade": {k: v for k, v in (x.get("autotrade") or {}).items() if k in keep}} if x else x  # noqa: E731
    return cut(a, kb), cut(b, ka)


def diff(a, b):
    fa, fb = _flat(a or {}), _flat(b or {})
    rows = []
    for k in sorted(set(fa) | set(fb), key=lambda k: (ORDER.index(k.split(".")[0]) if k.split(".")[0] in ORDER else 99, k)):
        x, y = fa.get(k), fb.get(k)
        if isinstance(x, list) or isinstance(y, list):
            sx, sy = set(x or []), set(y or [])
            if sx != sy:
                rows.append({"key": k, "label": label(k), "list": True, "added": sorted(sy - sx), "removed": sorted(sx - sy), "from_n": len(sx), "to_n": len(sy)})
        elif x != y:
            rows.append({"key": k, "label": label(k), "from": x, "to": y})
    return rows


def _max_dd(rs):
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return round(dd, 2)


RERUN = ("engine", "exec_costs", "pairs", "groups", "limit_cancel_bars")


def stale(run_snap, snap):
    """Settings of this release that the last backtest run did not use (its trades can't show them) — None if the run kept no snapshot."""
    if not run_snap:
        return None
    out = []
    for r in diff({k: run_snap.get(k) for k in RERUN}, {k: snap.get(k) for k in RERUN}):
        k = r["key"]
        if k == "engine.blocked":
            hit = bool(r["removed"])
        elif k == "pairs":
            hit = bool(r["added"])
        elif k.startswith(("engine.enabled.", "groups.")):
            hit = bool(r["to"]) and not r["from"]
        else:
            hit = True
        if hit:
            out.append(r["label"])
    return out


async def results(snap):
    """Backtest result now: engine trades with the current on/off rules + the «как в автоторговле» deposit replay."""
    s = await get_settings()
    P = engine_params(s)
    off, blocked, pairs = set(s.get("disabled_pairs") or []), set(P.get("blocked") or []), set(s["pairs"])
    import vision
    cut = await vision.bt_cut_ids()
    ts = await db.trades.find({"origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}},
                              {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "result_r": 1, "closed_time": 1, "setup_time": 1}).to_list(200000)
    ts = sorted((t for t in ts if t["symbol"] in pairs and t["symbol"] not in off and P["enabled"].get(t["strategy"], True)
                 and f"{t['symbol']}|{t['strategy']}" not in blocked and t["id"] not in cut), key=lambda t: t.get("closed_time") or t["setup_time"])
    rs = [t["result_r"] for t in ts]
    m = metrics(rs)
    run = await db.backtest_runs.find_one({"status": "done"}, {"_id": 0, "finished": 1, "started": 1, "bars": 1, "snap": 1}, sort=[("started", -1)]) or {}
    sim = await atsim.run()
    return {"bt_at": run.get("finished") or run.get("started"), "bt_bars": run.get("bars"), "stale": stale(run.get("snap"), snap),
            "engine": {k: m[k] for k in ("n", "winrate", "total_r", "pf", "avg_r", "wins", "losses", "be")} | {"max_dd_r": _max_dd(rs)},
            "auto": {"deposit": sim["deposit"], "final": sim["final"], "return_pct": sim["return_pct"], "max_dd_pct": sim["max_dd_pct"],
                     "taken": sim["taken"], "winrate": sim["metrics"]["winrate"], "total_r": sim["metrics"]["total_r"]} if sim["signals"] else None}


async def _busy():
    import backtest as bt
    if bt.running():
        raise ValueError("идёт бэктест — дождитесь окончания, чтобы итог релиза был полным")


def _name(name):
    return (name or "").strip()[:60] or f"Релиз от {datetime.now(at.MSK).strftime('%d.%m.%Y %H:%M')}"


async def listing():
    cur = await snapshot()
    docs = await db.presets.find({}, {"_id": 0}).sort("created_at", 1).to_list(MAX)
    out, prev = [], None
    for p in docs:
        out.append({k: p.get(k) for k in ("id", "name", "created_at", "updated_at", "applied_at", "metrics")} |
                   {"diff_prev": diff(*_common(prev["settings"], p["settings"])) if prev else [], "prev_name": prev and prev["name"],
                    "n_vs_current": len(diff(*_common(p["settings"], cur)))})
        prev = p
    for x in out:
        x["active"] = x["n_vs_current"] == 0
    return {"items": out[::-1], "max": MAX}


async def create(name, busy_ok=False):
    if await db.presets.count_documents({}) >= MAX:
        raise ValueError(f"не больше {MAX} релизов — удалите старые")
    if not busy_ok:
        await _busy()
    snap = await snapshot()
    doc = {"id": new_id(), "name": _name(name), "created_at": now_iso(), "updated_at": None, "applied_at": None,
           "settings": snap, "metrics": await results(snap)}
    await db.presets.insert_one(dict(doc))
    return {k: v for k, v in doc.items() if k != "settings"}


async def _get(pid):
    p = await db.presets.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise LookupError("релиз не найден")
    return p


async def rename(pid, name):
    await _get(pid)
    await db.presets.update_one({"id": pid}, {"$set": {"name": _name(name)}})
    return {"id": pid, "name": _name(name)}


async def overwrite(pid):
    await _get(pid)
    await _busy()
    snap = await snapshot()
    upd = {"settings": snap, "metrics": await results(snap), "updated_at": now_iso()}
    await db.presets.update_one({"id": pid}, {"$set": upd})
    return {"id": pid, "updated_at": upd["updated_at"]}


async def remove(pid):
    await _get(pid)
    await db.presets.delete_one({"id": pid})
    return {"id": pid}


async def apply(pid):
    p = await _get(pid)
    cfg, cur = p["settings"], await snapshot()
    changes = diff(*_common(cur, cfg))
    raw = await db.settings.find_one({"_id": "main"}, {"_id": 0, "autotrade": 1}) or {}
    await save_settings({**{k: cfg[k] for k in KEYS if k in cfg}, "autotrade": {**(raw.get("autotrade") or {}), **cfg.get("autotrade", {})}})
    await db.presets.update_one({"id": pid}, {"$set": {"applied_at": now_iso()}})
    return {"id": pid, "name": p["name"], "changed": len(changes)}


async def _side(x):
    if x == "current":
        snap = await snapshot()
        return {"id": "current", "name": "Текущие настройки", "settings": snap, "metrics": await results(snap)}
    return await _get(x)


async def compare(a, b):
    A, B = await _side(a), await _side(b)
    return {"a": {k: A.get(k) for k in ("id", "name", "created_at", "metrics")}, "b": {k: B.get(k) for k in ("id", "name", "created_at", "metrics")},
            "diff": diff(*_common(A["settings"], B["settings"]))}


def _row(k, fr, fc):
    saved, x, y = k in fr, fr.get(k), fc.get(k)
    row = {"key": k, "label": label(k), "saved": saved, "hint": ph.hint(k)}
    if isinstance(x, list) or isinstance(y, list):
        sx, sy = set(x or []), set(y or [])
        return {**row, "list": True, "rel": sorted(sx), "cur": sorted(sy), "n_rel": len(sx), "n_cur": len(sy), "diff": saved and sx != sy,
                "added": sorted(sy - sx), "removed": sorted(sx - sy)}
    return {**row, "rel": x, "cur": y, "diff": saved and x != y}


async def table(pid):
    """Every setting of the release by section next to the value in force now (polled by the page), with what raising it does to R and $."""
    p = await _get(pid)
    fr, fc = _flat(p["settings"]), _flat(await snapshot())
    keys = sorted(set(fr) | set(fc), key=lambda k: (ORDER.index(k.split(".")[0]) if k.split(".")[0] in ORDER else 99, k))
    by = {}
    for k in keys:
        by.setdefault(ph.section(k), []).append(_row(k, fr, fc))
    sections = [{"key": sk, "name": name, "rows": by[sk], "n_diff": sum(1 for r in by[sk] if r["diff"])} for sk, name in ph.SECTIONS if sk in by]
    return {"id": p["id"], "name": p["name"], "created_at": p.get("created_at"), "updated_at": p.get("updated_at"), "at": now_iso(),
            "sections": sections, "n_diff": sum(s["n_diff"] for s in sections), "n": len(keys)}
