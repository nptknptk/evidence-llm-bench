"""Access installed models on a loopback Ollama server without pulling weights."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from contextlib import contextmanager

from .client import NoRedirect
from .files import parse_json_strict

WARMUP = "Reply with the single word OK."


class ThinkingRequired(ValueError):
    """The selected Ollama revision explicitly requires thinking."""


def is_remote(model):
    """Exclude remote aliases before sending even the warm-up message."""
    return bool(
        model.get("remote_host")
        or model.get("remote_model")
        or re.search(r"[:-]cloud$", model["name"], re.IGNORECASE)
    )


def allows_chat(model):
    # Older inventories may omit capability metadata entirely.
    capabilities = model.get("capabilities")
    return capabilities is None or (isinstance(capabilities, list) and "completion" in capabilities)


class LocalServer:
    def __init__(self, port):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid Ollama port")
        self.url = f"http://127.0.0.1:{port}"
        self.opener = urllib.request.build_opener(NoRedirect(), urllib.request.ProxyHandler({}))

    def api(self, route, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(
            self.url + "/api/" + route, body, {"Content-Type": "application/json"}
        )
        try:
            with self.opener.open(req, timeout=180) as response:
                payload = response.read(8 * 1024**2 + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ValueError(f"Ollama API error on {route} (HTTP {exc.code})") from None
        if len(payload) > 8 * 1024**2:
            raise ValueError("Ollama response too large")
        result = parse_json_strict(payload.decode("utf-8"))
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError(f"Ollama API error on {route}")
        return result

    def inventory(self):
        items = self.api("tags").get("models")
        if not isinstance(items, list):
            raise ValueError("Invalid model inventory")
        result = {}
        for item in items:
            name = item.get("name") if isinstance(item, dict) else None
            if (
                not isinstance(name, str)
                or not name.strip()
                or not name.isprintable()
                or name in result
            ):
                raise ValueError("Invalid or ambiguous installed model ID")
            result[name] = item
        return result

    @staticmethod
    def require_local(inventory, name, revision=None):
        if not isinstance(name, str) or name not in inventory:
            raise ValueError("Select an installed Ollama model by its exact ID")
        item = inventory[name]
        if is_remote(item):
            raise ValueError("Expected an installed local model, found a remote model")
        if not allows_chat(item):
            raise ValueError("Select an Ollama model with text completion support")
        if not isinstance(item.get("digest"), str) or not item["digest"]:
            raise ValueError("Missing local model digest")
        if revision is not None and revision != item["digest"]:
            raise ValueError("The installed model revision changed")
        return item

    def active(self):
        models = self.api("ps").get("models")
        if not isinstance(models, list) or not all(isinstance(m, dict) for m in models):
            raise ValueError("Invalid list of loaded models")
        return models

    def check_no_thinking(self, model):
        """Check only verified local models. Older servers may omit this setting."""
        thinking = self.api("show", {"model": model["name"]}).get("thinking")
        values = thinking.get("values") if isinstance(thinking, dict) else None
        if isinstance(values, list) and values and all(item is True for item in values):
            raise ThinkingRequired(
                f"{model['name']} requires thinking. Omit --no-thinking or choose another model"
            )

    def idle(self):
        if self.active():
            raise ValueError("Expected a dedicated idle server. No existing model will be unloaded")

    def snapshot(self, model):
        current = self.active()
        if (
            len(current) != 1
            or current[0].get("name") != model["name"]
            or current[0].get("digest") != model["digest"]
            or is_remote(current[0])
        ):
            raise ValueError("Unexpected active models or model revision")
        active = current[0]
        details = model.get("details")
        if not isinstance(details, dict):
            details = {}
        return {
            "id": model["name"],
            "digest": active["digest"],
            "quantization": details.get("quantization_level"),
            "parameters": details.get("parameter_size"),
            "context_window": active.get("context_length"),
            "runner": active.get("runner"),
        }

    @contextmanager
    def warmed(self, model, *, reuse=False):
        name = model["name"]
        self.require_local(self.inventory(), name, model["digest"])
        if reuse and self.active():
            # A user-loaded model may be used for extraction, but never released by us.
            setup = self.snapshot(model)
            yield setup, {}
            if self.snapshot(model) != setup:
                raise ValueError("Server settings changed while extracting")
            return
        self.idle()
        warm = self.api(
            "chat",
            {
                "model": name,
                "stream": False,
                "messages": [{"role": "user", "content": WARMUP}],
                "options": {"temperature": 0, "num_predict": 16},
            },
        )
        setup = self.snapshot(model)
        try:
            yield setup, {k: v for k, v in warm.items() if k.endswith(("_duration", "_count"))}
        finally:
            # Never unload another model or a changed revision.
            if self.snapshot(model) != setup:
                raise ValueError("Server settings changed while measuring")
            self.api("generate", {"model": name, "keep_alive": 0, "stream": False})
