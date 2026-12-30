"""No credentials, DB service, broker or external calls required."""
import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock


class Collection:
    def __init__(self): self.docs = {}
    async def find_one(self, q, *args): return self.docs.get(q['_id'])
    async def replace_one(self, q, doc, **kwargs): self.docs[q['_id']] = doc
    async def update_one(self, q, update, **kwargs): self.docs.setdefault(q['_id'], update['$setOnInsert'])
    def find(self, *args): return self
    async def to_list(self, n): return list(self.docs.values())[:n]


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = types.SimpleNamespace(**{x: Collection() for x in ('setup_scan_state','setup_observations','setup_scan_run','trades')})
        self.s = {'signal_source':'backend','candle_source':'tradingview','pairs':['EURUSD','GBPUSD'],'disabled_pairs':['GBPUSD']}
        self.settings = AsyncMock(return_value=self.s)
        self.now = 1800000000
        self.source = 'tradingview'
        self.quote = AsyncMock(side_effect=self.candles)
        self.eval = unittest.mock.Mock(return_value=[{'symbol':'EURUSD','strategy':'S3','bar_time':(self.now-14400)*1000,'direction':'long'}])
        mods = {'tenant':types.SimpleNamespace(UserLock=asyncio.Lock),
                'core':types.SimpleNamespace(db=self.db,get_settings=self.settings,now_iso=lambda:'2027-01-01T00:00:00+00:00'),
                'candles':types.SimpleNamespace(get_candles=self.quote),
                'engine':types.SimpleNamespace(evaluate=self.eval,engine_params=lambda s:{'range_len':30},H4=14400,D1=86400,W1=604800)}
        with patch.dict(sys.modules, mods):
            spec = importlib.util.spec_from_file_location('setup_scan_test', Path(__file__).parents[1]/'setup_scan.py')
            self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)
        self.m.time = types.SimpleNamespace(time=lambda:self.now)

    async def candles(self, sym, gran, count, **kw):
        sec={'H4':14400,'D':86400,'W':604800}[gran]
        return [{'t':self.now-i*sec,'o':1,'h':1.2,'l':.8,'c':1.1} for i in range(50, -1, -1)], self.source

    async def test_existing_range_rules_on_closed_candles(self):
        backend = str(Path(__file__).parents[1])
        sys.path.insert(0, backend)
        broker_event = AsyncMock(side_effect=AssertionError('trade pipeline must not be used'))
        mods = {'tenant':types.SimpleNamespace(UserLock=asyncio.Lock),
                'core':types.SimpleNamespace(db=self.db,get_settings=self.settings,now_iso=lambda:'now',pip_size=lambda _:0.0001),
                'candles':types.SimpleNamespace(get_candles=self.quote),
                'trades':types.SimpleNamespace(ACTIVE={'pending','open'},process_event=broker_event)}
        try:
            with patch.dict(sys.modules, mods):
                spec=importlib.util.spec_from_file_location('engine_real',Path(backend)/'engine.py')
                engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)
            h=[{'t':self.now-(50-i)*14400,'o':1,'h':1.1,'l':.9,'c':1} for i in range(50)]
            h[-1].update(h=1.3, c=1.05)
            with patch.object(engine,'market_phase',return_value={'phase':'range','bias':'none'}):
                results=engine.evaluate('EURUSD',h,[],[],engine.engine_params({}),[])
            self.assertEqual({r['strategy'] for r in results},{'R-A','R-C'})
            broker_event.assert_not_awaited()
        finally:
            sys.path.remove(backend)

    async def test_real_scan_idempotent_and_no_order(self):
        result=await self.m.scan()
        self.assertEqual((result['checked'],result['pairs'],result['setups']), (1,1,1))
        self.assertEqual(len(self.db.setup_observations.docs),1)
        self.assertEqual(self.db.trades.docs,{})
        self.assertEqual(self.eval.call_args.args[1][-1]['t'], self.now-14400)
        result=await self.m.scan()
        self.assertEqual(result['unchanged'],1)
        self.assertEqual(self.eval.call_count,1)
        self.assertEqual(len(self.db.setup_observations.docs),1)

    async def test_demo_or_stale_quote_never_evaluated(self):
        for source in ('demo','stale'):
            self.source=source
            result=await self.m.scan()
            self.assertEqual(len(result['errors']),1)
            self.assertEqual(result['setups'],0)
        self.eval.assert_not_called()

    async def test_pine_routing_is_not_changed_and_demo_skipped(self):
        self.s['signal_source']='pine'
        self.assertEqual((await self.m.scan())['checked'],1)
        self.assertEqual(self.s['signal_source'],'pine')
        self.quote.reset_mock()
        self.s.update(candle_source='demo')
        self.assertEqual((await self.m.scan())['status'],'inactive')
        self.quote.assert_not_awaited()

    async def test_empty_quotes_and_old_bar_not_marked_no_signal(self):
        self.quote.side_effect=None
        self.quote.return_value=([], 'tradingview')
        result=await self.m.scan()
        self.assertEqual(len(result['errors']),1)
        self.assertEqual(self.db.setup_scan_state.docs,{})
        bars,_=await self.candles('EURUSD','H4',500)
        with self.assertRaisesRegex(ValueError,'устарела'):
            self.m.validated_bars(bars,'tradingview',14400,self.now+10*14400,36,28800)

    async def test_one_failed_pair_other_continues(self):
        self.s['disabled_pairs']=[]
        original=self.candles
        async def fail_one(sym,*args,**kw):
            if sym=='GBPUSD': raise RuntimeError('private provider response')
            return await original(sym,*args,**kw)
        self.quote.side_effect=fail_one
        result=await self.m.scan()
        self.assertEqual((result['checked'],len(result['errors']),result['setups']),(1,1,1))
        self.assertEqual(result['errors'][0]['error'],'RuntimeError')

if __name__=='__main__': unittest.main()
