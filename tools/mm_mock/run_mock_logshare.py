"""Every job's log reaches the log folder on the share, however the job ended (logshare.py).

2026-12-29 (Naz): scans "stopped after a few pictures", and nothing of them was on the share: a job's log was copied
there only with its run's results.  Checked here, on the simulator, the "share" a folder next to the local one:

  1. a job that stops in its set-up (a lost stage: no run, no results folder): its log and its problems are in
     <share>/<PC>/jobs/<month>/, problems_log.txt in <share>/<PC>/;
  2. a log that grew after it was copied (a background export's lines) is written again, over the same file; the
     run's analysis log is copied next to it; nothing is copied twice when nothing changed;
  3. the share not reachable at the end of the job: nothing raises, one line is logged, and the log is copied by the
     next sync (the next job's end, the program's start);
  4. a job the program never ended (a crash: only the log's registration is left): copied by the start's sync;
  5. tokens that look like GitHub / Slack ones are blanked out; a long log keeps its end;
  6. on the simulator nothing is copied unless a test asks for it (log_share_simulator); log_share false: nothing;
  7. log_share_dir whose parent folder is missing, and no network results folder: no place, nothing copied.

    python tools/mm_mock/run_mock_logshare.py
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from flakeid.scope import logshare as LS  # noqa: E402
from flakeid.scope.mock import MockCore  # noqa: E402
from flakeid.scope.scan import Scanner, Stop  # noqa: E402
from flakeid.scope.settings import load  # noqa: E402
from flakeid.scope.ui import AutoUI  # noqa: E402

LIMITS = [116.4, 69242.6, 762.8, 51071.8]
LOST = (10306.9, -11886.5)
OUT = ROOT / "tools" / "mm_mock" / "out" / "logshare"
fails = []


def check(name, ok, detail=""):
    print(("  ok    " if ok else "  FAIL  ") + name + (f"   [{detail}]" if detail and not ok else ""))
    if not ok:
        fails.append(name)


class UI(AutoUI):
    def __init__(self, core):
        super().__init__(core, analysis=False)

    def message(self, title, msg):
        pass


def scanner(local, share, xy=LOST, **over):
    local.mkdir(parents=True, exist_ok=True)
    (local / "stage_limits.json").write_text(json.dumps({"XY": LIMITS}))
    core = MockCore(1.09, x0=xy[0], y0=xy[1])
    kw = dict(local_root=str(local), z_settle_ms=0.0, verbose=False, log_share_dir=str(share), log_upload=False)
    kw.update(over)
    s = load(None, **kw)
    sc = Scanner(core, s, UI(core))
    sc.xy = core.getXYStageDevice()
    return sc


def job_files(share):
    return sorted(p for p in share.rglob("*") if p.is_file() and "jobs" in p.parts)


def lost_stage_job(local, share, **over):
    """A job as the window's job loop runs it: run(), then end_early() and the log's copy, whatever happened."""
    sc = scanner(local, share, **over)
    said = []
    try:
        sc.stage_self_test()
    except Stop:
        pass
    finally:
        sc.end_early(False)
        LS.sync(sc.s, log=lambda m: (said.append(m), sc.say(m)))
    return sc, said


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    pc = LS.pc_name()

    print("1. a job that stops in its set-up")
    local, share = OUT / "a" / "FlakeScans", OUT / "a" / "share" / "Autoscanner logs"
    share.parent.mkdir(parents=True)
    sc, said = lost_stage_job(local, share, log_share_simulator=True)
    jf = job_files(share)
    logs = [p for p in jf if p.name.endswith("_log.txt")]
    probs = [p for p in jf if p.name.endswith("_problems.txt")]
    check("the job's log is on the share", len(logs) == 1, str(jf))
    check("... under <PC>/jobs/<month>/", bool(logs) and logs[0].parent == share / pc / "jobs" / time.strftime("%Y-%m"))
    check("... with the reason the job stopped", bool(logs) and "lost its position" in logs[0].read_text(encoding="utf-8"))
    check("the job's problems file is next to it", len(probs) == 1 and probs[0].parent == logs[0].parent, str(jf))
    check("problems_log.txt is in <PC>/", (share / pc / "problems_log.txt").is_file()
          and "lost its position" in (share / pc / "problems_log.txt").read_text(encoding="utf-8"))
    check("the log says where it was copied", any("copied to" in m for m in said), str(said))
    same = bool(logs) and logs[0].read_text(encoding="utf-8") == Path(sc.log_path).read_text(encoding="utf-8")
    check("the copy is the whole log, its last line too", same)

    print("2. a log that grows; the analysis log; nothing twice")
    n0 = LS.sync(sc.s, log=lambda m: None)
    check("nothing is copied when nothing changed", n0 == 0, str(n0))
    sc.say("[run] analysis finished (exit 0)")
    alog = local / "results" / "analysis_log.txt"
    alog.parent.mkdir(parents=True, exist_ok=True)
    alog.write_text("analysis: 3 chips\n", encoding="utf-8")
    LS.add_file(sc.s, sc.log_path, alog)
    n1 = LS.sync(sc.s, log=lambda m: None)
    jf2 = job_files(share)
    logs2 = [p for p in jf2 if p.name.endswith("_log.txt") and "analysis" not in p.name]
    check("the grown log is written again over the same file", len(logs2) == 1 and logs2[0] == logs[0]
          and "analysis finished" in logs2[0].read_text(encoding="utf-8"), str(jf2))
    check("the analysis log is copied next to it", any(p.name.endswith("analysis_log.txt") and p.parent == logs[0].parent for p in jf2), str(jf2))
    check("no .part file is left", not any(p.name.endswith(".part") for p in share.rglob("*")))
    check("a second sync copies nothing", n1 >= 2 and LS.sync(sc.s, log=lambda m: None) == 0, str(n1))

    print("3. the share not reachable at the end of the job")
    local, gone = OUT / "b" / "FlakeScans", OUT / "b" / "share_not_there" / "Autoscanner logs"
    try:
        sc, said = lost_stage_job(local, gone, log_share_simulator=True)
        check("nothing raises", True)
    except Exception as e:
        check("nothing raises", False, repr(e))
    check("one line says it was not copied", sum("not copied to the share" in m for m in said) == 1, str(said))
    check("nothing was written", not gone.exists())
    gone.parent.mkdir(parents=True)                       # (the share is back)
    n = LS.sync(sc.s, log=lambda m: None)
    check("the next sync copies the job's log", n >= 2 and len([p for p in job_files(gone) if p.name.endswith("_log.txt")]) == 1, f"{n} {job_files(gone)}")

    print("4. a job the program never ended (a crash)")
    local, share = OUT / "c" / "FlakeScans", OUT / "c" / "share" / "Autoscanner logs"
    share.parent.mkdir(parents=True)
    sc = scanner(local, share, log_share_simulator=True)
    sc.open_log(local / "crashrun_log.txt")
    sc.say("ERROR: something went wrong, then the program was gone")
    sc.logf.flush()
    check("nothing on the share yet", not share.exists())
    s2 = load(None, local_root=str(local), log_share_dir=str(share))          # (the next start: new settings object)
    n = LS.sync(s2, log=lambda m: None)
    logs = [p for p in job_files(share) if p.name.endswith("crashrun_log.txt")]
    check("the start's sync copies it", n >= 1 and len(logs) == 1 and "the program was gone" in logs[0].read_text(encoding="utf-8"), f"{n} {job_files(share)}")
    check("its name starts with the job's date, time and kind", bool(logs) and logs[0].name[:9] == time.strftime("%Y%m%d_") and "_multi_" in logs[0].name,
          logs[0].name if logs else "")

    print("5. tokens blanked out; a long log keeps its end")
    sc.say("token ghp_" + "A1b2C3d4E5f6G7h8I9j0" + " and xoxb-" + "1234567890-abcdefgh")
    old_max, LS.JOB_MAX_BYTES = LS.JOB_MAX_BYTES, 400
    try:
        sc.say("x" * 2000)
        sc.say("THE LAST LINE")
        sc.logf.flush()
        LS.sync(s2, log=lambda m: None)
    finally:
        LS.JOB_MAX_BYTES = old_max
    txt = logs[0].read_text(encoding="utf-8") if logs else ""
    check("a long log keeps its end", "THE LAST LINE" in txt and "left out" in txt and len(txt) < 600, str(len(txt)))
    LS.sync(s2, log=lambda m: None)
    sc.say("one more line")
    sc.logf.flush()
    LS.sync(s2, log=lambda m: None)
    txt = logs[0].read_text(encoding="utf-8") if logs else ""
    check("tokens are blanked out", "ghp_[removed]" in txt and "xoxb-[removed]" in txt and "A1b2C3d4" not in txt and "abcdefgh" not in txt)

    print("6. the simulator, and log_share false")
    local, share = OUT / "d" / "FlakeScans", OUT / "d" / "share" / "Autoscanner logs"
    share.parent.mkdir(parents=True)
    sc, said = lost_stage_job(local, share)
    check("on the simulator nothing is copied by default", not share.exists() and not sc.s.log_share)
    local, share = OUT / "e" / "FlakeScans", OUT / "e" / "share" / "Autoscanner logs"
    share.parent.mkdir(parents=True)
    sc, said = lost_stage_job(local, share, log_share_simulator=True, log_share=False)
    check("log_share false: nothing is copied, nothing is said", not share.exists() and not said and LS.sync_later(sc.s) is None, str(said))

    print("7. where")
    s = load(None, local_root=str(OUT / "f" / "FlakeScans"), log_share_dir=str(OUT / "f" / "nowhere" / "logs"))
    check("no place: None", LS.share_dir(s) is None, str(LS.share_dir(s)))
    (OUT / "f" / "FlakeScans").mkdir(parents=True)
    (OUT / "f" / "FlakeScans" / "results_folder.json").write_text(json.dumps(dict(folder=str(OUT / "f" / "local_results" / "x" / "y"))))
    check("a local results folder is not used as the share", LS.share_dir(s) is None, str(LS.share_dir(s)))
    check("a UNC path counts as the share", LS.is_network(r"\\server\share\Microscope Images\me") and LS.is_network("//server/share/x"))
    check("a local path does not", not LS.is_network(str(OUT)))
    s = load(None, local_root=str(OUT / "f" / "FlakeScans"), log_share_dir=str(OUT / "f" / "logs here"))
    check("log_share_dir is used when the folder it is in exists", LS.share_dir(s) == OUT / "f" / "logs here", str(LS.share_dir(s)))

    print("8. in the background, with a wait")
    local, share = OUT / "g" / "FlakeScans", OUT / "g" / "share" / "Autoscanner logs"
    share.parent.mkdir(parents=True)
    sc = scanner(local, share, log_share_simulator=True)
    sc.open_log(local / "bg_run_1_log.txt")
    sc.say("a line")
    th = LS.sync_later(sc.s, log=sc.say, wait=10.0)
    check("sync_later with a wait: done on return", th is not None and not th.is_alive() and len(job_files(share)) == 1, str(job_files(share)))
    ths = [LS.sync_later(sc.s, log=lambda m: None) for _ in range(5)]
    for t in ths:
        if t is not None:
            t.join(10.0)
    time.sleep(0.2)
    check("several calls at once: still one file, nothing left running", len(job_files(share)) == 1 and LS._worker[0] is None, str(job_files(share)))

    print()
    print("RESULT:", "PASS" if not fails else f"FAIL ({len(fails)}: {'; '.join(fails)})")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
