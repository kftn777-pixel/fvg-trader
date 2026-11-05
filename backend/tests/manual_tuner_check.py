import asyncio, time, sys
sys.path.insert(0, '/app/backend')
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')


async def main():
    import tuner, atsim, autotrade, grid
    c0 = {k: v for k, v in (await autotrade.config()).items() if k in tuner.AT_KEYS}
    c0["grid_cfg"] = grid.params(c0)
    t = time.time()
    ds, off0, cmap, muted = await tuner._dataset_db(lambda s: None)
    print("ds", round(time.time() - t, 1), len(ds.sigs), "paths", ds.P["T"] if ds.P else 0, "w", ds.W["T"] if ds.W else 0, "off0", len(off0))
    dep = await atsim.deposit()
    price, mg = await tuner._price_mg(ds.sigs)
    ev = tuner.Eval(ds, c0, dep, price, mg)
    r, usew = ds.rvec(c0)
    sigs = [{**x, "r": float(r[i]), "pre": x["pre0"] or ("engine_off" if x["ckey"] in off0 else None)} for i, x in enumerate(ds.sigs)]
    rep = atsim.replay(sigs, c0, dep, price, mg)
    ref = await atsim.run()
    print("tuner all", round(rep["final"], 2), round(sum(x["r"] for x in rep["taken"]), 2), len(rep["taken"]))
    print("atsim     ", ref["final"], ref["metrics"]["total_r"], ref["taken"])
    t = time.time(); e = ev(c0, off0); print("eval", round(time.time() - t, 2), e["h1"], e["h2"])
    if len(sys.argv) > 1:
        logs = []
        t = time.time()
        c, off, cur = tuner._search(ev, "bal", dict(c0), set(off0), e["h1"], time.time() + 200, lambda s: None, logs)
        print("search", round(time.time() - t, 1), ev.n, cur["h1"], cur["h2"])
        print([l["h"] for l in logs if l["ok"]])

asyncio.run(main())
