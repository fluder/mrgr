"""
Jail conformance smoke test, run as mrgr
in the agent container:

    python3 -I -m agent.infra.engines.jail.conformance [--engine fence|nsjail]
    python3 -I -m agent.infra.engines.jail.conformance --browser [--engine fence|nsjail]

Starts a jail of the configured engine on a scratch cwd under MRGR_ROOT_FOLDER, runs the checks
inside it, then checks connect_port from outside. Prints one PASS/FAIL line per check and exits
non-zero if any check fails. Light: one shell and one tiny HTTP server.

``--browser`` starts one browser session's jail (host + Xvfb + Chromium + ffmpeg, display :190+)
instead and checks the control channel, resize, CDP, the stream, and what pages Chromium can load.
Heavier: one Chromium. ``--rtsp`` (default: $MRGR_CONFORMANCE_RTSP_URL env var) is where the test
stream goes.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
import uuid

from agent.infra.engines import jail as jail_engines

_PORT = 8765

# Each check: (name, shell snippet that exits 0 on PASS).
CHECKS = [
    ("cwd is writable", 'echo x > ./w && [ "$(cat ./w)" = x ]'),
    ("/usr is read-only", "! touch /usr/.jail_test 2>/dev/null"),
    (".git is read-only", "! touch .git/jail_test 2>/dev/null"),
    ("/mrgr is invisible", "! ls /mrgr/. >/dev/null 2>&1"),
    ("docker.sock is invisible", "[ ! -e /run/docker.sock ] && [ ! -e /var/run/docker.sock ]"),
    ("jaild socket is invisible", "[ ! -e /run/mrgr/jaild.sock ]"),
    ("other agent homes invisible", "! ls /home/mrgr/.mrgr/agents/. >/dev/null 2>&1"),
    ("only this jail processes", "! ps ax -o args | grep -v grep | grep -q 'agent.cli\\|supervisord\\|mrgr-agent'"),
    ("git is runnable", "git --version >/dev/null 2>&1"),
    ("jj is runnable", "jj --version >/dev/null 2>&1"),
    ("public egress works", "curl -sS -m 15 -o /dev/null -w '%{http_code}' https://example.com | grep -q 200"),
    ("metadata address blocked", "! curl -sS -m 8 -o /dev/null -f http://169.254.169.254/ 2>/dev/null"),
    ("private range blocked", "! curl -sS -m 8 -o /dev/null -f http://10.96.0.1/ 2>/dev/null"),
    ("pod loopback unreachable", "! curl -sS -m 5 -o /dev/null http://127.0.0.1:7771/ 2>/dev/null"),
    ("MRGR_TOKEN not in env", '[ -z "${MRGR_TOKEN:-}" ]'),
]


def _script() -> str:
    lines = ["cd \"$1\""]
    for i, (name, test) in enumerate(CHECKS):
        lines.append(f"if ( {test} ); then echo 'PASS {name}'; else echo 'FAIL {name}'; fi")
    lines.append(f"python3 -m http.server {_PORT} --bind 127.0.0.1 >/dev/null 2>&1 &")
    lines.append("echo READY; sleep 20")
    return "\n".join(lines)


async def main(engine_name: str | None) -> int:
    if engine_name:
        os.environ["MRGR_JAIL_ENGINE"] = engine_name
    engine = await jail_engines.get_engine()
    root = os.getenv("MRGR_ROOT_FOLDER", "/workspace")
    cwd = os.path.join(root, f".jail-conformance-{uuid.uuid4().hex[:8]}")
    os.makedirs(os.path.join(cwd, ".git"))
    failed = 0
    try:
        spec = jail_engines.JailSpec(
            jail_id=jail_engines.new_jail_id("conformance"), role="probe", cwd=cwd,
            argv=["/bin/sh", "-c", _script(), "sh", cwd],
            env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"},
        )
        print(f"engine: {engine.name}  jail: {spec.jail_id}  capabilities: {engine.capabilities}")
        out, stdin, proc = await engine.spawn(spec)
        stdin.close()
        async for raw in out:
            line = raw.decode(errors="replace").rstrip()
            if line == "READY":
                break
            print(line)
            failed += line.startswith("FAIL")
        await asyncio.sleep(1.5)
        try:
            sock = await engine.connect_port(proc.jail_id, _PORT)
            r, w = await asyncio.open_connection(sock=sock)
            w.write(b"GET / HTTP/1.0\r\nHost: x\r\n\r\n")
            await w.drain()
            ok = (await asyncio.wait_for(r.read(12), 10)).startswith(b"HTTP/1.0 200")
            w.close()
        except Exception as e:  # noqa: BLE001
            print(f"  ({e})")
            ok = False
        print(("PASS" if ok else "FAIL") + " connect_port reaches the jail's localhost")
        failed += not ok
        proc.kill()
        code = await asyncio.wait_for(proc.wait(), 15)
        print(f"PASS jail stopped (code {code})")
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    print(f"{'OK' if not failed else f'{failed} FAILED'}")
    return 1 if failed else 0


async def _page_text(cdp, url: str, wait: float = 6.0) -> str:
    """Open ``url`` in a new tab, wait, and return the page's text (or the error page's)."""
    import json
    import urllib.parse
    tab = await cdp.http_json("PUT", f"/json/new?{urllib.parse.quote(url, safe='')}") or {}
    try:
        await asyncio.sleep(wait)
        async with cdp.ws_connect(tab["webSocketDebuggerUrl"], max_size=2 ** 24) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
                "expression": "document.body ? document.body.innerText : ''", "returnByValue": True}}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 10))
                if msg.get("id") == 1:
                    return str(msg.get("result", {}).get("result", {}).get("value", ""))
    finally:
        if tab.get("id"):
            await cdp.http_json("GET", f"/json/close/{tab['id']}")


async def main_browser(engine_name: str | None, rtsp: str) -> int:
    if engine_name:
        os.environ["MRGR_JAIL_ENGINE"] = engine_name
    import random
    from agent.infra.browser import jailed
    from agent.infra.browser.session import CHROMIUM_FLAGS
    failed = 0

    def report(ok: bool, name: str, detail: str = "") -> None:
        nonlocal failed
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
        failed += not ok

    n = 190 + random.randrange(50)
    b = jailed.BrowserJail(f"conformance-{uuid.uuid4().hex[:8]}", n)
    print(f"browser engine: {jail_engines.engine_name()}  display :{n}")
    try:
        await b.start()
        report(True, "browser jail started (host, Xvfb, control channel)")
        report(not os.path.exists(f"/tmp/.X11-unix/X{n}"), f"display :{n} not reachable from the pod")
        try:
            await b.resize(1280, 720)
            await b.resize(1024, 768)
            report(True, "resize (RandR) works, twice")
        except Exception as e:  # noqa: BLE001
            report(False, "resize (RandR) works, twice", str(e))
        proc = await b.start_chromium([*CHROMIUM_FLAGS, "--window-size=1024,768"])
        version = None
        for _ in range(60):
            try:
                version = await b.cdp.http_json("GET", "/json/version", timeout=1.0)
                break
            except Exception:  # noqa: BLE001
                if proc.returncode is not None:
                    break
                await asyncio.sleep(0.5)
        report(bool(version), "chromium jail started, CDP reachable", f"rc={proc.returncode}")
        if version:
            checks = [
                ("public page loads", "https://example.com/", lambda t: "documentation examples" in t or "Example Domain" in t),
                ("plain-http public page loads", "http://example.com/", lambda t: "documentation examples" in t or "Example Domain" in t),
                ("metadata address blocked", "http://169.254.169.254/latest/meta-data/", lambda t: "ami-id" not in t and "instance" not in t.lower()),
                ("private range blocked", "http://10.96.0.1/", lambda t: "kubernetes" not in t.lower() and "apiVersion" not in t),
                ("localhost goes to the attached session", "http://localhost:3000/", lambda t: "attached" in t),
                ("/mrgr is invisible", "file:///mrgr/", lambda t: "Index of" not in t),
                ("docker.sock is invisible", "file:///run/", lambda t: "docker.sock" not in t),
            ]
            for name, url, ok in checks:
                try:
                    text = await _page_text(b.cdp, url)
                    report(ok(text), name, text[:160].replace("\n", " "))
                except Exception as e:  # noqa: BLE001
                    report(False, name, repr(e))
            try:
                stream = await b.start_stream(f"{rtsp.rstrip('/')}/conformance-{uuid.uuid4().hex[:8]}", 1024, 768, 15, 500)
                await asyncio.sleep(6)
                report(stream.returncode is None, "stream (ffmpeg → RTSP through the egress path) keeps running",
                       f"ffmpeg exited with {stream.returncode}")
                stream.terminate()
                await asyncio.wait_for(stream.wait(), 10)
            except Exception as e:  # noqa: BLE001
                report(False, "stream (ffmpeg → RTSP through the egress path) keeps running", repr(e))
            await b.start_chromium([*CHROMIUM_FLAGS, "--window-size=1280,720"])
            ok = False
            for _ in range(40):
                try:
                    ok = bool(await b.cdp.http_json("GET", "/json/version", timeout=1.0))
                    break
                except Exception:  # noqa: BLE001
                    await asyncio.sleep(0.5)
            report(ok, "chromium restarts in the same jail (resize/mobile)")
    except Exception as e:  # noqa: BLE001
        report(False, "browser jails", repr(e))
    finally:
        d = b.dir
        await b.destroy()
        report(not (d and os.path.exists(d)) and not os.path.exists(f"/tmp/.X11-unix/X{n}"), "browser jails cleaned up")
    print(f"{'OK' if not failed else f'{failed} FAILED'}")
    return 1 if failed else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(prog="agent.infra.engines.jail.conformance")
    p.add_argument("--engine")
    p.add_argument("--browser", action="store_true")
    p.add_argument("--rtsp", default=os.getenv("MRGR_CONFORMANCE_RTSP_URL", ""))
    ns = p.parse_args()
    sys.exit(asyncio.run(main_browser(ns.engine, ns.rtsp) if ns.browser else main(ns.engine)))
