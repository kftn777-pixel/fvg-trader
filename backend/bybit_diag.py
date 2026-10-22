"""Bybit connectivity diagnostics: demo and real API hosts, directly and via the saved proxy. Raw HTTP status, body, Bybit codes,
CloudFront headers, outgoing IP/country, a verdict and a copyable report with the proxy password and API key masked."""
import asyncio
import time
from datetime import datetime, timezone
import httpx
import bybit_exec as bx

HDRS = ("server", "x-cache", "x-amz-cf-pop", "x-amz-cf-id", "via", "retry-after")
ENV_RU = {"demo": "демо", "real": "реальный"}
KEY_HINT = {0: "ключ работает", 10003: "ключ неверный или создан не для этого счёта (демо-ключ — в Demo Trading)", 10004: "неверная подпись — проверьте секрет",
            10005: "у ключа нет нужных прав", 10010: "IP прокси не разрешён для ключа — добавьте его в настройках ключа или снимите ограничение",
            10002: "часы сервера расходятся с Bybit", 33004: "срок действия ключа истёк"}


def _secrets(cfg):
    p = cfg["proxy"]
    cred = p.split("://", 1)[-1].rsplit("@", 1)[0] if "@" in p else ""
    pw = cred.split(":", 1)[1] if ":" in cred else ""
    return [x for x in (pw, *(v[k] for v in cfg["keys"].values() for k in ("key", "secret"))) if len(x) >= 3]


def _clean(text, secrets):
    for x in sorted(secrets, key=len, reverse=True):
        text = text.replace(x, "***")
    return text


def _err(e):
    return f"{e.__class__.__name__}: {e}"[:300]


async def _ip(cl):
    for url, ip, cc in (("https://ipinfo.io/json", "ip", "country"), ("http://ip-api.com/json", "query", "countryCode")):
        try:
            r = await cl.get(url, timeout=10)
            if r.status_code != 200:
                raise ValueError(f"HTTP {r.status_code}")
            j = r.json()
            return {"ip": j.get(ip), "country": j.get(cc), "city": j.get("city"), "org": j.get("org") or j.get("isp")}
        except Exception as e:  # noqa: BLE001
            err = _err(e)
    return {"error": err}


async def _probe(cl, env, path, params=None, keys=None):
    q = httpx.QueryParams(params or {})
    h = bx.sign(keys["key"], keys["secret"], str(q)) if keys else {}
    out = {"env": env, "path": path, "signed": bool(keys)}
    t0 = time.monotonic()
    try:
        r = await cl.get(bx.URLS[env] + path, params=q, headers=h, timeout=12)
    except Exception as e:  # noqa: BLE001
        return {**out, "error": _err(e), "ms": int((time.monotonic() - t0) * 1000)}
    out.update(status=r.status_code, ms=int((time.monotonic() - t0) * 1000), headers={k: r.headers[k] for k in HDRS if k in r.headers},
               body=" ".join(r.text[:400].split())[:300])
    try:
        j = r.json()
        out.update(ret_code=j.get("retCode"), ret_msg=j.get("retMsg"))
    except ValueError:
        pass
    return out


async def _route(name, proxy, cfg):
    async with httpx.AsyncClient(proxy=proxy or None) as cl:
        jobs = [_probe(cl, e, "/v5/market/time") for e in bx.ENVS]
        jobs += [_probe(cl, e, "/v5/account/wallet-balance", {"accountType": "UNIFIED"}, cfg["keys"][e]) for e in bx.ENVS if cfg["keys"][e]["key"]]
        ip, *probes = await asyncio.gather(_ip(cl), *jobs)
    return {"name": name, "ip": ip, "probes": probes}


def _ok(p):
    return p.get("status") == 200 and p.get("ret_code") == 0


def _blocked(p):
    return p.get("status") in (403, 451) or "country" in (p.get("body") or "").lower()


def _where(r):
    ip = r["ip"]
    return f"IP {ip['ip']}, {ip.get('country') or '?'}" if ip.get("ip") else "IP не определён"


def _proxy_fail(errs):
    t = " ".join(errs)
    if "407" in t:
        return "прокси отклонил логин или пароль (407) — проверьте строку BasicAuth на VPS и пароль в адресе"
    if "Timeout" in t:
        return "прокси не отвечает (таймаут) — проверьте IP, порт 8888 и файрвол у провайдера VPS"
    if "ConnectError" in t or "Connection refused" in t:
        return "к прокси не подключиться — tinyproxy не запущен или порт закрыт"
    return f"ошибка прокси: {errs[0]}"


def verdict(routes, cfg):
    lines, ok = [], False
    d, p = routes.get("direct"), routes.get("proxy")
    pub = {x["env"]: x for x in d["probes"] if not x["signed"]}
    if _blocked(pub.get(cfg["env"], {})):
        lines.append(f"Напрямую Bybit отвечает {pub[cfg['env']].get('status')}: страна сервера приложения ({_where(d)}) заблокирована — нужен прокси.")
    elif _ok(pub.get(cfg["env"], {})):
        lines.append(f"Напрямую Bybit доступен ({_where(d)}).")
    if not p:
        lines.append("Прокси не указан — вставьте адрес в поле прокси и нажмите «Сохранить».")
        return False, lines
    pp = {(x["env"], x["signed"]): x for x in p["probes"]}
    errs = [x["error"] for x in p["probes"] if x.get("error")]
    cur = pp.get((cfg["env"], False), {})
    if cur.get("error"):
        lines.append("Через прокси: " + _proxy_fail(errs))
    elif _blocked(cur):
        lines.append(f"Через прокси Bybit отвечает {cur.get('status')}: страну прокси ({_where(p)}) Bybit блокирует — нужен VPS в другой стране.")
    elif _ok(cur):
        ok = True
        lines.append(f"Через прокси Bybit доступен ({_where(p)}), {cur.get('ms')} мс.")
    else:
        lines.append(f"Через прокси неожиданный ответ: HTTP {cur.get('status')} {cur.get('body', '')[:120]}")
    for e in bx.ENVS:
        s = pp.get((e, True))
        if not s:
            if e == cfg["env"]:
                ok = False
                lines.append(f"Ключ для счёта «{ENV_RU[e]}» не сохранён.")
            continue
        if s.get("ret_code") is not None:
            hint = KEY_HINT.get(s["ret_code"], s.get("ret_msg") or "")
            lines.append(f"Ключ ({ENV_RU[e]}): {hint} (Bybit {s['ret_code']}).")
            ok = ok and (e != cfg["env"] or s["ret_code"] == 0)
        elif e == cfg["env"]:
            ok = False
    if ok:
        lines.append("Всё в порядке: можно ставить тестовый ордер.")
    return ok, lines


def report(res, cfg):
    out = [f"FVG Trader · диагностика Bybit · {res['at']}", f"Счёт: {ENV_RU[cfg['env']]} · прокси: {bx._mask_proxy(cfg['proxy']) or 'не указан'}",
           "Вывод:"] + [f"  - {x}" for x in res["verdict"]]
    for r in res["routes"].values():
        ip = r["ip"]
        out += ["", f"[{'напрямую' if r['name'] == 'direct' else 'через прокси'}] " + (f"IP {ip['ip']} · {ip.get('country')} · {ip.get('city') or ''} · {ip.get('org') or ''}"
                                                                                         if ip.get("ip") else f"IP: {ip.get('error')}")]
        for x in r["probes"]:
            head = f"  {ENV_RU[x['env']]} {bx.URLS[x['env']]}{x['path']}{' (подписанный)' if x['signed'] else ''}: "
            if x.get("error"):
                out.append(head + f"ошибка {x['error']} · {x['ms']} мс")
                continue
            code = f" · retCode {x['ret_code']} {x.get('ret_msg') or ''}".rstrip() if x.get("ret_code") is not None else ""
            out.append(head + f"HTTP {x['status']}{code} · {x['ms']} мс")
            if x["headers"]:
                out.append("    " + " · ".join(f"{k}: {v}" for k, v in x["headers"].items()))
            if not _ok(x):
                out.append(f"    ответ: {x['body'][:200]}")
    return "\n".join(out)


async def run():
    cfg = await bx.config()
    names = [("direct", None)] + ([("proxy", cfg["proxy"])] if cfg["proxy"] else [])
    rs = await asyncio.gather(*(_route(n, p, cfg) for n, p in names))
    routes = {r["name"]: r for r in rs}
    ok, lines = verdict(routes, cfg)
    res = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": ok, "verdict": lines, "env": cfg["env"],
           "proxy": bx._mask_proxy(cfg["proxy"]), "routes": routes}
    res["report"] = report(res, cfg)
    secrets = _secrets(cfg)
    for r in routes.values():
        for x in r["probes"]:
            for k in ("error", "body", "ret_msg"):
                if x.get(k):
                    x[k] = _clean(x[k], secrets)
        if r["ip"].get("error"):
            r["ip"]["error"] = _clean(r["ip"]["error"], secrets)
    res["report"] = _clean(res["report"], secrets)
    res["verdict"] = [_clean(x, secrets) for x in lines]
    return res
