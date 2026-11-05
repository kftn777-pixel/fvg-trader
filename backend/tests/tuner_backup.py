# Backup / restore of admin settings touched by tuner apply (autotrade, engine, breakout) + bo_config_history rows added after backup
import sys, json, pickle, asyncio, os
from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
from motor.motor_asyncio import AsyncIOMotorClient

F = '/tmp/tuner_backup.pkl'
KEYS = ('autotrade', 'engine', 'breakout')


async def main(cmd):
    db = AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    if cmd == 'backup':
        s = await db.settings.find_one({'_id': 'main'}) or {}
        hist = [d['_id'] async for d in db.bo_config_history.find({}, {'_id': 1})]
        tun = await db.tuner.find_one({'_id': 'last'})
        pickle.dump({'s': {k: s[k] for k in KEYS if k in s}, 'missing': [k for k in KEYS if k not in s], 'hist': hist, 'tuner': tun}, open(F, 'wb'))
        print('backed up', {k: (len(json.dumps(s[k], default=str)) if k in s else None) for k in KEYS}, 'hist', len(hist))
    elif cmd == 'restore':
        b = pickle.load(open(F, 'rb'))
        upd = {'$set': b['s']}
        if b['missing']:
            upd['$unset'] = {k: '' for k in b['missing']}
        await db.settings.update_one({'_id': 'main'}, upd)
        r = await db.bo_config_history.delete_many({'_id': {'$nin': b['hist']}})
        print('restored settings; removed new bo_config_history rows:', r.deleted_count)
    elif cmd == 'verify':
        b = pickle.load(open(F, 'rb'))
        s = await db.settings.find_one({'_id': 'main'}) or {}
        for k in KEYS:
            print(k, 'SAME' if s.get(k) == b['s'].get(k) else 'DIFF')
        print('hist', await db.bo_config_history.count_documents({}), 'vs', len(b['hist']))

asyncio.run(main(sys.argv[1]))
