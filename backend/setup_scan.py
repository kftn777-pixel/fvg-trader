"""Independent, signal-only observations. Never calls trade lifecycle or notification code."""
import asyncio
import logging
import time
import math
import hashlib
import json

import tenant
from core import db, get_settings, now_iso
from candles import get_candles
from engine import evaluate, engine_params, H4, D1, W1

log = logging.getLogger(__name__)
_lock = tenant.UserLock()
INTERVAL = 900
SOURCES = {'mt5', 'mt5+tv', 'tv', 'tradingview', 'oanda', 'cache'}


def validated_bars(bars, source, sec, now, min_count, max_age):
    if source not in SOURCES:
        raise ValueError(f'Нет актуальных рыночных котировок: {source}')
    closed = []
    for b in bars:
        if b['t'] + sec > now:
            continue
        if not all(math.isfinite(b[k]) for k in ('t', 'o', 'h', 'l', 'c')) or not b['l'] <= min(b['o'], b['c']) <= max(b['o'], b['c']) <= b['h']:
            raise ValueError('Некорректная свеча')
        if closed and b['t'] <= closed[-1]['t']:
            raise ValueError('Нарушена хронология свечей')
        closed.append(b)
    if len(closed) < min_count:
        raise ValueError('Недостаточно закрытых свечей')
    if now - (closed[-1]['t'] + sec) > max_age:
        raise ValueError('Последняя закрытая свеча устарела')
    return closed


async def inspect_symbol(sym, s, params):
    now = time.time()
    h, hs = await get_candles(sym, 'H4', 500, fresh=True)
    h = validated_bars(h, hs, H4, now, params['range_len'] + 6, 2 * H4)
    bar = h[-1]['t']
    param_key = hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()
    state = await db.setup_scan_state.find_one({'_id': sym}) or {}
    if state.get('bar') == bar and state.get('params') == param_key and state.get('source') == hs:
        return {'symbol': sym, 'bar': bar, 'source': hs, 'state': 'unchanged', 'setups': state.get('setups', [])}
    d, ds = await get_candles(sym, 'D', 300, fresh=True)
    w, ws = await get_candles(sym, 'W', 120, fresh=True)
    # Use only data available at the evaluated H4 close, not the current D/W bar.
    cutoff = bar + H4
    d = validated_bars(d, ds, D1, cutoff, 20, 3 * D1)
    w = validated_bars(w, ws, W1, cutoff, 20, 2 * W1)
    history = await db.trades.find({'symbol': sym, 'source': 'live'}, {'_id': 0}).to_list(2000)
    setups = evaluate(sym, h, d, w, params, history)
    sources = {'H4': hs, 'D': ds, 'W': ws}
    entries = []
    for setup in setups:
        entry = {**setup, 'mode': 'observation', 'quote_sources': sources, 'observed_at': now_iso()}
        key = f"{sym}|{setup['strategy']}|{setup['bar_time']}|{setup['direction']}"
        await db.setup_observations.update_one({'_id': key}, {'$setOnInsert': entry}, upsert=True)
        entries.append(entry)
    await db.setup_scan_state.replace_one({'_id': sym}, {'_id': sym, 'bar': bar, 'params': param_key, 'source': hs, 'setups': entries}, upsert=True)
    return {'symbol': sym, 'bar': bar, 'source': hs, 'state': 'checked', 'setups': entries}


async def scan():
    if _lock.locked():
        return {'status': 'busy'}
    async with _lock:
        s = await get_settings()
        if s.get('candle_source') == 'demo':
            return {'status': 'inactive', 'reason': 'Выбраны синтетические DEMO-котировки'}
        p = engine_params(s)
        pairs = list(dict.fromkeys(x for x in s['pairs'] if x not in (s.get('disabled_pairs') or [])))
        sem = asyncio.Semaphore(4)

        async def one(sym):
            async with sem:
                try:
                    return await asyncio.wait_for(inspect_symbol(sym, s, p), timeout=70)
                except ValueError as exc:
                    return {'symbol': sym, 'state': 'no_data', 'error': str(exc)}
                except Exception as exc:
                    # No headers/credentials or provider URLs in persisted/public errors.
                    return {'symbol': sym, 'state': 'error', 'error': type(exc).__name__}

        started = now_iso()
        await db.setup_scan_run.replace_one({'_id': 'latest'}, {'_id': 'latest', 'status': 'running', 'started': started, 'pairs': len(pairs)}, upsert=True)
        results = await asyncio.gather(*(one(sym) for sym in pairs))
        doc = {'status': 'complete', 'started': started, 'at': now_iso(), 'pairs': len(pairs),
               'checked': sum(r['state'] == 'checked' for r in results),
               'unchanged': sum(r['state'] == 'unchanged' for r in results),
               'errors': [r for r in results if r.get('error')],
               'setups': sum(len(r.get('setups', [])) for r in results),
               'markets': [{k: v for k, v in r.items() if k != 'setups'} for r in results]}
        await db.setup_scan_run.replace_one({'_id': 'latest'}, {'_id': 'latest', **doc}, upsert=True)
        log.info('Signal-only scan finished: pairs=%s checked=%s unchanged=%s errors=%s setups=%s', len(pairs), doc['checked'], doc['unchanged'], len(doc['errors']), doc['setups'])
        return doc


async def status():
    s = await get_settings()
    return {'automatic': bool(tenant.is_admin() and s.get('candle_source') != 'demo'),
            'candle_source': s.get('candle_source'), 'signal_source': s.get('signal_source'),
            'last': await db.setup_scan_run.find_one({'_id': 'latest'}, {'_id': 0}),
            'observations': await db.setup_observations.find({}, {'_id': 0}).sort('bar_time', -1).limit(100).to_list(100)}


async def loop():
    # Only the existing owner/admin; never fan out to other customers.
    await asyncio.sleep(10)
    while True:
        try:
            admin = await tenant.admin_user()
            if admin:
                with tenant.as_user(admin):
                    await scan()
        except Exception as exc:
            log.warning('Signal-only scan cycle failed: %s', type(exc).__name__)
        await asyncio.sleep(INTERVAL)
