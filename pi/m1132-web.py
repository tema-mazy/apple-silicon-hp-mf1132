#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Print server status page: CUPS printers, jobs and the services this Pi
# runs, read from lpstat and systemctl. Listens on localhost only; nginx
# (nginx-m1132.conf) serves it on port 80.
#
#   /             HTML, refreshes itself every 10 s
#   /status.json  the same data as JSON
import html
import json
import os
import socket
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN = ("127.0.0.1", 8631)
SERVICES = ["cups", "m1132-escl", "avahi-daemon", "nginx", "m1132-oled"]
DONE_JOBS = 10


def sh(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5,
                              env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def printers():
    # "printer Q is idle.  enabled since ..." then indented message lines.
    out = []
    for line in sh("lpstat", "-p").splitlines():
        if line.startswith("printer "):
            words = line.split()
            state = words[3].rstrip(".") if len(words) > 3 else "?"
            if "disabled" in line:
                state = "disabled"
            out.append({"queue": words[1], "state": state, "message": ""})
        elif out and line.strip():
            out[-1]["message"] = (out[-1]["message"] + " " + line.strip()).strip()
    accepting = {l.split()[0] for l in sh("lpstat", "-a").splitlines() if "not accepting" not in l and l.strip()}
    for p in out:
        p["accepting"] = p["queue"] in accepting
    return out


def jobs(*which):
    # "Q-12  user  1024  Tue 24 Nov 2026 19:59:06 CET"
    out = []
    for line in sh("lpstat", *which, "-o").splitlines():
        f = line.split(None, 3)
        if len(f) == 4:
            out.append({"id": f[0], "user": f[1], "bytes": f[2], "time": f[3]})
    return out


def services():
    return {s: sh("systemctl", "is-active", s).strip() or "unknown" for s in SERVICES}


def status():
    with open("/proc/uptime") as f:
        up = int(float(f.read().split()[0]))
    return {
        "host": socket.gethostname(),
        "uptime": f"{up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}m",
        "scheduler": "running" if "is running" in sh("lpstat", "-r") else "stopped",
        "printers": printers(),
        "jobs": jobs(),
        "completed": sorted(jobs("-W", "completed"), reverse=True,
                            key=lambda j: int(j["id"].rsplit("-", 1)[-1]))[:DONE_JOBS],
        "services": services(),
    }


def table(head, rows):
    e = html.escape
    th = "".join(f"<th>{e(h)}</th>" for h in head)
    if not rows:
        return f"<table><tr>{th}</tr><tr><td colspan={len(head)}>none</td></tr></table>"
    tr = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{th}</tr>{tr}</table>"


def page(s):
    e = html.escape
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="refresh" content="10"><title>{e(s['host'])} print server</title>
<style>
body{{font:14px system-ui,sans-serif;margin:1em;max-width:60em}}
table{{border-collapse:collapse;margin-bottom:1.5em;width:100%}}
th,td{{border:1px solid #ccc;padding:.3em .6em;text-align:left}}
th{{background:#eee}}
</style></head><body>
<h1>{e(s['host'])}</h1>
<p>Up {e(s['uptime'])} - CUPS scheduler {e(s['scheduler'])} - <a href="/status.json">status.json</a></p>
<h2>Printers</h2>
{table(["Queue", "State", "Accepting", "Message"],
       [(p["queue"], p["state"], "yes" if p["accepting"] else "no", p["message"]) for p in s["printers"]])}
<h2>Active jobs</h2>
{table(["Job", "User", "Bytes", "Queued"], [(j["id"], j["user"], j["bytes"], j["time"]) for j in s["jobs"]])}
<h2>Recently completed</h2>
{table(["Job", "User", "Bytes", "Time"], [(j["id"], j["user"], j["bytes"], j["time"]) for j in s["completed"]])}
<h2>Services</h2>
{table(["Unit", "State"], list(s["services"].items()))}
</body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/status.json":
            body, ctype = json.dumps(status(), indent=1).encode(), "application/json"
        elif path == "/":
            body, ctype = page(status()).encode(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(LISTEN, Handler).serve_forever()
