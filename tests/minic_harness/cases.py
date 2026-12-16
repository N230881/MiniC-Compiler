"""Load test fixtures (tests/expected/*.json) and check compiler results.

Fixture format (all keys are validated; unknown keys are an error):

    {
      "description": "what this case proves",
      "source": "tests/cases/arith_precedence.mc",   # path from repo root
      "category": "arithmetic",
      "kind": "ok" | "semantic_error" | "error" | "timeout",

      # kind == "ok": exit 0, empty stderr, all sections, exact VM output
      "output": ["14", "20"],

      # kind == "semantic_error": exit 0, VM skipped, diagnostics on stderr
      # kind == "error": non-zero exit; compiler stops inside `stopped_in`
      "exit_code": 1,
      "stopped_in": "TOKENS" | "AST" | "OPTIMIZER" | "OUTPUT",
      "stderr_contains": ["Parse error at line 2"],

      # kind == "timeout": must still be running after timeout_seconds
      "timeout_seconds": 2,

      # optional exact / partial checks on individual compiler views
      "tokens": ["INT int", "IDENT x", ...],
      "ast": ["Program", "  Decl int x", ...],
      "ir": [...], "optimized_ir": [...],
      "ir_contains": [...], "optimized_ir_contains": [...], "optimized_ir_excludes": [...],
      "optimizer": {"folded": 2, "eliminated": 4},
      "ir_instructions": 8, "optimized_ir_instructions": 4,

      # optional: a documented bug. The case is reported as XFAIL while the
      # expectation above is not met, and fails (XPASS) once it is met when
      # strict is true, so the fixture gets updated with the fix.
      "known_issue": {"reason": "...", "strict": true}
    }
"""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import tac
from .compiler import RunResult, Sections, parse_sections, sanitizer_report_in

KINDS = ("ok", "semantic_error", "error", "timeout")
ERROR_STAGES = ("TOKENS", "AST", "SEMANTIC", "IR", "OPTIMIZER", "OPTIMIZED_IR", "CFG", "OUTPUT")

ALLOWED_KEYS = {
    "description", "source", "category", "kind", "output", "exit_code", "stopped_in",
    "stderr_contains", "timeout_seconds", "tokens", "ast", "ir", "optimized_ir",
    "ir_contains", "optimized_ir_contains", "optimized_ir_excludes", "optimizer",
    "ir_instructions", "optimized_ir_instructions", "known_issue",
}

SEMANTIC_OK = "No semantic errors found."
SEMANTIC_BAD = "Semantic errors found (see above)."
VM_SKIPPED = "(skipped: fix semantic errors first)"


class FixtureError(Exception):
    pass


@dataclass
class Case:
    name: str
    fixture_path: Path
    source_path: Path
    data: Dict[str, Any]

    @property
    def kind(self) -> str:
        return self.data["kind"]

    @property
    def category(self) -> str:
        return self.data.get("category", "general")

    @property
    def known_issue(self) -> Optional[Dict[str, Any]]:
        return self.data.get("known_issue")

    @property
    def timeout(self) -> Optional[float]:
        return self.data.get("timeout_seconds")


@dataclass
class Outcome:
    case: Case
    status: str  # PASS, FAIL, XFAIL, XPASS
    failures: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    run: Optional[RunResult] = None


def _require(cond: bool, path: Path, msg: str) -> None:
    if not cond:
        raise FixtureError(f"{path.name}: {msg}")


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def load_case(fixture: Path, root: Path) -> Case:
    try:
        data = json.loads(fixture.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureError(f"{fixture.name}: invalid JSON: {exc}") from exc
    _require(isinstance(data, dict), fixture, "top level must be an object")
    unknown = sorted(set(data) - ALLOWED_KEYS)
    _require(not unknown, fixture, f"unknown keys {unknown}")
    for key in ("description", "source", "kind"):
        _require(isinstance(data.get(key), str) and data[key], fixture, f"'{key}' is required")
    kind = data["kind"]
    _require(kind in KINDS, fixture, f"kind must be one of {KINDS}")
    source = (root / data["source"]).resolve()
    _require(source.is_file(), fixture, f"source file not found: {data['source']}")

    if kind == "ok":
        _require(_str_list(data.get("output")), fixture, "kind 'ok' needs an 'output' list of strings")
    if kind in ("semantic_error", "error"):
        _require(_str_list(data.get("stderr_contains")) and data["stderr_contains"], fixture,
                 f"kind '{kind}' needs a non-empty 'stderr_contains' list")
    if kind == "error":
        _require(isinstance(data.get("exit_code"), int) and data["exit_code"] != 0, fixture,
                 "kind 'error' needs a non-zero integer 'exit_code'")
        _require(data.get("stopped_in") in ERROR_STAGES, fixture,
                 f"kind 'error' needs 'stopped_in' from {ERROR_STAGES}")
        if "output" in data:
            _require(data["stopped_in"] == "OUTPUT" and _str_list(data["output"]), fixture,
                     "'output' on an error case is only allowed with stopped_in OUTPUT")
    if kind == "timeout":
        t = data.get("timeout_seconds")
        _require(isinstance(t, (int, float)) and t > 0, fixture,
                 "kind 'timeout' needs a positive 'timeout_seconds'")
    for key in ("tokens", "ast", "ir", "optimized_ir", "ir_contains",
                "optimized_ir_contains", "optimized_ir_excludes"):
        if key in data:
            _require(_str_list(data[key]), fixture, f"'{key}' must be a list of strings")
    if "optimizer" in data:
        opt = data["optimizer"]
        _require(isinstance(opt, dict) and set(opt) <= {"folded", "eliminated"} and opt
                 and all(isinstance(v, int) for v in opt.values()), fixture,
                 "'optimizer' must be {\"folded\": int, \"eliminated\": int}")
    for key in ("ir_instructions", "optimized_ir_instructions"):
        if key in data:
            _require(isinstance(data[key], int), fixture, f"'{key}' must be an integer")
    if "known_issue" in data:
        ki = data["known_issue"]
        _require(isinstance(ki, dict) and isinstance(ki.get("reason"), str)
                 and isinstance(ki.get("strict"), bool) and set(ki) <= {"reason", "strict"},
                 fixture, "'known_issue' must be {\"reason\": str, \"strict\": bool}")
    return Case(fixture.stem, fixture, source, data)


def discover(root: Path) -> List[Case]:
    tests_dir = root / "tests"
    fixtures = sorted((tests_dir / "expected").glob("*.json"))
    if not fixtures:
        raise FixtureError("no fixtures found in tests/expected/")
    cases = [load_case(f, root) for f in fixtures]
    referenced = {c.source_path for c in cases}
    orphans = sorted(p.name for p in (tests_dir / "cases").glob("*.mc") if p.resolve() not in referenced)
    if orphans:
        raise FixtureError("these test programs have no fixture in tests/expected/: " + ", ".join(orphans))
    return cases


# ------------------------------------------------------------------- checks

def _count(lines: Optional[List[str]]) -> int:
    return len([ln for ln in (lines or []) if ln != ""])


def _optimizer_stats(lines: Optional[List[str]]) -> Dict[str, int]:
    stats: Dict[str, int] = {}
    for ln in lines or []:
        if "simplified" in ln:
            stats["folded"] = int(ln.split("simplified")[1].split()[0])
        if "removed" in ln:
            stats["eliminated"] = int(ln.split("removed")[1].split()[0])
    return stats


def _tokens(lines: Optional[List[str]]) -> List[str]:
    out = []
    for ln in lines or []:
        # "  [line  1] INT      'int'"
        head, _, rest = ln.partition("] ")
        kind, _, text = rest.strip().partition(" ")
        text = text.strip()
        if text.startswith("'") and text.endswith("'"):
            text = text[1:-1]
        out.append(f"{kind} {text}")
    return out


def check(case: Case, run: RunResult, sanitize: bool) -> Outcome:
    failures: List[str] = []
    notes: List[str] = []
    d = case.data
    sec = parse_sections(run.stdout)
    failures.extend(sec.problems)

    if sanitize and sanitizer_report_in(run.stderr):
        failures.append("sanitizer reported a memory/undefined-behaviour error:\n" + run.stderr[-2000:])

    kind = case.kind
    if kind == "timeout":
        if run.output_limit:
            failures.append("expected a silent endless loop, but it printed too much output")
        elif not run.timed_out:
            failures.append(f"expected the program to run past {case.timeout}s, but it finished "
                            f"({run.describe_exit()})")
        return _finish(case, run, failures, notes)

    if run.output_limit:
        failures.append("compiler printed more output than the harness allows (runaway loop?)")
        return _finish(case, run, failures, notes)

    if run.timed_out:
        failures.append("compiler timed out")
        return _finish(case, run, failures, notes)

    if kind in ("ok", "semantic_error"):
        if run.returncode != 0:
            failures.append(f"expected exit code 0, got {run.describe_exit()}; stderr: {run.stderr.strip()!r}")
        if not sec.complete:
            failures.append(f"output stopped early (last section: {sec.last})")
    if kind == "ok":
        if run.stderr.strip():
            failures.append(f"expected empty stderr, got {run.stderr.strip()!r}")
        _expect_eq(failures, "SEMANTIC result", sec.get("SEMANTIC"), [SEMANTIC_OK])
        _expect_eq(failures, "program output", sec.get("OUTPUT"), d["output"])
    elif kind == "semantic_error":
        _expect_eq(failures, "SEMANTIC result", sec.get("SEMANTIC"), [SEMANTIC_BAD])
        _expect_eq(failures, "OUTPUT section", sec.get("OUTPUT"), [VM_SKIPPED])
    elif kind == "error":
        if run.returncode != d["exit_code"]:
            failures.append(f"expected exit code {d['exit_code']}, got {run.describe_exit()}")
        if sec.complete:
            failures.append("expected the compiler to stop, but it printed ===END===")
        if sec.last != d["stopped_in"]:
            failures.append(f"expected to stop in section {d['stopped_in']}, stopped in {sec.last}")
        if "output" in d:
            _expect_eq(failures, "output before the error", sec.get("OUTPUT"), d["output"])

    for fragment in d.get("stderr_contains", []):
        if fragment not in run.stderr:
            failures.append(f"stderr does not contain {fragment!r}; stderr was {run.stderr.strip()!r}")

    if "tokens" in d:
        _expect_eq(failures, "tokens", _tokens(sec.get("TOKENS")), d["tokens"])
    if "ast" in d:
        _expect_eq(failures, "AST", sec.get("AST"), d["ast"])
    if "ir" in d:
        _expect_eq(failures, "IR", sec.get("IR"), d["ir"])
    if "optimized_ir" in d:
        _expect_eq(failures, "optimized IR", sec.get("OPTIMIZED_IR"), d["optimized_ir"])
    for key, section in (("ir_contains", "IR"), ("optimized_ir_contains", "OPTIMIZED_IR")):
        present = {ln.strip() for ln in sec.get(section) or []}
        for want in d.get(key, []):
            if want.strip() not in present:
                failures.append(f"{section} is missing the line {want.strip()!r}")
    present = {ln.strip() for ln in sec.get("OPTIMIZED_IR") or []}
    for bad in d.get("optimized_ir_excludes", []):
        if bad.strip() in present:
            failures.append(f"OPTIMIZED_IR still contains {bad.strip()!r}")
    if "optimizer" in d:
        stats = _optimizer_stats(sec.get("OPTIMIZER"))
        for key, want in d["optimizer"].items():
            if stats.get(key) != want:
                failures.append(f"optimizer {key}: expected {want}, got {stats.get(key)}")
    if "ir_instructions" in d and _count(sec.get("IR")) != d["ir_instructions"]:
        failures.append(f"IR instruction count: expected {d['ir_instructions']}, got {_count(sec.get('IR'))}")
    if "optimized_ir_instructions" in d and _count(sec.get("OPTIMIZED_IR")) != d["optimized_ir_instructions"]:
        failures.append(f"optimized IR instruction count: expected {d['optimized_ir_instructions']}, "
                        f"got {_count(sec.get('OPTIMIZED_IR'))}")

    if sec.complete or "CFG" in sec.body:
        failures.extend(_ir_checks(case, sec, notes, run_vm_compare=(kind == "ok")))

    return _finish(case, run, failures, notes)


def _ir_checks(case: Case, sec: Sections, notes: List[str], run_vm_compare: bool) -> List[str]:
    """Automatic checks on every case that reaches the CFG stage."""
    problems: List[str] = []
    src = case.source_path.read_text(encoding="utf-8", errors="replace")
    ambiguous = tac.ambiguous_identifiers(src)
    if ambiguous:
        return [f"variable names {ambiguous} look like temps/labels in printed IR; rename them so "
                "the IR can be checked"]
    try:
        before = tac.parse_tac(sec.get("IR") or [])
        after = tac.parse_tac(sec.get("OPTIMIZED_IR") or [])
    except tac.TACParseError as exc:
        return [f"could not parse IR: {exc}"]

    stats = _optimizer_stats(sec.get("OPTIMIZER"))
    problems.extend("optimizer invariant: " + p for p in
                    tac.optimizer_invariants(before, after, stats.get("folded"), stats.get("eliminated")))

    if "CFG" in sec.body:
        expected_cfg = tac.render_cfg(after)
        if (sec.get("CFG") or []) != expected_cfg:
            problems.append("CFG does not match the leader algorithm applied to the optimized IR:\n"
                            + _diff(expected_cfg, sec.get("CFG") or []))

    if run_vm_compare:
        ref_before = tac.interpret(before, strict=False)
        ref_after = tac.interpret(after, strict=False)
        vm = sec.get("OUTPUT") or []
        if ref_before.error:
            problems.append(f"reference run of the unoptimized IR failed: {ref_before.error}")
        elif ref_before.output != vm:
            problems.append(f"behaviour changed: unoptimized IR prints {ref_before.output}, VM printed {vm}")
        if ref_after.error is None and ref_after.output != vm:
            problems.append(f"optimized IR (reference run) prints {ref_after.output}, VM printed {vm}")
        if not problems:
            notes.append("optimized == unoptimized behaviour")
    return problems


def _expect_eq(failures: List[str], what: str, actual: Optional[List[str]], expected: List[str]) -> None:
    if actual is None:
        failures.append(f"{what}: section missing")
    elif actual != expected:
        failures.append(f"{what}: expected {expected}, got {actual}")


def _diff(expected: List[str], actual: List[str]) -> str:
    return "\n".join(difflib.unified_diff(expected, actual, "expected", "actual", lineterm="", n=2))


def _finish(case: Case, run: RunResult, failures: List[str], notes: List[str]) -> Outcome:
    ki = case.known_issue
    if ki is None:
        status = "FAIL" if failures else "PASS"
    else:
        status = "XFAIL" if failures else "XPASS"
    return Outcome(case, status, failures, notes, run)
