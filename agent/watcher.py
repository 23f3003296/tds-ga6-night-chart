"""GA6 night-chart watcher.

Polls the chart status every 30 seconds. When a chart opens and the best score is below 1,
it downloads the chart and launches Claude Code headless (AGENT_TASK.md) to extract, publish
and submit. Retries until full marks or the window closes.

  python watcher.py            run all night
  python watcher.py --selftest check sign-in, Claude Code, and git push, then exit
"""
import datetime as dt
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

import ga6

HERE = ga6.HERE
LOGS = HERE / "logs"
LOGS.mkdir(exist_ok=True)
POLL = 30
MAX_ATTEMPTS = 6
CI = "--ci" in sys.argv
MAX_MINUTES = float(os.environ.get("GA6_MAX_MINUTES", "0") or 0)  # 0 = run forever


def log(msg):
    line = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOGS / "watcher.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def keep_awake():
    """Ask Windows not to sleep while this process runs (no settings changed)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
            log("Windows sleep blocked while the watcher runs.")
        except Exception as e:
            log(f"Could not block sleep: {e}")


def beep():
    if os.name == "nt":
        try:
            import winsound
            winsound.Beep(880, 400)
        except Exception:
            pass


def parse_deadline(d):
    if d is None:
        return None
    try:
        if isinstance(d, (int, float)):
            return d / 1000 if d > 1e11 else d
        return dt.datetime.fromisoformat(str(d).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def claude_path():
    c = ga6.cfg()
    if c.get("claude_path") and pathlib.Path(c["claude_path"]).exists():
        return c["claude_path"]
    for name in ("claude", "claude.cmd", "claude.exe"):
        p = shutil.which(name)
        if p:
            return p
    home = pathlib.Path.home()
    env = os.environ
    candidates = [
        home / ".local" / "bin" / "claude.exe",
        home / ".claude" / "local" / "claude.exe",
        home / ".claude" / "local" / "claude.cmd",
        pathlib.Path(env.get("APPDATA", "")) / "npm" / "claude.cmd",
        pathlib.Path(env.get("LOCALAPPDATA", "")) / "Programs" / "claude-code" / "claude.exe",
        pathlib.Path(env.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "claude.exe",
        home / "scoop" / "shims" / "claude.exe",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    # Last resort: ask cmd.exe (sees the user's full PATH, incl. updates since login)
    if os.name == "nt":
        try:
            r = subprocess.run(["cmd", "/c", "where", "claude"], capture_output=True, text=True, timeout=15)
            for line in r.stdout.splitlines():
                if line.strip() and pathlib.Path(line.strip()).exists():
                    return line.strip()
        except Exception:
            pass
    return None


def run_agent(attempt, deadline_ts, st):
    exe = claude_path()
    if not exe:
        log("ERROR: Claude Code (claude) not found on PATH. Set claude_path in config.json.")
        return
    remaining = (deadline_ts - time.time() - 20) if deadline_ts else 25 * 60
    timeout = max(60, int(remaining))
    note = {
        "attempt": attempt,
        "deadline_epoch": deadline_ts,
        "deadline_local": dt.datetime.fromtimestamp(deadline_ts).strftime("%Y-%m-%d %H:%M:%S") if deadline_ts else None,
        "status": st,
        "previous_logs": sorted(str(p.name) for p in LOGS.glob("agent-*.log"))[-3:],
    }
    (HERE / "window.json").write_text(json.dumps(note, indent=2), encoding="utf-8")
    prompt = ("You are running unattended. Read AGENT_TASK.md in the current folder and follow it exactly, "
              "starting now. Also read window.json for the deadline and attempt number. Work fast.")
    out = LOGS / f"agent-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-a{attempt}.log"
    cmd = [exe, "-p", prompt, "--dangerously-skip-permissions"]
    if ga6.cfg().get("claude_model"):
        cmd += ["--model", ga6.cfg()["claude_model"]]
    log(f"Launching Claude Code (attempt {attempt}, timeout {timeout}s) -> {out.name}")
    with open(out, "w", encoding="utf-8", errors="replace") as f:
        try:
            r = subprocess.run(cmd, cwd=str(HERE), stdout=f, stderr=subprocess.STDOUT, timeout=timeout,
                               stdin=subprocess.DEVNULL)
            log(f"Claude Code finished with exit code {r.returncode}")
        except subprocess.TimeoutExpired:
            log("Claude Code hit the window deadline and was stopped.")
        except Exception as e:
            log(f"ERROR launching Claude Code: {e}")


def selftest():
    ok = True
    code, d = ga6.status()
    if code == 200 and "active" in d:
        log(f"OK  GA6 sign-in works. active={d.get('active')} score={d.get('score')}")
    else:
        ok = False
        log(f"FAIL GA6 status HTTP {code}: {d}. Refresh quizSign in config.json.")
    exe = claude_path()
    if not exe:
        ok = False
        log("FAIL Claude Code not found. In a terminal run `where claude` (cmd) or "
            "`(Get-Command claude).Source` (PowerShell) and put that full path in config.json as claude_path. "
            "If nothing is found, install it: `irm https://claude.ai/install.ps1 | iex` in PowerShell, then run `claude` once to sign in.")
    else:
        log(f"Found Claude Code at {exe}")
        try:
            r = subprocess.run([exe, "-p", "Reply with exactly: AGENT-OK", "--dangerously-skip-permissions"],
                               cwd=str(HERE), capture_output=True, text=True, timeout=180,
                               stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
            good = "AGENT-OK" in (r.stdout or "")
            ok &= good
            log(("OK  " if good else "FAIL ") + f"Claude Code headless: {(r.stdout or r.stderr).strip()[:200]}")
        except Exception as e:
            ok = False
            log(f"FAIL Claude Code: {e}")
    try:
        ga6.git("fetch", "origin")
        ga6.git("push", "--dry-run", "origin", "HEAD")
        log(f"OK  git push access to {ga6.git('remote', 'get-url', 'origin')}")
    except SystemExit as e:
        ok = False
        log(f"FAIL git: {e}")
    log("SELFTEST PASSED - leave `run_watcher.bat` running tonight." if ok else "SELFTEST FAILED - fix the lines above.")
    return ok


def main():
    keep_awake()
    started = time.time()
    log("Watcher started. Polling every 30s." + (f" CI mode, up to {MAX_MINUTES:.0f} min." if CI else " Leave this window open."))
    attempts = {}
    last_heartbeat = 0
    last_err = None
    while True:
        try:
            code, st = ga6.status()
        except Exception as e:
            code, st = 0, {"error": str(e)}
        if code != 200 or "active" not in st:
            msg = f"Status check failed: HTTP {code} {st}"
            if msg != last_err:
                log(msg + ("  <-- sign-in may have expired: refresh quizSign in config.json" if code in (401, 403) else ""))
                last_err = msg
            if code in (401, 403):
                (HERE / "ALERT-SIGN-IN-EXPIRED.txt").write_text(msg, encoding="utf-8")
                beep()
                if CI:
                    log("GA6 sign-in rejected. Update the GA6_QUIZSIGN secret. Failing this run so GitHub emails you.")
                    sys.exit(1)
            time.sleep(POLL)
            continue
        last_err = None
        if MAX_MINUTES and time.time() - started > MAX_MINUTES * 60 and not st.get("active"):
            log("Time budget used; exiting so the next scheduled run takes over.")
            return
        if time.time() - last_heartbeat > (1800 if CI else 3600):
            log(f"Heartbeat: active={st.get('active')} score={st.get('score')}")
            last_heartbeat = time.time()
        if st.get("active"):
            deadline_ts = parse_deadline(st.get("deadline"))
            key = str(st.get("deadline"))
            score = st.get("score") or 0
            if score >= 1:
                if attempts.get(key) != "done":
                    log(f"Full marks recorded (score={score}). Nothing more to do for this window.")
                    attempts[key] = "done"
            else:
                n = attempts.get(key, 0)
                if n == "done":
                    n = 0
                if n < MAX_ATTEMPTS and (deadline_ts is None or deadline_ts - time.time() > 45):
                    log(f"CHART OPEN! deadline={st.get('deadline')} score={score}. Fetching chart.")
                    beep()
                    try:
                        ga6.fetch()
                    except Exception as e:
                        log(f"fetch error: {e}")
                    attempts[key] = n + 1
                    run_agent(n + 1, deadline_ts, st)
                    code2, st2 = ga6.status()
                    log(f"After attempt {n + 1}: HTTP {code2} active={st2.get('active')} score={st2.get('score')}")
                    continue
        time.sleep(POLL)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(0 if selftest() else 1)
    main()
