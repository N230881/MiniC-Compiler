# MiniC Testing Guide

This guide explains the automated test suite in `tests/`: what it checks, how to run it on Linux, macOS and Windows, how to read failures, and how to add new tests.

## 1. What the suite does

One command builds the compiler and checks it:

```bash
python tests/run_tests.py
```

The runner does four things in order:

1. **Build.** It compiles every `*.c` file in the repository root with `gcc -Wall -Wextra -O2` into a temporary folder. The repository is not changed and no binary is left behind. If the build fails, the run fails.
2. **Fixture cases.** It runs every program listed in `tests/expected/*.json` through the compiler and checks the result against the expected values in that file.
3. **Automatic checks.** For every case that gets as far as the CFG stage, it also runs these checks without any extra setup:
   - **Optimizer checks:**
     - The optimizer leaves stores, prints, labels and jumps unchanged.
     - The size of the IR drops by exactly the number of instructions that dead-code elimination (DCE) reports it removed.
     - Every safely evaluable constant expression is folded.
     - Every folded value is correct.
     - Unused temporary instructions are removed unless they may trap.
   - **CFG check:** the printed CFG must exactly match an independent Python version of the leader algorithm, run on the optimized IR.
   - **Behaviour check (successful programs only):** a Python reference interpreter runs the *unoptimized* IR. Its output must match the output of the C virtual machine (VM), which runs the *optimized* IR. This shows the optimizer did not change what the program prints.
4. **Differential test.** It generates random MiniC programs from a fixed seed (default: 200 programs, seed 2026). It compiles each one as real C with the system C compiler, and the printed values must match MiniC's output exactly.

The exit status is `0` only if every step passes and at least one case ran. The other exit codes are:
- `1`: a test failed.
- `2`: the test setup is broken, for example no C compiler, a bad fixture, or a `.mc` file without a fixture.

### Results you will see

| Status | Meaning | Fails the run? |
| --- | --- | --- |
| `PASS` | All checks for the case held. | No |
| `FAIL` | At least one check did not hold. The reasons are printed below it. | Yes |
| `XFAIL` | A documented known bug (`known_issue` in the fixture) is still present. | No |
| `XPASS` | A known bug now behaves correctly. | Yes if the fixture says `"strict": true`. Remove `known_issue` from the fixture. |

## 2. Requirements

- **Python 3.8 or newer.** Only the standard library is used, so you don't need `pip install`.
- **A C compiler** on your `PATH`: GCC (recommended) or Clang. The runner tries, in order, `--cc`, `$CC`, `gcc`, `cc`, then `clang`.
- **Optional:** a GCC or Clang build with AddressSanitizer and UBSan, for `--sanitize`. This is not available with MinGW on Windows.

## 3. Running the tests

### Linux / macOS

```bash
cd MiniC-Compiler
python3 tests/run_tests.py
echo "exit code: $?"
```

On macOS, `gcc` is usually Apple Clang, which works. You can also install GCC with Homebrew and pass `--cc gcc-14` (or whichever version you have).

### Windows (PowerShell)

1. Install GCC, for example with MSYS2:
   - Install MSYS2, then run `pacman -S mingw-w64-ucrt-x86_64-gcc` in the MSYS2 UCRT64 terminal.
   - Add `C:\msys64\ucrt64\bin` to your `PATH`.
2. Install Python 3 from python.org and tick "Add to PATH".
3. Open a new PowerShell window and run:

```powershell
cd MiniC-Compiler
gcc --version
python tests\run_tests.py
echo "exit code: $LASTEXITCODE"
```

The runner adds `.exe` to the binaries it builds on Windows. It also turns Windows `\r\n` line endings into `\n` before comparing output.

### Useful options

| Command | What it does |
| --- | --- |
| `python tests/run_tests.py --list` | List every case with its category and kind. |
| `python tests/run_tests.py -k optimizer` | Run only the cases whose name or category contains "optimizer". The differential test is skipped when `-k` is used. |
| `python tests/run_tests.py -v` | On failure, also print the end of stdout and stderr. |
| `python tests/run_tests.py --show tests/cases/loop_for.mc` | Print every compiler section for one program, plus the reference interpreter result. Nothing is asserted. |
| `python tests/run_tests.py --sanitize` | Build with `-fsanitize=address,undefined` and fail on any sanitizer report. Leak detection is turned off, because the AST is never freed. |
| `python tests/run_tests.py --differential 0` | Skip the differential test. |
| `python tests/run_tests.py --differential 1000 --seed 7` | Run a bigger or different random sample. |
| `python tests/run_tests.py --compiler ./minicompiler` | Test a binary you already built, instead of building one. |
| `python tests/run_tests.py --cc clang --cflags "-Wall -O0"` | Use a different compiler or flags. |
| `python tests/run_tests.py --json-report report.json` | Also write the results as JSON. CI uses this. |
| `python tests/run_tests.py --timeout 3` | Change the per-run time limit (default 5 seconds). Timeout cases use their own `timeout_seconds`. |

## 4. How the compiler output is read

`main.c` prints each stage between fixed markers:

```
===TOKENS=== ===AST=== ===SEMANTIC=== ===IR=== ===OPTIMIZER===
===OPTIMIZED_IR=== ===CFG=== ===OUTPUT=== ===END===
```

The runner splits stdout on these exact lines. It also checks that they appear in this order.

- **Program output** is only the text between `===OUTPUT===` and `===END===`. Numbers in tokens, IR or CFG are never mistaken for program output.
- **Error messages** are read from stderr.
- **Where the compiler stopped:** when it calls `exit(1)`, the last marker that was printed shows the stage it stopped in. For example, a parse error stops in `AST`, a lexer error in `TOKENS`, and a runtime error in `OUTPUT`.

What the current compiler does with each kind of input:

| Situation | Exit code | Last section | stderr |
| --- | --- | --- | --- |
| Valid program | 0 | `END` | empty |
| Semantic error | **0** | `END`; `OUTPUT` says `(skipped: fix semantic errors first)` | `Semantic error at line N: ...` |
| Parse error | 1 | `AST` | `Parse error at line N: ...` |
| Lexer error | 1 | `TOKENS` | `Lexer error: unexpected character 'c' at line N` |
| Constant division by zero | 1 | OUTPUT (if executed) | Runtime error: division by zero |
| Division or modulo by zero at run time | 1 | `OUTPUT` (earlier prints are kept) | `Runtime error: division by zero` / `mod by zero` |
| Endless loop | never finishes | — | — |

## 5. Test layout

```
tests/
├── run_tests.py            # the command you run (CI runs the same one)
├── minic_harness/          # helper code used by run_tests.py
│   ├── compiler.py         # build, run with timeout/output limit, split sections
│   ├── cases.py            # fixture loading, schema validation, assertions
│   ├── tac.py              # IR parser, reference interpreter, CFG + optimizer checks
│   └── differential.py     # seeded random programs compared with GCC/Clang
├── cases/*.mc              # test programs (one main purpose each)
├── expected/*.json         # one fixture per case: what must happen
├── test1.mc                # original samples, also used as fixtures
└── test2_optimizer.mc
```

Each fixture must name its `.mc` file, and each `.mc` in `tests/cases/` must have a fixture. If either is missing, the run stops with exit code 2, so a test can't be skipped without anyone noticing.

### Coverage by category (55 cases)

| Category | Cases | Examples |
| --- | --- | --- |
| arithmetic | 6 | precedence, C-style `/` and `%` with negative numbers, unary operators, comparisons, `&&`/`||` precedence, int limits |
| assignment | 2 | declaration without a value reads as 0, reassignment, unusual identifiers |
| conditionals | 3 | `if` with no `else`, `else if` chains, the "dangling else" rule |
| loops | 3 | `while` and `for`, loops that run zero times, nested loops |
| programs | 4 | Fibonacci, primes, factorial + GCD, empty file |
| samples | 2 | the original `tests/test1.mc` and `tests/test2_optimizer.mc` |
| lexer / parser / codegen | 6 | exact token stream for every operator, exact AST shape, exact IR for `if` and `while` |
| optimizer | 6 | folding counts and output, no folding through variables, unused variable store **kept**, constant branch **kept**, folding inside loops |
| syntax_error / lexer_error | 9 | missing `;`, `)` or `}`, function definitions, `i++`, `break`, `@`, a single `&` |
| semantic_error | 6 | use or assignment before declaration, redeclaration, several errors at once, no block scope |
| runtime_error | 4 | division and modulo by zero, constant `1/0`, no short-circuit evaluation for `&&` |
| timeout | 2 | endless loops are stopped by the time limit |
| known_issue | 2 | Resolved regression tests: unreachable division by zero is skipped correctly; identifiers up to 255 characters are supported safely |

Some cases are named `limit_*`. They record what the compiler does **today** where it differs from C: there is no block scope, and `&&` always evaluates both sides. If you change the language on purpose, update those fixtures.

## 6. Fixture format

```json
{
  "description": "what this case proves",
  "source": "tests/cases/my_case.mc",
  "category": "loops",
  "kind": "ok",
  "output": ["0", "1", "2"]
}
```

`kind` decides what is required:

| kind | Required keys | What is always checked |
| --- | --- | --- |
| `ok` | `output` | exit 0, empty stderr, all sections present, `No semantic errors found.`, exact output, optimizer/CFG/behaviour checks |
| `semantic_error` | `stderr_contains` | exit 0, `Semantic errors found (see above).`, VM skipped |
| `error` | `exit_code`, `stopped_in`, `stderr_contains` | exit code, last section reached, no `===END===`, optional `output` printed before the error |
| `timeout` | `timeout_seconds` | the program is still running when the time limit is reached |

Optional checks:
- **Exact text of one compiler view:** `tokens` (as `"TYPE text"`), `ast`, `ir`, `optimized_ir`.
- **Lines that must or must not appear:** `ir_contains`, `optimized_ir_contains`, `optimized_ir_excludes`.
- **Numbers:** `optimizer` (`{"folded": n, "eliminated": m}`), `ir_instructions`, `optimized_ir_instructions`.
- **Known bugs:** `known_issue` (`{"reason": "...", "strict": true}`).

Unknown keys are rejected, so a typo can't turn a check off without you noticing.

Avoid variable names like `t3` or `L1`. They look the same as temporaries and labels in the printed IR. If you use them, the runner reports a failure instead of guessing.

## 7. Adding a test

1. Write a small program in `tests/cases/<name>.mc` that tests one thing.
2. Work out the expected result **yourself**, from the language rules or by writing the same program in C. Don't copy the compiler's output: the test is only useful if the expectation comes from somewhere else.
3. Look at what the compiler actually does with `python tests/run_tests.py --show tests/cases/<name>.mc`.
4. Write `tests/expected/<name>.json` with the expected values.
5. Run `python tests/run_tests.py -k <name>`, then run the full suite.
6. When you fix a bug, add a test that failed before the fix. For a known bug you aren't fixing yet, add `known_issue` so it shows as `XFAIL`.

## 8. When a test fails

1. Read the lines printed under `FAIL`. They say what was expected and what actually happened, for example `program output: expected ['14'], got ['15']`.
2. Re-run just that case with more detail: `python tests/run_tests.py -k <name> -v`.
3. Look at every stage: `python tests/run_tests.py --show tests/cases/<name>.mc`.
4. Use this table to find the likely cause:

| Message | Likely cause |
| --- | --- |
| `FAIL: build` | A compile error in a `.c` file. The full GCC output is printed. |
| `program output: expected ... got ...` | Wrong lowering in `codegen.c`, wrong VM behaviour in `vm.c`, or wrong operator logic in `ops.c`. |
| `behaviour changed: unoptimized IR prints ...` | The optimizer changed what the program does. Look at `optimizer.c`. |
| `optimizer invariant: constant expression not folded` | `constantFold()` missed a case. |
| `optimizer invariant: dead temp left after DCE` | `deadCodeEliminate()` stopped too early. |
| `CFG does not match the leader algorithm` | `cfg.c` has a wrong leader or edge. The message includes a diff. |
| `expected to stop in section AST, stopped in ...` | The parser accepted bad input, or rejected good input. |
| `killed by signal 11` / `signal 6` | A crash (segfault or abort). Run with `--sanitize` to find the line. |
| `stderr does not contain ...` | The wording or line number of a diagnostic changed. If the change is on purpose, update the fixture. |
| `differential: N mismatch(es)` | MiniC and C disagree. The failing program is printed so you can turn it into a fixture. |
| `SETUP ERROR` | A missing compiler, an invalid fixture, or a `.mc` without a fixture. |

## 9. Continuous integration

`.github/workflows/tests.yml` runs on every push, every pull request, and on manual runs ("Run workflow"). It has two jobs:

- **Build and test (GCC):** runs `python tests/run_tests.py --json-report test-report.json`. This is the same command as local development, and it uploads the JSON report as an artifact.
- **Memory-safety check (ASan + UBSan):** runs `python tests/run_tests.py --sanitize --differential 50`.

To see the results, open the repository on GitHub, click **Actions**, then **MiniC Compiler Tests**, then a run, then a job. A red X on a commit means a job failed. The log shows the same `FAIL` lines you would see locally.

Add a status badge only after a run on `main` has passed:

```markdown
![Tests](https://github.com/N230881/MiniC-Compiler/actions/workflows/tests.yml/badge.svg)
```

## 10. What the suite does not show

- **No coverage number.** No coverage tool is set up, so don't quote a coverage percentage.
- **No performance claim.** The optimizer tests check that the IR changes correctly and that behaviour stays the same. They don't measure speed.
- **Limits of the differential test.** It compares MiniC with C on one family of random programs: integer expressions, `if`, `for` and `while`. It is strong evidence for those features, not a proof that the compiler is correct. Programs that would overflow a 32-bit `int` are skipped, because that is undefined behaviour in C.
- **Dead-code elimination is limited.** It only removes unused *temporaries*. A store to an unused variable (`unused = t2`) stays in the IR, and `opt_dce_keeps_variable_store` checks exactly that.
- **Resolved bugs.** Both original known issues now pass as regression tests. Future known issues can be marked XFAIL.
