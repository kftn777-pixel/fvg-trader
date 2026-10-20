import { useCallback, useEffect, useState } from "react";
import { Brain } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const API = process.env.REACT_APP_BACKEND_URL;
const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");
const day = (t) => new Date(t * 1000).toLocaleDateString("ru-RU");

const Box = ({ label, value, sub, cls = "", testId }) => (
  <div data-testid={testId} className="border border-[#262626] p-3">
    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">{label}</div>
    <div className={`font-mono text-xl font-bold ${cls}`}>{value}</div>
    <div className="font-mono text-[11px] text-neutral-500">{sub}</div>
  </div>
);

const Examples = ({ kind, m, arch }) => (
  <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mt-4" data-testid={`vision-${kind}-examples`}>
    {(m.examples || []).map((e, i) => (
      <div key={i} className="border border-[#262626] p-2">
        <img alt="снимок H4 и W" className="w-full [image-rendering:pixelated]" src={`${API}/api/vision/example/${kind}/${i}?arch=${arch}&v=${m.id}`} />
        <div className="text-[11px] font-mono text-neutral-400 mt-1">{e.symbol} · {day(e.t)} · {e.dir === -1 ? "шорт (развёрнут)" : "лонг"} · факт {e.y === 1 ? "тейк" : "стоп"} · модель: тейк {Math.round(e.p * 100)}%</div>
      </div>
    ))}
  </div>
);

const PairTable = ({ kind, m, pairs, onToggle }) => (
  <table className="w-full text-sm" data-testid={`vision-${kind}-pairs`}>
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
      <th className="pb-2 font-medium">Вкл</th><th className="pb-2 font-medium">Инструмент</th><th className="pb-2 font-medium">Сделок (тест)</th>
      <th className="pb-2 font-medium">Без фильтра</th><th className="pb-2 font-medium">С фильтром</th><th className="pb-2 font-medium">Разница</th><th className="pb-2 font-medium">Рекомендация</th>
    </tr></thead>
    <tbody>{Object.entries(m.per_pair).sort((a, b) => b[1].delta - a[1].delta).map(([s, v]) => (
      <tr key={s} className="border-t border-[#1a1a1a]">
        <td className="py-1.5"><input type="checkbox" data-testid={`vision-${kind}-pair-${s}`} checked={pairs.includes(s)} onChange={() => onToggle(s)} /></td>
        <td className="text-xs">{s.split(":").pop()}</td>
        <td className="font-mono text-xs">{v.n} <span className="text-neutral-600">(оставлено {v.kept})</span></td>
        <td className={`font-mono text-xs ${tone(v.without.total_r)}`}>{sg(v.without.total_r)}</td>
        <td className={`font-mono text-xs ${tone(v.with.total_r)}`}>{sg(v.with.total_r)}</td>
        <td className={`font-mono text-xs ${tone(v.delta)}`}>{sg(v.delta)}</td>
        <td className="text-xs">{m.pairs.includes(s) ? <span className="text-emerald-400">применять</span> : <span className="text-neutral-600">{v.n < 5 ? "мало сделок" : "не улучшает"}</span>}</td>
      </tr>
    ))}</tbody>
  </table>
);

const Scan = ({ kind, m, thr, onApply }) => (
  <div className="mt-4" data-testid={`vision-${kind}-scan`}>
    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-2">Порог: отсеять X% сделок с самой низкой вероятностью тейка (тест 30%)</div>
    <div className="overflow-x-auto scroll-thin"><table className="w-full text-sm">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        <th className="pb-2 font-medium">Отсеять</th><th className="pb-2 font-medium">Порог P(тейк)</th><th className="pb-2 font-medium">Отсеяно</th><th className="pb-2 font-medium">Итог R</th>
        <th className="pb-2 font-medium">Разница</th><th className="pb-2 font-medium">1-я / 2-я половина</th><th className="pb-2 font-medium">R на сделку</th><th className="pb-2 font-medium">Тейков у оставленных</th><th />
      </tr></thead>
      <tbody>{m.scan.map((x) => {
        const cur = Math.abs(x.thr - thr) < 1e-4;
        return (
          <tr key={x.pct} className={`border-t border-[#1a1a1a] ${cur ? "bg-[#3b82f6]/10" : ""}`} data-testid={`vision-${kind}-scan-${x.pct}`}>
            <td className="py-1.5 font-mono text-xs">{x.pct}%{m.rec_pct === x.pct && <span className="ml-2 text-emerald-400 font-sans">лучший ≤30%</span>}</td>
            <td className="font-mono text-xs">{x.pct ? `${Math.round(x.thr * 1000) / 10}%` : "—"}</td>
            <td className="font-mono text-xs">{x.blocked}</td>
            <td className={`font-mono text-xs ${tone(x.with)}`}>{sg(x.with)}</td>
            <td className={`font-mono text-xs ${tone(x.delta)}`}>{sg(x.delta)}</td>
            <td className="font-mono text-xs"><span className={tone(x.h1)}>{sg(x.h1)}</span> / <span className={tone(x.h2)}>{sg(x.h2)}</span></td>
            <td className="font-mono text-xs">{x.exp_without}R → <span className={x.exp_with > x.exp_without ? "text-emerald-400" : "text-red-400"}>{x.exp_with}R</span></td>
            <td className="font-mono text-xs">{x.tp_kept}%</td>
            <td>{cur ? <span className="text-xs text-sky-300">действует</span> : <button data-testid={`vision-${kind}-scan-apply-${x.pct}`} onClick={() => onApply(x.pct ? x.thr : -1)} className="text-xs px-2 h-7 border border-[#262626] hover:border-neutral-500">Применить</button>}</td>
          </tr>
        );
      })}</tbody>
    </table></div>
    {m.strong && <div className="text-sm border-l-2 border-emerald-500 pl-3 mt-3" data-testid={`vision-${kind}-strong`}>
      «Сильный сетап» = верхние 20% по вероятности тейка (P ≥ {Math.round(m.strong.thr * 1000) / 10}%, обычно ≈{Math.round(m.strong.p_median * 100)}%): {m.strong.top.n} сделок, тейков {m.strong.top.tp_rate}%, {m.strong.top.exp}R на сделку
      против {m.strong.rest.tp_rate}% и {m.strong.rest.exp}R у остальных ({m.strong.rest.n}).
    </div>}
  </div>
);

const Forward = ({ kind, f }) => (
  <div data-testid={`vision-${kind}-forward`} className="text-sm border-l-2 border-[#3b82f6] pl-3 mt-3">
    Форвард (живые сигналы): {f.n ? <>прогнозов <b>{f.n}</b>, закрыто {f.closed} · совпало с фактом <b>{f.hit}</b> ({f.acc}%) · уверенных {f.conf}, из них верно {f.conf_hit} · «ждёт стоп» {f.blocked}</> : "живых прогнозов пока нет — статистика начнёт копиться с новыми сигналами"}. Итог приходит в Telegram каждое воскресенье.
  </div>
);

const Report = ({ kind, m, cfg, put, f, arch, lv, onApply }) => {
  const toggle = (s) => put({ pairs: cfg.pairs.includes(s) ? cfg.pairs.filter((x) => x !== s) : [...cfg.pairs, s] });
  const v2 = m.version === 2;
  const edge = v2 ? m.acc_test - m.base_test : -1;
  return <>
    <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
      <Box testId={`vision-${kind}-acc`} label="Тейк раньше стопа · сбаланс. точность" value={`${m.acc_test}%`} cls={edge > 0 ? "text-emerald-400" : "text-red-400"}
        sub={`50% = случайно · ${m.n_test_labeled} сделок · тейков ${m.tp_rate ?? "—"}% · у отсеянных ${m.tp_rate_blocked ?? "—"}% / у оставленных ${m.tp_rate_kept ?? "—"}%`} />
      <Box testId={`vision-${kind}-without`} label="Тест · без фильтра" value={sg(m.without.total_r)} cls={tone(m.without.total_r)} sub={`${m.without.n} сд · WR ${m.without.winrate}% · PF ${m.without.pf}`} />
      <Box testId={`vision-${kind}-with`} label="Тест · жёсткий порог P(тейк)<40%" value={sg(m.with.total_r)} cls={tone(m.with.total_r)} sub={`${m.with.n} сд · WR ${m.with.winrate}% · PF ${m.with.pf} · отсеяно ${m.n_checked ?? 0}`} />
      <Box testId={`vision-${kind}-delta`} label="Разница · все / рекомендованные" value={<><span className={tone(m.delta_all)}>{sg(m.delta_all)}</span> <span className="text-neutral-600">/</span> <span className={tone(m.delta_selected)}>{sg(m.delta_selected)}</span></>}
        sub={`дообучено на ${m.n_train} сделках до ${day(m.split_t)}`} />
    </div>
    <div className="text-xs text-neutral-500 mt-3" data-testid={`vision-${kind}-meta`}>
      Модель от {fmtDate(m.at)}{m.market ? ` · предобучение на ${m.market.n_train} снимках рынка: точность направления ${m.market.acc}% (база ${m.market.base}%)` : ""} · рекомендовано пар: <b className="text-neutral-300">{m.pairs.length}</b> · сейчас отмечено: {cfg.pairs.length}.
      Все цифры — только на последних 30% истории. Дообучение: {m.hist.map((h) => `${h.val_acc}%`).join(" → ")} (валидация по эпохам).
      {!v2 && <span className="text-amber-400"> Это старая модель (метка ±1 ATR, без зон) — переобучите.</span>}
    </div>
    {m.confirm && <div data-testid={`vision-${kind}-confirm`} className={`text-sm border-l-2 pl-3 mt-3 ${m.confirm.delta > 0 ? "border-emerald-500" : "border-red-500"}`}>
      Честная проверка выбора пар: пары, выбранные по первой половине теста ({m.confirm.pairs}), на второй половине дали <span className={tone(m.confirm.delta)}>{sg(m.confirm.delta)}</span> на {m.confirm.n} сделках
      {m.confirm.delta > 0 ? " — эффект подтвердился." : " — не подтвердилось: выигрыш на «рекомендованных» парах, скорее всего, случайность."}
      {edge <= 1 && <div className="text-xs text-amber-400 mt-1">Точность почти не выше «всегда угадывать самый частый исход» — сеть пока не видит устойчивого рисунка.</div>}
    </div>}
    {m.scan ? <Scan kind={kind} m={m} thr={lv?.thr ?? -2} onApply={onApply} /> : <div className="text-xs text-amber-400 mt-3">Подбора порога для этой модели нет — переобучите её.</div>}
    <Forward kind={kind} f={f} />
    <Examples kind={kind} m={m} arch={arch} />
    <div className="overflow-x-auto scroll-thin max-h-96 mt-4"><PairTable kind={kind} m={m} pairs={cfg.pairs} onToggle={toggle} /></div>
  </>;
};

export const VisionPanel = ({ kind, onChanged = () => {} }) => {
  const [d, setD] = useState(null);
  const [view, setView] = useState(null);
  const load = useCallback(() => api.get("/vision/state").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load]);
  const running = d?.status.running;
  useEffect(() => {
    if (!running) return undefined;
    const id = setInterval(load, 4000);
    return () => clearInterval(id);
  }, [running, load]);
  const put = async (body, msg) => {
    try { await api.put(`/vision/${kind}`, body); if (msg) toast(msg); await load(); onChanged(); } catch (e) { toast.error(errMsg(e)); }
  };
  const train = async (url) => {
    try { await api.post(url); toast("Обучение запущено — ход виден на кнопке"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  const applyThr = async (thr) => {
    try { await api.put(`/vision/thr/${kind}`, { thr }); toast("Порог сохранён"); await load(); onChanged(); } catch (e) { toast.error(errMsg(e)); }
  };
  const setMode = (mode) => put({ mode }, mode === "mark" ? "Режим «метка»: сделки не запрещаются, сильные сетапы помечаются в Telegram" : "Режим «запрет»: сделки ниже порога не открываются");
  const setArch = async (a) => {
    try { await api.put("/vision/arch", { arch: a }); toast(`В фильтре теперь: ${d.archs[a]} — переразмечаю пробои`); await load(); onChanged(); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  const { config: cfg, models } = d[kind];
  const v = view || d.arch;
  const m = models[v];
  const st = d.status;
  return (
    <Panel title={`Фото-фильтр (нейросеть по снимкам H4 + W) · ${d.kinds[kind]}`} testId={`vision-${kind}-panel`}
      right={<div className="flex items-center gap-3 flex-wrap">
        <button data-testid={`vision-${kind}-train-button`} disabled={running} onClick={() => train(`/vision/train/${kind}`)} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-50">
          <Brain className={`w-3.5 h-3.5 ${running && st.kind !== "resnet" ? "animate-pulse" : ""}`} />{running && st.kind !== "resnet" ? `CNN: ${st.stage}` : "Обучить CNN"}
        </button>
        <button data-testid={`vision-${kind}-train-resnet-button`} disabled={running} onClick={() => train("/vision/train-resnet")} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm border border-[#3b82f6]/60 text-sky-300 hover:border-sky-400 disabled:opacity-50">
          <Brain className={`w-3.5 h-3.5 ${running && st.kind === "resnet" ? "animate-pulse" : ""}`} />{running && st.kind === "resnet" ? `ResNet: ${st.stage}` : "Обучить ResNet-18"}
        </button>
        <label className="flex items-center gap-2 text-sm text-neutral-300">
          <Switch data-testid={`vision-${kind}-switch`} disabled={!models[d.arch]} checked={cfg.on} onCheckedChange={(x) => put({ on: x }, x ? "Фото-фильтр включён для отмеченных пар" : "Фото-фильтр выключен")} />{cfg.on ? "Включено" : "Выключено"}
        </label>
      </div>}>
      <div className="flex flex-wrap items-center gap-2 mb-4" data-testid={`vision-${kind}-arch`}>
        <span className="text-xs text-neutral-500 mr-1">Модель в фильтре и Telegram:</span>
        {Object.entries(d.archs).map(([a, l]) => (
          <button key={a} data-testid={`vision-${kind}-arch-${a}`} aria-pressed={d.arch === a} disabled={!models[a] || (a === "resnet" && !d.resnet_file)} onClick={() => setArch(a)}
            className={`h-8 px-3 text-xs border transition-colors duration-150 disabled:opacity-40 ${d.arch === a ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{l}</button>
        ))}
        <span className="text-xs text-neutral-500 ml-4 mr-1">Режим:</span>
        {[["block", "Запрет ниже порога"], ["mark", "Метка «сильный сетап»"]].map(([k2, l]) => (
          <button key={k2} data-testid={`vision-${kind}-mode-${k2}`} onClick={() => setMode(k2)}
            className={`h-8 px-3 text-xs border transition-colors duration-150 ${(cfg.mode || "block") === k2 ? "border-emerald-500 bg-emerald-500/10 text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{l}</button>
        ))}
        <span className="text-xs text-neutral-500 ml-4 mr-1">Показать отчёт:</span>
        {Object.entries(d.archs).map(([a, l]) => (
          <button key={a} data-testid={`vision-${kind}-view-${a}`} onClick={() => setView(a)}
            className={`h-8 px-3 text-xs border-b-2 transition-colors duration-150 ${v === a ? "border-[#3b82f6] text-white" : "border-transparent text-neutral-500 hover:text-white"}`}>
            {l}{models[a] ? ` · ${models[a].acc_test}%` : " · нет"}
          </button>
        ))}
      </div>
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        Как «кошка или собака», только «тейк или стоп». <b className="text-neutral-200">Лёгкая CNN</b>: снимок 32×64 (H4 + W, FVG, фракталы, TP/SL), предобучение на каждой 4-й свече H4 всех инструментов, затем дообучение на сделках; переобучается каждое воскресенье.
        {" "}<b className="text-neutral-200">ResNet-18</b> (заранее обучена на миллионах фото ImageNet): цветной скриншот 224×224 — сверху 56 свечей H4 с FVG-прямоугольниками, линиями несбитых фракталов, TP и SL, снизу 32 недели W; учится только на сделках бэктеста; обучается по кнопке, веса сохраняются в бэкенде и уезжают на сервер при публикации.
        Обе учатся на первых 70% времени и проверяются на последних 30%; шорт зеркально развёрнут в лонг. Фильтр срабатывает только когда выбранная модель <b className="text-neutral-200">уверена &gt;60%, что будет стоп</b>.
      </p>
      {m ? <Report kind={kind} m={m} cfg={cfg} put={put} f={d.forward[kind]} arch={v} lv={v === d.arch ? d[kind].levels : null} onApply={applyThr} /> : <div className="text-sm text-neutral-500" data-testid={`vision-${kind}-empty`}>Модель «{d.archs[v]}» ещё не обучена — нажмите кнопку обучения.</div>}
    </Panel>
  );
};
