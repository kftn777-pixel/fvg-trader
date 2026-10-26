const RULES = [
  [/\b4014\b/, "ошибка 4014", "Адрес приложения не разрешён: MT5 → Сервис → Настройки → Советники → «Разрешить WebRequest для» → добавьте адрес из InpUrl (без /api)."],
  [/err 520[0-3]\b|код -1\b|post -1\b/, "ошибки 5200–5203, код -1", "Нет соединения с приложением: проверьте интернет или VPS, адрес InpUrl (https://…) и что приложение опубликовано."],
  [/(post|ответило|code) 403\b|bad token|неверный ключ/i, "ответ 403 / неверный ключ", "Неверный ключ: скачайте советник заново из своего кабинета — ключ вшит в файл, старый файл после смены ключа не работает."],
  [/(post|ответило|code) 413\b/, "ответ 413", "Слишком большой пакет свечей — скачайте последнюю версию советника."],
  [/copy_error_4401/, "copy_error_4401", "История символа ещё не загружена терминалом — советник повторит запрос сам; открытие графика символа ускоряет загрузку."],
  [/copy_error_430[12]|unknown_symbol/, "copy_error_4301/4302, unknown_symbol", "Символ не найден у брокера или скрыт: проверьте «Свои названия символов» в «Автоторговле» или включите символ в «Обзоре рынка»."],
  [/algo_off|retcode_10027/, "algo_off, retcode 10027", "Включите «Алготорговля» на панели MT5 и галочку «Разрешить алготорговлю» в свойствах советника."],
  [/retcode_10018/, "retcode 10018", "Рынок закрыт — ордера будут отклоняться до открытия торгов."],
  [/retcode_10019/, "retcode 10019", "Недостаточно маржи — уменьшите риск на сделку."],
  [/lot_too_small/, "lot_too_small", "Лот меньше минимального у брокера — увеличьте риск на сделку или депозит."],
];

const COMPILE = [
  ["cannot open file 'Trade\\Trade.mqh'", "Компилируйте в MetaEditor этого же терминала MT5 (F4): стандартная библиотека лежит в MQL5\\Include\\Trade."],
  ["ошибки при открытии в MT4", "Это файл для MetaTrader 5 (.mq5), в MetaTrader 4 он не компилируется."],
  ["советника нет в «Навигаторе»", "Сохраните файл в «Файл → Открыть каталог данных → MQL5\\Experts», нажмите «Компилировать» (F7) и «Обновить» в Навигаторе."],
  ["предупреждения «possible loss of data»", "На работу не влияют — главное, чтобы внизу было «0 errors»."],
  ["кракозябры вместо русского текста", "Скачайте файл заново и откройте как есть, не копируя текст через буфер обмена (кодировка UTF-8)."],
];

export const hintsFor = (texts) => {
  const all = texts.filter(Boolean).join(" ");
  return RULES.filter(([re]) => re.test(all)).map(([, , h]) => h);
};

export const EaHints = ({ texts = [], testId = "ea-hints" }) => {
  const hints = hintsFor(texts);
  return (
    <div data-testid={testId} className="space-y-2">
      {hints.length > 0 && (
        <ul className="text-xs text-amber-200 space-y-1" data-testid={`${testId}-auto`}>
          {hints.map((h) => <li key={h}>• {h}</li>)}
        </ul>
      )}
      <details data-testid={`${testId}-compile`}>
        <summary className="cursor-pointer text-[11px] text-neutral-500 hover:text-white w-fit">Частые ошибки компиляции и связи</summary>
        <ul className="mt-2 space-y-1.5 text-[11px] text-neutral-400">
          {COMPILE.map(([e, h]) => <li key={e}><span className="font-mono text-neutral-300">{e}</span> — {h}</li>)}
          {RULES.map(([, label, h]) => <li key={h}><span className="font-mono text-neutral-300">{label}</span> — {h}</li>)}
        </ul>
      </details>
    </div>
  );
};
