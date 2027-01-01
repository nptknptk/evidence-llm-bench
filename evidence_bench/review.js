"use strict";
const t = (en, ru) => (document.documentElement.lang === "ru" ? ru : en);
const {
  cases,
  digest,
  retained,
  parent_review_sha256: parentHash,
} = JSON.parse(document.getElementById("tasks").textContent);
const visible = cases.map((_, i) => i).filter((i) => !retained?.[i]);
const get = (id) => document.getElementById(id);
const modes = Array.from(document.querySelectorAll('input[name="mode"]'));
const fresh = (_, i) => ({ number: i + 1, status: "", value: "", evidence: [], note: "" });
let answers = cases.map((task, i) => retained?.[i] ?? fresh(task, i)),
  index = 0,
  dirty = false;
const active = () => answers[index];
const previous = () => visible[visible.indexOf(index) - 1] ?? -1;
const openNote = t("Comment", "Замечание");
const valid = (r) =>
  (r.status === "present" && r.value.trim() && r.evidence.length > 0) ||
  r.status === "absent" ||
  (r.status === "unclear" && r.note.trim().length > 0);
const completed = () => visible.filter((i) => valid(answers[i])).length;
const allDone = () => completed() === visible.length;
const firstOpen = () => visible.find((i) => !valid(answers[i])) ?? visible[0];
for (const item of document.querySelectorAll(".practice-item")) {
  const choices = item.querySelectorAll("button");
  const feedback = item.querySelector('[role="status"]');
  for (const button of choices) {
    button.addEventListener("click", () => {
      for (const choice of choices) choice.setAttribute("aria-pressed", String(choice === button));
      const correct = button.dataset.correct === "1";
      feedback.textContent =
        (correct ? t("Correct. ", "Верно. ") : t("Try again. ", "Попробуйте ещё раз. ")) +
        feedback.dataset.explanation;
    });
  }
}
function el(tag, text, cls = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function say(id, text = "") {
  get(id).textContent = text;
  get(id).hidden = !text;
}
function progress(currentOnly = false) {
  const n = completed();
  get("completed").textContent =
    t("Completed ", "Заполнено ") + n + t(" of ", " из ") + visible.length;
  get("download").textContent =
    n === visible.length
      ? t("Download answers", "Скачать ответы")
      : t("Save draft", "Сохранить черновик");
  get("next").textContent = allDone()
    ? t("Download answers", "Скачать ответы")
    : index < visible[visible.length - 1]
      ? t("Next", "Дальше")
      : t("First incomplete case", "К пропущенным");
  get("prev").disabled = previous() < 0;
  const update = (b, slot) => {
    const i = visible[slot];
    const done = !!valid(answers[i]);
    b.classList.toggle("done", done);
    b.setAttribute(
      "aria-label",
      t("Case ", "Задание ") +
        (i + 1) +
        (done ? t(", complete", ", заполнено") : t(", incomplete", ", не заполнено")),
    );
    if (i === index) b.setAttribute("aria-current", "step");
    else b.removeAttribute("aria-current");
  };
  const slot = visible.indexOf(index);
  if (currentOnly) update(get("rail").children[slot], slot);
  else Array.from(get("rail").children).forEach(update);
}
function edit() {
  dirty = true;
  say("saveState", t("Unsaved changes", "Есть несохранённые изменения"));
  say("notice");
  say("problem");
  progress(true);
}
function checkSeparator() {
  // Use only the visible task and the reviewer's input. Never infer a value from a source.
  const mentionsPoint = /с\s+десятичной\s+точкой|\bdecimal\s+point\b/iu.test(
    cases[index].instruction,
  );
  const decimal = /^[+−-]?[0-9]+,[0-9]+$/u.test(active().value.trim());
  const suggest = mentionsPoint && decimal;
  get("separator").hidden = !suggest;
  get("value").setAttribute("aria-describedby", suggest ? "hint separatorHint" : "hint");
}
function syncMode() {
  const r = active();
  modes.forEach((b) => (b.checked = b.value === r.status));
  const allow = !r.status || r.status === "present";
  get("present").hidden = !allow;
  get("selectHint").hidden = !allow;
  get("value").value = r.value;
  checkSeparator();
  get("note").value = r.note;
  get("note").required = r.status === "unclear";
  get("noteLabel").replaceChildren(
    document.createTextNode(
      r.status === "unclear" ? t("What needs revision?", "Что нужно исправить?") : openNote + " ",
    ),
  );
  if (r.status !== "unclear") get("noteLabel").append(el("small", t("optional", "по желанию")));
  get("docs")
    .querySelectorAll("input")
    .forEach((check) => {
      check.disabled = !allow;
      check.checked = r.evidence.some(
        (x) => x.document_id === check.dataset.doc && x.paragraph === Number(check.dataset.para),
      );
    });
  const selected = r.evidence.map((q) => q.document_id + " [" + q.paragraph + "]");
  get("chosen").textContent = selected.length
    ? t("Selected · ", "Выбрано — ") + selected.join(", ")
    : t("No evidence selected yet.", "Подтверждающие абзацы пока не выбраны.");
}
function show(i, focus = true) {
  index = i;
  const c = cases[index];
  say("problem");
  say("notice");
  get("where").replaceChildren(
    document.createTextNode(t("Case ", "Задание № ") + (i + 1) + "  ·  "),
    el("code", c.field),
  );
  get("task").textContent = c.instruction;
  get("docs").replaceChildren();
  for (const doc of c.documents) {
    const box = el("div", "", "document"),
      h = el("h3", t("Document ", "Документ "));
    h.append(el("code", doc.id));
    box.append(h);
    doc.paragraphs.forEach((text, p) => {
      const label = el("label", "", "quote");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.dataset.doc = doc.id;
      check.dataset.para = String(p);
      check.setAttribute("aria-label", doc.id + " [" + p + "] " + text);
      const para = el("span", text);
      para.dir = "auto";
      label.append(check, el("code", "[" + p + "]"), para);
      check.addEventListener("change", () => {
        const r = active();
        if (check.checked) {
          r.status = "present";
          r.evidence.push({ document_id: doc.id, paragraph: p });
        } else {
          r.evidence = r.evidence.filter((x) => x.document_id !== doc.id || x.paragraph !== p);
        }
        syncMode();
        edit();
      });
      box.append(label);
    });
    get("docs").append(box);
  }
  syncMode();
  progress();
  const rail = get("rail"),
    button = rail.children[visible.indexOf(index)];
  const top = button.getBoundingClientRect().top - rail.getBoundingClientRect().top;
  if (top < 0 || top + button.offsetHeight > rail.clientHeight) rail.scrollTop += top - 6;
  if (focus) {
    get("task").focus({ preventScroll: true });
    get("where").scrollIntoView({ block: "start" });
  }
}
function next() {
  if (allDone()) return save();
  const r = active();
  if (!r.status) {
    say(
      "problem",
      t(
        "Choose an answer or skip to another numbered case.",
        "Выберите вариант ответа. Чтобы пропустить задание, нажмите другой номер.",
      ),
    );
    modes[0].focus();
    return;
  }
  if (r.status === "unclear" && !r.note.trim()) {
    say("problem", t("Describe what needs clarification.", "Уточните, что вызывает сомнение."));
    get("note").focus();
    return;
  }
  if (r.status === "present" && !r.value.trim()) {
    say(
      "problem",
      t("Enter a value in the requested format.", "Введите значение в формате из задания."),
    );
    get("value").focus();
    return;
  }
  if (r.status === "present" && r.evidence.length === 0) {
    say(
      "problem",
      t("Select at least one supporting paragraph.", "Отметьте хотя бы один подтверждающий абзац."),
    );
    get("docs").querySelector("input").focus();
    return;
  }
  show(visible.find((i) => i > index && !valid(answers[i])) ?? firstOpen());
}
for (const radio of modes)
  radio.addEventListener("change", () => {
    const r = active(),
      status = radio.value;
    if (status !== "present" && (r.value || r.evidence.length)) {
      if (
        !confirm(
          t(
            "Clear the value and selected paragraphs for this case? Any comment will remain.",
            "Очистить значение и выбранные абзацы этого задания? Замечание сохранится.",
          ),
        )
      ) {
        syncMode();
        return;
      }
      r.value = "";
      r.evidence = [];
    }
    r.status = status;
    syncMode();
    edit();
  });
get("value").addEventListener("input", () => {
  const r = active();
  r.value = get("value").value;
  r.status = "present";
  modes[0].checked = true;
  checkSeparator();
  edit();
});
get("usePoint").addEventListener("click", () => {
  const input = get("value");
  input.value = input.value.replace(",", ".");
  input.dispatchEvent(new Event("input"));
  input.focus();
});
get("note").addEventListener("input", () => {
  active().note = get("note").value;
  edit();
});
get("prev").addEventListener("click", () => show(previous()));
get("next").addEventListener("click", next);
get("rail").classList.toggle("short", visible.length <= 4);
visible.forEach((i) => {
  const b = el("button", String(i + 1));
  b.type = "button";
  b.addEventListener("click", () => show(i));
  get("rail").append(b);
});
function save() {
  const done = allDone();
  const data = { version: 1, dataset_sha256: digest, complete: done, responses: answers };
  if (parentHash) data.parent_review_sha256 = parentHash;
  const link = document.createElement("a");
  link.download =
    "evidence-" +
    (done ? "review" : "draft") +
    "-" +
    digest.slice(0, 8) +
    (parentHash ? "-recheck-" + parentHash.slice(0, 8) : "") +
    ".json";
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" }),
  );
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  dirty = false;
  say("saveState", t("Check the file in your downloads folder", "Проверьте файл в папке загрузок"));
  say("notice");
}
function readAnswers(data) {
  if (
    !data ||
    data.version !== 1 ||
    data.dataset_sha256 !== digest ||
    data.parent_review_sha256 !== parentHash ||
    !Array.isArray(data.responses) ||
    data.responses.length !== cases.length
  ) {
    throw new Error(
      t(
        "Select a JSON file saved from this version of the review form.",
        "Выберите JSON, сохранённый из этой версии листа.",
      ),
    );
  }
  const problem = t(
    "Invalid answer file. Your entries in this tab are unchanged.",
    "Некорректный файл ответов. Текущие записи сохранены в этой вкладке.",
  );
  const rows = data.responses.map((r, i) => {
    // A follow-up always carries over the original entries from the form itself.
    if (retained?.[i]) return retained[i];
    if (
      !r ||
      r.number !== i + 1 ||
      !["", "present", "absent", "unclear"].includes(r.status) ||
      typeof r.note !== "string" ||
      typeof r.value !== "string" ||
      /[\r\n]/.test(r.value) ||
      !Array.isArray(r.evidence) ||
      (r.status !== "present" && (r.value !== "" || r.evidence.length))
    )
      throw new Error(problem);
    const used = new Set();
    const evidence = r.evidence.map((q) => {
      const doc = q && cases[i].documents.find((d) => d.id === q.document_id);
      if (
        !doc ||
        !Number.isInteger(q.paragraph) ||
        q.paragraph < 0 ||
        q.paragraph >= doc.paragraphs.length
      )
        throw new Error(problem);
      const key = JSON.stringify([doc.id, q.paragraph]);
      if (used.has(key)) throw new Error(problem);
      used.add(key);
      return { document_id: doc.id, paragraph: q.paragraph };
    });
    return { number: i + 1, status: r.status, value: r.value, evidence, note: r.note };
  });
  if (data.complete !== rows.every(valid)) throw new Error(problem);
  return rows;
}
get("download").addEventListener("click", save);
get("open").addEventListener("click", () => get("upload").click());
get("upload").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    let data;
    try {
      data = JSON.parse(await file.text());
    } catch {
      throw new Error(t("Cannot read this JSON file.", "Не удалось прочитать файл JSON."));
    }
    const rows = readAnswers(data);
    if (
      dirty &&
      !confirm(
        t(
          "Replace unsaved entries with the answers in this file?",
          "Заменить текущие несохранённые ответы данными из файла?",
        ),
      )
    )
      return;
    answers = rows;
    dirty = false;
    show(firstOpen(), false);
    say("saveState", t("Answers loaded from file", "Ответы загружены из файла"));
  } catch (error) {
    say("notice", error.message);
  }
});
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = true;
  }
});
get("digest").textContent = digest;
show(firstOpen(), false);
