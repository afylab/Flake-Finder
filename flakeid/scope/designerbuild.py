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

By hand (a run copied before this, or a build that failed):

    <the designer's Python> <its flakeid_designer folder> --build <run folder> [--full]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CONFIG = dict(on=True, dir="", python="", workers=2, log_dir="", log=print)
_PROCS = {}                                          # run folder -> its build processes started here (still running?)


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


def start(run_dir, log=None):
    """Start building run_dir's designer files in the background (see the module's docstring).  At most one waiting
    build per run: a copy while one runs and another waits is picked up by the waiting one.  -> the process or None."""
    log = log or CONFIG["log"]
    if not CONFIG["on"]:
        return None
    d = str(Path(run_dir))
    alive = [p for p in _PROCS.get(d, []) if p.poll() is None]
    _PROCS[d] = alive
    if len(alive) >= 2:
        return None                                  # (the second one builds this copy too once the first ends)
    cmd, where = designer_cmd()
    if cmd is None:
        log(f"  designer files of {Path(d).name} NOT built: {where}")
        return None
    cwd = str(Path(cmd[1]).parent) if len(cmd) > 1 and Path(cmd[1]).is_dir() else None     # (beside the designer)
    cmd = cmd + ["--build", d, "--workers", str(CONFIG["workers"])]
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
    log(f"  designer files of {Path(d).name}: being built on this PC ({where}; log {lp})")
    return p
