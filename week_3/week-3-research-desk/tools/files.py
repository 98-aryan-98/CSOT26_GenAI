"""
Sandboxed file tools — see week_3/2_agent_class.md

Implement:
  - resolve_path
  - read_file(path, start_line=1, read_lines=200)  — numbered lines, has_more
  - write_file(path, content)
  - edit_file(path, operation, start_line, end_line?, content?)  — replace | delete | append
  - list_files(path, pattern)
"""

# TODO: implement — see Build 2
import os
from dotenv import load_dotenv
import glob as glob_module

load_dotenv()

WORKSPACE_ROOT = os.path.abspath(os.environ.get("WORKSPACE_ROOT", "."))
MAX_ITERATIONS = 10
MAX_READ_CHARS = 12_000


def resolve_path(path: str) -> str:
    full = os.path.abspath(os.path.join(WORKSPACE_ROOT, path))
    if not (full == WORKSPACE_ROOT or full.startswith(WORKSPACE_ROOT + os.sep)):
        raise ValueError(f"Path escapes workspace: {path}")
    return full


def read_file(path: str, start_line: int = 1, read_lines: int = 200) -> dict:
    try:
        full = resolve_path(path)
        with open(full, "r") as f:
            all_lines = f.readlines()
        total_lines = len(all_lines)
        start_idx = max(start_line - 1, 0)
        end_idx = start_idx + read_lines
        window = all_lines[start_idx:end_idx]

        numbered = "".join(
            f"{start_idx + i + 1:>5}| {line}" for i, line in enumerate(window)
        )

        if len(numbered) > MAX_READ_CHARS:
            numbered = numbered[:MAX_READ_CHARS] + "\n[...truncated]"

        return {
            "content": numbered,
            "path": path,
            "total_lines": total_lines,
            "start_line": start_line,
            "lines_returned": len(window),
            "has_more": end_idx < total_lines,
        }
    except Exception as e:
        return {"error": str(e)}


def write_file(path: str, content: str) -> dict:
    try:
        full = resolve_path(path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            bytes_written = f.write(content)
        return {"success": True, "path": path, "bytes_written": bytes_written}
    except Exception as e:
        return {"error": str(e)}


def edit_file(
    path: str,
    operation: str,
    start_line: int,
    end_line: int | None = None,
    content: str | None = None,
) -> dict:
    try:
        full = resolve_path(path)
        with open(full, "r") as f:
            lines = f.readlines()

        def ensure_trailing_newline(text: str) -> list[str]:
            new_lines = text.split("\n")
            return [line + "\n" for line in new_lines]

        if operation == "replace":
            if end_line is None or content is None:
                return {"error": "replace requires end_line and content"}
            old_chunk = lines[start_line - 1 : end_line]
            new_chunk = ensure_trailing_newline(content)
            lines[start_line - 1 : end_line] = new_chunk
            preview = "".join(f"-{line}" for line in old_chunk) + "".join(
                f"+{line}" for line in new_chunk
            )

        elif operation == "delete":
            if end_line is None:
                return {"error": "delete requires end_line"}
            old_chunk = lines[start_line - 1 : end_line]
            del lines[start_line - 1 : end_line]
            preview = "".join(f"-{line}" for line in old_chunk)

        elif operation == "append":
            if content is None:
                return {"error": "append requires content"}
            new_chunk = ensure_trailing_newline(content)
            insert_at = start_line
            lines[insert_at:insert_at] = new_chunk
            preview = "".join(f"+{line}" for line in new_chunk)

        else:
            return {"error": "Unknown operation: {operation}"}

        with open(full, "w") as f:
            f.writelines(lines)

        return {
            "success": True,
            "path": path,
            "operation": operation,
            "diff_preview": preview,
            "new_total_lines": len(lines),
        }
    except Exception as e:
        return {"error": str(e)}


def list_files(path: str = ".", pattern: str = "*") -> dict:
    try:
        full = resolve_path(path)
        search_pattern = os.path.join(full, pattern)
        matches = glob_module.glob(search_pattern)
        relative = sorted(os.path.relpath(m, WORKSPACE_ROOT) for m in matches)
        return {"files": relative, "count": len(relative)}
    except Exception as e:
        return {"error": str(e)}


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a file from the workspace. Returns numbered lines so you can "
                "reference exact line numbers in edit_file. For large files, use "
                "start_line and read_lines to read a window, and check has_more to "
                "see if there's more content beyond what was returned."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "descrption": "Relative path to the file, e.g. 'notes/foo.md'",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "First line to read (1-indexed). Default 1.",
                    },
                    "read_lines": {
                        "type": "integer",
                        "description": "How many lines to return. Default 200.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": (
                "Create a new file or completely overwrite an existing one. "
                "Use this for new notes. To update an existing file, prefer edit_file instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path to write, e.g. 'notes/topic.md'",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full file content to write",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": (
                "Make a targeted line-level edit to an existing file: replace, delete, "
                "or append lines. Always read_file immediately before editing so your "
                "line numbers are accurate. Returns a diff preview of the change."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path to the file to edit",
                    },
                    "operation": {
                        "type": "string",
                        "enum": ["replace", "delete", "append"],
                        "description": "replace/delete need end_line; append needs content (start_line=0 inserts before line 1)",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "First line of the operation (1-indexed; 0 for append-at-top)",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "Last line, inclusive. Required for replace and delete.",
                    },
                    "content": {
                        "type": "string",
                        "description": "New text. Required for replace and append.",
                    },
                },
                "required": ["path", "operation", "start_line"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory matching a glob pattern. Use this to explore what's available before reading.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Directory to list, e.g. 'notes'. Default '.'",
                    },
                    "pattern": {
                        "type": "string",
                        "description": "Glob pattern, e.g. '*.md'. Default '*'",
                    },
                },
                "required": [],
            },
        },
    },
]
