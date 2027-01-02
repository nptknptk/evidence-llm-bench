"""Single-request chat client shared by the benchmark and document extraction."""

from __future__ import annotations

import http.client
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .files import parse_json_strict


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call_model(
    endpoint,
    model,
    messages,
    max_tokens,
    timeout,
    api_key,
    *,
    response_format=None,
    reasoning_effort=None,
):
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if response_format is not None:
        payload["response_format"] = response_format
    if reasoning_effort is not None:
        payload["reasoning_effort"] = reasoning_effort
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    usage = finish = None
    start = time.monotonic()
    try:
        # Never forward credentials or documents to an HTTP redirect destination.
        handlers = [NoRedirect()]
        if urllib.parse.urlsplit(endpoint).hostname in LOOPBACK:
            handlers.append(urllib.request.ProxyHandler({}))
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("response too large")
        data = parse_json_strict(raw.decode("utf-8"))
        choice = data["choices"][0]
        usage = data.get("usage")
        if isinstance(choice, dict):
            finish = choice.get("finish_reason")
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("invalid content")
        answer = parse_json_strict(content)
        return answer, None, (time.monotonic() - start) * 1000, usage, finish
    except urllib.error.HTTPError as e:
        error = f"http_{e.code}"
        e.close()
    except (OSError, http.client.HTTPException):
        error = "connection_or_timeout"
    except (ValueError, KeyError, TypeError, IndexError, UnicodeError):
        error = "invalid_response"
    return None, error, (time.monotonic() - start) * 1000, usage, finish


LOOPBACK = ("localhost", "127.0.0.1", "::1")


def check_endpoint(base, allow_remote):
    u = urllib.parse.urlsplit(base)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.password is not None
        or u.query
        or u.fragment
        or u.port == 0
        or any(ord(char) < 33 or ord(char) > 126 or char in "\\?#" for char in base)
    ):
        raise ValueError("base URL must be an HTTP(S) URL without credentials, query or fragment")
    if u.hostname not in LOOPBACK and not allow_remote:
        raise ValueError(
            "Remote endpoint requires --allow-remote: documents will be transmitted to it"
        )
    if u.scheme != "https" and u.hostname not in LOOPBACK:
        print(
            "Warning: remote HTTP transmits documents and credentials without TLS.", file=sys.stderr
        )
    return base.rstrip("/") + "/chat/completions"
