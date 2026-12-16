"""Independent Python model of MiniC three-address code (TAC).

Used to check the C compiler from the outside:

* parse_tac()     reads the IR text printed by printTAC() in codegen.c
* interpret()     runs TAC with C int semantics (a reference for the VM)
* render_cfg()    rebuilds the CFG text that printCFG() in cfg.c should print
* optimizer_invariants()  checks properties the two optimizer passes promise
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

INT_MIN = -(2 ** 31)
INT_MAX = 2 ** 31 - 1

BINARY_OPS = ("+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "!=", "&&", "||")
UNARY_OPS = ("-", "!")

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_RE_BINOP = re.compile(r"^  t(\d+) = t(\d+) (\S+) t(\d+)$")
_RE_UNOP = re.compile(r"^  t(\d+) = ([-!]) t(\d+)$")
_RE_CONST = re.compile(r"^  t(\d+) = (-?\d+)$")
_RE_LOADVAR = re.compile(r"^  t(\d+) = (" + _NAME + r")$")
_RE_STORE = re.compile(r"^  (" + _NAME + r") = t(\d+)$")
_RE_PRINT = re.compile(r"^  print t(\d+)$")
_RE_LABEL = re.compile(r"^L(\d+):$")
_RE_GOTO = re.compile(r"^  goto L(\d+)$")
_RE_IFFALSE = re.compile(r"^  if_false t(\d+) goto L(\d+)$")

_AMBIGUOUS_NAME = re.compile(r"^(t\d+|L\d+)$")

TEMP_WRITERS = ("LOADCONST", "LOADVAR", "BINOP", "UNOP")


class TACParseError(Exception):
    pass


class RefError(Exception):
    """Base class for errors raised by the reference interpreter."""


class RefDivisionByZero(RefError):
    pass


class RefOverflow(RefError):
    pass


class RefStepLimit(RefError):
    pass


@dataclass(frozen=True)
class Instr:
    op: str
    dst: int = -1
    src1: int = -1
    src2: int = -1
    name: str = ""
    ival: int = 0
    opstr: str = ""
    label: int = -1
    text: str = ""

    def reads(self) -> Tuple[int, ...]:
        if self.op == "BINOP":
            return (self.src1, self.src2)
        if self.op in ("UNOP", "STOREVAR", "PRINT", "IFFALSE_GOTO"):
            return (self.src1,)
        return ()

    def structural_key(self) -> Tuple:
        return (self.op, self.src1, self.name, self.label)


def ambiguous_identifiers(source: str) -> List[str]:
    """Variable names that make printed TAC ambiguous (e.g. a variable called t3)."""
    words = set(re.findall(_NAME, source))
    return sorted(w for w in words if _AMBIGUOUS_NAME.match(w))


def parse_tac(lines: Sequence[str]) -> List[Instr]:
    out: List[Instr] = []
    for raw in lines:
        if raw == "":
            continue
        out.append(parse_instr(raw))
    return out


def parse_instr(line: str) -> Instr:
    m = _RE_BINOP.match(line)
    if m and m.group(3) in BINARY_OPS:
        return Instr("BINOP", dst=int(m.group(1)), src1=int(m.group(2)),
                     opstr=m.group(3), src2=int(m.group(4)), text=line)
    m = _RE_UNOP.match(line)
    if m:
        return Instr("UNOP", dst=int(m.group(1)), opstr=m.group(2), src1=int(m.group(3)), text=line)
    m = _RE_CONST.match(line)
    if m:
        return Instr("LOADCONST", dst=int(m.group(1)), ival=int(m.group(2)), text=line)
    m = _RE_PRINT.match(line)
    if m:
        return Instr("PRINT", src1=int(m.group(1)), text=line)
    m = _RE_GOTO.match(line)
    if m:
        return Instr("GOTO", label=int(m.group(1)), text=line)
    m = _RE_IFFALSE.match(line)
    if m:
        return Instr("IFFALSE_GOTO", src1=int(m.group(1)), label=int(m.group(2)), text=line)
    m = _RE_LABEL.match(line)
    if m:
        return Instr("LABEL", label=int(m.group(1)), text=line)
    m = _RE_LOADVAR.match(line)
    if m:
        return Instr("LOADVAR", dst=int(m.group(1)), name=m.group(2), text=line)
    m = _RE_STORE.match(line)
    if m:
        return Instr("STOREVAR", name=m.group(1), src1=int(m.group(2)), text=line)
    raise TACParseError(f"unrecognised TAC line: {line!r}")


# ---------------------------------------------------------------- C semantics

def wrap32(v: int) -> int:
    return ((v - INT_MIN) % 2 ** 32) + INT_MIN


def _checked(v: int, strict: bool) -> int:
    if INT_MIN <= v <= INT_MAX:
        return v
    if strict:
        raise RefOverflow(f"signed overflow: {v}")
    return wrap32(v)


def c_div(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def apply_binop(op: str, a: int, b: int, strict: bool = True) -> int:
    if op == "+":
        return _checked(a + b, strict)
    if op == "-":
        return _checked(a - b, strict)
    if op == "*":
        return _checked(a * b, strict)
    if op == "/":
        if b == 0:
            raise RefDivisionByZero("division by zero")
        return _checked(c_div(a, b), strict)
    if op == "%":
        if b == 0:
            raise RefDivisionByZero("mod by zero")
        if a == INT_MIN and b == -1:
            if strict:
                raise RefOverflow("INT_MIN % -1")
            return 0
        return a - b * c_div(a, b)
    if op == "<":
        return int(a < b)
    if op == ">":
        return int(a > b)
    if op == "<=":
        return int(a <= b)
    if op == ">=":
        return int(a >= b)
    if op == "==":
        return int(a == b)
    if op == "!=":
        return int(a != b)
    if op == "&&":
        return int(bool(a) and bool(b))
    if op == "||":
        return int(bool(a) or bool(b))
    raise ValueError(f"unknown binary operator {op!r}")


def apply_unop(op: str, a: int, strict: bool = True) -> int:
    if op == "-":
        return _checked(-a, strict)
    if op == "!":
        return int(a == 0)
    raise ValueError(f"unknown unary operator {op!r}")


# --------------------------------------------------------------- interpreter

@dataclass
class ExecResult:
    output: List[str]
    error: Optional[RefError] = None
    steps: int = 0


def interpret(code: Sequence[Instr], step_limit: int = 2_000_000, strict: bool = True) -> ExecResult:
    """Run TAC the way vm.c does: unknown variables read as 0."""
    labels = {ins.label: i for i, ins in enumerate(code) if ins.op == "LABEL"}
    temps: Dict[int, int] = {}
    variables: Dict[str, int] = {}
    output: List[str] = []
    pc = 0
    steps = 0
    try:
        while pc < len(code):
            steps += 1
            if steps > step_limit:
                raise RefStepLimit(f"more than {step_limit} steps")
            ins = code[pc]
            op = ins.op
            if op == "LOADCONST":
                temps[ins.dst] = ins.ival
            elif op == "LOADVAR":
                temps[ins.dst] = variables.get(ins.name, 0)
            elif op == "STOREVAR":
                variables[ins.name] = temps.get(ins.src1, 0)
            elif op == "BINOP":
                temps[ins.dst] = apply_binop(ins.opstr, temps.get(ins.src1, 0),
                                             temps.get(ins.src2, 0), strict)
            elif op == "UNOP":
                temps[ins.dst] = apply_unop(ins.opstr, temps.get(ins.src1, 0), strict)
            elif op == "PRINT":
                output.append(str(temps.get(ins.src1, 0)))
            elif op == "GOTO":
                pc = labels[ins.label]
                continue
            elif op == "IFFALSE_GOTO":
                if not temps.get(ins.src1, 0):
                    pc = labels[ins.label]
                    continue
            pc += 1
    except RefError as exc:
        return ExecResult(output, exc, steps)
    return ExecResult(output, None, steps)


# ----------------------------------------------------------------------- CFG

def render_cfg(code: Sequence[Instr]) -> List[str]:
    """Expected CFG text, computed independently with the leader algorithm."""
    if not code:
        return ["(empty program)"]
    n = len(code)
    leader = [False] * n
    leader[0] = True
    for i, ins in enumerate(code):
        if ins.op == "LABEL":
            leader[i] = True
        if ins.op in ("GOTO", "IFFALSE_GOTO") and i + 1 < n:
            leader[i + 1] = True
    starts = [i for i in range(n) if leader[i]]
    label_block = {code[s].label: b for b, s in enumerate(starts) if code[s].op == "LABEL"}
    lines: List[str] = []
    for b, start in enumerate(starts):
        end = starts[b + 1] - 1 if b + 1 < len(starts) else n - 1
        lines.append(f"Block B{b}:")
        lines.extend(code[i].text for i in range(start, end + 1))
        last = code[end]
        if last.op == "GOTO":
            lines.append(f"  -> B{label_block[last.label]}")
        elif last.op == "IFFALSE_GOTO":
            if b + 1 < len(starts):
                lines.append(f"  -> B{b + 1} (if true)")
            lines.append(f"  -> B{label_block[last.label]} (if false)")
        elif b + 1 < len(starts):
            lines.append(f"  -> B{b + 1} (fall through)")
        else:
            lines.append("  -> end of program")
        lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return lines


# ----------------------------------------------------------------- optimizer

def constant_values(code: Sequence[Instr]) -> Dict[int, int]:
    known: Dict[int, int] = {}

    for ins in code:
        try:
            if ins.op == "LOADCONST":
                known[ins.dst] = ins.ival

            elif ins.op == "BINOP" and ins.src1 in known and ins.src2 in known:
                known[ins.dst] = apply_binop(
                    ins.opstr,
                    known[ins.src1],
                    known[ins.src2],
                    strict=True
                )

            elif ins.op == "UNOP" and ins.src1 in known:
                known[ins.dst] = apply_unop(
                    ins.opstr,
                    known[ins.src1],
                    strict=True
                )

        except (RefDivisionByZero, RefOverflow):
            continue

    return known

def single_definition(code: Sequence[Instr]) -> bool:
    dsts = [ins.dst for ins in code if ins.op in TEMP_WRITERS]
    return len(dsts) == len(set(dsts))


def optimizer_invariants(before: Sequence[Instr], after: Sequence[Instr],
                         folded: Optional[int], eliminated: Optional[int]) -> List[str]:
    """Properties that constantFold() + deadCodeEliminate() must satisfy.

    Returns a list of human-readable violations (empty means all hold).
    """
    problems: List[str] = []

    s_before = [i.structural_key() for i in before if i.op not in TEMP_WRITERS]
    s_after = [i.structural_key() for i in after if i.op not in TEMP_WRITERS]
    if s_before != s_after:
        problems.append("stores, prints, labels or jumps changed during optimization "
                        "(neither pass is allowed to touch them)")

    if len(after) > len(before):
        problems.append(f"optimized IR is longer than IR ({len(after)} > {len(before)})")
    if eliminated is not None and len(before) - len(after) != eliminated:
        problems.append(f"DCE reported {eliminated} removed instruction(s) but the IR shrank "
                        f"by {len(before) - len(after)}")

    if not single_definition(before):
        problems.append("a temp is defined more than once in the IR; optimizer checks skipped")
        return problems

    defs_after = {i.dst: i for i in after if i.op in TEMP_WRITERS}
    used_after = {t for i in after for t in i.reads()}

    for t in sorted(used_after):
        if t not in defs_after:
            problems.append(f"t{t} is read in the optimized IR but never defined")
    for t, ins in sorted(defs_after.items()):
        may_trap = (
            (ins.op == "BINOP" and
             ins.opstr in ("+", "-", "*", "/", "%"))
            or
            (ins.op == "UNOP" and ins.opstr == "-")
        )

        if t not in used_after and not may_trap:
            problems.append(
                f"dead temp left after DCE: {ins.text.strip()}"
            )

    consts_before = constant_values(before)
    defs_before = {i.dst: i for i in before if i.op in TEMP_WRITERS}
    rewritten = 0
    for t, ins in defs_after.items():
        orig = defs_before.get(t)
        if orig is None:
            problems.append(f"optimized IR defines t{t}, which the IR never defined")
            continue
        if ins.op == "LOADCONST" and orig.op in ("BINOP", "UNOP"):
            rewritten += 1
            if consts_before.get(t) != ins.ival:
                problems.append(f"t{t} folded to {ins.ival}, expected {consts_before.get(t)} "
                                f"from '{orig.text.strip()}'")
        elif ins != orig:
            problems.append(f"instruction for t{t} changed unexpectedly: "
                            f"'{orig.text.strip()}' -> '{ins.text.strip()}'")
        if ins.op in ("BINOP", "UNOP"):
            srcs = ins.reads()

            if all(s in defs_after and
                   defs_after[s].op == "LOADCONST"
                   for s in srcs):

                try:
                    if ins.op == "BINOP":
                        apply_binop(
                            ins.opstr,
                            defs_after[ins.src1].ival,
                            defs_after[ins.src2].ival,
                            strict=True
                        )
                    else:
                        apply_unop(
                            ins.opstr,
                            defs_after[ins.src1].ival,
                            strict=True
                        )

                except (RefDivisionByZero, RefOverflow):
                    continue

                problems.append(
                    f"constant expression not folded: {ins.text.strip()}"
                )

    if folded is not None and rewritten > folded:
        problems.append(f"{rewritten} folded instruction(s) survive but the report says {folded}")
    return problems
