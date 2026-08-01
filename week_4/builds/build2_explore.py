"""
Build 2: Finding Code (grep + AST Outline)
=============================================
Two tools for finding the right place in a codebase you've never seen:
search file contents by pattern, and get a structural outline of a
single file without reading the whole thing.

Tasks:
  1. resolve_path(path) -> str | None
  2. grep(pattern, path=".", case_sensitive=False, max_results=50) -> dict
  3. list_definitions(path) -> dict   — AST-aware: list every function/class
     declared in a Python file, with line numbers
  4. Wire grep + list_definitions into TOOLS

Real-world reference for #3: Aider's repo map does this across an entire
multi-language repo using tree-sitter "tag" queries (see
https://aider.chat/2023/10/22/repomap.html and the implementation at
https://github.com/Aider-AI/aider/blob/main/aider/repomap.py), then ranks
files by reference count with PageRank. That's the bonus-tier "repo map"
challenge (see the README) — list_definitions here is the Python-only,
stdlib-`ast`-based version, scoped to one file at a time. See
https://docs.python.org/3/library/ast.html for the module reference;
every `ast.FunctionDef`/`ast.AsyncFunctionDef`/`ast.ClassDef` node carries
`.name`, `.lineno`, and `.end_lineno` once parsed.

Test this against a real external repo, not this file's own directory —
clone something like https://github.com/pallets/flask into ../target_repo
and point WORKSPACE_ROOT at it before running the demo below.

Run directly: grep for a common pattern, then outline the first match.
"""

import ast
import os
import re

WORKSPACE_ROOT = os.path.abspath(os.environ.get("WORKSPACE_ROOT", "."))
MAX_GREP_RESULTS = 50
EXCLUDE_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}


def resolve_path(path: str) -> str | None:
    """Resolve `path` inside WORKSPACE_ROOT; return None if it escapes."""
    full = os.path.abspath(os.path.join(WORKSPACE_ROOT, path))
    if not (full == WORKSPACE_ROOT or full.startswith(WORKSPACE_ROOT + os.sep)):
        return None
    return full


def grep(
    pattern: str,
    path: str = ".",
    case_sensitive: bool = False,
    max_results: int = MAX_GREP_RESULTS,
) -> dict:
    """
    Search file contents for `pattern` under `path`.

    Return: {"matches": [{"file": ..., "line": ..., "text": ...}, ...],
             "truncated": bool, "total_matches": int}
    """
    full_path = resolve_path(path)
    if full_path is None:
        return {"error": f"Path escapes workspace: {path}"}

    flags = 0 if case_sensitive else re.IGNORECASE
    matches = []
    total = 0

    for root, dirs, files in os.walk(full_path):
        # prune excluded directories in-place so os.walk doesn't descend
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]

        for filename in files:
            filepath = os.path.join(root, filename)

            # skip obviously binary files by extension
            if any(filename.endswith(ext) for ext in (
                ".pyc", ".png", ".jpg", ".jpeg", ".gif", ".pdf",
                ".zip", ".tar", ".gz", ".exe", ".bin", ".so", ".dylib",
            )):
                continue

            try:
                with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, start=1):
                        if re.search(pattern, line, flags):
                            total += 1
                            if len(matches) < max_results:
                                matches.append({
                                    "file": os.path.relpath(filepath, WORKSPACE_ROOT),
                                    "line": lineno,
                                    "text": line.rstrip(),
                                })
            except (PermissionError, IsADirectoryError):
                continue

    return {
        "matches": matches,
        "total_matches": total,
        "truncated": total > max_results,
    }


def list_definitions(path: str) -> dict:
    """
    Parse a Python file with `ast` and return every function/class it
    declares, in source order, with line numbers.

    Return: {"definitions": [
                {"kind": "function" | "async function" | "class" | "method",
                 "name": ...,
                 "line": ...,
                 "end_line": ...},
                ...
             ]}
    or {"error": ...} on a path outside the sandbox, missing file, or
    SyntaxError (not valid Python).
    """
    full_path = resolve_path(path)
    if full_path is None:
        return {"error": f"Path escapes workspace: {path}"}

    if not os.path.isfile(full_path):
        return {"error": f"File not found: {path}"}

    try:
        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
            source = f.read()
    except Exception as e:
        return {"error": str(e)}

    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return {"error": f"SyntaxError: {e}"}

    definitions = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            definitions.append({
                "kind": "class",
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno,
            })
            # Walk the class body for methods
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    definitions.append({
                        "kind": "method",
                        "name": item.name,
                        "line": item.lineno,
                        "end_line": item.end_lineno,
                    })
                elif isinstance(item, ast.AsyncFunctionDef):
                    definitions.append({
                        "kind": "async method",
                        "name": item.name,
                        "line": item.lineno,
                        "end_line": item.end_lineno,
                    })

        elif isinstance(node, ast.FunctionDef) and not _is_method(node, tree):
            definitions.append({
                "kind": "function",
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno,
            })
        elif isinstance(node, ast.AsyncFunctionDef) and not _is_method(node, tree):
            definitions.append({
                "kind": "async function",
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno,
            })

    # Sort by line number so the output reads top-to-bottom
    definitions.sort(key=lambda d: d["line"])

    return {"definitions": definitions, "file": path}


def _is_method(node, tree) -> bool:
    """Return True if `node` is directly inside a ClassDef body."""
    for parent in ast.walk(tree):
        if isinstance(parent, ast.ClassDef):
            if node in parent.body:
                return True
    return False


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": (
                "Search file contents for a pattern across the workspace. "
                "Use this before read_file when you don't already know which "
                "file you need. Returns file, line number, and matching text."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Text or regex to search for."},
                    "path": {"type": "string", "description": "Subdirectory to search. Default workspace root."},
                    "case_sensitive": {"type": "boolean", "description": "Default false."},
                    "max_results": {"type": "integer", "description": f"Cap on matches. Default {MAX_GREP_RESULTS}."},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_definitions",
            "description": (
                "List the functions and classes declared in a Python file, "
                "with line numbers, without reading the whole file. Use this "
                "right after grep to decide which match is worth reading in "
                "full with read_file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to a Python file."},
                },
                "required": ["path"],
            },
        },
    },
]


if __name__ == "__main__":
    print("Searching for top-level function definitions ('def '):")
    result = grep("def ", max_results=10)
    print(result)

    if result and result.get("matches"):
        first_file = result["matches"][0]["file"]
        print(f"\nOutline of {first_file}:")
        print(list_definitions(first_file))