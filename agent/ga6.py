"""Helpers for the GA6 "chart without a CSV" question.

Usage (run from this folder):
  python ga6.py status              -> print chart status JSON
  python ga6.py fetch               -> save the open chart into ./chart/
  python ga6.py chart-url           -> print the signed chart URL (for a local browser only; never publish it)
  python ga6.py get URL OUTFILE     -> download any URL to a file
  python ga6.py publish             -> commit + push repo/report.json, README.md, extract.txt; prints the permalink
  python ga6.py submit PERMALINK    -> submit the permalink to GA6 and print the grade

The sign-in (email + quizSign) lives only in config.json, which is outside the public repo.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://exam.sanand.workers.dev"
QID = "q-night-chart-server"
HERE = pathlib.Path(os.path.abspath(os.path.dirname(__file__)))
REPO = HERE / "repo"
CHART_DIR = HERE / "chart"
STATE = HERE / "state.json"


def cfg():
    # GitHub Actions: everything comes from encrypted secrets / built-in env vars.
    if os.environ.get("GA6_QUIZSIGN"):
        owner, _, name = os.environ.get("GITHUB_REPOSITORY", "/").partition("/")
        return {"email": os.environ["GA6_EMAIL"], "quizSign": os.environ["GA6_QUIZSIGN"],
                "github_user": owner, "github_repo": name}
    return json.loads((HERE / "config.json").read_text(encoding="utf-8"))


def params(c):
    return urllib.parse.urlencode({"email": c["email"], "quizSign": c["quizSign"], "questionId": QID})


def http(url, data=None, timeout=60):
    headers = {"Cache-Control": "no-store", "User-Agent": "Mozilla/5.0 ga6-night-agent"}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("content-type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", ""), e.read()


def status(c=None):
    """Returns (http_code, dict)."""
    c = c or cfg()
    code, _, b = http(f"{BASE}/night-chart-status?{params(c)}", timeout=30)
    try:
        d = json.loads(b.decode("utf-8", "replace"))
    except Exception:
        d = {"raw": b.decode("utf-8", "replace")[:500]}
    return code, d


def chart_url(c=None):
    c = c or cfg()
    return f"{BASE}/questionData?{params(c)}"


def fetch(c=None):
    """Save the open chart (raw response) into chart/. Returns the saved path or None."""
    c = c or cfg()
    CHART_DIR.mkdir(exist_ok=True)
    code, ct, b = http(chart_url(c))
    ts = time.strftime("%Y%m%d-%H%M%S")
    ext = "html" if "html" in ct else "json" if "json" in ct else "bin"
    p = CHART_DIR / f"chart-{ts}.{ext}"
    p.write_bytes(b)
    (CHART_DIR / f"latest.{ext}").write_bytes(b)
    (CHART_DIR / "latest-meta.json").write_text(
        json.dumps({"http": code, "content_type": ct, "saved": str(p), "fetched_at": ts}, indent=2), encoding="utf-8")
    if code != 200:
        print(f"fetch: HTTP {code}: {b[:300]!r}")
        return None
    # If the JSON wraps HTML or a launch URL, save those too for convenience.
    if ext == "json":
        try:
            d = json.loads(b)
            for k, v in (d.items() if isinstance(d, dict) else []):
                if isinstance(v, str) and ("<svg" in v or "<html" in v.lower() or "<div" in v):
                    (CHART_DIR / f"latest-{k}.html").write_text(v, encoding="utf-8")
        except Exception:
            pass
    print(f"fetch: saved {p} ({ct}, {len(b)} bytes)")
    return p


def get(url, out):
    code, ct, b = http(url)
    pathlib.Path(out).write_bytes(b)
    print(f"get: HTTP {code} {ct} {len(b)} bytes -> {out}")


def git(*args, check=True):
    r = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


def forbidden_strings(c):
    bad = [c["quizSign"], "quizSign", "id_token", "@ds.study.iitm.ac.in", "@study.iitm.ac.in", c["email"]]
    sign = c["quizSign"].split(".")
    if len(sign) > 2:
        bad.append(sign[2][:20])
    return [s for s in bad if s]


def validate_report(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(d, dict), "report.json must be a JSON object"
    assert isinstance(d.get("assignment"), str) and d["assignment"].strip(), "assignment must be a non-empty string"
    v = d.get("values")
    assert isinstance(v, dict) and v, "values must be a non-empty object"
    for k, x in v.items():
        assert isinstance(k, str), "date codes must be strings"
        assert isinstance(x, int) and not isinstance(x, bool), f"value for {k} must be a whole-dollar integer, got {x!r}"
    return d


def publish(c=None):
    c = c or cfg()
    files = ["report.json", "README.md", "extract.txt"]
    for f in files:
        if not (REPO / f).exists():
            raise SystemExit(f"publish: repo/{f} is missing")
    d = validate_report(REPO / "report.json")
    # Safety scan: never publish tokens or the student email.
    for f in files:
        text = (REPO / f).read_text(encoding="utf-8", errors="replace")
        for s in forbidden_strings(c):
            if s in text:
                raise SystemExit(f"publish: refused, repo/{f} contains a forbidden string (token/email). Remove it.")
        if re.search(r"questionData\?[^\s]*email=", text):
            raise SystemExit(f"publish: refused, repo/{f} contains a signed chart URL. Remove it.")
    git("add", *files)
    git("commit", "--allow-empty", "-m", f"GA6 night chart report {d['assignment']} {time.strftime('%Y-%m-%d %H:%M:%S')}")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    git("pull", "--rebase", "origin", branch, check=False)
    git("push", "origin", f"HEAD:{branch}")
    sha = git("rev-parse", "HEAD")
    permalink = f"https://github.com/{c['github_user']}/{c['github_repo']}/blob/{sha}/report.json"
    raw = f"https://raw.githubusercontent.com/{c['github_user']}/{c['github_repo']}/{sha}/report.json"
    ok = False
    for _ in range(12):
        code, _, b = http(raw, timeout=20)
        if code == 200:
            try:
                ok = json.loads(b) == d
            except Exception:
                ok = False
            if ok:
                break
        time.sleep(5)
    print(json.dumps({"permalink": permalink, "visible_on_github": ok}))
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    st["last_permalink"] = permalink
    STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")
    return permalink


def submit(url, c=None):
    c = c or cfg()
    code, _, b = http(f"{BASE}/night-chart-submit", {"email": c["email"], "quizSign": c["quizSign"], "url": url})
    text = b.decode("utf-8", "replace")
    print(f"submit: HTTP {code}: {text}")
    try:
        return json.loads(text)
    except Exception:
        return {"error": text}


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
    elif a[0] == "status":
        code, d = status()
        print(json.dumps({"http": code, **d}, indent=2))
    elif a[0] == "fetch":
        fetch()
    elif a[0] == "chart-url":
        print(chart_url())
    elif a[0] == "get" and len(a) == 3:
        get(a[1], a[2])
    elif a[0] == "publish":
        publish()
    elif a[0] == "submit" and len(a) == 2:
        submit(a[1])
    else:
        print(__doc__)
