"""Differential testing: MiniC vs a real C compiler on random programs.

Every generated program is valid in both MiniC and C. It is compiled with
the C compiler (with a `print` macro) and with MiniC, and the printed
values must match. Programs are generated from a fixed seed, so a run is
reproducible. A program is skipped and regenerated when the reference
interpreter shows it would overflow a 32-bit int (undefined behaviour in
C), so every compared program has one well-defined answer.
"""
from __future__ import annotations

import random
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import tac
from .compiler import EXE_SUFFIX, parse_sections, run_compiler

BINARY = ["+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "!=", "&&", "||"]

C_PRELUDE = '#include <stdio.h>\n#define print(x) printf("%d\\n", (x))\nint main(void) {\n'
C_EPILOGUE = "\nreturn 0;\n}\n"


@dataclass
class DiffResult:
    compared: int = 0
    skipped_overflow: int = 0
    mismatches: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class Generator:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)

    def expr(self, names: List[str], depth: int = 0) -> str:
        r = self.rng.random()
        if depth > 3 or r < 0.25:
            return str(self.rng.randint(0, 20))
        if r < 0.4 and names:
            return self.rng.choice(names)
        if r < 0.5:
            return self.rng.choice(["-", "!"]) + "(" + self.expr(names, depth + 1) + ")"
        op = self.rng.choice(BINARY)
        a = self.expr(names, depth + 1)
        b = self.expr(names, depth + 1)
        if op in ("/", "%"):
            # divisor is always 1..9 at run time but is still a real expression
            b = "((" + b + ") * 0 + " + str(self.rng.randint(1, 9)) + ")"
        return "(" + a + " " + op + " " + b + ")"

    def program(self) -> str:
        names: List[str] = []
        lines: List[str] = []
        for i in range(self.rng.randint(2, 6)):
            name = f"v{i}"
            lines.append(f"int {name} = {self.expr(names)};")
            names.append(name)
        for _ in range(self.rng.randint(1, 4)):
            k = self.rng.random()
            if k < 0.3:
                lines.append(f"{self.rng.choice(names)} = {self.expr(names)};")
            elif k < 0.55:
                lines.append(f"if ({self.expr(names)}) {{ print({self.expr(names)}); }} "
                             f"else {{ print({self.expr(names)}); }}")
            elif k < 0.75:
                c = f"c{len(lines)}"
                lines.append(f"for (int {c} = 0; {c} < {self.rng.randint(0, 4)}; {c} = {c} + 1) "
                             f"{{ {self.rng.choice(names)} = {self.expr(names)} % 1000; }}")
            else:
                w = f"w{len(lines)}"
                lines.append(f"int {w} = {self.rng.randint(0, 4)};")
                lines.append(f"while ({w} > 0) {{ {self.rng.choice(names)} = {self.expr(names)} % 1000; "
                             f"{w} = {w} - 1; }}")
            lines.append(f"print({self.expr(names)});")
        for name in names:
            lines.append(f"print({name});")
        return "\n".join(lines) + "\n"


def run_differential(minic: Path, cc: str, count: int, seed: int, timeout: float,
                     env: Optional[Dict[str, str]] = None) -> DiffResult:
    result = DiffResult()
    gen = Generator(seed)
    attempts = 0
    with tempfile.TemporaryDirectory(prefix="minic-diff-") as tmp:
        work = Path(tmp)
        mc_file = work / "prog.mc"
        c_file = work / "prog.c"
        exe = work / ("prog" + EXE_SUFFIX)
        while result.compared < count and attempts < count * 5 and len(result.errors) < 5:
            attempts += 1
            src = gen.program()
            mc_file.write_text(src, encoding="utf-8")
            run = run_compiler(minic, mc_file, timeout, env)
            sec = parse_sections(run.stdout)
            if run.timed_out or run.returncode != 0 or not sec.complete:
                result.errors.append(f"MiniC failed ({run.describe_exit()}): {run.stderr.strip()}\n{src}")
                continue
            ir = tac.parse_tac(sec.get("IR") or [])
            ref = tac.interpret(ir, strict=True)
            if isinstance(ref.error, tac.RefOverflow):
                result.skipped_overflow += 1
                continue
            if ref.error is not None:
                result.errors.append(f"reference interpreter error {ref.error}:\n{src}")
                continue
            c_file.write_text(C_PRELUDE + src + C_EPILOGUE, encoding="utf-8")
            build = subprocess.run([cc, "-w", "-O0", "-o", str(exe), str(c_file)],
                                   capture_output=True, text=True)
            if build.returncode != 0:
                result.errors.append(f"{cc} could not compile generated C:\n{build.stderr}\n{src}")
                continue
            try:
                native = subprocess.run([str(exe)], capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                result.errors.append(f"native program timed out:\n{src}")
                continue
            expected = native.stdout.replace("\r\n", "\n").splitlines()
            got = sec.get("OUTPUT") or []
            result.compared += 1
            if got != expected:
                result.mismatches.append(f"program #{result.compared}: {cc} printed {expected}, "
                                         f"MiniC printed {got}\n{src}")
    if result.compared < count:
        result.errors.append(f"only {result.compared} of {count} programs could be compared")
    return result
