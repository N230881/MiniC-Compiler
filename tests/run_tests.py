#!/usr/bin/env python3
"""MiniC compiler test runner.

Builds the compiler from the repository's *.c files into a temporary
directory, runs every case in tests/expected/*.json, then runs a seeded
differential test against the system C compiler.

    python tests/run_tests.py                 # full suite (same command as CI)
    python tests/run_tests.py -k optimizer    # only cases whose name/category match
    python tests/run_tests.py --sanitize      # AddressSanitizer + UBSan build
    python tests/run_tests.py --show tests/cases/loop_for.mc   # inspect one program

Exit status: 0 only if the build succeeds, at least one case runs, no case
fails, and the differential test has no mismatches. 1 means a test failed;
2 means the test setup itself is broken (missing compiler, bad fixture, ...).
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional

sys.dont_write_bytecode = True

from minic_harness import tac  # noqa: E402
from minic_harness.cases import Case, FixtureError, Outcome, check, discover  # noqa: E402
from minic_harness.compiler import (  # noqa: E402
    DEFAULT_CFLAGS, SANITIZER_CFLAGS, HarnessError, build_compiler, find_c_compiler,
    parse_sections, python_version_ok, run_compiler, sanitizer_env,
)
from minic_harness.differential import run_differential  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build MiniC and run its automated tests.")
    p.add_argument("-k", dest="filter", help="only run cases whose name or category contains this text")
    p.add_argument("-v", "--verbose", action="store_true", help="print stdout/stderr of failing cases")
    p.add_argument("--list", action="store_true", help="list cases and exit")
    p.add_argument("--cc", help="C compiler to use (default: $CC, gcc, cc or clang)")
    p.add_argument("--cflags", help=f"build flags (default: {' '.join(DEFAULT_CFLAGS)})")
    p.add_argument("--compiler", type=Path, help="test an already-built minicompiler instead of building")
    p.add_argument("--sanitize", action="store_true", help="build with -fsanitize=address,undefined")
    p.add_argument("--timeout", type=float, default=5.0, help="seconds allowed per compiler run (default 5)")
    p.add_argument("--differential", type=int, default=200, metavar="N",
                   help="random programs to compare against the C compiler (default 200, 0 to skip)")
    p.add_argument("--seed", type=int, default=2026, help="seed for the differential test (default 2026)")
    p.add_argument("--json-report", type=Path, help="write machine-readable results to this file")
    p.add_argument("--show", type=Path, metavar="FILE.mc",
                   help="run one program and print each section plus reference checks (no assertions)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    if not python_version_ok():
        print("Python 3.8 or newer is required.")
        return 2
    args = parse_args(argv)
    try:
        cases = discover(ROOT)
    except FixtureError as exc:
        print(f"SETUP ERROR: {exc}")
        return 2
    if args.filter:
        f = args.filter.lower()
        cases = [c for c in cases if f in c.name.lower() or f in c.category.lower()]
    if args.list:
        for c in cases:
            print(f"{c.name:34} {c.category:14} {c.kind:15} {c.data['description']}")
        return 0
    if not cases and not args.show:
        print("SETUP ERROR: no test cases selected")
        return 2

    try:
        cc = find_c_compiler(args.cc)
    except HarnessError as exc:
        print(f"SETUP ERROR: {exc}")
        return 2

    with tempfile.TemporaryDirectory(prefix="minic-build-") as tmp:
        if args.compiler:
            binary = args.compiler.resolve()
            if not binary.is_file():
                print(f"SETUP ERROR: {binary} does not exist")
                return 2
            print(f"Using prebuilt compiler: {binary}")
        else:
            if args.cflags is not None:
                cflags = shlex.split(args.cflags)
            else:
                cflags = list(SANITIZER_CFLAGS if args.sanitize else DEFAULT_CFLAGS)
            try:
                build = build_compiler(ROOT, Path(tmp), cc, cflags)
            except HarnessError as exc:
                print(f"SETUP ERROR: {exc}")
                return 2
            print("BUILD:", " ".join(Path(a).name if a.endswith(".c") else a for a in build.command))
            if not build.ok:
                print("FAIL: build\n" + build.stdout + build.stderr)
                return 1
            for w in build.warnings:
                print("  warning:", w.split("warning:", 1)[1].strip())
            print(f"PASS: build ({len(build.warnings)} warning(s))")
            binary = build.binary

        env = sanitizer_env() if args.sanitize else None
        if args.show:
            return show(binary, args.show, args.timeout, env)
        return run_suite(cases, binary, cc, args, env)


def run_suite(cases: List[Case], binary: Path, cc: str, args: argparse.Namespace, env) -> int:
    started = time.monotonic()
    outcomes: List[Outcome] = []
    print(f"\nRunning {len(cases)} case(s)\n")
    for case in cases:
        timeout = case.timeout if case.timeout else args.timeout
        run = run_compiler(binary, case.source_path, timeout, env)
        outcome = check(case, run, args.sanitize)
        outcomes.append(outcome)
        extra = ""
        if outcome.status in ("XFAIL", "XPASS"):
            extra = f"  [known issue: {case.known_issue['reason']}]"
        print(f"{outcome.status:5}  {case.name:34} {case.category}{extra}")
        if outcome.status in ("FAIL", "XPASS") or (args.verbose and outcome.status == "XFAIL"):
            for msg in outcome.failures:
                print("         - " + msg.replace("\n", "\n           "))
            if outcome.status == "XPASS":
                print("         - this known issue now behaves as expected: remove 'known_issue' from "
                      f"{case.fixture_path.name}")
            if args.verbose:
                print("         stdout tail: " + repr(run.stdout[-600:]))
                print("         stderr: " + repr(run.stderr[-600:]))

    counts = {s: sum(1 for o in outcomes if o.status == s) for s in ("PASS", "FAIL", "XFAIL", "XPASS")}
    strict_xpass = [o for o in outcomes if o.status == "XPASS" and o.case.known_issue["strict"]]
    failed = counts["FAIL"] + len(strict_xpass)

    diff = None
    if args.differential > 0 and not args.filter:
        print(f"\nDifferential test: {args.differential} random programs, seed {args.seed}, vs {cc}")
        diff = run_differential(binary, cc, args.differential, args.seed, args.timeout, env)
        status = "PASS" if not diff.mismatches and not diff.errors else "FAIL"
        print(f"{status:5}  differential: {diff.compared} compared, {len(diff.mismatches)} mismatch(es), "
              f"{diff.skipped_overflow} skipped (would overflow int)")
        for msg in (diff.mismatches + diff.errors)[:5]:
            print("         - " + msg.replace("\n", "\n           "))
        if status == "FAIL":
            failed += 1

    elapsed = time.monotonic() - started
    print("\nSUMMARY: {PASS} passed, {FAIL} failed, {XFAIL} known issue(s) still present, "
          "{XPASS} known issue(s) now passing".format(**counts) + f"  ({elapsed:.1f}s)")
    if args.json_report:
        write_report(args.json_report, outcomes, diff, counts)
    print("RESULT: " + ("FAIL" if failed else "PASS"))
    return 1 if failed else 0


def write_report(path: Path, outcomes: List[Outcome], diff, counts) -> None:
    data = {
        "counts": counts,
        "cases": [{"name": o.case.name, "category": o.case.category, "kind": o.case.kind,
                   "status": o.status, "failures": o.failures} for o in outcomes],
    }
    if diff is not None:
        data["differential"] = {"compared": diff.compared, "mismatches": len(diff.mismatches),
                                "skipped_overflow": diff.skipped_overflow, "errors": len(diff.errors)}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Report written to {path}")


def show(binary: Path, source: Path, timeout: float, env) -> int:
    run = run_compiler(binary, source.resolve(), timeout, env)
    sec = parse_sections(run.stdout)
    print(f"\n{source}: {run.describe_exit()} in {run.seconds:.2f}s")
    for name in sec.order:
        print(f"\n--- {name} ---")
        print("\n".join(sec.body[name]))
    print("\n--- stderr ---\n" + (run.stderr or "(empty)"))
    if "OPTIMIZED_IR" in sec.body:
        try:
            before = tac.parse_tac(sec.get("IR") or [])
            after = tac.parse_tac(sec.get("OPTIMIZED_IR") or [])
        except tac.TACParseError as exc:
            print(f"\n(IR could not be parsed: {exc})")
            return 0
        ref = tac.interpret(before, strict=False)
        print("\n--- reference interpreter on unoptimized IR ---")
        print(ref.output, f"error: {ref.error}" if ref.error else "")
        problems = tac.optimizer_invariants(before, after, None, None)
        print("optimizer invariants:", "all hold" if not problems else problems)
    print("\nThis is information only. Review it before copying anything into a fixture.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
