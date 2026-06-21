"""
Research Desk — Week 3 Project
===============================
Class hierarchy:
    Agent       — brain: chat(), _run_loop(), dispatch(), sessions
    REPLAgent   — terminal REPL + one-shot CLI
    TUIAgent    — Textual UI (in tui.py)

Usage:
    python agent.py                              # REPLAgent.run()
    python agent.py "What is quantum computing?" # REPLAgent.run_once()
    python agent.py --tui                        # TUIAgent.run()
    python agent.py --session abc123 "continue"
"""

import os
import sys
import json
import uuid
import argparse
from datetime import datetime, timezone

from openai import OpenAI
from dotenv import load_dotenv

from tools.web import web_search, web_fetch, WEB_TOOLS
from tools.papers import paper_search, read_paper, PAPER_TOOLS
from tools.files import (
    read_file,
    write_file,
    edit_file,
    list_files,
    TOOLS as FILE_TOOLS,
)

load_dotenv()

WORKSPACE_ROOT = os.path.abspath(os.environ.get("WORKSPACE_ROOT", "."))
SESSIONS_DIR = os.path.join(WORKSPACE_ROOT, ".agent", "sessions")
AGENTS_PATHS = (
    os.path.join(WORKSPACE_ROOT, "AGENTS.md"),
    os.path.join(WORKSPACE_ROOT, ".agent", "AGENTS.md"),
)
BASE_PROMPT = "You are Research Desk, a helpful research assistant."

MAX_ITERATIONS = 10

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.environ["OPENROUTER_API_KEY"],
)
DEFAULT_MODEL = os.environ.get("RESEARCH_DESK_MODEL", "deepseek/deepseek-v4-flash")


def create_session() -> str:
    """Return a new 8-char hex session ID."""
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    return uuid.uuid4().hex[:8]


def save_session(
    session_id: str,
    messages: list,
    title: str = "Untitled",
    tool_events: list | None = None,
) -> None:
    """Write session JSON to .agent/sessions/{id}.json"""
    path = os.path.join(SESSIONS_DIR, f"{session_id}.json")
    now = datetime.now(timezone.utc).isoformat()

    if os.path.isfile(path):
        with open(path, "r") as f:
            existing = json.load(f)
        created_at = existing.get("created_at", now)
        existing_tool_events = existing.get("tool_events", [])
    else:
        created_at = now
        existing_tool_events = []

    session = {
        "id": session_id,
        "title": title,
        "created_at": created_at,
        "updated_at": now,
        "messages": messages,
        "tool_events": tool_events if tool_events is not None else existing_tool_events,
    }
    with open(path, "w") as f:
        json.dump(session, f, indent=2)


def load_session(session_id: str) -> dict:
    """Load and return session dict including messages list."""
    path = os.path.join(SESSIONS_DIR, f"{session_id}.json")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"No session found with id: {session_id}")
    with open(path, "r") as f:
        return json.load(f)


def list_sessions() -> list[dict]:
    """Return sessions sorted by updated_at descending."""
    if not os.path.isdir(SESSIONS_DIR):
        return []

    summaries = []
    for filename in os.listdir(SESSIONS_DIR):
        if not filename.endswith(".json"):
            continue
        path = os.path.join(SESSIONS_DIR, filename)
        with open(path, "r") as f:
            data = json.load(f)
        summaries.append(
            {
                "id": data["id"],
                "title": data.get("title", "Untitled"),
                "updated_at": data.get("updated_at", ""),
            }
        )
    summaries.sort(key=lambda s: s["updated_at"], reverse=True)
    return summaries


def build_system_prompt() -> str:
    """Base prompt + AGENTS.md if it exists."""
    parts = [BASE_PROMPT]
    for path in AGENTS_PATHS:
        if os.path.isfile(path):
            with open(path, "r") as f:
                parts.append(f"## Project rules\n{f.read()}")
            break
    return "\n\n".join(parts)


TOOLS = FILE_TOOLS + WEB_TOOLS + PAPER_TOOLS

TOOL_REGISTRY = {
    "read_file": read_file,
    "write_file": write_file,
    "edit_file": edit_file,
    "list_files": list_files,
    "web_search": web_search,
    "web_fetch": web_fetch,
    "paper_search": paper_search,
    "read_paper": read_paper,
}


class Agent:
    """Core agent: loop, tools, sessions. No UI."""

    def __init__(
        self,
        workspace: str = ".",
        session_id: str | None = None,
        model: str = DEFAULT_MODEL,
    ):
        self.workspace = os.path.abspath(workspace)
        self.model = model
        if session_id:
            session = load_session(session_id)
            self.session_id = session_id
            self.messages = session["messages"]
            self.title = session.get("title", "Untitled")
            self.tool_log = session.get("tool_events", [])
        else:
            self.session_id = create_session()
            self.messages = [{"role": "system", "content": build_system_prompt()}]
            self.title = "Untitled"
            self.tool_log = []

    def chat(self, user_message: str) -> str:
        was_untitled = self.title == "Untitled"

        self.messages.append({"role": "user", "content": user_message})
        save_session(
            self.session_id, self.messages, title=self.title, tool_events=self.tool_log
        )
        answer = self._run_loop()
        save_session(
            self.session_id, self.messages, title=self.title, tool_events=self.tool_log
        )

        if was_untitled and len(self.messages) >= 3:
            self._maybe_auto_title()

        return answer

    def _maybe_auto_title(self) -> None:
        """
        After the first exchange in a fresh session, ask the model for a short
        title and save it. Best-effort: if this fails for any reason, the
        session just keeps its "Untitled" title rather than raising -- this
        runs inside chat(), so an exception here would otherwise take down
        an answer the user already received.
        """
        try:
            title_prompt = [
                {
                    "role": "system",
                    "content": (
                        "Reply with ONLY a concise 5-word-or-fewer title for "
                        "this conversation. No punctuation, no quotes."
                    ),
                },
                {"role": "user", "content": self.messages[1]["content"]},
                {
                    "role": "assistant",
                    "content": str(self.messages[-1].get("content") or ""),
                },
            ]
            response = client.chat.completions.create(
                model=self.model, messages=title_prompt
            )
            title = response.choices[0].message.content.strip().strip('"')
            if title:
                self.title = title
                save_session(
                    self.session_id,
                    self.messages,
                    title=self.title,
                    tool_events=self.tool_log,
                )
        except Exception:
            pass

    def run_once(self, prompt: str) -> str:
        return self.chat(prompt)

    def _run_loop(self) -> str:
        for _ in range(MAX_ITERATIONS):
            response = client.chat.completions.create(
                model=self.model,
                messages=self.messages,
                tools=TOOLS,
            )
            message = response.choices[0].message
            finish_reason = response.choices[0].finish_reason

            if finish_reason == "tool_calls":
                self.messages.append(message.model_dump(exclude_none=True))
                for tool_call in message.tool_calls:
                    self._emit(
                        "tool_call",
                        name=tool_call.function.name,
                        arguments=tool_call.function.arguments,
                    )
                    result = self.dispatch(tool_call)
                    self._emit(
                        "tool_result", name=tool_call.function.name, result=result
                    )
                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": result,
                        }
                    )
                    self.tool_log.append(
                        {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "tool": tool_call.function.name,
                            "arguments": tool_call.function.arguments,
                            "result_preview": str(result)[:300],
                        }
                    )
                save_session(
                    self.session_id,
                    self.messages,
                    title=self.title,
                    tool_events=self.tool_log,
                )

            elif finish_reason == "stop":
                self.messages.append(message.model_dump(exclude_none=True))
                return message.content
            else:
                self.messages.append(message.model_dump(exclude_none=True))
                return (
                    message.content or f"[Stopped early: finish_reason={finish_reason}]"
                )

        return (
            f"[Agent stopped after {MAX_ITERATIONS} iterations without a final answer]"
        )

    def dispatch(self, tool_call) -> str:
        name = tool_call.function.name
        try:
            arguments = json.loads(tool_call.function.arguments)
        except json.JSONDecodeError:
            return json.dumps(
                {"error": f"Invalid arguments JSON: {tool_call.function.arguments}"}
            )

        tool = TOOL_REGISTRY.get(name)
        if tool is None:
            return json.dumps({"error": f"Unknown tool: {name}"})
        try:
            result = tool(**arguments)
            return json.dumps(result)
        except Exception as e:
            return json.dumps({"error": str(e)})

    def _emit(self, event: str, **data) -> None:
        """Override in REPLAgent/TUIAgent for tool logging."""
        pass


class REPLAgent(Agent):
    """Terminal REPL + one-shot CLI."""

    def run(self) -> None:
        print(
            f"Research Desk [{self.session_id}: {self.title}] — /quit to exit, /sessions, /resume <id>"
        )
        while True:
            try:
                user_input = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user_input or user_input in ("/quit", "/exit"):
                break
            if user_input == "/sessions":
                self._print_sessions()
                continue
            if user_input.startswith("/resume"):
                parts = user_input.split(maxsplit=1)
                if len(parts) != 2:
                    print("Usage: /resume <session_id>\n")
                    continue
                self._resume(parts[1].strip())
                continue
            answer = self.chat(user_input)
            print(answer)
            print()

    def _print_sessions(self) -> None:
        sessions = list_sessions()
        if not sessions:
            print("No saved sessions yet.\n")
            return
        print("Saved sessions:")
        for s in sessions:
            marker = " (current)" if s["id"] == self.session_id else ""
            print(f" {s['id']} {s['title']} -updated {s['updated_at']}{marker}")
        print()

    def _resume(self, session_id: str) -> None:
        try:
            session = load_session(session_id)
        except FileNotFoundError as e:
            print(f"{e}\n")
            return
        self.session_id = session_id
        self.messages = session["messages"]
        self.title = session.get("title", "Untitled")
        print(f"Resumed [{self.session_id}: {self.title}]\n")

    def _emit(self, event: str, **data) -> None:
        if event == "tool_call":
            print(
                f"  [tool] {data.get('name')}({data.get('arguments')})", file=sys.stderr
            )
        elif event == "tool_result":
            preview = str(data.get("result"))[:200]
            print(f"  [result] {data.get('name')}: {preview}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="Research Desk agent")
    parser.add_argument("--tui", action="store_true", help="Launch the Textual UI")
    parser.add_argument(
        "--session", type=str, default=None, help="Resume an existing session by id"
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"OpenRouter model to use (default: {DEFAULT_MODEL}, or set RESEARCH_DESK_MODEL env var)",
    )
    parser.add_argument("prompt", nargs="*", help="One-shot question (omit for REPL)")
    args = parser.parse_args()

    if args.tui:
        from tui import TUIAgent

        TUIAgent(session_id=args.session, model=args.model).run()
        return

    agent = REPLAgent(session_id=args.session, model=args.model)

    if args.prompt:
        print(agent.run_once(" ".join(args.prompt)))
        return

    agent.run()


if __name__ == "__main__":
    main()
