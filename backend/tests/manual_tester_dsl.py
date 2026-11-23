"""Offline check of the tester DSL + LLM build on a real history (no HTTP)."""
import asyncio
import sys
import time

sys.path.insert(0, "/app/backend")
import tenant  # noqa: E402,F401
import tester  # noqa: E402
import tester_dsl as dsl  # noqa: E402

SPEC = {"name": "EMA pullback", "timeframe": "H4", "sides": "both",
        "long": [{"a": {"src": "close"}, "op": ">", "b": {"src": "ema", "period": 200}}, {"a": {"src": "rsi", "period": 14}, "op": "crosses_above", "b": {"src": "value", "value": 30}},
                 {"pattern": "candle_bull", "tf": "D1"}],
        "short": [{"a": {"src": "close"}, "op": "<", "b": {"src": "ema", "period": 200}}, {"a": {"src": "rsi", "period": 14}, "op": "crosses_below", "b": {"src": "value", "value": 70}}],
        "stop": {"type": "atr", "mult": 1.5}, "target": {"type": "rr", "value": 2}, "breakeven_r": 1}


async def main():
    s = dsl.validate(SPEC)
    print("\n".join(tester.describe(s)))
    t = time.time()
    ctx = await tester._ctx("EURUSD", s, 5)
    print("bars", ctx.b.n, "htf", {k: v.n for k, v in ctx.htf.items()})
    tr = dsl.simulate(s, ctx, tester._start_t(5), 0.00012)
    print("trades", len(tr), "sec", round(time.time() - t, 2))
    res = tester.analyze([{**x, "symbol": "EURUSD"} for x in tr], s)
    print(res["metrics"])
    print([(x["slice"], x["key"], x["n"], x["expectancy"]) for x in res["strengths"][:3]])
    for o in ("tp", "sl", "be", "time", "exit", "open"):
        print(o, sum(1 for x in tr if x["outcome"] == o))
    # sanity: no trade overlaps, sl/tp sides
    for a, b in zip(tr, tr[1:]):
        assert b["signal_t"] >= a["exit_t"] - 14400, (a, b)
    for x in tr:
        d = 1 if x["direction"] == "long" else -1
        assert (x["entry"] - x["sl"]) * d > 0 and (x["tp"] - x["entry"]) * d > 0
    if "--ai" in sys.argv:
        spec, notes = await tester.build_spec("Покупаю, когда цена выше 50 EMA на дневке и на H4 появляется бычий FVG; стоп за последним фракталом, тейк 3R. Продаю зеркально.")
        print(spec, "\nNOTES:", notes)
        print("\n".join(tester.describe(spec)))

asyncio.run(main())
