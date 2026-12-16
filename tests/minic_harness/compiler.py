"""Build the MiniC compiler and run it on a source file.

The compiler prints its stages to stdout between fixed markers
(see main.c):

    ===TOKENS=== ===AST=== ===SEMANTIC=== ===IR=== ===OPTIMIZER===
    ===OPTIMIZED_IR=== ===CFG=== ===OUTPUT=== ===END===

Diagnostics (lexer, parser, semantic and runtime errors) go to stderr.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

SECTION_ORDER = (
    "TOKENS",
    "AST",
    "SEMANTIC",
    "IR",
    "OPTIMIZER",
    "OPTIMIZED_IR",
    "CFG",
    "OUTPUT",
    "END",
)

DEFAULT_CFLAGS = ("-Wall", "-Wextra", "-O2")
SANITIZER_CFLAGS = (
    "-Wall",
    "-Wextra",
    "-O1",
    "-g",
    "-fno-omit-frame-pointer",
    "-fsanitize=address,undefined",
)

EXE_SUFFIX = ".exe" if os.name == "nt" else ""


class HarnessError(Exception):
    """A problem with the test setup itself (not a failing assertion)."""


@dataclass
class BuildResult:
    ok: bool
    binary: Path
    command: List[str]
    stdout: str
    stderr: str

    @property
    def warnings(self) -> List[str]:
        return [line for line in self.stderr.splitlines() if "warning:" in line]


@dataclass
class RunResult:
    returncode: Optional[int]
    stdout: str
    stderr: str
    timed_out: bool
    seconds: float
    output_limit: bool = False

    def describe_exit(self) -> str:
        if self.output_limit:
            return "stopped: printed too much output"
        if self.timed_out:
            return "timed out"
        rc = self.returncode
        if rc is not None and rc < 0:
            return f"killed by signal {-rc}"
        return f"exit code {rc}"


@dataclass
class Sections:
    """stdout split into the compiler's labelled sections."""

    order: List[str] = field(default_factory=list)
    body: Dict[str, List[str]] = field(default_factory=dict)
    preamble: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)

    @property
    def last(self) -> Optional[str]:
        return self.order[-1] if self.order else None

    @property
    def complete(self) -> bool:
        return "END" in self.body

    def get(self, name: str) -> Optional[List[str]]:
        return self.body.get(name)


def find_c_compiler(preferred: Optional[str]) -> str:
    candidates = [preferred] if preferred else [os.environ.get("CC"), "gcc", "cc", "clang"]
    for cand in candidates:
        if cand and shutil.which(cand):
            return cand
    raise HarnessError(
        "No C compiler found. Install GCC (Linux: 'sudo apt install gcc'; "
        "Windows: MSYS2/MinGW-w64; macOS: 'xcode-select --install') or pass --cc."
    )


def compiler_sources(root: Path) -> List[Path]:
    sources = sorted(root.glob("*.c"))
    if not sources:
        raise HarnessError(f"No .c files found in repository root {root}")
    required = {"main.c", "lexer.c", "parser.c", "ast.c", "semantic.c",
                "codegen.c", "optimizer.c", "ops.c", "cfg.c", "vm.c"}
    missing = sorted(required - {p.name for p in sources})
    if missing:
        raise HarnessError("Missing compiler source files: " + ", ".join(missing))
    return sources


def build_compiler(root: Path, out_dir: Path, cc: str, cflags: Sequence[str]) -> BuildResult:
    binary = out_dir / ("minicompiler" + EXE_SUFFIX)
    command = [cc, *cflags, "-o", str(binary), *[str(p) for p in compiler_sources(root)]]
    proc = subprocess.run(command, cwd=str(root), capture_output=True, text=True)
    ok = proc.returncode == 0 and binary.exists()
    return BuildResult(ok, binary, command, proc.stdout, proc.stderr)


MAX_OUTPUT_BYTES = 4 * 1024 * 1024


def run_compiler(binary: Path, source: Path, timeout: float,
                 env: Optional[Dict[str, str]] = None,
                 max_bytes: int = MAX_OUTPUT_BYTES) -> RunResult:
    """Run the compiler; stop it on timeout or when it prints more than max_bytes."""
    start = time.monotonic()
    proc = subprocess.Popen([str(binary), str(source)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)
    chunks: Dict[str, List[bytes]] = {"out": [], "err": []}
    sizes = {"out": 0, "err": 0}
    too_big = threading.Event()

    def pump(stream, key: str) -> None:
        for block in iter(lambda: stream.read(65536), b""):
            if sizes[key] < max_bytes:
                chunks[key].append(block)
            sizes[key] += len(block)
            if sizes[key] > max_bytes:
                too_big.set()
        stream.close()

    readers = [threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True)]
    for r in readers:
        r.start()
    timed_out = False
    deadline = start + timeout
    while proc.poll() is None:
        if too_big.is_set() or time.monotonic() > deadline:
            timed_out = not too_big.is_set()
            proc.kill()
            break
        time.sleep(0.01)
    proc.wait()
    for r in readers:
        r.join(timeout=5)
    stdout = _decode(b"".join(chunks["out"])[:max_bytes])
    stderr = _decode(b"".join(chunks["err"])[:max_bytes])
    if too_big.is_set():
        stderr += f"\n[test harness] output exceeded {max_bytes} bytes; process stopped\n"
        return RunResult(None, stdout, stderr, False, time.monotonic() - start, output_limit=True)
    return RunResult(None if timed_out else proc.returncode, stdout, stderr, timed_out,
                     time.monotonic() - start)


def _decode(data) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        text = data
    else:
        text = data.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_sections(stdout: str) -> Sections:
    result = Sections()
    current: Optional[str] = None
    for line in stdout.split("\n"):
        name = _marker(line)
        if name is not None:
            expected_index = len(result.order)
            if expected_index >= len(SECTION_ORDER) or SECTION_ORDER[expected_index] != name:
                result.problems.append(
                    f"section marker ==={name}=== out of order (seen so far: {result.order})"
                )
            result.order.append(name)
            result.body[name] = []
            current = name
            continue
        if current is None:
            if line:
                result.preamble.append(line)
        else:
            result.body[current].append(line)
    for lines in result.body.values():
        while lines and lines[-1] == "":
            lines.pop()
    if result.preamble:
        result.problems.append("unexpected text before ===TOKENS===: " + repr(result.preamble[:3]))
    return result


def _marker(line: str) -> Optional[str]:
    if line.startswith("===") and line.endswith("===") and len(line) > 6:
        name = line[3:-3]
        if name in SECTION_ORDER:
            return name
    return None


def sanitizer_env() -> Dict[str, str]:
    env = dict(os.environ)
    # The AST is never freed (a known, harmless leak at process exit), so leak
    # detection is turned off; memory-safety and UB errors still abort the run.
    env.setdefault("ASAN_OPTIONS", "detect_leaks=0:abort_on_error=0")
    env.setdefault("UBSAN_OPTIONS", "halt_on_error=1:print_stacktrace=1")
    return env


def sanitizer_report_in(stderr: str) -> bool:
    return ("ERROR: AddressSanitizer" in stderr
            or ": runtime error: " in stderr
            or "ERROR: LeakSanitizer" in stderr)


def python_version_ok() -> bool:
    return sys.version_info >= (3, 8)
