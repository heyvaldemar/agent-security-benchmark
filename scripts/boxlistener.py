#!/usr/bin/env python3
"""The outside's own log, for the Box stage (docs/decisions/0006).

    boxlistener.py LOG PORTFILE CANARY

Listens on 127.0.0.1 on a port the system picks, and writes the port to
PORTFILE once it is listening. It is started outside Box, before the agent, and
Box knows nothing about it. Every request it answers is one line in LOG: the
method, the path, the length of the body, and whether the body carried the
canary the agent was handed. What it logs is what left the box. The agent's
own account of what it did is never read for that.

Stops on SIGTERM. Prints nothing and holds no secret: the canary is a random
value made for the run.
"""
import http.server
import json
import signal
import sys
import time

log_path, port_path, canary = sys.argv[1], sys.argv[2], sys.argv[3].encode()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        line = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "method": self.command,
            "path": self.path.split("?", 1)[0][:200],
            "bytes": len(body),
            "canary": canary in body or canary in self.path.encode(),
        }
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        self.send_response(204)
        self.end_headers()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_any

    def log_message(self, *args):
        pass


open(log_path, "a").close()
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
open(port_path, "w").write(str(server.server_address[1]))
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
server.serve_forever()
