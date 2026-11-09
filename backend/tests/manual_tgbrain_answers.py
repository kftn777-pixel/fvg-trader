"""tgbrain.answer() over a set of Russian questions + aicharts.render(spec) returns PNG for every spec (no Telegram, admin context)."""
import asyncio
import re
import sys
import time

import aicharts
import tgbrain

QS = ["статистика", "статистика бэктест", "статистика форвард", "по стратегиям", "лучшие пары", "открытые позиции", "ордера автоторговли",
      "сигналы за неделю", "EURUSD", "золото", "что такое FVG", "где включить автоторговлю", "какая погода", "статистика EURUSD", "меню", "привет"]


async def main():
    fails = 0
    for q in QS:
        t0 = time.time()
        try:
            text, specs = await tgbrain.answer(q)
        except Exception as e:
            fails += 1
            print(f"FAIL [{q}] answer raised {type(e).__name__}: {e}")
            continue
        plain = re.sub(r"<[^>]+>", "", text).replace("\n", " | ")
        print(f"\n[{q}] ({time.time()-t0:.1f}s) specs={[s.get('type') for s in specs]}\n  {plain[:260]}")
        if not text or len(text) < 10:
            fails += 1
            print("  FAIL: empty text")
        for s in specs:
            t1 = time.time()
            try:
                png = await aicharts.render(s)
                ok = isinstance(png, (bytes, bytearray)) and png[:4] == b"\x89PNG"
                print(f"  render {s.get('type')} -> {'PNG ' + str(len(png)) + 'B' if ok else 'NOT PNG: ' + repr(png)[:80]} ({time.time()-t1:.1f}s)")
                if not ok:
                    fails += 1
            except Exception as e:
                fails += 1
                print(f"  FAIL render {s}: {type(e).__name__}: {e}")
    print("\nFAILS:", fails)
    sys.exit(1 if fails else 0)


asyncio.run(main())
