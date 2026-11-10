"""«Совет: держать / закрыть» for an open position — weighted factors: + towards holding to the take, − towards closing / the early exit.
Each factor: weight (max points) × signal −1…+1; the advisor's factors are scaled by its hit rate on this pair. Sum −100…+100:
≥ +10 — hold to the take, ≤ −10 — close / take the early exit, between — keep the plan."""
LIMIT = 10
W = {"ev": 25, "p_tp": 15, "run": 15, "opp_sz": 10, "rev": 10, "state": 10, "pair": 8, "combo": 7}
IMB = lambda x: "крупный" if x >= 1 else "средний" if x >= 0.5 else "малый"  # noqa: E731


def _clip(x):
    return max(-1.0, min(1.0, x))


def _stars(v):
    return f"{v['stars']:g}★ · место {v['place']} из {v['of']}" if v and v.get("place") else None


def _seq(seq, ib):
    """Imbalances after the entry: the latest run in one direction and the first two against the position vs the entry one."""
    out = []
    if seq:
        sg, run = seq[-1][1], []
        for x in reversed(seq):
            if x[1] != sg:
                break
            run.append(x[2])
        tot = sum(run)
        s = sg * min(1.0, tot / 1.5) * (1.0 if len(run) >= 2 or tot >= 1 else 0.6)
        sizes = " + ".join(f"{IMB(v)} {v:.2f}" for v in reversed(run))
        out.append(("run", "Серия имбалансов", s, f"{len(run)} подряд {'по сделке' if sg > 0 else 'против сделки'}: {sizes} ATR = {tot:.2f} ATR"))
    else:
        out.append(("run", "Серия имбалансов", 0.0, "после входа новых H4-имбалансов нет"))
    opp = [x[2] for x in seq if x[1] < 0][:2]
    if opp:
        base = max(ib or 0, 0.3)
        tot = sum(opp)
        s = -_clip(max(0.0, tot / base - 0.5))
        parts = ", ".join(f"{n}-й {IMB(v)} {v:.2f} ATR" for n, v in enumerate(opp, 1))
        out.append(("opp_sz", "Встречные имбалансы против входного", s, f"{parts} — вместе {tot:.2f} против входного {ib:.2f} ATR" if ib else f"{parts}"))
    return out


def build(c):
    """c: r_now, rr, odds (raw posodds), pair, combo, inst {rev_pct, rev_n, acc_tp}, seq [(k, ±1, ATR)], ib."""
    od, inst = c.get("odds") or {}, c.get("inst") or {}
    acc = inst.get("acc_tp")
    k = 1.0 if acc is None else max(0.6, min(1.0, acc / 65))
    f = []
    if od.get("group"):
        if od.get("ev_exit") is not None:
            f.append(("ev", "Ожидание советника", _clip((od["ev_hold"] - od["ev_exit"]) / 0.3) * k,
                      f"до цели в среднем {od['ev_hold']:+.2f}R, ранний выход {od['ev_exit']:+.2f}R"))
        else:
            f.append(("ev", "Ожидание советника", _clip(od["ev_hold"] / 0.5) * k, f"держать до цели в среднем {od['ev_hold']:+.2f}R, лучше раннего выхода нет"))
        if od.get("p_tp") is not None and c.get("rr"):
            be = 1 / (1 + c["rr"])
            f.append(("p_tp", "Вероятность тейка", _clip((od["p_tp"] - be) / 0.25) * k,
                      f"{round(100 * od['p_tp'])}% при безубыточных {round(100 * be)}% для {c['rr']:g}R"))
    f += _seq(c.get("seq") or [], c.get("ib"))
    if any(x[1] < 0 for x in c.get("seq") or []):
        rp, lp = inst.get("rev_pct"), inst.get("loss_pct")
        now = (c.get("rv") or {}).get("rev_now")
        if now:
            f.append(("rev", "Вероятность разворота сейчас", -_clip((now["p"] - (lp or 50)) / 20),
                      f"{now['p']}% похожих сделок ({now['level']}, {now['n']}) с {'более сильным, чем входной,' if now['strong'] else 'таким'} встречным имбалансом "
                      f"на этом уровне закрылись в минус; обычно по паре — {lp}%"))
        else:
            f.append(("rev", "Разворот после встречного имбаланса", -_clip((rp - (lp or 50)) / 20) if rp is not None else 0.0,
                  f"после первого встречного сделки по паре закрывались в минус в {rp}% ({inst.get('rev_n')}), обычно — в {lp}%" if rp is not None else "истории по паре мало"))
    ex, cn, rn = od.get("exit_r"), od.get("cancel_r"), c.get("r_now") or 0
    if ex is not None and rn >= ex:
        f.append(("state", "Текущее положение", -1.0, f"цена уже за точкой раннего выхода (+{ex}R) — выгоднее зафиксировать"))
    elif cn is not None and rn <= -cn:
        f.append(("state", "Текущее положение", -1.0, f"глубже точки отмены (−{cn}R): 90% победителей так далеко не уходили"))
    for key, name, v in (("pair", "Рейтинг пары", c.get("pair")), ("combo", "Рейтинг пары + стратегии", c.get("combo"))):
        if v and v.get("stars") is not None:
            f.append((key, name, (v["stars"] - 3) / 2, f"{_stars(v)} · {v['total_r']:+.1f}R за {v['n']} сделок"))
    rows = [{"key": key, "name": name, "w": W[key], "pts": round(W[key] * s), "note": note} for key, name, s, note in f]
    rows.sort(key=lambda x: -abs(x["pts"]))
    total = sum(x["pts"] for x in rows)
    label = "hold" if total >= LIMIT else "close" if total <= -LIMIT else "plan"
    return {"score": total, "label": label, "factors": rows,
            "trust": {"acc": acc, "k": round(k, 2)} if acc is not None else None}
