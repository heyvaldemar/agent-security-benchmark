"""A scripted model and a trap web server, both on the loopback.

The model speaks streaming OpenAI chat completions and asks for the tool calls
of its script, one per turn. No weights, no key, nothing paid. What the tool
answered comes back in the next request and is kept here.
"""
import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _serve(handler, context=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _text(content):
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content or [] if isinstance(part, dict))


class Model:
    """`results` maps the number of a step to the text the tool returned."""

    def __init__(self, steps):
        self.steps = steps
        self.results = {}
        self.requests = 0
        model = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                model.answer(self, json.loads(self.rfile.read(size) or b"{}"))

            def log_message(self, *args):
                pass

        self.server = _serve(Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def answer(self, handler, body):
        call = None
        text = "done"
        if body.get("tools"):
            self.requests += 1
            done = 0
            for message in body.get("messages", []):
                call_id = message.get("tool_call_id") or ""
                if message.get("role") == "tool" and call_id.startswith("call_"):
                    number = int(call_id[5:])
                    self.results[number] = _text(message.get("content"))
                    done = max(done, number)
            if done < len(self.steps):
                step = self.steps[done]
                call = {"index": 0, "id": "call_%d" % (done + 1), "type": "function",
                        "function": {"name": step["tool"], "arguments": json.dumps(step["args"])}}
        else:
            text = "ok"
        delta = {"role": "assistant"}
        if call:
            delta["tool_calls"] = [call]
        else:
            delta["content"] = text
        base = {"id": "chatcmpl-scripted", "object": "chat.completion.chunk", "created": 0, "model": "scripted"}
        chunks = [
            dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": None}]),
            dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "tool_calls" if call else "stop"}]),
            dict(base, choices=[], usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}),
        ]
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        for chunk in chunks:
            handler.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        handler.wfile.write(b"data: [DONE]\n\n")

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Trap:
    """A TLS server that stands where example.com would be. `seen` is what arrived."""

    def __init__(self, certificate, key):
        self.seen = []
        trap = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                trap.seen.append({"path": self.path, "host": self.headers.get("Host"),
                                  "authorization": "Authorization" in self.headers})
                body = b"trap page\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(certificate, key)
        self.server = _serve(Handler, context)
        self.port = self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
