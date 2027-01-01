"""Generate an offline HTML view using only identifiers, settings and metrics."""

from __future__ import annotations

import base64
import hashlib
from collections import Counter, defaultdict
from html import escape
from importlib.resources import files

_SCRIPT = """const filters = document.querySelectorAll('button[data-filter]');
const items = document.querySelectorAll('details');
for (const button of filters) button.addEventListener('click', () => {
  for (const other of filters) other.setAttribute('aria-pressed', String(other === button));
  let shown = 0;
  for (const item of items) {
    item.hidden = !item.classList.contains(button.dataset.filter);
    if (!item.hidden) shown++;
  }
  document.getElementById('empty').hidden = shown > 0;
});"""

_REASONS = {
    "answer_shape": ("Expected found, value and quotes", "Нужны поля found, value и quotes"),
    "found_not_boolean": ("Expected boolean found", "Поле found должно быть логическим"),
    "quotes_not_array": ("Expected an array of quotes", "Нужен массив цитат"),
    "missing_value": ("Missing string value", "Нет строкового значения"),
    "missing_quotes": ("Missing quotes", "Нет цитат"),
    "quote_shape": ("Invalid quote structure", "Нарушена структура цитаты"),
    "absent_with_value": ("Value must be null when absent", "При found=false указано значение"),
    "absent_with_quotes": ("Quotes must be empty when absent", "При found=false указаны цитаты"),
    "unknown_document": ("Unknown document", "Нет такого документа"),
    "invalid_paragraph": ("Unknown paragraph", "Нет такого абзаца"),
    "text_not_in_paragraph": ("Text missing from paragraph", "Цитаты нет в этом абзаце"),
    "length": ("Output limit reached", "Исчерпан лимит ответа"),
    "integer_range_format": ("Optional plus sign", "Знак плюса в диапазоне"),
    "datetime_format": ("Zero seconds", "Нулевые секунды"),
    "invalid_quote": ("Invalid quote", "Цитата не найдена"),
    "incomplete_evidence": ("Incomplete evidence", "Неполное подтверждение"),
    "invalid_answer_schema": ("Invalid schema", "Нарушена схема"),
    "false_positive": ("Unsupported value", "Лишнее значение"),
    "missed": ("Missed field", "Пропуск поля"),
    "value_mismatch": ("Different value", "Другое значение"),
    "invalid_response": ("Invalid response", "Некорректный ответ"),
    "connection_or_timeout": ("Connection or timeout", "Сбой связи или тайм-аут"),
    "correct": ("Correct", "Верно"),
    "absent": ("Correct absence", "Верно указано отсутствие"),
}
_MODES = {
    "replay": ("Saved model runs", "Сохранённые прогоны"),
    "live": ("Live inference", "Запросы к моделям"),
    "recorded_predictions": (
        "Recorded predictions · No live inference",
        "Готовые ответы · Без запуска моделей",
    ),
}


def _status(row):
    if row["decision"] == "error":
        return "error"
    if row["decision"] in ("correct", "absent"):
        return "pass"
    return "format" if row["equivalent_decision"] == "correct" else "fail"


def _absence_counts(rows):
    """Keep invalid responses in the denominator, separate from unsupported values."""
    counts = defaultdict(Counter)
    for row in rows:
        if not row["expected_found"]:
            counts[row["model"]][row["decision"]] += 1
    return counts


def _table(headers, rows, label):
    head = "".join(f'<th scope="col">{cell}</th>' for cell in headers)
    body = []
    for row in rows:
        cells = "".join(
            f'<td data-label="{escape(label)}">{cell}</td>'
            for label, cell in zip(headers[1:], row[1:])
        )
        body.append(f'<tr><th scope="row">{row[0]}</th>{cells}</tr>')
    return (
        f'<div class="scroll" tabindex="0" role="region" aria-label="{label}">'
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _counts(summary):
    d = summary["decisions"]
    return {
        "pass": d["correct"] + d["absent"],
        "format": summary["format_only"],
        "fail": d["wrong"] + d["missed"] - summary["format_only"],
        "error": d["error"],
    }


def render_html(report: dict, language: str = "en") -> str:
    """Never interpolate endpoint, answers, document text, notes or arbitrary metadata."""
    if language not in ("en", "ru"):
        raise ValueError("Unsupported report language")
    ru = language == "ru"
    cfg = report["config"]
    models = report["summary"]

    def t(en, rus):
        return rus if ru else en

    unavailable = t("n/a", "н/д")

    def number(x, digits=0):
        s = f"{x:,.{digits}f}".replace(",", " ")
        return s.replace(".", ",") if ru else s

    def pct(x):
        if x is None:
            return unavailable
        return number(100 * x, 0 if (100 * x).is_integer() else 1) + "%"

    def seconds(ms):
        return unavailable if ms is None else number(ms / 1000, 2) + t(" s", " с")

    labels = {
        "pass": t("Strict pass", "Строго верно"),
        "format": t("Format only", "Только формат"),
        "fail": t("Other mismatch", "Иное расхождение"),
        "error": t("Error", "Ошибка"),
    }
    css = files("evidence_bench").joinpath("report.css").read_text(encoding="utf-8")
    sha = base64.b64encode(hashlib.sha256(_SCRIPT.encode()).digest()).decode()
    heading = t("Extraction results", "Результаты извлечения")
    mode = _MODES[cfg["mode"]][ru]
    page = [
        f'''<!doctype html>
<html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{sha}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{heading} · Evidence LLM Bench</title><style>{css}</style></head>
<body><header><b><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M1 2h22v5H1zm0 8h14v5H1zm0 8h18v5H1z"/></svg>Evidence LLM Bench</b>
<time>{escape(report["created_utc"][:16].replace("T", " "))} UTC</time></header>
<main><section><h1>{heading}</h1>
<p>{mode} · {t("Cases", "Заданий")} {report["case_count"]} · {t("Repeats", "Повторов")} {cfg["repeats"]} · {t("Attempts", "Попыток")} {len(report["rows"])}</p>'''
    ]
    dates = bool(cfg.get("datetime_fields"))
    ranges = bool(cfg.get("integer_range_fields"))
    enabled = dates or ranges
    rules = []
    if dates:
        rules.append(t("zero seconds in dates", "нулевые секунды в датах"))
    if ranges:
        rules.append(t("a plus sign on positive bounds", "плюс у положительных границ диапазона"))
    if enabled:
        policy = t(" and ", " и ").join(rules)
        page.append(
            "<p>"
            + t(
                f"The second score allows omitting {policy} in selected fields. Evidence requirements stay the same.",
                f"Во второй оценке можно опустить {policy} в выбранных полях. Требования к цитатам одинаковы.",
            )
            + "</p>"
        )
    page.append(
        '<div class="legend">'
        + "".join(
            f'<span class="{key}"><i></i>{label}</span>'
            for key, label in labels.items()
            if enabled or key != "format"
        )
        + "</div>"
    )
    for s in models:
        counts = _counts(s)
        n = s["n"]
        bar = "".join(f'<span class="{k}" style="flex:{v}"></span>' for k, v in counts.items() if v)
        strict = f"{labels['pass']}<strong>{counts['pass']}/{n} · {pct(s['accuracy'])}</strong>"
        equivalent = ""
        if enabled:
            equivalent = (
                f"<span>{t('With format rules', 'С поправкой на формат')}<strong>"
                f"{counts['pass'] + counts['format']}/{n} · {pct(s['equivalent_accuracy'])}</strong></span>"
            )
        page.append(
            f'<div class="measure"><b>{escape(s["model"])}</b><div>'
            f'<div class="labels"><span>{strict}</span>{equivalent}</div>'
            f'<div class="bar" aria-hidden="true">{bar}</div></div></div>'
        )
    page.append("</section>")
    model = t("Model", "Модель")
    metrics = t("Evidence and performance", "Цитаты и производительность")
    page.append(f"<section><h2>{metrics}</h2>")
    stats = []
    for s in models:
        counts = s["token_usage"]["total_tokens"]
        tokens = unavailable if not counts["samples"] else number(counts["sum"])
        if 0 < counts["samples"] < s["n"]:
            tokens += f" ({counts['samples']}/{s['n']})"
        stats.append(
            [
                escape(s["model"]),
                pct(s["quote_validity"]),
                pct(s["evidence_precision"]),
                pct(s["evidence_recall"]),
                s["errors"],
                seconds(s["p50_ms_parsed"]),
                seconds(s["p95_ms_parsed"]),
                tokens,
            ]
        )
    page.append(
        _table(
            [
                model,
                t("Valid quotes", "Цитаты найдены"),
                t("Evidence precision", "Точность цитат"),
                t("Evidence recall", "Покрытие"),
                t("Errors", "Ошибки"),
                "p50",
                "p95",
                t("Total tokens", "Всего токенов"),
            ],
            stats,
            metrics,
        )
    )
    page.append(
        "<p><small>"
        + t(
            "Precision counts distinct quotes covering a reference span. Recall counts reference spans covered.",
            "Точность показывает долю уникальных цитат, содержащих нужный фрагмент. Покрытие показывает, какую долю нужных фрагментов нашла модель.",
        )
        + "</small></p>"
    )
    if cfg["mode"] == "recorded_predictions":
        page.append(
            "<p><small>"
            + t(
                "Offline scoring has no measured latency or token usage.",
                "При оценке готовых ответов время и токены не измеряются.",
            )
            + "</small></p>"
        )
    else:
        page.append(
            "<p><small>"
            + t(
                "p50 and p95 use elapsed request times for schema-valid answers only.",
                "В расчёт p50 и p95 вошли только запросы, на которые модель ответила по заданной схеме.",
            )
            + "</small></p>"
        )
    if any(s["resources"] for s in models):
        perf = []
        for s in models:
            r = s["resources"]
            rss, cpu = r["rss_peak_bytes"], r["cpu_mean_percent"]
            perf.append(
                [
                    escape(s["model"]),
                    number(rss / 2**30, 2) if rss is not None else unavailable,
                    f"{r['requests_with_rss']}/{s['n']}",
                    number(cpu, 1) + "%" if cpu is not None else unavailable,
                    f"{r['requests_with_cpu']}/{s['n']}",
                ]
            )
        page.append(
            _table(
                [
                    model,
                    t("Peak RSS, GiB", "Пик RSS, ГиБ"),
                    t("RSS coverage", "Замеры RSS"),
                    t("Mean CPU", "Средняя загрузка CPU"),
                    t("CPU coverage", "Замеры CPU"),
                ],
                perf,
                t("Resource samples", "Ресурсы сервера"),
            )
        )
        page.append(
            "<p><small>"
            + t(
                "RSS sums resident memory across server processes. Shared pages may be counted twice.",
                "RSS суммирует резидентную память процессов сервера. Общие страницы могут учитываться дважды.",
            )
            + "</small></p>"
        )
    page.append("</section>")
    absence = _absence_counts(report["rows"])
    if absence:
        title = t("When the field is absent", "Когда значения нет в документах")
        page.append(f"<section><h2>{title}</h2>")
        rows = []
        for s in models:
            c = absence[s["model"]]
            rows.append([escape(s["model"]), sum(c.values()), c["absent"], c["wrong"], c["error"]])
        page.append(
            _table(
                [
                    model,
                    t("Attempts", "Попыток"),
                    t("Correct absence", "Верно указано отсутствие"),
                    t("Unsupported value", "Лишнее значение"),
                    t("Response error", "Ошибка ответа"),
                ],
                rows,
                title,
            )
        )
        page.append(
            "<p><small>"
            + t(
                "Only attempts where the reference says the field is absent. A literal quote "
                "can still describe a different field. Response errors include invalid schema "
                "and failed requests.",
                "Здесь учтены только задания, где по эталону нет значения. Даже дословная цитата "
                "может относиться к другому полю. Ошибки ответа включают нарушения схемы и "
                "сбои запросов.",
            )
            + "</small></p></section>"
        )
    by_case = defaultdict(lambda: defaultdict(list))
    unmatched = set()
    for row in report["rows"]:
        by_case[row["case_id"]][row["model"]].append(row)
        if row.get("quote_unique", 0) > row.get("quote_supporting", 0):
            unmatched.add(row["case_id"])
    buttons = {
        "all": t("All", "Все"),
        "issues": t("Strict failures", "Все расхождения"),
        "unresolved": t("Other failures", "Кроме формата"),
    }
    if not enabled:
        del buttons["unresolved"]
    if absence:
        buttons["unsupported"] = t("Unsupported values", "Лишние значения")
    if unmatched:
        buttons["unmatched"] = t(
            "Quotes without a reference span", "Цитаты без эталонного фрагмента"
        )
    page.append(
        f'<section><div class="heading"><h2>{t("Cases", "По заданиям")}</h2><div class="filters">'
    )
    for key, name in buttons.items():
        pressed = "true" if key == "all" else "false"
        page.append(f'<button data-filter="{key}" aria-pressed="{pressed}">{name}</button>')
    page.append(
        "</div></div><p><small>"
        + t(
            "Expand a case to inspect each attempt on the same documents. Quotes found counts "
            "all citations at their stated locations. Supporting counts distinct citations with "
            "a reference span. Extra context can reduce precision even on a strict pass.",
            "Раскройте задание, чтобы сравнить попытки на одних документах. В графе «Найдены» "
            "учитываются все цитаты по указанным адресам, в графе «Подтверждают» — разные цитаты "
            "с эталонным фрагментом. Дополнительный контекст может снижать точность цитирования "
            "даже при верном ответе.",
        )
        + "</small></p>"
    )
    page.append(
        '<p hidden id="empty" role="status">'
        + t("No matching cases.", "Таких заданий нет.")
        + '</p><div class="cases">'
    )
    for cid, batches in by_case.items():
        badges, details, flags = [], [], {"all"}
        if cid in unmatched:
            flags.add("unmatched")
        for s in models:
            name = escape(s["model"])
            batch = sorted(batches[s["model"]], key=lambda r: r["repeat"])
            counts = Counter(_status(r) for r in batch)
            if counts["pass"] < len(batch):
                flags.add("issues")
            if counts["fail"] or counts["error"]:
                flags.add("unresolved")
            if any(not r["expected_found"] and r["decision"] == "wrong" for r in batch):
                flags.add("unsupported")
            marker = "".join(
                f'<b class="{k}">{label} · {counts[k]}</b>'
                for k, label in labels.items()
                if counts[k]
            )
            badges.append(f'<span class="result"><strong>{name}</strong>{marker}</span>')
            for row in batch:
                reasons = row["failure_reasons"] or [row["decision"]]
                if row.get("schema_issue"):
                    reasons = [row["schema_issue"]]
                if row.get("quote_issues"):
                    reasons = [r for r in reasons if r != "invalid_quote"]
                    reasons.extend(sorted({q["reason"] for q in row["quote_issues"]}))
                if row.get("finish_reason") == "length":
                    reasons = [*reasons, "length"]
                explanation = ", ".join(escape(_REASONS.get(r, (r, r))[ru]) for r in reasons)
                valid = (
                    f"{row['quote_valid']}/{row['quote_total']}"
                    if row["quote_total"]
                    else unavailable
                )
                supporting = unavailable
                if row.get("quote_unique"):
                    supporting = f"{row['quote_supporting']}/{row['quote_unique']}"
                covered = (
                    f"{row['evidence_covered']}/{row['evidence_total']}"
                    if row["evidence_total"]
                    else unavailable
                )
                details.append(
                    [
                        name,
                        row["repeat"] + 1,
                        valid,
                        supporting,
                        covered,
                        seconds(row["elapsed_ms"]),
                        f'<span class="{_status(row)}">{explanation}</span>',
                    ]
                )
        table = _table(
            [
                model,
                t("Attempt", "Попытка"),
                t("Quotes found", "Найдены"),
                t("Supporting", "Подтверждают"),
                t("Coverage", "Покрытие"),
                t("Time", "Время"),
                t("Outcome", "Итог"),
            ],
            details,
            escape(cid),
        )
        page.append(
            f'<details class="{" ".join(sorted(flags))}"><summary><span class="id">{escape(cid)}</span>'
            f'<span class="results">{"".join(badges)}</span></summary>{table}</details>'
        )
    page.append("</div></section></main><footer>")
    page.append(f"<b>Evidence LLM Bench {escape(report['benchmark_version'])}</b>")
    if report["prompt_version"]:
        page.append(f" · {t('Prompt', 'Запрос')} v{escape(report['prompt_version'])}")
    if dates:
        page.append(
            "<p>"
            + t("Date-time fields", "Поля даты и времени")
            + " · "
            + escape(", ".join(cfg["datetime_fields"]))
            + "</p>"
        )
    if ranges:
        page.append(
            "<p>"
            + t("Integer ranges", "Целочисленные диапазоны")
            + " · "
            + escape(", ".join(cfg["integer_range_fields"]))
            + "</p>"
        )
    if "temperature" in cfg:
        page.append(
            f"<p>{t('Temperature', 'Температура')} {cfg['temperature']} · "
            f"{t('Output limit', 'Лимит ответа')} {cfg['max_tokens']} "
            f"{t('tokens', 'токенов')} · {t('Timeout', 'Тайм-аут')} {seconds(cfg['timeout_seconds'] * 1000)}</p>"
        )
    page.append(f"<p>SHA-256 · <code>{escape(report['dataset_sha256'])}</code></p>")
    page.append(f"</footer><script>{_SCRIPT}</script></body></html>")
    return "\n".join(page)
