"""Every job's log copied to one folder on the share, however the job ended (Avram, 2026-12-30), so a job that failed
or was stopped can be read from any PC that sees the share.  Before, a job's log reached the share only with its run's
results: a job that stopped before its chips were defined, an "IR pictures of an old run" job that did not finish, a
job the program crashed in, and problems_log.txt itself stayed on the microscope PC.

  <log_share_dir>/<PC>/problems_log.txt                every problem of every run on that PC (problems.py), refreshed
  <log_share_dir>/<PC>/crash_log.txt, flakeid_console_log.txt, mm_startup_log.txt        the program's own logs
  <log_share_dir>/<PC>/jobs/<YYYY-MM>/<YYYYMMDD_HHMMSS>_<mode>_<the log's name>          one per job, any kind of job
      ... and next to it, with the same start: the job's <run>_problems.txt and the run's analysis_log.txt

Text files only: a whole run's log is a few hundred kB.  Each file at most JOB_MAX_BYTES / LOG_MAX_BYTES (its end);
tokens that look like GitHub / Slack ones are blanked out, as for the upload to GitHub (logupload.py).

When.  A job's log is registered the moment it gets its name (Scanner.open_log: register), in
<local_root>/log_share_state.json.  sync() copies every registered log whose size is not the size copied, so the same
file on the share is written again when the log grew (a run's background export adds lines after the job's end), and

  - at the end of every job (the window's job loop: finished, stopped, failed with an error),
  - when a run's background export ends,
  - at the program's start: what a job left that the program did not end itself (it crashed, was closed or killed, or
    the share could not be reached then) is copied now.

Where: log_share_dir; when the folder it is in does not exist on this PC (another share, no Z: drive), "Autoscanner
logs" on the share the last results were saved to (<local_root>/results_folder.json, a network place only).  Nothing
here raises or stops a scan: a copy that fails is one line in the log and is tried again at the next sync.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from .logupload import LOG_MAX_BYTES, LOGS, SECRETS, log_dir, pc_name

FOLDER = "Autoscanner logs"
OWN = ("problems_log.txt", "crash_log.txt", "flakeid_console_log.txt", "mm_startup_log.txt")
JOB_MAX_BYTES = 20_000_000
KEEP_DAYS = 30.0                                  # (a job's log copied and unchanged this long is forgotten)
_state_lock = threading.Lock()                    # (the state file: short)
_sync_lock = threading.Lock()                     # (one sync at a time: a share that does not answer can take long)
_work_lock = threading.Lock()                     # (the background thread's start and end)
_again = [False]
_worker = [None]


def _state_file(s):
    return log_dir(s) / "log_share_state.json"


def _read_state(s):
    try:
        st = json.loads(_state_file(s).read_text(encoding="utf-8"))
        if isinstance(st, dict):
            st.setdefault("jobs", {})
            st.setdefault("own", {})
            return st
    except (OSError, ValueError):
        pass
    return dict(jobs={}, own={})


def _write_state(s, st):
    try:
        f = _state_file(s)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
        os.replace(str(tmp), str(f))
    except OSError:
        pass


def is_network(path):
    """A place on another computer: a UNC path, or (Windows) a mapped network drive."""
    p = str(path).replace("/", "\\")
    if p.startswith("\\\\"):
        return True
    try:
        import ctypes
        return len(p) >= 2 and p[1] == ":" and int(ctypes.windll.kernel32.GetDriveTypeW(p[:2] + "\\")) == 4   # DRIVE_REMOTE
    except Exception:
        return False


def share_dir(s):
    """The folder the logs are copied to, or None (off, or no place known)."""
    if not getattr(s, "log_share", True):
        return None
    d = (getattr(s, "log_share_dir", "") or "").strip()
    try:
        if d and Path(d).parent.is_dir():
            return Path(d)
    except OSError:
        pass
    cands = [getattr(s, "copy_results_to", "") or ""]
    try:
        cands.append(json.loads((log_dir(s) / "results_folder.json").read_text(encoding="utf-8")).get("folder") or "")
    except (OSError, ValueError, AttributeError):
        pass
    for c in cands:
        try:
            parts = Path(c).parts if c else ()
            if len(parts) >= 2 and is_network(c):       # (Z:\Microscope Images\<user>\... -> Z:\Microscope Images)
                top = Path(parts[0]) / parts[1] if len(parts) >= 4 else Path(parts[0])
                if top.is_dir():
                    return top / FOLDER
        except OSError:
            continue
    return None


def register(s, path, mode=""):
    """A job's log has its name: remembered until it is copied (sync).  Returns its name on the share."""
    try:
        if not getattr(s, "log_share", True):
            return None
        src = str(Path(path).resolve())
        base = Path(path).name
        t = time.localtime()
        tag = re.sub(r"[^A-Za-z0-9._-]+", "_", str(mode or "job")).strip("_") or "job"
        name = base if re.match(r"\d{8}_\d{6}_", base) else f"{time.strftime('%Y%m%d_%H%M%S', t)}_{tag}_{base}"
        with _state_lock:
            st = _read_state(s)
            e = st["jobs"].get(src)
            if e is None or time.time() - float(e.get("t", 0)) > 120:      # (the same file opened again by a new job)
                st["jobs"][src] = dict(name=name, month=time.strftime("%Y-%m", t), t=time.time(), sizes={}, extra=[])
                _write_state(s, st)
            return st["jobs"][src]["name"]
    except Exception:
        return None


def add_file(s, log_path, other):
    """Another text file of the job whose log is log_path (the run's analysis_log.txt): copied next to it."""
    try:
        src, other = str(Path(log_path).resolve()), str(Path(other).resolve())
        with _state_lock:
            st = _read_state(s)
            e = st["jobs"].get(src)
            if e is not None and other not in e.setdefault("extra", []):
                e["extra"].append(other)
                _write_state(s, st)
    except Exception:
        pass


def _text(path, most):
    """(the file's text, at most its last `most` bytes, tokens blanked out; the bytes read)."""
    with open(path, "rb") as fh:
        b = fh.read()
    n, head = len(b), ""
    if n > most:
        head = f"[... the first {n - most} bytes left out ...]\n"
        b = b[-most:]
    return SECRETS.sub(lambda m: m.group(1) + "[removed]", head + b.decode("utf-8", "replace")), n


def _put(src, dst, most):
    """src's text written to dst (through a .part file, so a half-written copy never has the final name).  Returns
    the bytes of src that were read."""
    txt, n = _text(src, most)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    with open(part, "w", encoding="utf-8", newline="") as fh:
        fh.write(txt)
    os.replace(str(part), str(dst))
    return n


def _job_files(src, e):
    """[(file, its name on the share)] of one job: its log, its problems file, the files added to it."""
    p = Path(src)
    pre = e["name"][:-len(p.name)] if e["name"].endswith(p.name) else ""
    run = re.sub(r"_log$", "", p.stem)
    out = [(p, e["name"]), (p.with_name(run + "_problems.txt"), pre + run + "_problems.txt")]
    for x in e.get("extra") or ():
        x = Path(x)
        out.append((x, pre + (x.name if x.name.startswith(run) else f"{run}_{x.name}")))
    return out


def sync(s, log=print):
    """Copy what is new to the share.  Returns the number of files written (0 when there is nothing new, the copy is
    off or the share cannot be reached)."""
    n = 0
    try:
        with _sync_lock:
            with _state_lock:
                st = _read_state(s)
            todo = []                                   # (job's key or None, file, its size, where to)
            for src, e in st["jobs"].items():
                for f, name in _job_files(src, e):
                    try:
                        size = f.stat().st_size
                    except OSError:
                        continue
                    if int((e.get("sizes") or {}).get(str(f), -1)) != size:
                        todo.append((src, f, size, Path("jobs") / e.get("month", "") / name))
            for nm in OWN:
                f = Path(LOGS.get(nm) or log_dir(s) / nm)
                try:
                    stt = f.stat()
                except OSError:
                    continue
                if list(st["own"].get(nm) or ()) != [stt.st_size, int(stt.st_mtime)]:
                    todo.append((None, f, [stt.st_size, int(stt.st_mtime)], Path(nm)))
            if not todo:
                _forget(s)
                return 0
            root = share_dir(s)
            if root is None:
                if any(k is not None for k, _, _, _ in todo) and getattr(s, "log_share", True):
                    log("  (the job's log is not copied to the share: log_share_dir "
                        f"{getattr(s, 'log_share_dir', '') or '(empty)'} is not there; tried again after the next job)")
                return 0
            root = root / pc_name()
            if any(k is not None for k, _, _, _ in todo):
                log(f"  the job's log is copied to {root / 'jobs'} (every job's log, however it ended; "
                    f"{root / 'problems_log.txt'}: every problem)")
            for k, f, size, rel in todo:
                try:
                    nread = _put(f, root / rel, JOB_MAX_BYTES if k is not None else LOG_MAX_BYTES)
                    if k is not None:
                        size = nread                    # (the log may have grown since it was listed: what was copied)
                except Exception as ex:
                    log(f"  (logs not copied to the share ({root}): {type(ex).__name__}: {ex}; tried again after the next job)")
                    break
                n += 1
                with _state_lock:
                    st2 = _read_state(s)
                    if k is None:
                        st2["own"][rel.name] = size
                    elif k in st2["jobs"]:
                        st2["jobs"][k].setdefault("sizes", {})[str(f)] = size
                        st2["jobs"][k]["copied"] = time.time()
                    _write_state(s, st2)
            _forget(s)
    except Exception as ex:                               # (never an error of the scan)
        try:
            log(f"  (logs not copied to the share: {type(ex).__name__}: {ex})")
        except Exception:
            pass
    return n


def _forget(s):
    """Jobs whose log is copied and has not changed for KEEP_DAYS, or is gone, leave the state file."""
    with _state_lock:
        st = _read_state(s)
        now, drop = time.time(), []
        for src, e in st["jobs"].items():
            if now - float(e.get("t", now)) < KEEP_DAYS * 86400:
                continue
            try:
                same = int((e.get("sizes") or {}).get(src, -1)) == Path(src).stat().st_size
            except OSError:
                same = True                              # (the log is gone: nothing left to copy)
            if same:
                drop.append(src)
        if drop:
            for src in drop:
                del st["jobs"][src]
            _write_state(s, st)


def sync_later(s, log=print, wait=0.0):
    """sync() in a background thread (one at a time; a call during a sync makes it run once more).  wait: seconds to
    wait for it here (the end of a job: the copy is normally done before the operator can close the program)."""
    try:
        if not getattr(s, "log_share", True):
            return None
        def work():
            while True:
                with _work_lock:
                    if not _again[0]:
                        _worker[0] = None
                        return
                    _again[0] = False
                sync(s, log)
        with _work_lock:
            _again[0] = True
            th = _worker[0]
            if th is None:
                th = threading.Thread(target=work, daemon=True, name="logs to the share")
                _worker[0] = th
                th.start()
        if wait > 0:
            th.join(wait)
        return th
    except Exception:
        return None
