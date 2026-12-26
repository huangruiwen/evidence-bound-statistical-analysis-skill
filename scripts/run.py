#!/usr/bin/env python3
"""One-command orchestration: analyze -> report -> finalize contract -> independent verify."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def call(script, args):
    cmd = [sys.executable, str(Path(__file__).resolve().parent / script)] + args
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.stdout.strip():
        print("[%s] %s" % (script, p.stdout.strip()[:500]))
    if p.stderr.strip():
        print("[%s stderr] %s" % (script, p.stderr.strip()[:1000]), file=sys.stderr)
    return p.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--plan", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None)
    ap.add_argument("--policy", default=None)
    ap.add_argument("--auto", action="store_true",
                    help="discover inputs and emit a deterministic auto-approved plan before running")
    a = ap.parse_args()
    out = Path(a.out)
    work = Path(a.work or out.parent / "work")
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    case = Path(a.input) / "case.json"
    task = Path(a.input) / "task.md"
    if not task.is_file():
        task = Path("/input/task.md")
    plan_path = a.plan
    if a.auto or not plan_path:
        rc = call("inspect_case.py", ["--input", a.input, "--task", str(task),
                                      "--out", str(work), "--approve"])
        if rc != 0:
            return rc
        plan_path = str(work / "analysis_plan.json")
    rc = call("analyze.py", ["--input", a.input, "--plan", plan_path, "--out", a.out,
                             "--work", str(work)] + (["--policy", a.policy] if a.policy else []))
    if rc != 0:
        return rc
    call("report.py", ["--result", str(out / "result.json"), "--plan", plan_path,
                       "--out", str(out / "report.md")])
    call("finalize.py", ["--case", str(case), "--task", str(task), "--plan", plan_path, "--out", a.out])
    vrc = call("verify.py", ["--output", a.out, "--input", a.input, "--plan", plan_path])
    # rerun report/finalize with verification appended, then re-verify once
    call("report.py", ["--result", str(out / "result.json"), "--plan", plan_path,
                       "--verification", str(out / "verification.json"),
                       "--out", str(out / "report.md")])
    call("finalize.py", ["--case", str(case), "--task", str(task), "--plan", plan_path, "--out", a.out])
    vrc = call("verify.py", ["--output", a.out, "--input", a.input, "--plan", plan_path])
    return vrc


if __name__ == "__main__":
    raise SystemExit(main())
