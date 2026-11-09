"""CPU budget of the server: heavy work (backtests, optimisers, model training) uses as many worker processes as the container is
really allowed (cgroup limit, not the host's cores) at the lowest OS priority, so the site itself never waits for it."""
import os
from concurrent.futures import ProcessPoolExecutor


def _cpus():
    for qf, pf in (("/sys/fs/cgroup/cpu.max", None), ("/sys/fs/cgroup/cpu/cpu.cfs_quota_us", "/sys/fs/cgroup/cpu/cpu.cfs_period_us")):
        try:
            parts = open(qf).read().split()
            q, p = parts[0], (parts[1] if pf is None else open(pf).read().strip())
            if q not in ("max", "-1") and int(q) > 0:
                return max(1, int(q) // int(p))
        except (OSError, ValueError, IndexError):
            continue
    return len(os.sched_getaffinity(0))


CPUS = _cpus()
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, str(CPUS))


def _low(init, args):
    os.nice(19)
    if init:
        init(*args)


def pool(n, initializer=None, initargs=()):
    return ProcessPoolExecutor(max_workers=max(1, min(n, CPUS)), initializer=_low, initargs=(initializer, initargs))
