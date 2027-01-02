"use strict";

const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="evidence-session"]').content;
const text = {
  benchTab: ["Compare", "Сравнение"], docTab: ["Document", "Документ"],
  compare: ["Compare local models", "Сравнение моделей"],
  benchIntro: ["Check accuracy, citations and speed. Then use a model on your document.",
    "Проверьте точность, цитаты и скорость. Затем выберите модель для своего документа."],
  installed: ["Installed models", "Локальные модели"], refresh: ["Refresh", "Обновить"],
  prompt: ["Extraction mode", "Режим извлечения"], repeats: ["Repeats", "Повторы"],
  v1: ["v1 · Original", "v1 · Исходная"], v2: ["v2 · Format", "v2 · Формат"],
  v3: ["v3 · Relevance", "v3 · Условия"],
  v4: ["v4 · Select lines", "v4 · Выбор строк"],
  noThinking: ["Ask the model to skip thinking if supported", "Запросить ответ без рассуждений, если модель это поддерживает"],
  shortMode: ["Thinking off requested", "Запрошено без рассуждений"],
  outputLimit: ["Output limit in tokens", "Лимит ответа в токенах"],
  responseSettings: ["Response settings", "Параметры ответа"],
  limitNote: ["Allow space for both the document and the answer in the model’s context window. Thinking can use output tokens.",
    "Запрос с документом и ответ должны поместиться в контекстное окно модели. На рассуждения тоже могут уходить токены ответа."],
  tokenCap: ["Token limit", "Лимит токенов"],
  tryMore: ["If the prompt and a longer answer fit the context window, try increasing the output limit.",
    "Если в контекстном окне есть место для запроса и более длинного ответа, попробуйте увеличить лимит."],
  lineMode: ["The model selects lines. The app copies them from the source. Check whether they support the answer.",
    "Модель выбирает строки, приложение копирует их из документа. Проверьте, подтверждают ли они ответ."],
  badSelection: ["The model returned an invalid selection of source lines.",
    "Модель неверно указала строки источника."],
  experimental: ["Experimental mode", "Экспериментальный режим"],
  start: ["Run comparison", "Запустить проверку"], report: ["Save HTML report", "Скачать отчёт HTML"],
  dataset: ["Benchmark", "Проверочный набор"], synthetic: ["Synthetic examples", "Учебные примеры"],
  custom: ["Your dataset", "Ваш набор"], tasks: ["Distinct cases", "Разных заданий"],
  absent: ["Field absent", "Без значения"], multiple: ["Multiple documents", "Из нескольких документов"],
  what: ["What counts as a pass?", "Что считается верным ответом?"],
  rule: ["The value must match the reference. Every quote must occur in the indicated paragraph and together they must cover the required evidence. When the field is absent, the model must return no value and no quotes.",
    "Значение должно совпасть с эталоном. Все цитаты должны найтись в указанных абзацах и вместе покрыть эталонные фрагменты. Если данных нет, модель должна оставить значение и цитаты пустыми."],
  limits: ["These short English and Russian examples are a first check. Try representative documents before relying on a model.",
    "Короткие примеры на русском и английском подходят для первой проверки. Для выбора модели проверьте её и на своих документах."],
  repeatNote: ["Repeats use the same documents. Errors count as failures.",
    "В повторах используются те же документы. Ошибки ответа входят в число неудач."],
  stop: ["Stop after this request", "Остановить после запроса"],
  stopping: ["Stopping after this request…", "Остановка после текущего запроса…"],
  cancelled: ["Stopped. Only completed models are shown.", "Остановлено. Показаны только полностью проверенные модели."],
  results: ["Results", "Результаты"], warm: ["Warming up", "Прогрев"], running: ["Testing", "Проверка"],
  attempts: ["Attempts", "Попыток"], passed: ["Strict passes", "Строго верно"], precision: ["Citation precision", "Точность цитат"],
  p50: ["Median time", "Медиана времени"], seconds: ["s", "с"],
  falsePos: ["Unsupported values", "Лишних значений"], missed: ["Missed fields", "Пропусков"], errors: ["Errors", "Ошибок ответа"],
  noAbsent: ["No missing fields tested", "Заданий без значения не было"],
  absenceWarning: ["In the last comparison, this model returned a value in {count} attempts where the field was absent. Check the subject and conditions even when the quote matches.",
    "В последней проверке доля лишних ответов на вопросы без данных составила {count}. Даже если цитата совпала, проверьте предмет вопроса и условия."],
  limitErrors: ["Output limit", "Исчерпан лимит"],
  invalidErrors: ["Invalid reply", "Неверный формат"],
  requestErrors: ["Failed requests", "Сбой запроса"],
  tryLines: ["For formatting errors, try v4 with a server that supports JSON Schema.",
    "При ошибках формата попробуйте v4, если сервер поддерживает JSON Schema."],
  tryShort: ["If your model allows it, try a separate run with thinking off.",
    "Если модель позволяет, попробуйте отдельный запуск без рассуждений."],
  use: ["Use for document →", "К документу →"],
  reading: ["Time includes all attempts, even failed requests. Citation precision is the share of distinct quotes covering reference evidence. Repeats use the same tasks.",
    "Время учитывает все попытки, включая неудачные. Точность цитат показывает долю разных цитат с эталонным фрагментом. В повторах используются те же задания."],
  loading: ["Looking for installed models…", "Поиск установленных моделей…"],
  none: ["No local models found. Install a chat model in Ollama, then refresh.",
    "Локальных моделей нет. Установите в Ollama модель для чата и обновите список."],
  excluded: ["Remote, non-chat or unverified entries hidden", "Скрыто облачных, непроверенных или неподходящих для чата моделей"],
  busyModels: ["Already loaded", "Уже загружены"], emptySelection: ["Select a model", "Выберите модель"],
  offline: ["Cannot reach local Ollama. Start Ollama and refresh the list.",
    "Нет связи с локальным Ollama. Запустите Ollama и обновите список."],
  disconnected: ["App unavailable. Restart the local app or reload the page.",
    "Локальное приложение недоступно. Запустите его снова или обновите страницу."],
  occupied: ["The server is in use. Comparison needs an idle Ollama server. You can extract with the only model already loaded.",
    "Сервер занят. Для сравнения нужен свободный Ollama. Если загружена одна модель, с ней можно работать во вкладке «Документ»."],
  changed: ["The selected model changed. Refresh the list and choose again.",
    "Выбранная модель изменилась. Обновите список и выберите её заново."],
  missingDefault: ["The requested model is unavailable. Select an installed local chat model.",
    "Указанная модель недоступна. Выберите установленную локальную модель для чата."],
  busy: ["Another request is running. Please wait.", "Дождитесь окончания другого запроса."],
  thinking_required: ["A selected model requires thinking. Clear the skip-thinking option or change models.",
    "Для одной из выбранных моделей рассуждения обязательны. Снимите флажок «Запросить ответ без рассуждений» или смените модель."],
  backend: ["Ollama returned unexpected data or its state changed. Check the server and refresh.",
    "Ollama вернул неожиданные данные или изменилось состояние сервера. Проверьте его и обновите список."],
  internal: ["The operation failed. Check the local app and try again.", "Не удалось выполнить операцию. Проверьте локальное приложение и повторите."],
  too_large: ["Input is too large. Use a shorter passage. Nothing has been truncated.",
    "Слишком большой объём. Выберите более короткий фрагмент. Текст не обрезался."],
  selection: ["Select an installed model.", "Выберите установленную модель."],
  document: ["Enter the field name and text for each source.", "Заполните название поля и текст каждого источника."],
  model: ["Model", "Модель"], source: ["Source text", "Текст документа"],
  docTitle: ["Extract a field", "Извлечение из документа"],
  docIntro: ["Use plain text or UTF-8 files. Review each quote against the source.",
    "Вставьте текст или откройте файлы в UTF-8. Сверьте цитаты с источником."],
  field: ["Field name", "Нужное поле"], fieldHint: ["e.g. Final price", "Например, итоговая стоимость"],
  instruction: ["Conditions and format (optional)", "Условия и формат (необязательно)"],
  instructionHint: ["e.g. After discount, digits only", "Например, после скидки, только число"],
  example: ["Try an example", "Подставить пример"], clear: ["Clear document", "Очистить форму"],
  open: ["Open .txt or .md", "Открыть .txt или .md"], add: ["+ Add text", "+ Добавить текст"],
  badFile: ["Select UTF-8 .txt or .md files with readable text.", "Выберите непустые текстовые файлы .txt или .md в UTF-8."],
  file: ["Text", "Текст"], chars: ["Characters", "Знаков"], remove: ["Remove", "Убрать"],
  paste: ["Paste the document here. Each non-empty line is one paragraph.", "Вставьте документ. Каждая непустая строка станет абзацем."],
  extract: ["Extract with citations", "Найти значение и цитаты"], answer: ["Answer", "Ответ"],
  retry: ["If a quote cannot be located, try once more with numbered paragraphs.",
    "Если цитата не найдена, повторить запрос один раз с номерами абзацев."],
  retried: ["The first citation did not match. The model tried again with numbered paragraphs.",
    "Первая цитата не совпала с указанным абзацем. Модель получила второй запрос с номерами абзацев."],
  skipped: ["The numbered request did not pass the prompt budget check.",
    "Повтор с номерами абзацев не прошёл проверку размера запроса."],
  conflict: ["The two attempts disagree about the value or its presence.",
    "В двух попытках модель дала разные значения или по-разному определила наличие поля."],
  save: ["Save JSON", "Скачать JSON"], line: ["Line", "Строка"], show: ["Show in text", "Показать в тексте"],
  empty: ["Enter a field and a document. The proposed value appears here only if every quote matches its cited paragraph.",
    "Укажите поле и добавьте текст. Значение появится здесь, только если все цитаты найдутся в указанных абзацах."],
  caution: ["Only the source location was checked. Make sure the quote refers to the right subject, conditions and units.",
    "Проверено расположение цитаты. Сверьте, к какому объекту и условиям относится значение, и проверьте единицы измерения."],
  not_found: ["The model did not find the field. Check the source before concluding it is absent.",
    "Модель не нашла значение. Перед выводом об отсутствии данных проверьте источник."],
  invalid: ["The answer could not be verified. No value is shown.", "Ответ не удалось проверить. Значение скрыто."],
  length: ["Output limit reached.", "Ответ прерван по лимиту."],
  badQuote: ["At least one citation did not match the given document and paragraph.",
    "Как минимум одна цитата не совпала с указанным документом и абзацем."],
  badSchema: ["The model did not follow the expected JSON format.", "Модель нарушила формат ответа JSON."],
  network: ["The request failed or timed out.", "Ошибка запроса или превышено время ожидания."],
  normalized: ["Spacing or Unicode normalized", "С учётом пробелов или нормализации Unicode"],
  pending: ["Reading the document locally…", "Модель читает документ…"],
  privacy: ["Local Ollama · Input text stays in memory. Saved answers include quotes.",
    "Локальный Ollama · Приложение не сохраняет тексты на диск. В скачанном ответе есть цитаты."],
};

let lang = document.documentElement.lang;
let info, models = [], active = [], excluded = 0, selected = new Set(), docModel = "";
let initialSelection = true;
let job = {phase: "idle", results: []}, reading = false, loading = false, requesting = false;
let answer = null, warning = "", stopping = false, pollTimer;
const t = key => (text[key] || text.internal)[lang === "ru" ? 1 : 0];
const number = n => n.toLocaleString(lang, {maximumFractionDigits: 2});
const time = n => n == null ? "—" : number(n / 1000) + " " + t("seconds");
const running = () => ["warming", "running"].includes(job.phase);
const inputs = () => [...$("sources").querySelectorAll("textarea")];
function node(tag, value, cls) {
  const element = document.createElement(tag);
  if (value != null) element.textContent = value;
  if (cls) element.className = cls;
  return element;
}
function button(label, action) {
  const result = node("button", label, "link");
  result.type = "button";
  result.addEventListener("click", action);
  return result;
}
function warn(code = "") {
  warning = code;
  $("notice").hidden = !code;
  $("notice").textContent = code ? t(code) : "";
}
async function api(action, data = {}) {
  let response, result;
  try {
    response = await fetch("/api/" + action, {
      method: "POST", cache: "no-store", credentials: "omit", redirect: "error",
      headers: {"Content-Type": "application/json", "X-Evidence-Session": token},
      body: JSON.stringify(data)
    });
    result = await response.json();
  } catch {
    throw new Error("disconnected");
  }
  if (!response.ok) throw new Error(result.error || "internal");
  return result;
}
function save(name, value, type) {
  const link = node("a");
  link.href = URL.createObjectURL(new Blob([value], {type}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}
function showDocument(show) {
  $("compare").hidden = show;
  $("document").hidden = !show;
  $("compare-tab").setAttribute("aria-pressed", String(!show));
  $("document-tab").setAttribute("aria-pressed", String(show));
  window.scrollTo(0, 0);
}
function versions(id) {
  const current = $(id).value || (id === "doc-version" ? "2" : "1");
  $(id).replaceChildren(...["1", "2", "3", "4"].map(v => new Option(t("v" + v), v)));
  $(id).value = current;
}
function translate() {
  document.documentElement.lang = lang;
  $("lang").value = lang;
  document.querySelectorAll("[data-t]").forEach(el => { el.textContent = t(el.dataset.t); });
  document.querySelectorAll("[data-placeholder]").forEach(el => { el.placeholder = t(el.dataset.placeholder); });
  versions("bench-version");
  versions("doc-version");
  if (info) {
    $("limits").textContent = t(info.bundled ? "limits" : "repeatNote");
    $("build").textContent = "Evidence LLM Bench " + info.version;
    $("total-cases").textContent = number(info.cases);
    $("absent-cases").textContent = number(info.absent);
    $("multi-cases").textContent = number(info.multi);
  }
  warn(warning);
  renderModels();
  labelSources();
  renderJob();
  renderAnswer();
}
function controls() {
  const busy = running() || reading || requesting;
  $("start").disabled = busy || loading || !selected.size || !info;
  for (const id of ["refresh", "bench-version", "repeats", "bench-no-thinking", "bench-tokens"]) $(id).disabled = busy || loading;
  $("inventory").querySelectorAll("input").forEach(i => {i.disabled = busy;});
  for (const el of $("extract-form").elements) el.disabled = reading;
  $("doc-refresh").disabled = loading || busy;
  $("doc-empty").hidden = loading || !!models.length || !!warning;
  const lines = $("doc-version").value === "4";
  $("retry-row").hidden = lines;
  $("lines-note").hidden = !lines;
  const options = [];
  if ($("doc-tokens").validity.valid) options.push(t("tokenCap") + " " + $("doc-tokens").value);
  if ($("doc-no-thinking").checked) options.push(t("shortMode"));
  $("doc-summary").textContent = options.length ? " · " + options.join(" · ") : "";
  $("extract").disabled = loading || busy || !docModel;
  const model = models.find(m => m.name === docModel);
  const score = job.results.find(s => s.name === docModel && s.digest === model?.digest &&
    s.version === $("doc-version").value && s.no_thinking === $("doc-no-thinking").checked &&
    s.max_tokens === $("doc-tokens").valueAsNumber);
  const caution = $("absence-warning");
  const message = score?.false_positives ? t("absenceWarning").replace("{count}",
    score.false_positives + "/" + score.absent_attempts) : "";
  if (caution.textContent !== message) caution.textContent = message;
  caution.hidden = !message;
  $("clear").disabled = $("example").disabled = reading;
  const count = info ? selected.size * info.cases * Number($("repeats").value) : 0;
  let note = count ? t("attempts") + " · " + number(count) : t("emptySelection");
  if ($("bench-version").value === "4") note += " · " + t("lineMode");
  else if ($("bench-version").value !== "1") note += " · " + t("experimental");
  $("request-count").textContent = note;
}
function renderModels() {
  const list = $("inventory");
  list.replaceChildren();
  $("doc-model").replaceChildren(new Option(t("emptySelection"), ""));
  for (const model of models) {
    const row = node("label", "", "choice");
    const box = node("input");
    box.type = "checkbox";
    box.checked = selected.has(model.name);
    box.addEventListener("change", () => {
      if (box.checked) selected.add(model.name);
      else selected.delete(model.name);
      controls();
    });
    const details = node("span", model.name);
    const meta = [model.parameters, model.quantization].filter(Boolean).join(" · ");
    if (meta) details.append(node("small", meta));
    row.append(box, details);
    if (model.size > 0) row.append(node("small", number(model.size / 1e9) + " GB"));
    list.append(row);
    $("doc-model").append(new Option(model.name, model.name));
  }
  $("doc-model").value = docModel;
  if (!models.length) list.append(node("p", !loading && warning ? info?.ollama : t(loading ? "loading" : "none")));
  const notes = [];
  if (excluded) notes.push(t("excluded") + " · " + excluded);
  if (active.length && !running()) notes.push(t("busyModels") + " · " + active.join(", "));
  $("inventory-note").textContent = notes.join(" · ");
  $("inventory-note").hidden = !notes.length;
  controls();
}
async function refresh() {
  warn();
  loading = true;
  renderModels();
  const old = models;
  try {
    const data = await api("models");
    models = data.models;
    active = data.active;
    excluded = data.excluded;
    const retained = name => models.some(m => m.name === name &&
      old.some(o => o.name === m.name && o.digest === m.digest));
    selected = new Set([...selected].filter(retained));
    if (docModel && !retained(docModel)) {
      docModel = "";
      invalidate();
      warn("changed");
    }
    if (initialSelection && models.length) {
      initialSelection = false;
      const preferred = info.document_defaults.model;
      if (preferred) {
        if (models.some(m => m.name === preferred)) docModel = preferred;
        else warn("missingDefault");
      } else if (models.length === 1) {
        selected.add(models[0].name);
        docModel = models[0].name;
      }
    }
    $("connection").classList.add("ok");
  } catch (e) {
    models = []; active = []; selected.clear(); docModel = ""; excluded = 0;
    invalidate();
    $("connection").classList.remove("ok");
    warn(e.message);
  } finally {
    loading = false;
    renderModels();
  }
}

function useModel(score) {
  const match = models.find(m => m.name === score.name && m.digest === score.digest);
  if (!match) {warn("changed"); return;}
  warn();
  docModel = score.name;
  $("doc-model").value = docModel;
  $("doc-version").value = score.version;
  $("doc-no-thinking").checked = score.no_thinking;
  $("doc-tokens").value = score.max_tokens;
  invalidate();
  showDocument(true);
  $("field").focus();
}
function renderJob() {
  const hasResults = job.results.length > 0;
  $("right-title").textContent = t(hasResults ? "results" : "dataset");
  $("source-name").textContent = info ? t(info.bundled ? "synthetic" : "custom") : "";
  $("progress-box").hidden = !running();
  $("stop").disabled = stopping;
  $("stop").textContent = t(stopping ? "stopping" : "stop");
  if (running()) {
    $("phase").textContent = t(job.phase === "warming" ? "warm" : "running") + " · " + job.name;
    $("count").textContent = job.done + " / " + job.total;
    $("progress").max = job.total;
    $("progress").value = job.done;
  }
  $("outcome").hidden = !["failed", "cancelled"].includes(job.phase);
  $("outcome").textContent = job.error ? t(job.error) : "";
  $("guide").hidden = hasResults;
  $("reading").hidden = $("report").hidden = !hasResults;
  $("results").replaceChildren();
  for (const score of job.results) {
    const row = node("article");
    const header = node("div", "", "row");
    header.append(node("h3", score.name), node("small", "v" + score.version + " · " +
      info.cases + " × " + job.repeats + " · " + t("tokenCap") + " " + score.max_tokens));
    const stats = node("dl", null, "stats");
    for (const [label, value] of [
      ["passed", score.passed + "/" + score.n], ["p50", time(score.p50_all)],
      ["precision", score.precision == null ? "—" : number(100 * score.precision) + "%"]
    ]) {
      const pair = node("div");
      pair.append(node("dt", t(label)), node("dd", value));
      stats.append(pair);
    }
    const note = [score.absent_attempts ? t("falsePos") + " " +
      score.false_positives + "/" + score.absent_attempts : t("noAbsent"),
      t("missed") + " " + score.missed, t("errors") + " " + score.errors].join(" · ");
    const choose = button(t("use"), () => useModel(score));
    choose.disabled = running() || reading || loading;
    row.append(header, stats, node("p", note, "note"));
    if (score.errors) {
      const {length, invalid, request} = score.error_breakdown;
      const counts = [["limitErrors", length], ["invalidErrors", invalid], ["requestErrors", request]];
      row.append(node("p", counts.filter(([, n]) => n).map(([label, n]) => t(label) + " " + n).join(" · "), "note"));
      if (length) row.append(node("p", limitAdvice(score.no_thinking), "note"));
      if (invalid && score.version !== "4") row.append(node("p", t("tryLines"), "note"));
    }
    if (score.no_thinking) row.append(node("p", t("shortMode"), "note"));
    row.append(choose);
    $("results").append(row);
  }
  controls();
}
async function poll() {
  clearTimeout(pollTimer);
  try {
    job = await api("status");
    if (warning === "disconnected") warn();
    renderJob();
  } catch (e) {
    warn(e.message);
  }
  if (running()) pollTimer = setTimeout(poll, 1200);
}
$("start").onclick = async () => {
  if (!$("bench-tokens").reportValidity()) return;
  warn();
  stopping = false;
  requesting = true;
  controls();
  try {
    job = await api("start", {
      models: models.filter(m => selected.has(m.name)),
      version: $("bench-version").value,
      no_thinking: $("bench-no-thinking").checked,
      max_tokens: $("bench-tokens").valueAsNumber,
      repeats: Number($("repeats").value)
    });
    renderJob();
    if (window.innerWidth <= 850) $("right-title").scrollIntoView({block: "start"});
    if (running()) pollTimer = setTimeout(poll, 1000);
  } catch (e) {
    warn(e.message);
  } finally {
    requesting = false;
    controls();
  }
};
$("stop").onclick = async () => {
  stopping = true;
  renderJob();
  try {await api("stop");}
  catch (e) {stopping = false; warn(e.message); renderJob();}
};
$("report").onclick = async () => {
  try {
    const result = await api("report", {lang});
    save("evidence-report.html", result.html, "text/html;charset=utf-8");
  } catch (e) {warn(e.message);}
};

function labelSources() {
  const areas = inputs();
  areas.forEach((area, i) => {
    const name = area.dataset.name || t("file");
    area.id = "text-" + (i + 1);
    area.placeholder = t("paste");
    const title = area.parentElement.querySelector("label");
    title.htmlFor = area.id;
    title.textContent = "doc" + (i + 1) + " · " + name;
    const del = area.parentElement.querySelector("button");
    del.hidden = areas.length === 1;
    del.textContent = t("remove");
  });
  const count = areas.reduce((n, a) => n + Array.from(a.value).length, 0);
  $("size").textContent = t("chars") + " · " + number(count);
  const filled = count || $("field").value || $("instruction").value || areas.length > 1;
  $("clear").hidden = !filled;
  $("example").hidden = Boolean(filled);
}
function invalidate() {
  answer = null;
  renderAnswer();
  labelSources();
  controls();
}
function source(value = "", filename = "") {
  const group = node("div"), header = node("div", null, "row");
  const area = node("textarea");
  area.value = value;
  area.dataset.name = filename;
  area.required = true;
  area.spellcheck = false;
  area.rows = 5;
  header.append(node("label"), button(t("remove"), () => {
    group.remove();
    invalidate();
  }));
  group.append(header, area);
  $("sources").append(group);
  return area;
}
$("add").onclick = () => {const a = source(); invalidate(); a.focus();};
$("open").onclick = () => $("files").click();
$("files").onchange = async () => {
  const files = Array.from($("files").files);
  $("files").value = "";
  if (!files.length) return;
  if (files.some(f => !/\.(txt|md)$/i.test(f.name))) {warn("badFile"); return;}
  if (files.reduce((sum, f) => sum + f.size, 0) > 96000) {warn("too_large"); return;}
  const values = [];
  try {
    for (const file of files) {
      const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
      if (!text.trim() || text.includes("\0")) throw new Error();
      values.push(text);
    }
  } catch {warn("badFile"); return;}
  if (reading) return;
  warn();
  if (inputs().length === 1 && inputs()[0].value === "") $("sources").replaceChildren();
  values.forEach((value, i) => source(value, files[i].name));
  invalidate();
};
$("clear").onclick = () => {
  $("sources").replaceChildren();
  $("field").value = $("instruction").value = "";
  source();
  warn();
  invalidate();
  $("field").focus();
};
$("example").onclick = () => {
  const ru = lang === "ru";
  $("field").value = ru ? "Итоговая стоимость" : "Final price";
  $("instruction").value = ru ? "После скидки, только число без валюты." : "After discount, digits only.";
  inputs()[0].value = ru
    ? "Предложение № 18\nСтоимость до скидки — 9500 рублей.\nСкидка — 1000 рублей.\nИтоговая стоимость после скидки — 8500 рублей."
    : "Offer 18\nPrice before discount: USD 9500.\nDiscount: USD 1000.\nFinal price after discount: USD 8500.";
  invalidate();
};

function citation(quote) {
  const area = inputs()[Number(quote.document_id.slice(3)) - 1];
  const lines = area.value.split("\n");
  const original = lines[quote.line - 1];
  const match = original.indexOf(quote.text);
  const position = match < 0 ? 0 : match;
  const length = match < 0 ? original.length : quote.text.length;
  const excerpt = node("blockquote");
  excerpt.append(original.slice(0, position), node("mark", original.slice(position, position + length)),
    original.slice(position + length));
  const label = (area.dataset.name || quote.document_id) + " · " + t("line") + " " + quote.line;
  const footer = node("div", null, "row");
  footer.append(node("small", label), button(t("show"), () => {
    const start = lines.slice(0, quote.line - 1).reduce((n, s) => n + s.length + 1, 0) + position;
    area.focus();
    area.setSelectionRange(start, start + length);
    area.scrollIntoView({block: "center"});
  }));
  $("answer").append(excerpt, footer);
  if (quote.match !== "exact") $("answer").append(node("small", t("normalized")));
}
function limitAdvice(withoutThinking) {
  return t("tryMore") + (withoutThinking ? "" : " " + t("tryShort"));
}
function renderAnswer() {
  const box = $("answer");
  box.replaceChildren();
  $("save").hidden = !answer || reading;
  if (reading || !answer) {
    box.append(node("p", t(reading ? "pending" : "empty")));
    return;
  }
  if (answer.status === "cited") {
    box.append(node("div", answer.value, "value"));
    answer.quotes.forEach(citation);
    box.append(node("p", t("caution"), "note"));
  } else {
    box.append(node("p", t(answer.status)));
    if (answer.reason) {
      let reason = "badSchema";
      if (answer.reason === "length") reason = "length";
      if (answer.reason === "inconsistent_retry") reason = "conflict";
      if (answer.reason === "invalid_selection") reason = "badSelection";
      if (["unknown_document", "invalid_paragraph", "text_not_in_paragraph"].includes(answer.reason)) reason = "badQuote";
      if (/^(connection_or_timeout|http_)/.test(answer.reason)) reason = "network";
      box.append(node("p", t(reason) + " · " + answer.reason, "note"));
      if (reason === "length") box.append(node("p", limitAdvice(answer.reasoning_effort === "none"), "note"));
      if (reason === "badSchema" && answer.prompt_version !== "4") box.append(node("p", t("tryLines"), "note"));
    }
  }
  if (answer.attempts.length > 1) box.append(node("p", t("retried"), "note"));
  if (answer.retry_skipped) box.append(node("p", t("skipped"), "note"));
  const details = [answer.model, "v" + answer.prompt_version, t("tokenCap") + " " + answer.max_tokens, time(answer.elapsed_ms)];
  if (answer.reasoning_effort === "none") details.push(t("shortMode"));
  box.append(node("p", details.join(" · "), "note"));
}
$("save").onclick = () => {
  if (answer) save("evidence-answer.json", JSON.stringify(answer, null, 2) + "\n", "application/json");
};
$("doc-model").onchange = () => {
  docModel = $("doc-model").value;
  if (warning === "missingDefault" && docModel) warn();
  invalidate();
};
$("doc-version").onchange = invalidate;
$("doc-tokens").oninvalid = () => { $("doc-options").open = true; };
$("extract-form").oninput = e => {if (e.target.type !== "file") invalidate();};
$("extract-form").onsubmit = async event => {
  event.preventDefault();
  if (reading || !docModel || running()) return;
  warn();
  const data = {
    model: models.find(m => m.name === docModel),
    version: $("doc-version").value, field: $("field").value,
    no_thinking: $("doc-no-thinking").checked,
    max_tokens: $("doc-tokens").valueAsNumber,
    instruction: $("instruction").value, texts: inputs().map(a => a.value),
    retry_citations: $("doc-version").value !== "4" && $("retry").checked
  };
  if (!data.field.trim() || data.texts.some(s => !s.trim())) {warn("document"); return;}
  reading = true;
  invalidate();
  renderJob();
  if (window.innerWidth <= 850) $("answer-box").scrollIntoView();
  try {
    answer = await api("extract", data);
  } catch (e) {
    warn(e.message);
    $("notice").scrollIntoView();
  } finally {
    reading = false;
    renderAnswer();
    renderJob();
  }
};
$("compare-tab").onclick = () => showDocument(false);
$("document-tab").onclick = () => showDocument(true);
$("refresh").onclick = $("doc-refresh").onclick = refresh;
$("bench-version").onchange = $("repeats").onchange = controls;
$("lang").onchange = () => {lang = $("lang").value; translate();};

async function initialize() {
  source();
  loading = true;
  translate();
  try {
    info = await api("info");
    $("doc-version").value = info.document_defaults.version;
    $("doc-no-thinking").checked = info.document_defaults.no_thinking;
    $("doc-tokens").value = info.document_defaults.max_tokens;
    $("connection").title = info.ollama;
    job = await api("status");
    if (running() || job.results.length) showDocument(false);
    if (job.version) $("bench-version").value = job.version;
    $("bench-no-thinking").checked = !!job.no_thinking;
    if (job.max_tokens) $("bench-tokens").value = job.max_tokens;
    if (job.repeats) $("repeats").value = job.repeats;
    translate();
    await refresh();
    renderJob();
    if (running()) pollTimer = setTimeout(poll, 1200);
  } catch (e) {warn(e.message);}
}
initialize();
