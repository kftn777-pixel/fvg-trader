"""HTTP for the strategy tester (words → strategy → history test → review → common history)."""
from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import tester
import tester_dsl as dsl
from core import db

router = APIRouter(prefix="/api/tester")
HIDE = {"_id": 0, "trades": 0}


class Build(BaseModel):
    prompt: str = Field(min_length=10, max_length=4000)


class SpecBody(BaseModel):
    spec: dict


class RunBody(BaseModel):
    symbols: List[str] = Field(min_length=1, max_length=60)
    years: float = Field(1, ge=0.25, le=5)
    timeframe: Optional[Literal["H1", "H4", "D1"]] = None


@router.get("/universe")
async def universe():
    return await tester.universe()


@router.get("/strategies")
async def strategies():
    return await db.tester_strategies.find({}, {"_id": 0}).sort("updated_at", -1).to_list(200)


@router.post("/strategies")
async def create(body: Build):
    return await tester.create(body.prompt)


@router.get("/strategies/{sid}")
async def get_one(sid: str):
    s = await db.tester_strategies.find_one({"id": sid}, {"_id": 0})
    if not s:
        raise HTTPException(404, "стратегия не найдена")
    return s


@router.post("/strategies/{sid}/refine")
async def refine(sid: str, body: Build):
    try:
        await tester.refine(sid, body.prompt)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"status": "building"}


@router.put("/strategies/{sid}/spec")
async def put_spec(sid: str, body: SpecBody):
    try:
        await tester.set_spec(sid, body.spec)
    except dsl.SpecError as e:
        raise HTTPException(400, str(e)) from e
    return await get_one(sid)


@router.delete("/strategies/{sid}")
async def delete(sid: str):
    for r in await db.tester_runs.find({"strategy_id": sid, "in_history": True}, {"id": 1}).to_list(500):
        await tester.from_history(r["id"])
    await db.tester_runs.delete_many({"strategy_id": sid})
    await db.tester_strategies.delete_one({"id": sid})
    return {"ok": True}


@router.post("/strategies/{sid}/run")
async def run(sid: str, body: RunBody):
    try:
        return {"run_id": await tester.run(sid, body.symbols, body.years, body.timeframe)}
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/runs")
async def runs(strategy_id: str):
    return await db.tester_runs.find({"strategy_id": strategy_id}, {**HIDE, "result": 0, "review": 0}).sort("created_at", -1).to_list(50)


@router.get("/runs/{rid}")
async def run_get(rid: str):
    r = await db.tester_runs.find_one({"id": rid}, HIDE)
    if not r:
        raise HTTPException(404, "тест не найден")
    return r


@router.get("/runs/{rid}/trades")
async def run_trades(rid: str, symbol: Optional[str] = None, limit: int = 300):
    r = await db.tester_runs.find_one({"id": rid}, {"_id": 0, "trades": 1})
    tr = [t for t in (r or {}).get("trades") or [] if not symbol or t["symbol"] == symbol]
    return {"n": len(tr), "items": tr[-limit:][::-1]}


@router.get("/runs/{rid}/chart")
async def run_chart(rid: str, symbol: str):
    d = await tester.chart(rid, symbol)
    if d is None:
        raise HTTPException(404, "тест не найден")
    return d


@router.post("/runs/{rid}/history")
async def add_history(rid: str):
    try:
        return {"added": await tester.to_history(rid)}
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.delete("/runs/{rid}/history")
async def remove_history(rid: str):
    return {"removed": await tester.from_history(rid)}


# ---------- Bybit testnet ----------
tn = APIRouter(prefix="/api/testnet")


class TnConfig(BaseModel):
    env: Optional[Literal["testnet", "demo"]] = None
    mode: Optional[Literal["off", "main", "tester", "both"]] = None
    strategies: Optional[List[str]] = None
    leverage: Optional[float] = Field(None, ge=1, le=50)
    proxy: Optional[str] = Field(None, max_length=300)


class TnKeys(BaseModel):
    key: str = Field(min_length=8, max_length=200)
    secret: str = Field(min_length=8, max_length=200)


class LiveSyms(BaseModel):
    symbols: List[str] = Field(max_length=60)


@tn.get("")
async def tn_get():
    import testnet
    orders = await db.tn_orders.find({}, {"_id": 0}).sort("created_at", -1).to_list(150)
    return {"config": testnet.public(await testnet.config()), **await testnet.summary(), "orders": orders}


@tn.put("/config")
async def tn_put(body: TnConfig):
    import testnet
    return await testnet.save(body.model_dump(exclude_none=True))


@tn.post("/check")
async def tn_check():
    import testnet
    return await testnet.check()


@tn.put("/keys")
async def tn_keys(body: TnKeys):
    import testnet
    return await testnet.set_keys(body.key, body.secret)


@tn.delete("/keys")
async def tn_keys_clear():
    import testnet
    return await testnet.set_keys(None, None)


@tn.post("/orders/{oid}/close")
async def tn_close(oid: str):
    import testnet
    o = await db.tn_orders.find_one({"id": oid, "status": {"$in": testnet.ACTIVE}}, {"_id": 0})
    if not o:
        raise HTTPException(404, "сделка не найдена или уже закрыта")
    await testnet.exit_ref(o["source"], o["ref"], "закрыто вручную")
    return {"ok": True}


@router.put("/strategies/{sid}/live-symbols")
async def live_symbols(sid: str, body: LiveSyms):
    await db.tester_strategies.update_one({"id": sid}, {"$set": {"live_symbols": body.symbols}})
    return await get_one(sid)
