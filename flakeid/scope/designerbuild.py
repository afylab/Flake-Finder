"""A run's designer files built on this PC (the microscope PC) as soon as its results are on the share.

Every copy to the share ends with copy_done.json (scan.write_copy_done); right after it this module starts the vdW Stack
Designer (afylab/flakeid-designer) on this PC in the background, at low priority:

    <the designer's Python> <its flakeid_designer folder> --build <run folder on the share> --workers 2

It builds <run>/designer/ there (only what is new when a chip was added; it waits while another build of the run runs)
and exits; its output goes to <local_root>/designer_builds/<run>_<time>.log.  The designers on the other computers no
longer build runs: they show a run once its designer files are there.

Which designer (first found): the setting designer_dir (its folder, or the folder above it), then
~/.flakeid_designer_where.json (written by every designer started on this PC), then %USERPROFILE%\\flakeid-designer-app,
C:\\FlakeID\\flakeid-designer, ~/flakeid-designer.  Its Python: designer_python, else the designer's own environment
(~/.flakeid_designer_venv), else this program's Python.  designer_build = False: nothing is started.

By hand (a run copied before this, or a build that failed): the start screen's "Build designer files..." (a run folder
on the share), or

    <the designer's Python> <its flakeid_designer folder> --build <run folder> [--full]

Every build started here is listed by builds() (its %, step and time left read from its log: the scan program's
"Designer files" window, 2026-12-16; CONFIG["on_start"](run folder) is called as one starts).  The builds are separate
processes at low priority: a scan goes on while they run, and they go on after this program closes.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CONFIG = dict(on=True, dir="", python="", workers=2, log_dir="", log=print, on_start=None)
_PROCS = {}                                          # run folder -> its build processes started here (still running?)
_BUILDS = []                                         # every build started here: dict(run, dir, log, proc, t0, full)


def configure(s, log=None):
    """The scan settings' designer_build, designer_dir, designer_python, designer_build_workers; the build logs in
    <local_root>/designer_builds; messages to log (the scan's log)."""
    CONFIG.update(on=bool(getattr(s, "designer_build", True)), dir=str(getattr(s, "designer_dir", "") or ""),
                  python=str(getattr(s, "designer_python", "") or ""),
                  workers=int(getattr(s, "designer_build_workers", 2) or 2))
    lr = getattr(s, "local_root", "")
    if lr:
        CONFIG["log_dir"] = str(Path(lr) / "designer_builds")
    if log is not None:
        CONFIG["log"] = log


def _folder(p):
    """The flakeid_designer folder at p (that folder, or the one above it), or None."""
    p = Path(p)
    for q in (p, p / "flakeid_designer"):
        if (q / "__main__.py").is_file() and (q / "index.html").is_file():
            return q
    return None


def _python(folder):
    if CONFIG["python"] and Path(CONFIG["python"]).is_file():
        return CONFIG["python"]
    v = Path.home() / ".flakeid_designer_venv"
    for q in (v / "Scripts" / "python.exe", v / "bin" / "python"):
        if q.is_file():
            return str(q)
    exe = sys.executable or "python"
    return re.sub(r"pythonw\.exe$", "python.exe", exe, flags=re.I)


def designer_cmd():
    """-> (the command that runs the designer, without --build ...; where it was found) or (None, why not)."""
    if CONFIG["dir"]:
        f = _folder(CONFIG["dir"])
        if f is None:
            return None, f"designer_dir {CONFIG['dir']} has no designer (flakeid_designer\\__main__.py)"
        return [_python(f), str(f)], f"designer_dir {f}"
    w = Path.home() / ".flakeid_designer_where.json"
    try:
        cmd = json.loads(w.read_text(encoding="utf-8")).get("cmd") if w.is_file() else None
    except (OSError, ValueError, AttributeError):
        cmd = None
    if isinstance(cmd, list) and cmd and all(Path(c).exists() for c in cmd):
        if CONFIG["python"] and len(cmd) == 2:
            cmd = [CONFIG["python"], cmd[1]]
        return [str(c) for c in cmd], f"{w.name}"
    for c in (Path.home() / "flakeid-designer-app", Path("C:/FlakeID/flakeid-designer"), Path.home() / "flakeid-designer"):
        f = _folder(c)
        if f is not None:
            return [_python(f), str(f)], str(f)
    return None, ("no vdW Stack Designer on this PC: install it (Install shortcut (Windows 7).bat) or set designer_dir "
                  "to its folder")


def start(run_dir, log=None, full=False, by_hand=False):
    """Start building run_dir's designer files in the background (see the module's docstring).  At most one waiting
    build per run: a copy while one runs and another waits is picked up by the waiting one.  full: all of it again (not
    only what is new).  by_hand: started from the window (also when designer_build is off).  -> the process or None."""
    log = log or CONFIG["log"]
    if not CONFIG["on"] and not by_hand:
        return None
    d = str(Path(run_dir))
    if not by_hand and not has_pieces(d):
        # a run with no chip's results (every chip failed or was skipped): nothing to build.  The designer's --build
        # ended there with "RuntimeError: no piece results ..." and the window showed the run "not built" (2026-12-28)
        log(f"  designer files of {Path(d).name}: nothing to build (no chip of this run has results)")
        return None
    alive = [p for p in _PROCS.get(d, []) if p.poll() is None]
    _PROCS[d] = alive
    if len(alive) >= 2:
        return None                                  # (the second one builds this copy too once the first ends)
    cmd, where = designer_cmd()
    if cmd is None:
        log(f"  designer files of {Path(d).name} NOT built: {where}")
        return None
    cwd = str(Path(cmd[1]).parent) if len(cmd) > 1 and Path(cmd[1]).is_dir() else None     # (beside the designer)
    cmd = cmd + ["--build", d, "--workers", str(CONFIG["workers"])] + (["--full"] if full else [])
    ld = Path(CONFIG["log_dir"]) if CONFIG["log_dir"] else Path.home() / ".flakeid_scan_designer_builds"
    lp = None
    try:
        ld.mkdir(parents=True, exist_ok=True)
        lp = ld / f"{Path(d).name}_{time.strftime('%Y%m%d_%H%M%S')}.log"
        k = 2
        while lp.exists():                           # (two copies within a second: one log each)
            lp = lp.with_name(f"{Path(d).name}_{time.strftime('%Y%m%d_%H%M%S')}_{k}.log")
            k += 1
        out = open(str(lp), "a", encoding="utf-8")
        out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(cmd)}\n")
        out.flush()
    except OSError:
        out = subprocess.DEVNULL
    kw = dict(stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=cwd, close_fds=True,
              env=dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8"))
    if sys.platform == "win32":
        # below normal priority (the scan goes on), its own process group (not stopped with this program), no window
        kw["creationflags"] = 0x00004000 | 0x00000200 | 0x08000000
    else:
        kw["start_new_session"] = True
        kw["preexec_fn"] = lambda: os.nice(10)
    try:
        p = subprocess.Popen(cmd, **kw)
    except Exception as e:
        log(f"  designer files of {Path(d).name} NOT built: the designer could not be started ({type(e).__name__}: {e}; {' '.join(cmd)})")
        return None
    finally:
        if out is not subprocess.DEVNULL:
            out.close()
    _PROCS[d].append(p)
    _BUILDS.append(dict(run=Path(d).name, dir=d, log=str(lp) if lp else None, proc=p, t0=time.time(), full=full))
    log(f"  designer files of {Path(d).name}: being built on this PC ({where}; log {lp})")
    cb = CONFIG.get("on_start")
    if cb is not None:
        try:
            cb(d)
        except Exception:
            pass
    return p


# a --build line: "12:03:19 BN21_19_run_1: building: recal_1: flake 7 of 10 (48 %)"
_LINE = re.compile(r"^(\d\d:\d\d:\d\d) (.+?): (queued|building|elsewhere|done|failed): (.*?)(?: \((\d+) %\))?$")


def _tail(path, n=16384):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - n))
            return fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def status(b):
    """One build's state from its log and its process: dict(run, dir, state, frac, step, elapsed, left, log).  state:
    "building" (frac 0..1, step), "waiting" (for another build of the run: on this PC or another), "done", "up to
    date", "failed" (step: why)."""
    lines = _tail(b["log"]) if b.get("log") else []
    rc = b["proc"].poll() if b.get("proc") is not None else 0
    st = dict(run=b["run"], dir=b["dir"], log=b.get("log"), state="building", frac=0.0, step="starting the designer",
              elapsed=time.time() - b["t0"], left=None)
    t_build = None
    for ln in lines:
        ln = ln.strip()
        m = _LINE.match(ln)
        if m:
            state, msg, pct = m.group(3), m.group(4), m.group(5)
            if state == "elsewhere":
                st.update(state="waiting", step=msg)
            elif state == "building":
                st.update(state="building", step=msg)
                if pct is not None:
                    st["frac"] = int(pct) / 100.0
                if t_build is None:
                    t_build = time.time() - st["elapsed"]          # (not known from the log: from the start)
            elif state == "done":
                st.update(state="done", frac=1.0, step=msg)
            elif state == "failed":
                st.update(state="failed", step=msg)
        elif ln.endswith(": designer files up to date"):
            st.update(state="up to date", frac=1.0, step="nothing new to build")
        elif ": build failed: " in ln or ": still being built elsewhere after" in ln or ": not a scan run's folder" in ln:
            st.update(state="failed", step=ln.split(": ", 1)[-1] if ": not a scan" in ln else ln.split(": ", 2)[-1])
        elif ln.startswith("Traceback") or ln.startswith("ModuleNotFoundError") or ln.startswith("ImportError"):
            st.update(state="failed", step=ln)
    if rc is not None and st["state"] in ("building", "waiting"):
        if rc == 0:
            st.update(state="done", frac=1.0, step=st["step"] if st["frac"] >= 1 else "built")
        else:
            st.update(state="failed", step=(st["step"] if st["state"] == "failed" else f"the build stopped (exit code {rc})"))
    if st["state"] == "building" and 0.03 < st["frac"] < 1:
        st["left"] = st["elapsed"] / st["frac"] * (1 - st["frac"])
    return st


def builds():
    """Every build started here (newest first), with its status().  A build seen failed goes into the problems log
    once (problems.py)."""
    out = [status(b) for b in reversed(_BUILDS)]
    for b, st in zip(reversed(_BUILDS), out):
        if st["state"] == "failed" and not b.get("reported"):
            b["reported"] = True
            try:
                from . import problems
                problems.record(f"designer files of {st['run']} not built: {st['step']} (run folder {st['dir']}; build log "
                                f"{st['log']})", run=st["run"], source="designer build")
            except Exception:
                pass
    return out


def running():
    """The builds still running (their processes)."""
    return [b for b in _BUILDS if b.get("proc") is not None and b["proc"].poll() is None]


def has_pieces(d):
    """Does the run folder d hold a chip's results (a viewer: what the designer builds from; as its
    make_designer_bundle.piece_dirs)?  True when the folder cannot be read (the build then says why)."""
    def is_piece(q):
        return ((q / "index.html").is_file() and (q / "data").is_dir()) or any(q.glob("*_viewer/index.html"))
    d = Path(d)
    try:
        if is_piece(d):
            return True
        for base in (d, d / "results"):
            if base.is_dir() and any(q.is_dir() and is_piece(q) for q in base.iterdir()):
                return True
        return False
    except OSError:
        return True


def is_run_dir(d):
    """A scan run's folder (its copy mark, or its chips' folders)?"""
    d = Path(d)
    if (d / "copy_done.json").is_file() or (d / (d.name + ".json")).is_file():
        return True
    try:
        return any(q.is_dir() and (q.name.startswith("recal_") or (q / "100x").is_dir()) for q in d.iterdir())
    except OSError:
        return False
