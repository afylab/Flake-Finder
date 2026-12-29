"""The IR (stacking-domain) pictures when the focus moved after the 100x pictures, on the simulated microscope.

2026-12-29 (Naz, EO-G017-1-_run_1): the focus moved eight times during the 100x imaging (FOCUS JUMPs, one of -509 um:
the coarse knob); the IR pictures were then taken at the heights of the 100x pictures of before: all 89 blank.  The
first IR flake's sweep gave a chance "focus" (peak / ends 1.04), so the operator was never asked.  Checked here, with
flakes drawn for the test (no demo pictures needed) and the simulator's IR camera:

  A. focus jumps found at 100x after a chip's pictures are added to its flakes' heights: every IR picture focused, no
     question;
  B. the focus moved without the scan knowing (e.g. while the IR objective was put in): the first IR flake has no
     focus, the operator focuses it by hand, the others follow from it;
  C. it moves in the middle of the IR pictures (after a first focus): three flakes in a row without a focus, then the
     operator is asked (domain_fail_ask), and the flakes after that are focused again;
  D. domain_fail_ask 0: as before this change (no question in case C; the end of the log warns).

    python tools/mm_mock/run_mock_irfocus.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from flakeid.scope.mock import MockCore  # noqa: E402
from flakeid.scope.scan import Scanner  # noqa: E402
from flakeid.scope.settings import load  # noqa: E402
from flakeid.scope.ui import AutoUI  # noqa: E402

N_FLAKES = 8                                             # 4 on each of two chips
STEP = 400.0                                             # um between flakes


def flake_picture(seed):
    """A 100x-like picture: a substrate with a few polygons (flakes) with sharp edges and some specks."""
    rng = np.random.default_rng(seed)
    im = np.full((1038, 1376, 3), (150, 110, 160), np.uint8)
    for _ in range(7):
        c = rng.uniform((150, 150), (1226, 888))
        ang = np.sort(rng.uniform(0, 2 * np.pi, rng.integers(5, 9)))
        r = rng.uniform(60, 260, len(ang))
        pts = np.stack([c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)], 1).astype(np.int32)
        col = tuple(int(v) for v in rng.integers(40, 230, 3))
        cv2.fillPoly(im, [pts], col)
    for _ in range(60):
        cv2.circle(im, tuple(int(v) for v in rng.uniform((0, 0), (1376, 1038))), int(rng.integers(1, 4)), (20, 20, 20), -1)
    return im


class UI(AutoUI):
    def __init__(self, core):
        super().__init__(core, analysis=False)
        self.asked = []

    def ask_focus(self, scanner, title, what, timeout=None, **kw):
        self.asked.append(what)
        return super().ask_focus(scanner, title, what, timeout, **kw)


def scenario(out, name, jump_known=0.0, moved_before_ir=0.0, moved_during_ir=0.0, fail_ask=3):
    """-> dict(rows, asked, log).  jump_known: the focus moves by this (um) between the two chips' 100x pictures and
    the 100x imaging finds it (a FOCUS JUMP).  moved_before_ir: it moves before the IR pictures, not known to the scan.
    moved_during_ir: it moves after the first IR picture."""
    d = out / name
    d.mkdir(parents=True)
    core = MockCore(1.09, x0=50000.0, y0=20000.0)
    core.focus_noise = 0.0
    core.patch_um_per_px = 1.0894 / 9.54
    for k in range(N_FLAKES):
        core.add_patch(cv2.cvtColor(flake_picture(k), cv2.COLOR_BGR2RGB), 50000.0 + STEP * k, 20000.0)
    core.mockObjective(100)
    s = load(None, mode="multi", name="ir", local_root=str(d), out_dir=str(d), domain_camera="DomainCam", domain_imaging="yes",
             z_settle_ms=0.0, verbose=False, domain_frames=2, operator_sound=False, copy_results_to="", domain_fail_ask=fail_ask,
             domain_xy_offset_um=(float(core.offD[0] - core.off100[0]), float(core.offD[1] - core.off100[1])),
             max_dz_um=5000.0)
    ui = UI(core)
    sc = Scanner(core, s, ui)
    sc.setup_devices()
    sc.open_log(d / "ir_run_1_log.txt")
    sc.pieces = [dict(name="chip_1", material="graphite"), dict(name="chip_2", material="graphite")]
    sc.manifest = None
    sc.domain_list, sc.mosaic_s, sc.mosaic_over = [], {"100x": 0.0, "IR": 0.0}, set()
    sc.domain_min_nm = 0.0

    # the "100x imaging": each flake's stage position and focus, as image_flake records them
    zs = []
    for k in range(N_FLAKES):
        if k == N_FLAKES // 2 and jump_known:
            core.setXYPosition("XY", 50000.0 + core.off100[0], 20000.0 + core.off100[1]); core.mockFocus(); z_before = sc.z_read()
            core.z0 += jump_known
            core.mockFocus()
            sc.focus_jumps.append(dict(time="12:00:00", piece="chip_2", label="F005", jump=sc.z_read() - z_before, off_before=0.0, off_after=0.0))
        x, y = 50000.0 + STEP * k + core.off100[0], 20000.0 + core.off100[1]
        core.setXYPosition("XY", x, y)
        core.mockFocus()
        z = sc.z_read()
        zs.append(z)
        sc.domain_list.append(dict(q=(x, y, z, 5.0), label=f"{k + 1:02d}_F{k + 1:03d}_5nm", piece="chip_1" if k < N_FLAKES // 2 else "chip_2",
                                   dir=str(d), how="auto", poly=None, tilt=None, nj=len(sc.focus_jumps)))
    # the IR focus offset as a calibration would have found it (domain - 100x, in the scan's Z)
    core.setXYPosition("XY", 50000.0 + core.off100[0], 20000.0 + core.off100[1])
    core.mockObjective(100); core.mockFocus(); z100 = sc.z_read()
    core.mockDomain(); core.setXYPosition("XY", 50000.0 + core.offD[0], 20000.0 + core.offD[1]); core.mockFocus(); zD = sc.z_read()
    s.domain_focus_offset_um = float(zD - z100)
    core.mockObjective(100)
    core.z0 += moved_before_ir
    if moved_during_ir:
        saved, real = [0], sc.save_image

        def save(path, img, meta=None, *a, **kw):
            r = real(path, img, meta, *a, **kw)
            saved[0] += 1
            if saved[0] == 1:
                core.z0 += moved_during_ir
            return r
        sc.save_image = save
    sc._image_domains()
    # how far from the true IR focus was each picture taken?
    import csv
    rows = []
    for piece in ("chip_1", "chip_2"):
        f = d / f"{piece}_domains" / f"{piece}_domains_index.csv"
        if f.is_file():
            rows += list(csv.DictReader(open(f, newline="")))
    core.mockDomain()
    for r in rows:
        k = int(r["order"]) - 1
        core.setXYPosition("XY", 50000.0 + STEP * k + core.offD[0], 20000.0 + core.offD[1])
        core.mockFocus()
        r["err"] = float(r["z_um"]) - sc.z_read()
    return dict(rows=rows, asked=ui.asked, log=(d / "ir_run_1_log.txt").read_text(encoding="utf-8"), d=d)


def main():
    out = ROOT / "tools" / "mm_mock" / "out" / "irfocus"
    if out.exists():
        shutil.rmtree(out)
    ok = True

    def check(what, cond, more=""):
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {'ok  ' if cond else 'FAIL'} {what}" + (f"  ({more})" if more else ""))

    def summary(r):
        return ", ".join(f"{x['focus'][:4]} {x['err']:+.1f}" for x in r["rows"])

    TOL = 1.5                                            # um from the true IR focus (its depth of field is several um)
    print("0. nothing moved (as every run before)")
    r = scenario(out, "still")
    check("8 IR pictures, all focused by the autofocus, no question", len(r["rows"]) == 8 and all(x["focus"] == "auto" and abs(x["err"]) <= TOL
          for x in r["rows"]) and not r["asked"], summary(r))

    print("A. a focus jump of -300 um found at 100x after the first chip's pictures")
    r = scenario(out, "jump_known", jump_known=-300.0)
    check("the first chip's IR pictures are looked for 300 um from their 100x heights", "the focus moved by" in r["log"] and "chip_1" in r["log"])
    check("8 IR pictures, all focused by the autofocus, no question", len(r["rows"]) == 8 and all(x["focus"] == "auto" and abs(x["err"]) <= TOL
          for x in r["rows"]) and not r["asked"], summary(r))

    print("B. the focus moved by -200 um before the IR pictures, not known to the scan")
    r = scenario(out, "moved_before", moved_before_ir=-200.0)
    check("the operator is asked once (the first flake), then every picture is in focus", len(r["asked"]) == 1 and len(r["rows"]) == 8
          and all(abs(x["err"]) <= TOL for x in r["rows"]) and r["rows"][0]["focus"] == "manual", summary(r))

    print("C. the focus moves by -200 um after the first IR picture (2026-12-29: a first \"focus\", then nothing)")
    r = scenario(out, "moved_during", moved_during_ir=-200.0)
    foc = [x["focus"] for x in r["rows"]]
    check("flakes 2 and 3 have no focus, at the third in a row the operator is asked", foc[:4] == ["auto", "predicted", "predicted", "manual"]
          and len(r["asked"]) == 1 and "in a row" in r["asked"][0], summary(r))
    check("the flakes after it are focused by the autofocus again", all(x["focus"] == "auto" and abs(x["err"]) <= TOL for x in r["rows"][4:]))
    check("the log says so", "3 IR flakes in a row without a focus" in r["log"] and "1 by hand after a row without a focus" in r["log"])
    from flakeid.scope import problems
    pf = problems.run_file(r["d"] / "ir_run_1_log.txt")
    check("... and the run's problems file", pf.is_file() and "in a row without a focus" in pf.read_text(encoding="utf-8"))

    print("D. the same with domain_fail_ask 0 (as before this change)")
    r = scenario(out, "moved_during_noask", moved_during_ir=-200.0, fail_ask=0)
    check("no question; the pictures after the first are not in focus", not r["asked"] and all(x["focus"] == "predicted" for x in r["rows"][1:])
          and all(abs(x["err"]) > 50 for x in r["rows"][1:]), summary(r))
    check("the end of the log warns that most IR pictures are not focused", "WARNING: only 1 of the 8 IR pictures were focused" in r["log"])
    print("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
