"""Every problem of the scan program in one place (Avram, 2026-12-28), so a run that went wrong can be diagnosed without
reading its whole log: each line the program logs that reports a problem (an error, a failed or skipped chip, a stage
or focus limit, a build that failed, an exception nobody caught) is also written, with the date, the PC, the program's
version and the run, to

  <local_root>/problems_log.txt          every run on this PC, the newest at the end (C:/FlakeScans/problems_log.txt)
  <run>_problems.txt                     next to the run's log: copied to the run's folder on the share with it
                                         (only made when the run had a problem)

and what is new in problems_log.txt goes to the logs repository with the other logs (logupload.py).

What counts as a problem: MARKS below, on the lines of Scanner.say (the run's log), the analysis' log
(analysis_log.txt, read when it ends: harvest), the designer builds started here (designerbuild) and exceptions that
reach the top of a thread, of the program or of a window's callback (install).  Nothing here ever raises or stops a
scan: a problem that cannot be written is dropped.
"""
from __future__ import annotations

import os
import re
import socket
import sys
import threading
import time
from pathlib import Path

NAME = "problems_log.txt"
MAX_CHARS = 6000                                     # (of one entry: a traceback's end is what matters)
MARKS = re.compile(r"ERROR|FAILED|WARNING|FOCUS JUMP|Traceback \(most recent|\b[Ff]ailed\b|\bstopped: |\bNOT \b|\bNO \b|did not arrive|"
                   r"not readable|timed out|\bcould not\b|\bnot copied\b|\bnot sent\b|beyond the stage's travel|"
                   r"travel ends at|drive stops|\b[Cc]rash|Error: |Exception: ")
NOT_MARKS = re.compile(r"self-test passed")           # (lines that match by a word but report nothing wrong)
STATE = dict(root="", version="")
_lock = threading.Lock()


def configure(local_root=None, version=None):
    """Where problems_log.txt is (the scan settings' local_root) and the program's version (in every entry)."""
    if local_root:
        STATE["root"] = str(local_root)
    if version:
        STATE["version"] = str(version)


def is_problem(msg):
    try:
        return bool(MARKS.search(msg)) and not NOT_MARKS.search(msg)
    except Exception:
        return False


def log_file(local_root=None):
    return Path(local_root or STATE["root"] or "C:/FlakeScans") / NAME


def run_file(log_path):
    """<run>_problems.txt for the run's log <run>_log.txt (in the same folder)."""
    p = Path(log_path)
    return p.with_name(re.sub(r"_log$", "", p.stem) + "_problems.txt")


def _pc():
    return os.environ.get("COMPUTERNAME") or socket.gethostname() or "pc"


def _append(path, text):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(str(path), "a", encoding="utf-8") as fh:
            fh.write(text)
        return True
    except Exception:
        return False


def record(msg, run="", source="scan", local_root=None, run_path=None, when=None):
    """One problem: appended to <local_root>/problems_log.txt and, with run_path, to the run's own problems file."""
    try:
        msg = str(msg).strip("\n")
        if len(msg) > MAX_CHARS:
            msg = "[...] " + msg[-MAX_CHARS:]
        lines = msg.splitlines() or [""]
        t = when or time.strftime("%Y-%m-%d %H:%M:%S")
        body = lines[0].strip() + "".join("\n      " + ln for ln in lines[1:])
        with _lock:
            _append(log_file(local_root), f"{t}  {_pc()}  {STATE['version'] or '?'}  {run or '-'}  {source}: {body}\n")
            if run_path:
                _append(run_path, f"{t}  {source}: {body}\n")
    except Exception:
        pass


def harvest(path, run="", source="analysis", local_root=None, run_path=None):
    """The problem lines of another program's log (the analysis' analysis_log.txt, a designer build's log), each with
    the lines of a traceback that follow it.  Returns how many were recorded."""
    try:
        with open(str(path), encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except Exception:
        return 0
    n, i = 0, 0
    while i < len(lines):
        ln = lines[i]
        if is_problem(ln):
            j = i + 1
            if "Traceback (most recent" in ln:           # (its frames and the error's own line)
                while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                    j += 1
                j = min(j + 1, len(lines))
            record("\n".join(lines[i:j]), run=run, source=source, local_root=local_root, run_path=run_path)
            n += 1
            i = j
        else:
            i += 1
    return n


def install(tk_root=None):
    """Exceptions nobody caught (the program's, a thread's, a window callback's) are recorded too, then handled as
    before (printed to the console log)."""
    import traceback

    def text(tp, e, tb):
        return "".join(traceback.format_exception(tp, e, tb))
    if not getattr(sys.excepthook, "_flakeid_problems", False):
        old = sys.excepthook

        def hook(tp, e, tb):
            if not issubclass(tp, (KeyboardInterrupt, SystemExit)):
                record("uncaught exception\n" + text(tp, e, tb), source="program")
            old(tp, e, tb)
        hook._flakeid_problems = True
        sys.excepthook = hook
    if hasattr(threading, "excepthook") and not getattr(threading.excepthook, "_flakeid_problems", False):
        old_t = threading.excepthook

        def thook(a):
            if a.exc_type is not SystemExit:
                record(f"uncaught exception in thread {getattr(a.thread, 'name', '?')}\n"
                       + text(a.exc_type, a.exc_value, a.exc_traceback), source="program")
            old_t(a)
        thook._flakeid_problems = True
        threading.excepthook = thook
    if tk_root is not None:
        old_tk = tk_root.report_callback_exception

        def tkhook(tp, e, tb):
            record("uncaught exception in a window callback\n" + text(tp, e, tb), source="window")
            old_tk(tp, e, tb)
        tk_root.report_callback_exception = tkhook
