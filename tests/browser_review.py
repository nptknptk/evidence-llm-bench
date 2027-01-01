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
        browser.close()
        assert not errors, errors
        print("Offline review, practice, draft restoration and verified follow-up passed.")
