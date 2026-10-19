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

const Forward = ({ kind, f }) => (
  <div data-testid={`vision-${kind}-forward`} className="text-sm border-l-2 border-[#3b82f6] pl-3 mt-3">
    Форвард (живые сигналы): {f.n ? <>прогнозов <b>{f.n}</b>, закрыто {f.closed} · совпало с фактом <b>{f.hit}</b> ({f.acc}%) · уверенных {f.conf}, из них верно {f.conf_hit} · «ждёт стоп» {f.blocked}</> : "живых прогнозов пока нет — статистика начнёт копиться с новыми сигналами"}. Итог приходит в Telegram каждое воскресенье.
  </div>
);

const Report = ({ kind, m, cfg, put, f, arch }) => {
  const toggle = (s) => put({ pairs: cfg.pairs.includes(s) ? cfg.pairs.filter((x) => x !== s) : [...cfg.pairs, s] });
  const v2 = m.version === 2;
  const edge = v2 ? m.acc_test - m.base_test : -1;
  return <>
    <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
      <Box testId={`vision-${kind}-acc`} label="Тейк раньше стопа · сбаланс. точность" value={`${m.acc_test}%`} cls={edge > 0 ? "text-emerald-400" : "text-red-400"}
        sub={`50% = случайно · ${m.n_test_labeled} сделок · тейков ${m.tp_rate ?? "—"}% · у отсеянных ${m.tp_rate_blocked ?? "—"}% / у оставленных ${m.tp_rate_kept ?? "—"}%`} />
      <Box testId={`vision-${kind}-without`} label="Тест · без фильтра" value={sg(m.without.total_r)} cls={tone(m.without.total_r)} sub={`${m.without.n} сд · WR ${m.without.winrate}% · PF ${m.without.pf}`} />
      <Box testId={`vision-${kind}-with`} label="Тест · с фильтром (все пары)" value={sg(m.with.total_r)} cls={tone(m.with.total_r)} sub={`${m.with.n} сд · WR ${m.with.winrate}% · PF ${m.with.pf} · отсеяно ${m.n_checked ?? 0}`} />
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
          <button key={a} data-testid={`vision-${kind}-arch-${a}`} disabled={!models[a] || (a === "resnet" && !d.resnet_file)} onClick={() => setArch(a)}
            className={`h-8 px-3 text-xs border transition-colors duration-150 disabled:opacity-40 ${d.arch === a ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{l}</button>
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
      {m ? <Report kind={kind} m={m} cfg={cfg} put={put} f={d.forward[kind]} arch={v} /> : <div className="text-sm text-neutral-500" data-testid={`vision-${kind}-empty`}>Модель «{d.archs[v]}» ещё не обучена — нажмите кнопку обучения.</div>}
    </Panel>
  );
};
