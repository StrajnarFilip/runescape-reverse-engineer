"""Export the click recorder as a readable, standard-library-only Windows script."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "python" / "rs3_reader"
OUTPUT = ROOT / "outputs" / "share" / "Click Recorder.pyw"

HEADER = '''"""Click Recorder for Windows 10/11 and Python 3.9+ with Tk.

Open the app and choose a window. Only Start recording begins a session.
Ctrl+Shift+F8 pauses or resumes. Ctrl+Shift+F9 stops and saves.
SQLite files stay under Click Recordings in your user folder.
This script does not upload data or generate input.
"""

from __future__ import annotations
'''

PORTABLE = '''
CLICK_ROOT = Path.home() / "Click Recordings"


def windows_library(name):
    """Load Windows functions for the recorder."""
    if os.name != "nt":
        raise OSError("Click Recorder requires Windows.")
    return ctypes.WinDLL(name, use_last_error=True)


def read_session(path):
    """Read eligible paths from the file just closed by this recorder."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        return _labelled_paths(click_reaches(connection))
'''


def build_script():
    """Copy recorder source and only its required helpers, preserving comments and formatting."""
    imports = {"from contextlib import closing", "from statistics import median"}
    blocks = []

    def include(filename, *names):
        source = (PACKAGE / filename).read_text(encoding="utf-8")
        lines = source.splitlines()
        missing = set(names)
        previous_assignment = False
        for node in ast.parse(source).body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if names or (
                    isinstance(node, ast.ImportFrom) and (node.level or node.module == "__future__")
                ):
                    continue
                imports.add(ast.get_source_segment(source, node))
                continue
            if isinstance(node, ast.Expr):
                continue  # Module docstring
            name = getattr(node, "name", None)
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
            if name == "CLICK_ROOT" or (names and name not in names):
                continue
            missing.discard(name)
            decorators = getattr(node, "decorator_list", ())
            first = decorators[0].lineno if decorators else node.lineno
            code = "\n".join(lines[first - 1 : node.end_lineno])
            if isinstance(node, ast.Assign) and previous_assignment:
                blocks[-1] += "\n" + code
            else:
                blocks.append(code)
            previous_assignment = isinstance(node, ast.Assign)
        if missing:
            raise ValueError(f"{filename} is missing {sorted(missing)}")

    include("rotation_keys.py", "bind")
    include("mouse_motion/windows.py", "MOUSE_BUTTONS", "DPI_PER_MONITOR_V2")
    include("mouse_motion/model.py", "Point", "MICRO_MOVE_PX")
    include(
        "mouse_motion/train.py",
        "NS_PER_MS",
        "PAUSE_MS",
        "MAX_STROKE_MS",
        "MAX_STRETCH",
        "MAX_STEP_PX",
        "MAX_BOUNDARY_STEP_PX",
        "MAX_MEAN_STEP_PX",
        "LONG_STROKE_STEPS",
        "_usable",
        "_period_ns",
        "_labelled_paths",
    )
    include("mouse_motion/clicks.py")
    include("mouse_motion/capture.py")
    include("mouse_motion/record.py")
    ordered = sorted(imports, key=lambda line: (line.startswith("from "), line))
    result = HEADER + "\n" + "\n".join(ordered) + "\n" + PORTABLE + "\n\n"
    result += "\n\n\n".join(blocks) + "\n"
    compile(result, OUTPUT.name, "exec")
    return result


if __name__ == "__main__":
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(build_script(), encoding="utf-8")
    print(OUTPUT)
