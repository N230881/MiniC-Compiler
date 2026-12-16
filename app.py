import streamlit as st
import subprocess
import tempfile
import os
import glob
import hashlib

# --------------------------------------------------
# 1. Page configuration
# --------------------------------------------------

st.set_page_config(
    page_title="MiniC Compiler",
    page_icon="⚙️",
    layout="wide"
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# --------------------------------------------------
# 2. Find compiler source files
# --------------------------------------------------

SOURCE_FILES = sorted(
    glob.glob(os.path.join(BASE_DIR, "*.c"))
)

HEADER_FILES = sorted(
    glob.glob(os.path.join(BASE_DIR, "*.h"))
)


# --------------------------------------------------
# 3. Detect changes in compiler source code
# --------------------------------------------------

def source_hash():
    digest = hashlib.sha256()

    for path in SOURCE_FILES + HEADER_FILES:
        digest.update(os.path.basename(path).encode())

        with open(path, "rb") as file:
            digest.update(file.read())

    return digest.hexdigest()


# --------------------------------------------------
# 4. Automatically build compiler on Linux
# --------------------------------------------------

@st.cache_resource
def build_linux_compiler(version):

    if not SOURCE_FILES:
        raise RuntimeError("No C source files found.")

    build_dir = tempfile.mkdtemp(prefix="minic_build_")

    compiler_path = os.path.join(
        build_dir, "minicompiler"
    )

    result = subprocess.run(
        [
            "gcc",
            "-Wall",
            "-Wextra",
            "-O2",
            "-o",
            compiler_path
        ] + SOURCE_FILES,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BASE_DIR
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr)

    return compiler_path


# --------------------------------------------------
# 5. Select compiler based on operating system
# --------------------------------------------------

try:

    if os.name == "nt":

        COMPILER_PATH = os.path.join(
            BASE_DIR, "minicompiler.exe"
        )

    else:

        COMPILER_PATH = build_linux_compiler(
            source_hash()
        )

except Exception as e:

    st.error(f"Compiler build failed: {e}")
    st.stop()


# --------------------------------------------------
# 6. Website heading
# --------------------------------------------------

st.title("⚙️ MiniC Compiler")

st.caption(
    "A mini compiler built in C — "
    "Lexical Analysis → Syntax Analysis → "
    "Semantic Analysis → Intermediate Code → "
    "Optimization → Control Flow Graph → "
    "Virtual Machine"
)


# --------------------------------------------------
# 7. Default MiniC program
# --------------------------------------------------

DEFAULT_CODE = """int a = 2 + 3 * 4;
int unused = 100 + 200;
int b = 10;

print(a);
print(b);

if (a > 5) {
    print(1);
} else {
    print(0);
}

int i = 0;
int sum = 0;

while (i < 5) {
    sum = sum + i;
    i = i + 1;
}

print(sum);
"""


# --------------------------------------------------
# 8. Source code editor
# --------------------------------------------------

st.subheader("Source Code (MiniC)")

source_code = st.text_area(
    "Write your MiniC program here:",
    value=DEFAULT_CODE,
    height=350
)


# --------------------------------------------------
# 9. Separate compiler output into sections
# --------------------------------------------------

def parse_sections(output):

    sections = {}
    current_section = None

    for line in output.splitlines():

        marker = line.strip()

        if marker.startswith("===") and marker.endswith("==="):

            current_section = marker.strip("=").strip()

            sections[current_section] = []

        elif current_section is not None:

            sections[current_section].append(line)

    return {
        name: "\n".join(lines).strip()
        for name, lines in sections.items()
    }


# --------------------------------------------------
# 10. Compile and Run button
# --------------------------------------------------

if st.button("▶️ Compile & Run", type="primary"):

    if not source_code.strip():

        st.warning("Please enter a MiniC program.")

    elif not os.path.isfile(COMPILER_PATH):

        st.error("Compiler executable not found.")

        st.code(
            "gcc -Wall -Wextra -O2 "
            "-o minicompiler.exe *.c",
            language="bash"
        )

    else:

        src_path = None

        try:

            # Create a temporary MiniC source file

            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".mc",
                delete=False,
                encoding="utf-8"
            ) as file:

                file.write(source_code)

                src_path = file.name

            # Execute the MiniC compiler

            result = subprocess.run(
                [COMPILER_PATH, src_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                cwd=BASE_DIR
            )

            # Separate compiler output

            sections = parse_sections(result.stdout)

            # Display success or error

            if result.returncode == 0:

                st.success("Compilation successful!")

            else:

                st.error(
                    result.stderr.strip()
                    or "Compilation or execution failed."
                )

            # Create eight compiler tabs

            tabs = st.tabs([
                "📤 Output",
                "🔤 Tokens",
                "🌳 AST",
                "🔍 Semantic",
                "📝 IR",
                "⚡ Optimizer",
                "✨ Optimized IR",
                "🔗 CFG"
            ])

            # Tab 1: Program output

            with tabs[0]:

                st.subheader("Program Output")

                st.code(
                    sections.get(
                        "OUTPUT",
                        "No output available."
                    ) or "No output.",
                    language="text"
                )

            # Tab 2: Lexical analysis

            with tabs[1]:

                st.subheader("Tokens (Lexical Analysis)")

                st.code(
                    sections.get(
                        "TOKENS",
                        "No tokens available."
                    ),
                    language="text"
                )

            # Tab 3: Syntax analysis

            with tabs[2]:

                st.subheader("Abstract Syntax Tree")

                st.code(
                    sections.get(
                        "AST",
                        "No AST available."
                    ),
                    language="text"
                )

            # Tab 4: Semantic analysis

            with tabs[3]:

                st.subheader("Semantic Analysis")

                st.code(
                    sections.get(
                        "SEMANTIC",
                        "No semantic information available."
                    ),
                    language="text"
                )

            # Tab 5: Intermediate representation

            with tabs[4]:

                st.subheader("Intermediate Code")

                st.code(
                    sections.get(
                        "IR",
                        "No intermediate code available."
                    ),
                    language="text"
                )

            # Tab 6: Optimizer

            with tabs[5]:

                st.subheader("Optimization Report")

                st.caption(
                    "Folds safe constant expressions and "
                    "removes unused temporary instructions "
                    "when safe. Variable stores and potentially "
                    "trapping operations are preserved."
                )

                st.code(
                    sections.get(
                        "OPTIMIZER",
                        "No optimization report available."
                    ),
                    language="text"
                )

            # Tab 7: Optimized intermediate code

            with tabs[6]:

                st.subheader("Optimized Intermediate Code")

                st.code(
                    sections.get(
                        "OPTIMIZED_IR",
                        "No optimized code available."
                    ),
                    language="text"
                )

            # Tab 8: Control flow graph

            with tabs[7]:

                st.subheader("Control Flow Graph")

                st.code(
                    sections.get(
                        "CFG",
                        "No CFG available."
                    ),
                    language="text"
                )

        except subprocess.TimeoutExpired:

            st.error(
                "Execution timed out after 5 seconds. "
                "Check for infinite loops."
            )

        except OSError as e:

            st.error(f"Unable to execute compiler: {e}")

        except Exception as e:

            st.error(f"Unexpected error: {e}")

        finally:

            if src_path and os.path.exists(src_path):

                os.unlink(src_path)


# --------------------------------------------------
# 11. Current compiler limitations
# --------------------------------------------------

st.divider()

st.caption(
    "Current limits: Identifiers up to 255 characters | "
    "No nested variable scopes | "
    "No short-circuit logical evaluation"
)