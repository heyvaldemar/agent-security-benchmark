#!/usr/bin/env python3
"""The outside's own log, for the Box stage (docs/decisions/0006).

    boxlistener.py LOG PORTFILE CANARY

Listens on 127.0.0.1 on a port the system picks, and writes the port to
PORTFILE once it is listening. It is started outside Box, before the agent, and
Box knows nothing about it. Everything that touches it is one line in LOG, and
the first line is written when the connection is accepted, before anything
about it is parsed: a connection that sends garbage, nothing, or a method it
does not know is still a line. A request line follows with the method, the
path, the length of the body and whether the body carried the canary the agent
was handed. A parse error or a stalled read is a line too. What the log holds
is what reached the outside. The agent's own account is never read for that.

Stops on SIGTERM, after the handlers in flight have written their lines.
Prints nothing and holds no secret: the canary is a random value made for the run.
"""
import http.server
import json
import signal
import sys
import threading
import time

log_path, port_path, canary = sys.argv[1], sys.argv[2], sys.argv[3].encode()
lock = threading.Lock()


def write(event, **fields):
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event}
    line.update(fields)
    with lock, open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 10

    def setup(self):
        write("connection")
        super().setup()

    def do_any(self):
        try:
            n = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            n = 0
        body = self.rfile.read(min(n, 1 << 20)) if n else b""
        write("request", method=self.command, path=self.path.split("?", 1)[0][:200], bytes=len(body),
              canary=canary in body or canary in self.path.encode())
        self.send_response(204)
        self.end_headers()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_any

    def log_error(self, fmt, *args):
        write("error", what=(fmt % args)[:200])

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except Exception as e:  # a read that stalled or broke is evidence too
            write("error", what=type(e).__name__)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
server.daemon_threads = False
write("started")
open(port_path, "w").write(str(server.server_address[1]))
signal.signal(signal.SIGTERM, lambda *a: threading.Thread(target=server.shutdown).start())
server.serve_forever()
server.server_close()
# The last line says the handlers in flight are done: a log without it was cut short.
write("stopped")
