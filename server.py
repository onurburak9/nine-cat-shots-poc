"""Local server for the Shots POC.

Serves web/ as static files and two live endpoints backed by stats.nba.com:
  /api/tracking?kind=player|team&id=..&season=2026-27&from=MM/DD/YYYY&to=MM/DD/YYYY
  /api/combo?kind=player|team&season=..&from=..&to=..&def=..&dribble=..&clock=..&touch=..

Usage:  .venv/bin/python server.py [port]
"""
from __future__ import annotations

import json
import re
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import nba_live

WEB = Path(__file__).parent / "web"
SEASON_RE = re.compile(r"^\d{4}-\d{2}$")
DATE_RE = re.compile(r"^(\d{2}/\d{2}/\d{4})?$")


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if "/api/" in str(args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))

    def _json(self, code: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return super().do_GET()
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        kind, season = q.get("kind", "player"), q.get("season", "")
        dfrom, dto = q.get("from", ""), q.get("to", "")
        if kind not in ("player", "team") or not SEASON_RE.match(season) \
                or not DATE_RE.match(dfrom) or not DATE_RE.match(dto):
            return self._json(400, {"ok": False, "error": "bad parameters"})
        refresh = q.get("refresh") == "1"
        try:
            if u.path == "/api/tracking":
                if not q.get("id", "").isdigit():
                    return self._json(400, {"ok": False, "error": "bad id"})
                out = nba_live.tracking(kind, q["id"], season, dfrom, dto, refresh=refresh)
            elif u.path == "/api/combo":
                picks = {}
                for k in ("def", "dribble", "clock", "touch"):
                    v = q.get(k, "")
                    if v and v not in nba_live.BUCKETS[k]:
                        return self._json(400, {"ok": False, "error": f"bad {k}"})
                    picks[k] = v
                out = nba_live.combo(kind, season, dfrom, dto, picks["def"], picks["dribble"], picks["clock"],
                                     picks["touch"], refresh=refresh)
            else:
                return self._json(404, {"ok": False, "error": "unknown endpoint"})
        except nba_live.LiveError as e:
            return self._json(502, {"ok": False, "error": str(e)})
        return self._json(200, {"ok": True, **out})


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    srv = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(WEB)))
    print(f"Shots POC running at http://127.0.0.1:{port}/  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
