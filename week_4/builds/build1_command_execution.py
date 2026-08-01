"""
Build 1: Command Execution
============================
A sandboxed run_command tool: search, inspect history, run tests — and,
once a human approves, make real changes to the repo.

Tasks:
  1. paths_within_sandbox(command, workspace_root) -> bool
  2. classify_command(command) -> "read_only" | "ask"
  3. run_command(command, cwd=WORKSPACE_ROOT, timeout=10) -> dict
  4. Wire run_command into the OpenAI tool schema (TOOLS)

Run directly: a read-only command should run immediately; a destructive
one should print a warning and wait for y/n before doing anything.
"""

import os
import shlex
import subprocess

WORKSPACE_ROOT = os.path.abspath(os.environ.get("WORKSPACE_ROOT", "."))
TIMEOUT_DEFAULT = 10
MAX_OUTPUT_CHARS = 8_000

# Known-safe: run immediately once the path check passes.
READ_ONLY_PREFIXES = (
    "grep", "find", "ls", "cat", "head", "tail", "wc",
    "git log", "git diff", "git status", "git blame", "git show",
    "pytest", "python -m pytest", "ruff", "flake8", "mypy",
)

# Known-destructive: always ask, even if they'd otherwise look harmless.
DESTRUCTIVE_PATTERNS = (
    "rm ", "mv ", ">", ">>", "git commit", "git push", "git checkout --",
    "pip install", "npm install", "curl ", "sudo ", "chmod ",
)


def paths_within_sandbox(command: str, workspace_root: str) -> bool:
    """
    Token-level check: no path-looking argument in `command` may resolve
    outside `workspace_root`.

    This is a heuristic, not a guarantee — see Lesson 1's caveat about
    pipes and command substitution. Still worth doing.
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        # Unparseable command (e.g. unclosed quote) -- let classify handle it,
        # don't incorrectly block it here.
        return True

    for token in tokens:
        # Only check tokens that look like paths (contain a separator or
        # start with "." -- flags like "-n" or plain words aren't paths).
        if os.path.sep in token or token.startswith("."):
            full = os.path.abspath(os.path.join(workspace_root, token))
            if not (full == workspace_root or full.startswith(workspace_root + os.sep)):
                return False
    return True


def classify_command(command: str) -> str:
    """
    Return "read_only" if `command` matches a known-safe prefix and no
    destructive pattern, otherwise "ask".

    Default to "ask" for anything unclassified — see Lesson 1.
    """
    stripped = command.strip()

    # Destructive patterns override everything — check these first.
    for pattern in DESTRUCTIVE_PATTERNS:
        if pattern in stripped:
            return "ask"

    # Known-safe prefixes run immediately.
    for prefix in READ_ONLY_PREFIXES:
        if stripped == prefix or stripped.startswith(prefix + " "):
            return "read_only"

    # Unclassified defaults to ask -- the safer choice.
    return "ask"


def _execute(command: str, cwd: str, timeout: int) -> dict:
    """Run the command and return a structured result dict."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=cwd,
            timeout=timeout,
            capture_output=True,
            text=True,
        )
        stdout = result.stdout
        truncated = False

        if len(stdout) > MAX_OUTPUT_CHARS:
            stdout = stdout[:MAX_OUTPUT_CHARS] + "\n[...truncated]"
            truncated = True

        return {
            "stdout": stdout,
            "stderr": result.stderr,
            "exit_code": result.returncode,
            "truncated": truncated,
        }
    except subprocess.TimeoutExpired:
        return {"error": f"command timed out after {timeout}s", "exit_code": -1}
    except Exception as e:
        return {"error": str(e), "exit_code": -1}


def run_command(command: str, cwd: str = WORKSPACE_ROOT, timeout: int = TIMEOUT_DEFAULT) -> dict:
    """
    Run a shell command, sandboxed to `cwd`.

    Behavior:
      - reject immediately if paths_within_sandbox() fails
      - if classify_command() == "read_only": execute right away
      - otherwise: print the command + a clear warning, input() for y/n,
        and block (return {"error": ...}) if the human declines
      - always: capture stdout/stderr/exit_code, truncate long output,
        and enforce `timeout`
    """
    if not paths_within_sandbox(command, cwd):
        return {
            "error": (
                f"blocked: command references a path outside the workspace: {command}"
            )
        }

    if classify_command(command) != "read_only":
        print(f"\n⚠️  WARNING: the agent wants to run a command that may write, delete, or install:")
        print(f"    {command}")
        try:
            approved = input("Allow this command? [y/N]: ").strip().lower() == "y"
        except (EOFError, KeyboardInterrupt):
            approved = False

        if not approved:
            return {"error": "blocked: user did not approve this command"}

    return _execute(command, cwd, timeout)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": (
                "Run a shell command in the workspace and return its output. "
                "Use this to search (grep/find), inspect history (git log/diff), "
                "run tests, or make a change. Read-only commands run immediately. "
                "Anything that writes, deletes, or installs will pause and ask the "
                "human operator for approval — expect that pause, it's not a failure."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The shell command to run.",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": (
                            f"Seconds before the command is killed. "
                            f"Default {TIMEOUT_DEFAULT}."
                        ),
                    },
                },
                "required": ["command"],
            },
        },
    }
]


if __name__ == "__main__":
    print("Read-only command (should run immediately):")
    print(run_command("git log --oneline -5"))

    print("\nDestructive command (should pause and ask for approval):")
    print(run_command("rm -rf /tmp/does-not-exist-example"))