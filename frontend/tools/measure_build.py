#!/usr/bin/env python3
"""Measure wall time and peak memory (whole process tree) of the frontend build stages.

Layout mimics Dockerfile.prod: <base>/package.json + <base>/node_modules (npm install
without lockfile), sources copied to <base>/app, commands run from <base>/app.

Usage: tools/measure_build.py [--base DIR] [--runs N] [--out FILE.json] STAGE...
Stages:
  npm         npm install (cold: empty node_modules and empty npm cache)
  tsc         tsc --noEmit -p .   (type check)
  tsc-inc     same with --incremental (build info removed first)
  wp-cold     webpack, filesystem cache wiped
  wp-warm     webpack, cache primed by a previous build, then one source file changed
  wp-nochange webpack, cache primed, nothing changed
The cache is primed outside the measurement. Memory = max over samples (every 50 ms)
of the summed RSS of the command and all its descendants (shared pages are counted
per process, so worker processes slightly over-report). Numbers are for the machine it runs on only.
"""
import argparse, json, os, shutil, statistics, subprocess, sys, time

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANGE_FILE = "utils/measure_touch.ts"


def children_map():
    m = {}
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            with open(f"/proc/{p}/stat") as f:
                s = f.read()
            ppid = int(s[s.rindex(")") + 2:].split()[1])
            m.setdefault(ppid, []).append(int(p))
        except Exception:
            pass
    return m


def rss_kb(pid):
    try:
        with open(f"/proc/{pid}/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
    except Exception:
        return 0


def run(cmd, cwd, env=None):
    e = dict(os.environ)
    e.update(env or {})
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=cwd, env=e, shell=True, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    peak = 0
    while p.poll() is None:
        cm = children_map()
        stack, tot = [p.pid], 0
        while stack:
            x = stack.pop()
            tot += rss_kb(x)
            stack += cm.get(x, [])
        peak = max(peak, tot)
        time.sleep(0.05)
    out = p.stdout.read().decode(errors="replace")
    return dict(rc=p.returncode, sec=round(time.time() - t0, 1), peak_mb=round(peak / 1024)), out


def sync_src(app):
    os.makedirs(app, exist_ok=True)
    subprocess.check_call(["rsync", "-a", "--delete", "--exclude", "node_modules", "--exclude", "static",
                           "--exclude", "tools", SRC + "/", app + "/"])
    os.makedirs(app + "/static", exist_ok=True)


def touch_source(app):
    """Change one source file that is part of the bundle."""
    idx = os.path.join(app, "index.tsx")
    with open(idx, "a") as f:
        f.write(f"\nexport const measureTouch = {time.time()};\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="/tmp/fe-measure")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out")
    ap.add_argument("--node-opts", default="")
    ap.add_argument("stages", nargs="+")
    a = ap.parse_args()
    base, app = a.base, a.base + "/app"
    env = {"NODE_OPTIONS": a.node_opts} if a.node_opts else {}
    results = {}
    for st in a.stages:
        rs = []
        for i in range(a.runs):
            if st == "npm":
                shutil.rmtree(base + "/node_modules", ignore_errors=True)
                shutil.rmtree(base + "/npmcache", ignore_errors=True)
                os.makedirs(base, exist_ok=True)
                shutil.copy(SRC + "/package.json", base + "/package.json")
                r, out = run("npm install --no-audit --no-fund", base, {"npm_config_cache": base + "/npmcache"})
            else:
                if not os.path.isdir(base + "/node_modules"):
                    sys.exit("run the npm stage first (node_modules missing in base)")
                shutil.rmtree(app + "/node_modules/.cache", ignore_errors=True)
                sync_src(app)
                if st in ("tsc", "tsc-inc"):
                    cmd = "../node_modules/.bin/tsc --noEmit -p ."
                    if st == "tsc-inc":
                        cmd = "../node_modules/.bin/tsc --noEmit --incremental --tsBuildInfoFile /tmp/fe-tsbuildinfo-%d -p ." % i
                        try: os.remove("/tmp/fe-tsbuildinfo-%d" % i)
                        except OSError: pass
                    r, out = run(cmd, app, env)
                    r["errors"] = out.count("error TS")
                else:
                    wp = "../node_modules/.bin/webpack"
                    if st != "wp-cold":
                        run(wp, app, env)  # prime cache (not measured)
                    if st == "wp-warm":
                        touch_source(app)
                    r, out = run(wp, app, env)
                    r["tail"] = out.strip().splitlines()[-1][:120] if out.strip() else ""
            print(st, i, r, flush=True)
            rs.append(r)
        results[st] = rs
        for k in ("sec", "peak_mb"):
            v = [x[k] for x in rs]
            print(f"== {st} {k}: min {min(v)} median {statistics.median(v)} max {max(v)}", flush=True)
    if a.out:
        json.dump(results, open(a.out, "w"), indent=1)


main()
