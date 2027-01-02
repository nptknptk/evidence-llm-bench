"""Optional Playwright test. Both the web app and its scripted Ollama API use loopback."""

import argparse
import json
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from evidence_bench.app import AppServer
from evidence_bench.workspace import Workspace
from tests.ollama_stub import OllamaTestCase


def answer(data):
    case = json.loads(data["messages"][1]["content"])
    if "lines" in case:
        assert data["response_format"]["type"] == "json_schema"
        return {"sources": [case["lines"][-1]["source"]], "value": "8500"}
    docs = case["documents"]
    if docs[0]["id"] == "doc1":
        doc = docs[-1]
        last = doc["paragraphs"][-1]
        numbered = isinstance(last, dict)
        # On the built-in example exercise a bad location, then a verified independent retry.
        index = 0 if len(docs) == 1 and not numbered else len(doc["paragraphs"]) - 1
        return {
            "found": True,
            "value": "8500",
            "quotes": [
                {
                    "document_id": doc["id"],
                    "paragraph": index,
                    "text": last["text"] if numbered else last,
                }
            ],
        }
    if data["model"] == "scripted-a":
        return {"malformed": True}
    return {
        "found": True,
        "value": "3",
        "quotes": [
            {"document_id": docs[0]["id"], "paragraph": 0, "text": docs[0]["paragraphs"][0]}
        ],
    }


def layout(page, sizes, path, title):
    for width in sizes:
        page.set_viewport_size({"width": width, "height": 920})
        page.evaluate("window.scrollTo(0, 0)")
        assert page.locator("body > header").count() == 1
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (title, width)
        if path:
            page.screenshot(path=path / f"{title}-{width}.png", full_page=True)


def check(browser, server, path):
    context = browser.new_context(accept_downloads=True)
    errors = []

    def restrict(route):
        if route.request.url.startswith(server.url + "/"):
            route.continue_()
        else:
            errors.append("Unexpected non-local request")
            route.abort()

    context.route("**/*", restrict)
    page = context.new_page()
    page.set_default_timeout(7000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(server.url)
    expect(page.locator("#document")).to_be_visible()
    expect(page.locator("#doc-version")).to_have_value("2")
    expect(page.locator("#doc-tokens")).to_have_value("2048")
    expect(page.locator("#doc-options summary")).to_contain_text("2048")
    expect(page.locator("#doc-tokens")).to_be_hidden()
    expect(page.locator("#retry")).to_be_checked()
    page.select_option("#doc-model", "scripted-a")
    page.set_viewport_size({"width": 1366, "height": 768})
    page.click("#example")
    if path:
        page.screenshot(path=path / "short-screen.png", full_page=True)
    action = page.locator("#extract").bounding_box()
    assert action["y"] + action["height"] <= 768, action
    page.click("#clear")
    page.select_option("#doc-version", "4")
    expect(page.locator("#doc-version")).to_have_value("4")
    expect(page.locator("#retry")).to_be_hidden()
    page.select_option("#doc-model", "scripted-a")
    page.click("#doc-refresh")
    expect(page.locator("#doc-model")).to_have_value("scripted-a")
    page.click("#example")
    page.click("#extract")
    expect(page.locator("#answer mark")).to_contain_text("8500 рублей")
    expect(page.locator("#answer")).to_contain_text("Строка 4")
    expect(page.locator("#lines-note")).to_be_visible()
    layout(page, [320, 390, 768, 1366], path, "source-lines")
    page.click("#clear")
    page.click("#compare-tab")
    choices = page.locator("#inventory input")
    expect(choices).to_have_count(2)
    expect(page.locator("#start")).to_be_disabled()
    choices.nth(0).check()
    choices.nth(1).check()
    page.select_option("#bench-version", "2")
    page.fill("#bench-tokens", "0")
    page.click("#start")
    assert not page.locator("#bench-tokens").evaluate("el => el.validity.valid")
    expect(page.locator("#progress-box")).to_be_hidden()
    page.fill("#bench-tokens", "3000")
    page.check("#bench-no-thinking")
    expect(page.locator("#request-count")).to_contain_text("24")
    widths = [320, 390, 768, 1366]
    layout(page, widths, path, "ready")
    page.click("#start")
    expect(page.locator("#results article")).to_have_count(2)
    expect(page.locator("#results article").first).to_contain_text("Лимит токенов 3000")
    expect(page.locator("#results article").first).to_contain_text("Неверный формат 12")
    expect(page.locator("#results article").first).to_contain_text("попробуйте v4")
    expect(page.locator("#results article").last).not_to_contain_text("Неверный формат")
    expect(page.locator("#progress-box")).to_be_hidden()
    layout(page, widths, path, "complete")
    with page.expect_download() as downloaded:
        page.click("#report")
    assert "Результаты извлечения" in downloaded.value.path().read_text(encoding="utf-8")
    page.locator("#results button").last.click()
    expect(page.locator("#doc-model")).to_have_value("scripted-b")
    expect(page.locator("#doc-version")).to_have_value("2")
    expect(page.locator("#doc-no-thinking")).to_be_checked()
    expect(page.locator("#doc-tokens")).to_have_value("3000")
    expect(page.locator("#doc-options summary")).to_contain_text("без рассуждений")
    page.locator("#doc-options summary").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#doc-tokens")).to_be_visible()
    warning = page.locator("#absence-warning")
    expect(warning).to_contain_text("3/3")
    page.fill("#doc-tokens", "1200")
    expect(warning).to_be_hidden()
    page.fill("#doc-tokens", "3000")
    expect(warning).to_be_visible()
    page.select_option("#doc-version", "4")
    expect(warning).to_be_hidden()
    page.select_option("#doc-version", "2")
    expect(warning).to_be_visible()
    page.uncheck("#doc-no-thinking")
    expect(warning).to_be_hidden()
    page.check("#doc-no-thinking")
    expect(warning).to_be_visible()
    page.select_option("#doc-model", "scripted-a")
    expect(warning).to_be_hidden()
    page.select_option("#doc-model", "scripted-b")
    expect(warning).to_be_visible()
    page.click("#example")
    page.fill("#doc-tokens", "-1")
    page.click("#doc-options summary")
    page.click("#extract")
    expect(page.locator("#doc-tokens")).to_be_visible()
    expect(page.locator(".value")).to_have_count(0)
    page.fill("#doc-tokens", "3000")
    page.click("#extract")
    expect(page.locator(".value")).to_have_text("8500")
    expect(page.locator("#answer")).to_contain_text("второй запрос")
    expect(page.locator("#answer mark")).to_contain_text("8500 рублей")
    page.locator("#answer button").click()
    assert page.evaluate(
        "document.activeElement.id === 'text-1' && window.getSelection().toString().includes('8500')"
    )
    page.locator("#text-1").blur()
    layout(page, widths, path, "document")
    with page.expect_download() as downloaded:
        page.click("#save")
    result = json.loads(downloaded.value.path().read_bytes())
    assert result["reasoning_effort"] == "none"
    assert result["max_tokens"] == 3000
    assert result["status"] == "cited" and result["quotes"][0]["line"] == 4
    assert [a["variant"] for a in result["attempts"]] == ["original", "numbered_v1"]
    page.uncheck("#retry")
    page.click("#extract")
    expect(page.locator("#answer")).to_contain_text("text_not_in_paragraph")
    expect(page.locator(".value")).to_have_count(0)
    page.fill("#instruction", "Updated")
    expect(page.locator("#save")).to_be_hidden()
    expect(page.locator(".value")).to_have_count(0)
    page.click("#clear")
    page.select_option("#lang", "en")
    expect(warning).to_contain_text("last comparison")
    page.fill("#field", "Total")
    page.set_input_files(
        "#files",
        [
            {"name": "old.md", "mimeType": "text/markdown", "buffer": b"Old offer"},
            {
                "name": "new.txt",
                "mimeType": "text/plain",
                "buffer": b"New offer\r\n\r\n<img src=x> 8500",
            },
        ],
    )
    expect(page.locator("#sources textarea")).to_have_count(2)
    page.click("#extract")
    expect(page.locator("#answer mark")).to_have_text("<img src=x> 8500")
    expect(page.locator("#answer img")).to_have_count(0)
    expect(page.locator("#answer")).to_contain_text("new.txt")
    expect(page.locator("#answer")).to_contain_text("Line 3")
    layout(page, widths, path, "english")
    page.click("#clear")
    expect(page.locator("#sources textarea")).to_have_count(1)
    expect(page.locator("#text-1")).to_have_value("")
    expect(page.locator("#save")).to_be_hidden()
    page.reload()
    expect(page.locator("#results article")).to_have_count(2)
    expect(page.locator("#text-1")).to_have_value("")
    context.close()
    assert not errors, errors[:5]


def check_document_defaults(browser, mock):
    workspace = Workspace(
        ollama_port=mock.server.server_port,
        document_model="scripted-b",
        document_version="2",
        document_no_thinking=True,
        document_max_tokens=3000,
    )
    mock.calls.clear()
    with AppServer(workspace, lang="ru") as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page = browser.new_page()
            page.goto(server.url)
            expect(page.locator("#doc-model")).to_have_value("scripted-b")
            expect(page.locator("#doc-version")).to_have_value("2")
            expect(page.locator("#doc-no-thinking")).to_be_checked()
            expect(page.locator("#doc-tokens")).to_have_value("3000")
            expect(page.locator("#bench-tokens")).to_have_value("2048")
            expect(page.locator("#bench-version")).to_have_value("1")
            expect(page.locator("#bench-no-thinking")).not_to_be_checked()
            page.select_option("#doc-model", "scripted-a")
            page.click("#doc-refresh")
            expect(page.locator("#doc-refresh")).to_be_enabled()
            expect(page.locator("#doc-model")).to_have_value("scripted-a")
            # Never silently fall back to a different model, even if it is the only one.
            mock.inventory[-1]["remote_host"] = "remote"
            page.reload()
            expect(page.locator("#notice")).to_contain_text("модель недоступна")
            expect(page.locator("#doc-model")).to_have_value("")
            expect(page.locator("#extract")).to_be_disabled()
            page.select_option("#doc-model", "scripted-a")
            expect(page.locator("#notice")).to_be_hidden()
            page.close()
        finally:
            mock.inventory[-1].pop("remote_host", None)
            server.shutdown()
            thread.join()
    assert not any(body for route, body in mock.calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel")
    parser.add_argument("--screens", type=Path)
    args = parser.parse_args()
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    mock = OllamaTestCase()
    mock.setUp()
    mock.reply = answer
    try:
        workspace = Workspace(ollama_port=mock.server.server_port)
        with AppServer(workspace, lang="ru") as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(channel=args.channel, headless=True)
                    try:
                        check(browser, server, args.screens)
                        check_document_defaults(browser, mock)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join()
        assert not mock.active
    finally:
        mock.doCleanups()
    print(
        "Two local models, report, document selection, citation, export and offline checks passed."
    )


if __name__ == "__main__":
    main()
