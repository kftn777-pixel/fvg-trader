# Independent recompute of n / p_grp / avg_post / ret_pct for a few pairs from posttp._items + grid._bars + posttp._path
import asyncio
import sys
from collections import defaultdict
import numpy as np

sys.path.insert(0, "/app/backend")
import posttp  # noqa: E402
import grid  # noqa: E402
from core import db  # noqa: E402


async def main():
    m = await db.posttp.find_one({"_id": "model"}, {"_id": 0})
    print("model at", m["at"], "n", m["n"], "n_items", m["n_items"])
    items = await posttp._items()
    print("items now", len(items))
    by = defaultdict(list)
    for it in items:
        by[it["base"]].append(it)
    pairs = sorted(m["pair"].items(), key=lambda kv: -kv[1]["n"])[:2] + [kv for kv in m["pair"].items() if kv[0] in ("NGAS", "GBPCAD")]
    for base, st in pairs:
        xs = by[base]
        bysym = defaultdict(list)
        for it in xs:
            bysym[it["sym"]].append(it)
        post, back, rr = [], [], []
        for sym, its in bysym.items():
            bars = await grid._bars(sym, min(i["end"] for i in its) - 86400)
            ts = [b["t"] for b in bars]
            for it in its:
                p = posttp._path(it, bars, ts) if bars else None
                if not p:
                    continue
                post.append(max(0.0, max(f for f, _, _ in p)))
                back.append(max(0.0, max(a for _, a, _ in p)))
                rr.append(it["rr"])
                # independent check of the window: number of distinct days after take day
        post, back = np.array(post), np.array(back)
        n = len(post)
        mine = {"n": n, "p_grp": round(100 * float((post >= 1).mean())) if n else None, "avg_post": round(float(post.mean()), 2) if n else None,
                "ret_pct": round(100 * float((back >= 0.1).mean())) if n else None, "entry_pct": round(100 * float((back >= np.array(rr)).mean())) if n else None}
        model = {k: st[k] for k in mine}
        print(base, "MODEL", model, "RECOMPUTED", mine, "OK" if mine == model else "MISMATCH")
        print("   hold", st["hold"], "advice", st["advice"])


asyncio.run(main())
