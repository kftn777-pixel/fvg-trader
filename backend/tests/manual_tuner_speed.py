import asyncio, time, sys
sys.path.insert(0, '/app/backend')
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')


async def main():
    import atsim, autotrade
    c = await autotrade.config()
    dep = await atsim.deposit()
    mg = await atsim.margin_cfg()
    t = time.time(); r0 = await atsim.run(); print("run", round(time.time() - t, 1), r0["final"], r0["metrics"]["total_r"], mg.get("on"), mg.get("guard"))
    sigs = await atsim.signals()
    atsim._apply_wtp(sigs, c); atsim._apply_grid(sigs, c)
    price = await atsim._prices(sigs)
    t = time.time(); r = atsim.replay(sigs, c, dep, price, mg); print("replay mg", round(time.time() - t, 2), r["final"], len(sigs))
    t = time.time(); r = atsim.replay(sigs, c, dep, None, None); print("replay plain", round(time.time() - t, 2), r["final"])

asyncio.run(main())
