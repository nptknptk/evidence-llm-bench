"""Exercise the offline forms with Playwright and a disposable synthetic dataset."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def validate(source, *args):
    output = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "evidence_bench",
            "validate",
            "--allow-drafts",
            "--dataset",
            source,
            *args,
        ]
    )
    return json.loads(output)


def save(page, selector, target):
    with page.expect_download() as download:
        page.locator(selector).click()
    download.value.save_as(target)
    return download.value.suggested_filename


def check_separator(page, root):
    source = root / "numbers.json"
    text = "The ribbon is 7,5 cm long."
    tasks = [
        "Return the length in centimetres with a decimal point.",
        "Введите длину в сантиметрах с десятичной точкой.",
        "Copy the value exactly as printed.",
    ]
    cases = [
        {
            "id": f"length-{i}",
            "field": "length",
            "instruction": task,
            "approved": False,
            "documents": [{"id": "label", "paragraphs": [text]}],
            "gold": {
                "found": True,
                "value": "7,5" if i == 2 else "7.5",
                "quotes": [{"document_id": "label", "paragraph": 0, "text": text}],
            },
        }
        for i, task in enumerate(tasks)
    ]
    source.write_text(json.dumps({"schema_version": 1, "cases": cases}), encoding="utf-8")
    form, draft = root / "number-form.html", root / "numbers-draft.json"
    validate(source, "--review-form", form, "--html-lang", "ru")
    page.goto(form.as_uri())
    value, button = page.locator("#value"), page.locator("#usePoint")
    expect(button).to_be_hidden()
    value.fill("7,5")
    page.locator("#docs input").check()
    expect(button).to_be_visible()
    save(page, "#download", draft)
    assert json.loads(draft.read_bytes())["responses"][0]["value"] == "7,5"
    page.reload()
    page.locator("#upload").set_input_files(draft)
    expect(page.locator("#rail [aria-current]")).to_have_text("2")
    page.locator("#prev").click()
    expect(button).to_be_visible()
    button.press("Enter")
    expect(button).to_be_hidden()
    expect(value).to_have_value("7.5")
    expect(page.locator("#docs input")).to_be_checked()
    expect(page.locator(".quote span")).to_have_text(text)
    page.locator("#next").click()
    for other in ("7,5 cm", "7,5,0", "7.5", "1..3"):
        value.fill(other)
        expect(button).to_be_hidden()
    value.fill("-0,50")
    button.click()
    expect(value).to_have_value("-0.50")
    page.locator("#rail button").last.click()
    value.fill("7,5")
    expect(button).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    save(page, "#download", draft)
    assert [r["value"] for r in json.loads(draft.read_bytes())["responses"]] == [
        "7.5",
        "-0.50",
        "7,5",
    ]


def exercise(page, root):
    source, first, followup = root / "cases.json", root / "first.html", root / "again.html"
    parent, draft, final = root / "parent.json", root / "draft.json", root / "final.json"
    cases = [
        {
            "id": f"test-{n}",
            "field": "shelf",
            "instruction": f"Which shelf holds sample {n}?",
            "approved": False,
            "documents": [{"id": "tag", "paragraphs": [f"Sample {n} has a green tag."]}],
            "gold": {"found": False, "value": None, "quotes": []},
        }
        for n in range(1, 6)
    ]
    source.write_text(json.dumps({"schema_version": 1, "cases": cases}), encoding="utf-8")
    validate(source, "--review-form", first)
    page.goto(first.as_uri())
    rail = page.locator("#rail button")
    expect(rail).to_have_count(5)
    page.locator(".practice summary").press("Enter")
    example = page.locator(".practice-item").first
    for correct, prefix in ((0, "Try again."), (1, "Correct.")):
        example.locator(f'[data-correct="{correct}"]').click()
        expect(example.get_by_role("status")).to_contain_text(prefix)
    expect(page.locator("#completed")).to_have_text("Completed 0 of 5")
    expect(page.locator("#saveState")).to_be_empty()
    for n in range(1, 6):
        expect(page.locator("#task")).to_contain_text(f"sample {n}?")
        page.locator('input[value="absent"]').check()
        if n in (2, 4):
            page.locator("#note").fill("Test comment")
        if n < 5:
            page.locator("#next").click()
    save(page, "#next", parent)
    digest = hashlib.sha256(parent.read_bytes()).hexdigest()
    validate(source, "--review-answers", parent, "--review-followup", followup, "--html-lang", "ru")
    page.set_viewport_size({"width": 320, "height": 720})
    page.goto(followup.as_uri())
    expect(rail).to_have_text(["2", "4"])
    expect(page.locator("#completed")).to_have_text("Заполнено 0 из 2")
    expect(page.locator("#prev")).to_be_disabled()
    expect(page.locator("#note")).to_have_value("")
    page.locator("#upload").set_input_files(parent)
    expect(page.locator("#notice")).to_be_visible()
    expect(page.locator("input:checked")).to_have_count(0)
    page.locator('input[value="absent"]').check()
    page.locator("#next").click()
    page.locator("#prev").click()
    expect(page.locator("#rail [aria-current]")).to_have_text("2")
    name = save(page, "#download", draft)
    assert name.startswith("evidence-draft-") and name.endswith(f"-recheck-{digest[:8]}.json")
    page.reload()
    page.locator("#upload").set_input_files(draft)
    expect(page.locator("#rail [aria-current]")).to_have_text("4")
    page.locator('input[value="absent"]').check()
    expect(page.locator("#completed")).to_have_text("Заполнено 2 из 2")
    name = save(page, "#next", final)
    assert name.startswith("evidence-review-") and name.endswith(f"-recheck-{digest[:8]}.json")
    summary = validate(source, "--review-answers", final, "--review-parent", parent)
    assert summary["review"]["parent_verified"] and not summary["review"]["discussion"]
    assert not summary["ready_to_run"] and summary["pending_review"] == 5
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", help="Use an installed browser, e.g. chrome")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel)
        page = browser.new_page(offline=True)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request", lambda req: errors.append(req.url) if req.url.startswith("http") else None
        )
        exercise(page, Path(tmp).resolve())
        check_separator(page, Path(tmp).resolve())
        browser.close()
        assert not errors, errors
        print("Offline review, practice, draft restoration and verified follow-up passed.")
