"""Server load for the header: database size, free disk / memory %, CPU % (container cgroup limits when present)."""
import asyncio
import os
import shutil
import time
from pathlib import Path
from core import db

CG = Path("/sys/fs/cgroup")
_cpu = {"t": 0.0, "u": 0.0, "pct": None}
_cache = {"at": 0.0, "res": None}


def _read(p):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return None


def _cores():
    v2 = _read(CG / "cpu.max")
    if v2 and not v2.startswith("max"):
        q, per = v2.split()[:2]
        return int(q) / int(per)
    q, per = _read(CG / "cpu/cpu.cfs_quota_us"), _read(CG / "cpu/cpu.cfs_period_us")
    if q and per and int(q) > 0:
        return int(q) / int(per)
    return float(os.cpu_count() or 1)


def _usage_s():
    st = _read(CG / "cpu.stat")
    if st:
        for line in st.splitlines():
            if line.startswith("usage_usec"):
                return int(line.split()[1]) / 1e6
    v1 = _read(CG / "cpuacct/cpuacct.usage")
    if v1:
        return int(v1) / 1e9
    parts = (_read("/proc/stat") or "cpu 0").splitlines()[0].split()[1:]
    vals = [int(x) for x in parts]
    return (sum(vals) - vals[3] - (vals[4] if len(vals) > 4 else 0)) / os.sysconf("SC_CLK_TCK") / (os.cpu_count() or 1) * _cores()


def cpu_pct():
    now, u = time.time(), _usage_s()
    if _cpu["t"] and now - _cpu["t"] >= 1:
        _cpu["pct"] = round(max(0.0, min(100.0, (u - _cpu["u"]) / (now - _cpu["t"]) / _cores() * 100)), 1)
    if not _cpu["t"] or now - _cpu["t"] >= 1:
        _cpu.update(t=now, u=u)
    return _cpu["pct"]


def mem():
    lim, cur = _read(CG / "memory.max"), _read(CG / "memory.current")
    if lim and cur and lim != "max":
        stat = dict(x.split() for x in (_read(CG / "memory.stat") or "").splitlines() if " " in x)
        used = int(cur) - int(stat.get("inactive_file", 0))
        return int(lim), used
    info = dict(x.split(":", 1) for x in (_read("/proc/meminfo") or "").splitlines() if ":" in x)
    total, avail = (int(info.get(k, "0 kB").split()[0]) * 1024 for k in ("MemTotal", "MemAvailable"))
    return total, total - avail


async def stats():
    if _cpu["pct"] is None:
        cpu_pct()
        await asyncio.sleep(1.05)
    pct = cpu_pct()
    if _cache["res"] and time.time() - _cache["at"] < 5:
        return {**_cache["res"], "cpu_pct": pct}
    d = await db.raw.command("dbstats")
    path = "/data/db" if os.path.isdir("/data/db") else "/"
    du = shutil.disk_usage(path)
    total, used = mem()
    res = {"db_bytes": int(d.get("storageSize", 0) + d.get("indexSize", 0)), "db_data_bytes": int(d.get("dataSize", 0)), "db_objects": int(d.get("objects", 0)),
           "disk_total": du.total, "disk_free_pct": round(du.free / du.total * 100, 1) if du.total else None,
           "mem_total": total, "mem_free_pct": round((total - used) / total * 100, 1) if total else None, "cpu_pct": pct, "cores": round(_cores(), 2)}
    _cache.update(at=time.time(), res=res)
    return res
