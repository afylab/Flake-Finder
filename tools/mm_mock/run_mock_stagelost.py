"""A stage that has lost its position (not initialized in Oasis), a run with no chip scanned, and the problems log.

2026-12-24 and 12-28 (Naz, graph016_1 / graph017_1): the stage reported -11.9 mm in y where its travel starts at
0.8 mm.  The self-test passed, every chip failed "beyond the stage's travel" right after the Chips window, and the
Designer files window showed the empty run "not built".  Checked here, on the simulator (no pictures needed):

  1. the self-test stops at once, with the Initialize stage message, when the stage stands outside its known travel
     (the real positions and limits of those runs); it passes inside the travel, just outside it (within
     stage_lost_um), without known limits, and with stage_lost_um 0;
  2. a whole multi-piece job with the lost stage stops before any chip is scanned (no "FAILED" piece, no run file);
     a run whose chips all failed says so, with each chip's reason;
  3. designerbuild starts no build for a run folder without a chip's results (and does by hand / with results);
  4. every problem line of the job is in <local_root>/problems_log.txt and <run>_problems.txt, and the analysis log's
     problem lines are added (problems.harvest).

    python tools/mm_mock/run_mock_stagelost.py
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from flakeid.scope import designerbuild as DB  # noqa: E402
from flakeid.scope import problems  # noqa: E402
from flakeid.scope.mock import MockCore  # noqa: E402
from flakeid.scope.scan import STAGE_INIT_MSG, Scanner, Stop  # noqa: E402
from flakeid.scope.settings import load  # noqa: E402
from flakeid.scope.ui import AutoUI, status_line  # noqa: E402

LIMITS = [116.4, 69242.6, 762.8, 51071.8]               # the microscope's learned travel (those runs' logs)
LOST = (10306.9, -11886.5)                              # where the stage said it was, 2026-12-28
GOOD = (38302.3, 25594.4)                               # ... after Initialize stage, 2026-12-24


class UI(AutoUI):
    def __init__(self, core):
        super().__init__(core, analysis=False)
        self.messages = []

    def message(self, title, msg):
        self.messages.append((title, msg))


def scanner(out, xy, limits=LIMITS, **over):
    out.mkdir(parents=True, exist_ok=True)
    f = out / "stage_limits.json"
    if limits is None:
        if f.exists():
            f.unlink()
    else:
        f.write_text(json.dumps({"XY": limits}))
    core = MockCore(1.09, x0=xy[0], y0=xy[1])
    s = load(None, local_root=str(out), z_settle_ms=0.0, verbose=False, **over)
    ui = UI(core)
    sc = Scanner(core, s, ui)
    sc.xy = core.getXYStageDevice()
    return sc, core, ui


def self_test(out, xy, **kw):
    """-> (stopped with the Initialize stage message?, the message, did the stage move?)"""
    sc, core, ui = scanner(out, xy, **kw)
    moves = []
    real = core.setXYPosition
    core.setXYPosition = lambda *a: (moves.append(a[-2:]), real(*a))[1]
    try:
        sc.stage_self_test()
        return False, "", bool(moves)
    except Stop as e:
        return True, str(e), bool(moves)


def main():
    out = ROOT / "tools" / "mm_mock" / "out" / "stagelost"
    if out.exists():
        shutil.rmtree(out)
    ok = True

    def check(what, cond, more=""):
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {'ok  ' if cond else 'FAIL'} {what}" + (f"  ({more})" if more else ""))

    print("1. the stage self-test")
    stopped, msg, moved = self_test(out / "a", LOST)
    check("lost stage (10306.9, -11886.5): stopped", stopped)
    check("... with the Initialize stage message", STAGE_INIT_MSG in msg and "outside its own travel" in msg, msg.splitlines()[0][:110] if msg else "")
    check("... says 12.6 mm outside", "12.6 mm" in msg)
    check("... its first line is short (it becomes the window's status line)", 0 < len(msg.splitlines()[0]) <= 100, msg.splitlines()[0])
    check("status_line: the first line only, clipped; a short one as it is",
          status_line(msg) == msg.splitlines()[0] + " ..." and len(status_line("x" * 400)) <= 164 and status_line("short") == "short"
          and status_line("") == "")
    check("... before the stage moved", not moved)
    check("... the window's job loop shows no second message (\"self-test\" in the text)", "self-test" in msg)
    stopped, msg, moved = self_test(out / "b", (-5718.5, -11243.8))
    check("lost stage of 2026-12-24 (-5718.5, -11243.8): stopped", stopped and STAGE_INIT_MSG in msg)
    stopped, msg, moved = self_test(out / "c", GOOD)
    check("initialized stage (38302.3, 25594.4): passes, the stage moved", not stopped and moved, msg[:80])
    stopped, msg, moved = self_test(out / "d", (5000.0, 762.8 - 600.0))
    check("0.6 mm outside the remembered limit (within stage_lost_um): passes", not stopped, msg[:80])
    stopped, msg, moved = self_test(out / "e", LOST, limits=None)
    check("no limits known: passes", not stopped, msg[:80])
    stopped, msg, moved = self_test(out / "f", LOST, stage_lost_um=0.0)
    check("stage_lost_um 0: no check", not stopped, msg[:80])
    stopped, msg, moved = self_test(out / "g", LOST, limits=None, stage_limits_um=LIMITS)
    check("limits from the settings (stage_limits_um): stopped", stopped and STAGE_INIT_MSG in msg)
    stopped, msg, moved = self_test(out / "h", (30000.0, 60000.0), limits=[None, None, None, 51071.8])
    check("only one limit known, 8.9 mm beyond it: stopped", stopped and "8.9 mm" in msg, msg[:80])

    print("2. a whole multi-piece job with the lost stage")
    root = out / "job"
    sc, core, ui = scanner(root, LOST, mode="multi", name="graph017_1_", out_dir=str(root), copy_results_to="",
                           piece_centers=[[LOST[0], LOST[1], 545.0]])
    err = None
    try:
        sc.run()
    except Stop as e:
        err = str(e)
    except Exception as e:                               # (anything else: the job did not get to the stage check)
        err = f"{type(e).__name__}: {e}"
    check("the job stops with the Initialize stage message", bool(err) and STAGE_INIT_MSG in err and "outside its own travel" in err,
          (err or "no error")[:140])
    check("... shown to the operator once", len([m for m in ui.messages if STAGE_INIT_MSG in m[1]]) == 1, f"{len(ui.messages)} messages")
    sc.end_early(False)                                  # (as the window's job loop does after every job)
    logs = sorted(root.glob("jobs_without_run/*_log.txt"))
    text = "\n".join(p.read_text(encoding="utf-8") for p in logs)
    check("... what it said is kept (jobs_without_run/<time>_multi_log.txt)", len(logs) == 1 and "outside its own travel" in text
          and "chip scan (flakeid.scope" in text, ", ".join(p.name for p in logs))
    check("... no chip was started (no FAILED piece, no run file)", "FAILED" not in text and not list(root.glob("*_run_*.json")))
    sc2, _, _ = scanner(out / "quiet", GOOD)
    sc2.say("  a job cancelled in the set-up")
    sc2.end_early(False)
    check("a job that ends in the set-up without a problem leaves no file", not (out / "quiet" / "jobs_without_run").exists())

    print("2b. a run in which no chip could be scanned (each one out of the stage's reach)")
    none = out / "none"
    sc3, _, _ = scanner(none, GOOD, mode="multi", name="x", operator_sound=False, copy_results_to="")
    sc3.open_log(none / "x_run_1_log.txt")
    sc3.run_dir, sc3.manifest = str(none), None
    sc3.pieces = [dict(name="x_1", state="failed", why="beyond the stage's travel: 1.0, 99999.0 is beyond the stage's travel")]
    jobs = sc3.targets_jobs()
    said3 = (none / "x_run_1_log.txt").read_text(encoding="utf-8")
    check("the log says that no piece was scanned, and why", jobs == [] and "NO piece was scanned (x_1: beyond the stage's travel" in said3)
    (none / "results").mkdir()
    (none / "results" / "analysis_log.txt").write_text("run file x_run_1.json\nx_1: scan failed, skipped\nall 1 pieces analysed\n")
    sc3.analysis_out = str(none / "results")
    sc3.upload()                                         # (no share here: only what comes before the copy)
    sc3.upload()
    prob3 = (none / "x_run_1_problems.txt").read_text(encoding="utf-8") if (none / "x_run_1_problems.txt").is_file() else ""
    check("x_run_1_problems.txt: the scan's line and the analysis' line, once each",
          prob3.count("NO piece was scanned") == 1 and prob3.count("analysis: x_1: scan failed, skipped") == 1, f"{len(prob3.splitlines())} lines")

    print("3. designer files of a run without results")
    said = []
    DB.CONFIG.update(on=True, dir=str(out / "no_designer_here"), log=said.append)
    empty = out / "share" / "graph017_1__run_1"
    for d in ("afm_scans", "afm_pgm", "flakes_updated", "designer"):
        (empty / d).mkdir(parents=True)
    (empty / "copy_done.json").write_text("{}")
    (empty / "graph017_1__run_1.json").write_text("{}")
    check("empty run: has_pieces False", not DB.has_pieces(empty))
    p = DB.start(empty)
    check("... no build started, said why", p is None and said and "nothing to build" in said[-1], said[-1] if said else "")
    said.clear()
    DB.start(empty, by_hand=True)
    check("... by hand: the build is tried (here: no designer on this PC)", said and "nothing to build" not in said[-1], said[-1][:90] if said else "")
    full = out / "share" / "graph_016_2__run_1"
    (full / "graph_016_2__1" / "data").mkdir(parents=True)
    (full / "graph_016_2__1" / "index.html").write_text("<html>")
    check("run with a chip's viewer: has_pieces True", DB.has_pieces(full))
    old = out / "share" / "old_layout_run_1"
    (old / "results" / "chip_1" / "chip_1_viewer").mkdir(parents=True)
    (old / "results" / "chip_1" / "chip_1_viewer" / "index.html").write_text("<html>")
    check("older layout (results/<chip>/<chip>_viewer): has_pieces True", DB.has_pieces(old))
    said.clear()
    DB.start(full)
    check("... its build is tried", said and "nothing to build" not in said[-1], said[-1][:90] if said else "")

    print("4. the problems log")
    plog = root / problems.NAME
    ptxt = plog.read_text(encoding="utf-8") if plog.is_file() else ""
    check("problems_log.txt has the job's stop", "outside its own travel" in ptxt and "ERROR" in ptxt, f"{len(ptxt.splitlines())} lines")
    runp = [problems.run_file(p) for p in logs]
    check("<run>_problems.txt next to the run's log has it too", any(q.is_file() and "outside its own travel" in q.read_text(encoding="utf-8") for q in runp),
          ", ".join(q.name for q in runp))
    first = ptxt.splitlines()[0] if ptxt else ""
    check("each entry: date, PC, version, run", first[:2] == "20" and "py-" in first, first[:120])
    ana = out / "analysis_log.txt"
    ana.write_text("waiting for a run file\ngraph017_1__1: scan failed, skipped\nall 1 pieces analysed\nTraceback (most recent call last):\n"
                   "  File \"x.py\", line 1, in f\n    g()\nValueError: no tiles\nend\n")
    before = len(ptxt.splitlines())
    n = problems.harvest(ana, run="graph017_1__run_1", local_root=str(root), run_path=root / "graph017_1__run_1_problems.txt")
    after = plog.read_text(encoding="utf-8")
    check("analysis log: 2 problems harvested (the skipped chip, the traceback with its error)",
          n == 2 and "scan failed, skipped" in after and "ValueError: no tiles" in after and "all 1 pieces analysed" not in after,
          f"{n} recorded, {len(after.splitlines()) - before} lines added")
    for line, want in (("  stage self-test passed (readout follows +100.0 um moves in X and Y)", False),
                       ("  piece graph017_1__1 FAILED: beyond the stage's travel: ...", True),
                       ("ERROR: stage did not arrive: sent 1, 2 but it reports 3, 4", True),
                       ("  100x flakes: 10 in a short path: 64.3 mm of stage travel", False),
                       ("  designer files of x NOT built: no vdW Stack Designer on this PC", True),
                       ("  WARNING: copying the results to Z: failed: [WinError 53]", True),
                       ("==== scans finished: 4 of 4 pieces scanned; target lists ready for 2", False)):
        check(f"is_problem {want}: {line.strip()[:60]}", problems.is_problem(line) == want)
    print("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
