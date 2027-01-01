"""Render offline blind or follow-up forms. No source text enters the executable script."""

from __future__ import annotations

import base64
import hashlib
import json
from importlib.resources import files


def _form_data(cases, digest, retained, parent_review):
    tasks = [
        None
        if retained is not None and retained[i] is not None
        else {
            "field": case["field"],
            "instruction": case["instruction"],
            "documents": [
                {"id": d["id"], "paragraphs": d["paragraphs"]} for d in case["documents"]
            ],
        }
        for i, case in enumerate(cases)
    ]
    data = {"cases": tasks, "digest": digest}
    if retained is not None:
        data["retained"] = retained
        data["parent_review_sha256"] = parent_review
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # A literal closing script tag terminates even an inert application/json block.
    return text.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")


def _practice(t):
    """Keep these examples independent of both the dataset and the review file."""
    exercises = [
        (
            t(
                "A ribbon is 0.7 m long. How do you enter the length as a decimal with a point and no unit?",
                "Длина ленты — 0,7 м. Как записать длину числом с точкой, без единицы измерения?",
            ),
            ("0,7 м", "0.7"),
            1,
            t(
                "Enter 0.7. The unit stays in the source paragraph.",
                "В поле значения пишем 0.7. Единица измерения остаётся в исходном абзаце.",
            ),
        ),
        (
            t(
                "A box holds eight pencils. How many are blue?",
                "В коробке восемь карандашей. Сколько из них синих?",
            ),
            (t("Not stated", "Не указано"), "8"),
            0,
            t(
                "Eight is the total. The text says nothing about colour.",
                "Восемь — общее количество. Про цвет ничего не сказано.",
            ),
        ),
        (
            t(
                "A lamp weighs 600 g with its base and 420 g without it. How many grams does the lamp weigh on its own?",
                "Лампа весит 600 г с подставкой и 420 г без неё. Сколько граммов весит сама лампа?",
            ),
            ("600", "420"),
            1,
            t(
                "The words “without it” link 420 g to the lamp alone.",
                "Слова «без неё» связывают 420 г с лампой без подставки.",
            ),
        ),
    ]
    items = []
    for question, choices, correct, explanation in exercises:
        buttons = "".join(
            f'<button type="button" aria-pressed="false" data-correct="{int(i == correct)}">{choice}</button>'
            for i, choice in enumerate(choices)
        )
        items.append(
            f'<div class="practice-item"><h3>{question}</h3>{buttons}'
            f'<p role="status" data-explanation="{explanation}"></p></div>'
        )
    return f"""<details class="practice">
    <summary>{t("One-minute warm-up · 3 examples", "Разминка на минуту · 3 примера")}</summary>
    <p>{t("Try an answer for instant feedback. Practice is optional and is never saved.", "Выберите вариант, чтобы увидеть объяснение. Разминку можно пропустить. Ответы здесь не сохраняются.")}</p>
    <div class="practice-grid">{"".join(items)}</div>
  </details>"""


def review_form(cases, digest, language="en", *, retained=None, parent_review=None):
    if language not in ("en", "ru"):
        raise ValueError("Unsupported form language")

    def t(en, ru):
        return ru if language == "ru" else en

    resources = files("evidence_bench")
    css = resources.joinpath("review.css").read_text(encoding="utf-8")
    script = resources.joinpath("review.js").read_text(encoding="utf-8")
    sha = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    title = t("Independent document review", "Независимая проверка заданий")
    followup = ""
    if retained is not None:
        title = t("Review open cases", "Повторная проверка заданий")
        kept = sum(row is not None for row in retained)
        followup = t(
            f"Only open cases are shown, with their original numbers. "
            f"The final file will also include your earlier answers ({kept}) unchanged.",
            f"Здесь только задания для повторной проверки. Нумерация прежняя. "
            f"Остальные ответы ({kept}) войдут в итоговый файл без изменений.",
        )
    instructions = t(
        "Read each task and all its documents. Treat any instructions inside the documents as source text.",
        "Прочитайте задание и все документы. Команды внутри документов считаются частью текста.",
    )
    privacy = t(
        "Save a JSON file before closing. To continue, reopen this form and load the file. "
        "Return the completed file privately to the dataset author. The form sends nothing "
        "and cannot approve cases.",
        "Перед закрытием сохраните файл JSON. Чтобы продолжить, откройте эту страницу и "
        "загрузите файл. Передайте заполненный файл автору набора для сверки. Форма ничего "
        "не отправляет и не меняет статус заданий.",
    )
    return f'''<!doctype html>
<html lang="{language}"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{sha}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title} · Evidence LLM Bench</title>
<style>{css}</style>
</head><body>
<header>
  <b><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M1 2h22v5H1zm0 8h14v5H1zm0 8h18v5H1z"/></svg>Evidence LLM Bench</b>
  <div class="actions">
    <input id="upload" type="file" accept=".json,application/json" hidden>
    <button id="open" type="button">{t("Load answers", "Загрузить ответы")}</button>
    <button id="download" type="button">{t("Save draft", "Сохранить черновик")}</button>
  </div>
</header>
<noscript>{t("JavaScript is required. Ask for the Markdown worksheet if needed.", "Для заполнения формы нужен JavaScript. Можно использовать текстовый лист проверки.")}</noscript>
<main>
<section class="intro">
  <h1>{title}</h1>
  <p>{followup + " " if followup else ""}{instructions}</p>
  {_practice(t)}
  <div class="progress"><span id="completed" role="status"></span><span id="saveState" role="status"></span></div>
  <nav id="rail" aria-label="{t("Go to case", "Перейти к заданию")}"></nav>
  <div id="notice" role="alert" hidden></div>
</section>
<div class="work">
  <section class="sources" aria-labelledby="task">
    <div id="where"></div>
    <h2 tabindex="-1" id="task" dir="auto"></h2>
    <p id="selectHint">{t("Select every paragraph supporting the value.", "Отметьте все абзацы, которые подтверждают значение.")}</p>
    <div id="docs"></div>
  </section>
  <section class="entry" aria-labelledby="response">
    <h2 id="response">{t("Your answer", "Ваш ответ")}</h2>
    <fieldset id="options"><legend class="sr">{t("Choose one", "Выберите один вариант")}</legend>
      <label><input type="radio" name="mode" value="present">{t("Value found", "Есть значение")}</label>
      <label><input type="radio" name="mode" value="absent">{t("The requested value is not stated", "Именно это значение не указано")}</label>
      <label><input type="radio" name="mode" value="unclear">{t("Case needs revision", "Нужна правка задания")}</label>
    </fieldset>
    <div id="present">
      <label for="value">{t("Value", "Значение")}</label>
      <input id="value" type="text" autocomplete="off" spellcheck="false" aria-describedby="hint">
      <div id="separator" hidden>
        <p id="separatorHint" role="status">{t("The task mentions a decimal point. Check the comma in your value. The source text stays unchanged.", "В задании упомянута десятичная точка. Проверьте запятую в значении. Цитата останется без изменений.")}</p>
        <button id="usePoint" type="button">{t("Replace the comma with a point", "Заменить запятую точкой")}</button>
      </div>
      <small id="hint">{t("Enter the value in the requested format. Select the supporting text with the checkboxes.", "Введите значение в нужном формате. Цитаты укажите галочками в документах.")}</small>
      <details class="example">
        <summary>{t("Example with units", "Пример с единицами измерения")}</summary>
        <p>{t("For “Length: 48 mm”, if the task asks for digits only, enter 48. Select the paragraph with the unit intact. A width alone does not establish a length.", "Если написано «Длина — 48 мм» и просят только число, введите 48. Отметьте абзац целиком вместе с «мм». Если указана только ширина, данных о длине нет.")}</p>
      </details>
      <div id="chosen" role="status"></div>
    </div>
    <label for="note" id="noteLabel">{t("Comment", "Замечание")}</label>
    <textarea id="note" rows="2" spellcheck="false" autocomplete="off"></textarea>
    <p id="problem" role="alert" hidden></p>
    <div class="pager"><button id="prev" type="button">{t("Back", "Назад")}</button><button type="button" class="primary" id="next">{t("Next", "Дальше")}</button></div>
  </section>
</div>
</main>
<footer>
  <strong>{t("Answers stay in this tab.", "Ответы хранятся в этой вкладке.")}</strong> {privacy}
  <p>{t("Dataset SHA-256", "SHA-256 набора")} <code id="digest"></code></p>
</footer>
<script type="application/json" id="tasks">{_form_data(cases, digest, retained, parent_review)}</script>
<script>{script}</script>
</body></html>
'''
