"""Manual check of the position-card odds model (admin data): builds it and prints a few forecasts."""
import asyncio
import time

import posodds


async def main():
    t0 = time.time()
    await posodds._run()
    m = await posodds.model()
    print("rows", m["n"], "built in", round(time.time() - t0, 1), "s")
    from collections import Counter
    doc = await posodds.db.posodds.find_one({"_id": "model"}, {"rows": 1})
    print("imb buckets", Counter(r[posodds.IB] for r in doc["rows"]))
    print("acc all", {k: v for k, v in m["acc"].items() if k.startswith("all|")})
    for kd, st, ib, base, r, rr in [("forex", "S2", 0.7, "EURUSD", 0.0, 2.5), ("forex", "S2", 0.7, "EURUSD", 0.8, 2.5), ("forex", "S3", 1.3, "GBPUSD", -0.4, 3.0),
                                    ("metals", "S1", 0.3, "XAUUSD", 0.2, 2.0), ("indices", "R-A", None, "US500", 0.0, 2.0), ("crypto", "BO", None, "BTCUSDT", 0.5, 3.0)]:
        o = await posodds.odds(kd, st, ib, base, r, rr)
        print(kd, st, ib, r, {k: o.get(k) for k in ("group", "key", "p_tp", "p_ex", "exit_r", "ev_exit", "ev_hold", "cancel_r", "n", "n_cond", "inst_false", "inst_false_n", "inst_n", "k_false")}, o.get("acc"))


asyncio.run(main())
