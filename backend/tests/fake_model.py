"""A language model provider for tests, spoken to over real HTTP messages."""
import json
import re

import httpx


class Model:
    """Stands in for a language model provider over real HTTP: `script(messages, tools)` returns text or tool calls."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.script = lambda m, t: "Okay."
        self.requests, self.fail, self.embed = [], {}, None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"][7:]
        body = json.loads(request.content)
        self.requests.append((key, body, str(request.url)))
        f = self.fail.get(key)
        if callable(f):
            f = f(body)
        if isinstance(f, httpx.Response):
            return f
        if request.url.path.endswith("/embeddings"):
            if not self.embed:
                return httpx.Response(404, json={"error": {"message": "model_not_found"}})
            return httpx.Response(200, json={"data": [{"index": i, "embedding": self.embed(x)} for i, x in enumerate(body["input"])], "usage": {"total_tokens": 5}})
        out = self.script(body["messages"], body.get("tools"))
        cut = f if isinstance(f, int) else None
        return httpx.Response(200, text=sse(out, cut), headers={"content-type": "text/event-stream"})


def sse(out, cut=None):
    chunks = []
    calls = out if isinstance(out, list) else None
    if calls:
        for i, (n, a) in enumerate(calls):
            raw = json.dumps(a)
            chunks.append({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"c{i}", "function": {"name": n, "arguments": raw[: len(raw) // 2]}}]}}]})
            chunks.append({"choices": [{"delta": {"tool_calls": [{"index": i, "function": {"arguments": raw[len(raw) // 2:]}}]}}]})
    else:
        for w in re.findall(r"\S+\s*", out):
            chunks.append({"choices": [{"delta": {"content": w}}]})
    if cut is not None:
        return "".join(f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks[:cut])
    chunks.append({"choices": [{"delta": {}, "finish_reason": "tool_calls" if calls else "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
    return "".join(f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks) + "data: [DONE]\n\n"
