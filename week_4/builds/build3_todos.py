"""
Build 3: Todo Tools
======================
A todo list the model maintains itself — what it's planning to do, what
it's actually done, and how it'll know each item really worked.

This build is intentionally less prescriptive than Builds 1 and 2. You
decide the exact shape of a todo and how the list is stored — in memory,
in a dict, in a JSON file under .agent/, however you like. The one hard
requirement, from Lesson 2: every todo needs a short title, a
description, and a verification method — some concrete, checkable way
to know the item is actually done ("run pytest tests/test_auth.py and
confirm exit code 0"), not just a status flag the model sets on its own
say-so.

Tasks (design these yourself — the signatures below are a starting
point, not a contract you have to match):
  1. add_todos(...)  — add one or more todos to the list
  2. get_todos(...)  — return the current list, however you choose to
     filter or shape it
  3. mark_todo(...)  — update a todo's status
  4. Once you've settled on a shape, write the TOOLS schema yourself
     and wire it into the agent loop's stop condition (Lesson 2) — the
     loop shouldn't consider itself done while a todo is incomplete.

Questions to resolve before you write code — there's no single right
answer, but you should be able to defend whatever you pick:
  - What does "status" need to express? pending/in_progress/completed
    is Lesson 2's minimum — is that enough once verification enters
    the picture, or do you need something like "blocked" too?
  - Should mark_todo require evidence (e.g. a command's exit code)
    before it'll accept "completed," and refuse otherwise? Lesson 2's
    "Completed Should Mean Verified, Not Just Claimed" argues yes —
    decide how strict to make that in code.
  - Where does the list live, and what survives a resumed session
    (Week 3)? A module-level list won't survive a process restart;
    is that good enough for this build, or do you need it on disk?
  - Should add_todos take one todo or a whole plan at once? (Lesson 2's
    todo_write always sends the full current list back — you don't
    have to copy that design, but know why it might matter.)

Run directly once you've implemented something real: add a couple of
todos, mark one in_progress, try to mark it completed without evidence
and see whether your own rules let that happen, then get_todos() and
confirm the list reflects what you'd expect.
"""

from datetime import datetime, timezone
 
_todos: dict[str, dict] = {}
_next_id: int = 1
 
 
def _new_id() -> str:
    global _next_id
    tid = str(_next_id)
    _next_id += 1
    return tid
 
 
def add_todos(items: list[dict]) -> dict:
    """
    Add one or more todo items to the list in one call.
 
    Each item must have:
      - title (str): short summary
      - description (str): what exactly needs to happen
      - verification (str): the concrete command that proves this is done
 
    Returns the full current todo list after adding.
    """
    if not isinstance(items, list) or not items:
        return {"error": "items must be a non-empty list of todo dicts"}
 
    added = []
    for item in items:
        if "title" not in item or "description" not in item or "verification" not in item:
            return {
                "error": (
                    f"Each todo must have 'title', 'description', and 'verification'. "
                    f"Got: {list(item.keys())}"
                )
            }
 
        status = item.get("status", "pending")
        if status not in ("pending", "in_progress", "completed", "blocked"):
            return {"error": f"Invalid status '{status}'"}
 
        tid = _new_id()
        todo = {
            "id": tid,
            "title": item["title"],
            "description": item["description"],
            "verification": item["verification"],
            "status": status,
            "evidence": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        _todos[tid] = todo
        added.append(tid)
 
    return {"added": added, "todos": list(_todos.values())}
 
 
def get_todos(status_filter: str | None = None) -> dict:
    """Return the current todo list, optionally filtered by status."""
    todos = list(_todos.values())
 
    if status_filter is not None:
        if status_filter not in ("pending", "in_progress", "completed", "blocked"):
            return {"error": f"Invalid status_filter '{status_filter}'"}
        todos = [t for t in todos if t["status"] == status_filter]
 
    incomplete = [t for t in _todos.values() if t["status"] in ("pending", "in_progress")]
    return {
        "todos": todos,
        "total": len(_todos),
        "incomplete_count": len(incomplete),
        "all_complete": len(incomplete) == 0 and len(_todos) > 0,
    }
 
 
def mark_todo(id: str, status: str, evidence: str | None = None) -> dict:
    """
    Update a todo's status.
 
    "completed" requires a non-empty evidence string -- the verification
    command's exit code or output. Without it the call is rejected.
    """
    if id not in _todos:
        return {"error": f"No todo with id '{id}'."}
 
    if status not in ("pending", "in_progress", "completed", "blocked"):
        return {"error": f"Invalid status '{status}'"}
 
    if status == "completed":
        if not evidence or not evidence.strip():
            return {
                "error": (
                    "Cannot mark a todo 'completed' without evidence. "
                    "Provide the verification command's exit code or output -- "
                    "e.g. 'python -m pytest tests/test_auth.py exited 0'. "
                    "Run the verification command first, then mark complete."
                )
            }
 
    _todos[id]["status"] = status
    _todos[id]["evidence"] = evidence
    _todos[id]["updated_at"] = datetime.now(timezone.utc).isoformat()
 
    incomplete = [t for t in _todos.values() if t["status"] in ("pending", "in_progress")]
 
    return {
        "todo": _todos[id],
        "all_complete": len(incomplete) == 0,
        "incomplete_count": len(incomplete),
    }
 
 
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_todos",
            "description": (
                "Record your plan as a list of todos before starting multi-step work. "
                "Call this once at the start with your full plan. Each todo needs a "
                "title, description, and a concrete verification method (the command "
                "that proves it is actually done). Update statuses with mark_todo."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "description": "List of todo items.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "description": {"type": "string"},
                                "verification": {
                                    "type": "string",
                                    "description": "Command or check that proves this is done.",
                                },
                                "status": {
                                    "type": "string",
                                    "enum": ["pending", "in_progress", "completed", "blocked"],
                                },
                            },
                            "required": ["title", "description", "verification"],
                        },
                    }
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_todos",
            "description": (
                "Return the current todo list. Check this to see what is pending, "
                "in progress, or blocked. Use status_filter to focus on incomplete items."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "status_filter": {
                        "type": "string",
                        "enum": ["pending", "in_progress", "completed", "blocked"],
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mark_todo",
            "description": (
                "Update a todo's status. To mark something 'completed' you must "
                "provide evidence -- the actual exit code or output from the "
                "verification command. Do not mark completed without running verification first."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "The todo id from get_todos() or add_todos()."},
                    "status": {
                        "type": "string",
                        "enum": ["pending", "in_progress", "completed", "blocked"],
                    },
                    "evidence": {
                        "type": "string",
                        "description": "Required when status='completed': verification command output or exit code.",
                    },
                },
                "required": ["id", "status"],
            },
        },
    },
]
 
 
if __name__ == "__main__":
    print("=== add_todos: write a two-item plan ===")
    result = add_todos([
        {
            "title": "Run failing test",
            "description": "Run pytest to confirm the test fails and read the traceback.",
            "verification": "python -m pytest tests/test_auth.py exits non-zero",
        },
        {
            "title": "Fix the bug and verify",
            "description": "Edit the source file to fix the root cause.",
            "verification": "python -m pytest tests/test_auth.py exits 0",
        },
    ])
    print(f"Added: {result['added']}")
 
    print("\n=== mark in_progress ===")
    r = mark_todo("1", "in_progress")
    print(f"status: {r['todo']['status']}, all_complete: {r['all_complete']}")
 
    print("\n=== try completed WITHOUT evidence (should be rejected) ===")
    r = mark_todo("1", "completed")
    print("rejected:", r.get("error"))
 
    print("\n=== mark completed WITH evidence ===")
    r = mark_todo("1", "completed", evidence="pytest exited 1 as expected")
    print(f"status: {r['todo']['status']}, evidence: {r['todo']['evidence']}")
 
    print("\n=== get_todos ===")
    r = get_todos()
    print(f"total: {r['total']}, incomplete: {r['incomplete_count']}, all_complete: {r['all_complete']}")
 
    print("\n=== mark second completed ===")
    r = mark_todo("2", "completed", evidence="python -m pytest tests/test_auth.py exited 0")
    print(f"all_complete: {r['all_complete']}")
 
    print("\n=== final get_todos ===")
    r = get_todos()
    print(f"all_complete: {r['all_complete']}, incomplete: {r['incomplete_count']}")
