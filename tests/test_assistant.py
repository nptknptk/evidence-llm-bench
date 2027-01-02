"""The chat host can supply text or ask about a snapshot, never choose files or a server."""

import asyncio
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

from evidence_bench.assistant import NAME, DocumentTool, ToolError
from evidence_bench.cli import main
from evidence_bench.ollama import LocalServer
from tests.ollama_stub import OllamaTestCase
from tools.build_app import build


class ToolTests(TestCase):
    def test_citation_retry_is_for_direct_modes_only(self):
        with self.assertRaisesRegex(ValueError, "Omit --retry-citations"):
            DocumentTool(LocalServer(1), "tiny", "4", retry_citations=True)

    def test_invalid_output_limit_prevents_startup(self):
        with self.assertRaisesRegex(ValueError, "positive"):
            DocumentTool(LocalServer(1), "tiny", "2", max_tokens=-1)

    def test_bad_arguments_are_private_and_rejected_before_connection(self):
        server = LocalServer(1)
        inline = DocumentTool(server, "tiny", "4")
        bound = DocumentTool(server, "tiny", "4", ["private notes"])
        self.assertIn("text", inline.schema()["required"])
        self.assertNotIn("text", bound.schema()["properties"])
        valid = {"field": "price", "text": "private text"}
        with patch.object(server, "inventory") as inventory:
            for tool, name, args in [
                (inline, "other", valid),
                (inline, NAME, None),
                (inline, NAME, {"field": "price"}),
                (inline, NAME, dict(valid, field=" ")),
                (inline, NAME, dict(valid, instruction=False)),
                (inline, NAME, dict(valid, url="https://invalid.test")),
                (inline, NAME, dict(valid, model="private model")),
                (inline, NAME, dict(valid, retry_citations="true")),
                (inline, NAME, dict(valid, max_tokens="20")),
                (inline, NAME, dict(valid, text="\0")),
                (inline, NAME, dict(valid, text="x" * 24001)),
                (inline, NAME, dict(valid, text="x" * 23990)),
                (bound, NAME, valid),
                (bound, NAME, {"field": "price", "file": "/private/file"}),
            ]:
                with self.assertRaises(ToolError) as ctx:
                    tool.call(name, args)
                self.assertNotIn("private", str(ctx.exception))
            with inline.busy, self.assertRaisesRegex(ToolError, "busy"):
                inline.call(NAME, valid)
            inventory.assert_not_called()

    def test_optional_dependencies_are_lazy(self):
        stderr = io.StringIO()
        with (
            patch.dict(sys.modules, {"mcp": None}),
            redirect_stderr(stderr),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(["mcp", "--model", "tiny"]), 2)
        self.assertIn("optional MCP", stderr.getvalue())


class ToolServerTests(OllamaTestCase):
    def test_conflicting_retry_hides_both_values_and_preserves_no_thinking(self):
        tool = DocumentTool(
            LocalServer(self.server.server_port),
            "scripted-a",
            "2",
            retry_citations=True,
            no_thinking=True,
            max_tokens=3000,
        )
        prompts = []

        def reply(data):
            prompts.append(data)
            nth = len(prompts)
            return {
                "found": True,
                "value": "wrong" if nth == 1 else "12 EUR",
                "quotes": [{"document_id": "doc1", "paragraph": nth - 1, "text": "Cost 12 EUR"}],
            }

        self.reply = reply
        result = tool.call(NAME, {"text": "Offer\nCost 12 EUR", "field": "cost"})
        self.assertEqual([p["reasoning_effort"] for p in prompts], ["none", "none"])
        self.assertEqual([p["max_tokens"] for p in prompts], [3000, 3000])
        self.assertNotIn("wrong", str(prompts[1]))
        self.assertEqual((result["status"], result["reason"]), ("invalid", "inconsistent_retry"))
        self.assertIsNone(result["value"])
        self.assertEqual(result["quotes"], [])
        self.assertNotIn("wrong", str(result))
        self.assertNotIn("12 EUR", str(result))
        self.assertFalse(self.active)

    def test_required_thinking_returns_only_actionable_guidance(self):
        self.metadata["scripted-a"] = {"thinking": {"values": [True]}}
        tool = DocumentTool(
            LocalServer(self.server.server_port), "scripted-a", "4", no_thinking=True
        )
        with self.assertRaisesRegex(ToolError, "without --no-thinking") as caught:
            tool.call(NAME, {"text": "private text", "field": "price"})
        self.assertNotIn("scripted-a", str(caught.exception))
        self.assertNotIn("private", str(self.calls))
        self.assertFalse(self.active)

    def test_pinned_revision_no_paths_no_logging(self):
        tool = DocumentTool(LocalServer(self.server.server_port), "scripted-a", "4")
        self.reply = lambda data: {"sources": [1], "value": "3"}
        with tempfile.TemporaryDirectory() as work:
            private = Path(work) / "path"
            private.write_text("Secret not to read")
            text = f"Cost 3\n{private}"
            result = tool.call(NAME, {"text": text, "field": "cost"})
        self.assertEqual(result["quotes"][0]["text"], "Cost 3")
        self.assertEqual(result["verification"], "source_location_only")
        self.assertNotIn(str(private), json.dumps(result))
        self.assertNotIn("Secret not to read", str(self.calls))
        self.inventory[0]["digest"] = "changed"
        with self.assertRaisesRegex(ToolError, "revision"):
            tool.call(NAME, {"text": "different", "field": "price"})
        self.assertNotIn("different", str(self.calls))
        self.assertFalse(self.active)

    @skipUnless(importlib.util.find_spec("mcp"), "Optional MCP SDK")
    def test_sdk_handshake_bound_snapshot_and_inline_text_from_portable_build(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        folder = self.out.parent
        source = folder / "data file.md"
        source.write_text("private note\n\nRate 7\n")
        app = folder / "evidence.pyz"
        build(app)

        def present(data):
            if "response_format" in data:
                return {"value": "7", "sources": [2]}
            document = json.loads(data["messages"][1]["content"])["documents"][0]
            numbered = isinstance(document["paragraphs"][0], dict)
            quote = {"document_id": "doc1", "paragraph": 1 if numbered else 0, "text": "Rate 7"}
            return {"found": True, "value": "7", "quotes": [quote]}

        async def exercise(bound):
            self.reply = present
            args = [
                str(app),
                "mcp",
                "--model",
                "scripted-a",
                "--ollama-port",
                str(self.server.server_port),
            ]
            if bound:
                args += [
                    "--file",
                    str(source),
                    "--no-thinking",
                    "--retry-citations",
                    "--max-tokens",
                    "3000",
                ]
            else:
                args += ["--prompt-version", "4"]
            settings = StdioServerParameters(command=sys.executable, args=args, cwd=folder)
            async with (
                stdio_client(settings) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual([t.name for t in tools], [NAME])
                self.assertTrue(tools[0].annotations.readOnlyHint)
                self.assertFalse(tools[0].inputSchema["additionalProperties"])
                self.assertEqual("text" in tools[0].inputSchema["required"], not bound)
                self.assertFalse(self.calls)
                bad = await session.call_tool(NAME, {"field": "rate", "path": "secret-path"})
                self.assertTrue(bad.isError)
                self.assertNotIn("secret-path", str(bad))
                self.assertFalse(self.calls)
                arguments = {"field": "rate"}
                if bound:
                    source.write_text("edited after startup\n")
                else:
                    arguments["text"] = "Other\n\nRate 7"
                result = await session.call_tool(NAME, arguments)
                self.assertFalse(result.isError, result)
                data = result.structuredContent
                self.assertEqual(data, json.loads(result.content[0].text))
                self.assertEqual(data["prompt_version"], "2" if bound else "4")
                self.assertEqual(data["max_tokens"], 3000 if bound else 2048)
                self.assertEqual(data.get("reasoning_effort"), "none" if bound else None)
                self.assertEqual(data["verification"], "source_location_only")
                self.assertEqual((data["value"], data["quotes"][0]["line"]), ("7", 3))
                self.assertEqual(data["quotes"][0]["text"], "Rate 7")
                self.assertNotIn("private note", str(result))
                self.assertNotIn(str(source), str(self.calls))
                self.assertFalse(self.active)
                self.reply = lambda data: (
                    {"found": False, "value": None, "quotes": []}
                    if bound
                    else {"value": "", "sources": []}
                )
                missing = await session.call_tool(NAME, arguments)
                self.assertFalse(missing.isError)
                self.assertEqual(missing.structuredContent["status"], "not_found")
                self.assertIsNone(missing.structuredContent["value"])
                self.reply = lambda data: {"value": "unchecked", "sources": [9]}
                invalid = await session.call_tool(NAME, arguments)
                self.assertTrue(invalid.isError)
                self.assertNotIn("unchecked", str(invalid))
                self.assertEqual(invalid.structuredContent["status"], "invalid")

        for bound in (False, True):
            self.calls.clear()
            asyncio.run(asyncio.wait_for(exercise(bound), timeout=30))
