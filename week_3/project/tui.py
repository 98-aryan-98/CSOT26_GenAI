"""
TUIAgent — full-screen Textual UI inheriting from Agent.

Usage:
  python agent.py --tui

Tasks:
  1. class TUIAgent(Agent) — override _emit() for tool log panel
  2. class ResearchDeskApp(App) — layout, input, key bindings
  3. on_input_submitted -> worker -> self.chat() (inherited from Agent)
  4. Ctrl+L / Ctrl+K / Ctrl+Q from Week 2
"""

import os
from datetime import datetime

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Header, Footer, Input, RichLog

from agent import Agent, DEFAULT_MODEL


class TUIAgent(Agent):
    """Textual full-screen UI. Adds presentation only -- no loop/tool logic here."""

    def __init__(
        self,
        workspace: str = ".",
        session_id: str | None = None,
        model: str = DEFAULT_MODEL,
    ):
        # All session/loop/tool state comes from Agent.__init__ unchanged.
        super().__init__(workspace=workspace, session_id=session_id, model=model)
        self._app: "ResearchDeskApp | None" = None

    def _emit(self, event: str, **data) -> None:
        """Route tool activity into the TUI's tool-log panel instead of stderr."""
        if self._app is None:
            return  # not yet attached to a running app

        if event == "tool_call":
            self._app.log_tool_call(data.get("name"), data.get("arguments"))
        elif event == "tool_result":
            self._app.log_tool_result(data.get("name"), data.get("result"))

    def run(self) -> None:
        """Launch the Textual app, wired to this agent instance."""
        self._app = ResearchDeskApp(agent=self)
        self._app.run()


class ResearchDeskApp(App):
    """Textual App: chat panel + tool activity panel + input box."""

    CSS = """
    #panels {
        height: 1fr;
    }
 
    #chat-log {
        width: 2fr;
        border: round $accent;
        padding: 0 1;
    }
 
    #tool-log {
        width: 1fr;
        border: round $secondary;
        padding: 0 1;
    }
 
    #user-input {
        margin: 0 1;
    }
    """

    BINDINGS = [
        # priority=True so these win over the focused Input widget's own
        # bindings -- Textual's Input has a built-in ctrl+k ("delete to end
        # of line") that would otherwise swallow the keypress first.
        Binding("ctrl+l", "clear_display", "Clear display", priority=True),
        Binding("ctrl+k", "clear_history", "Clear history", priority=True),
        Binding("ctrl+s", "save_notes", "Save notes", priority=True),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    TITLE = "Research Desk"
    SUB_TITLE = "web + papers + notes, with memory"

    def __init__(self, agent: TUIAgent):
        super().__init__()
        self.agent = agent

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="panels"):
            yield RichLog(id="chat-log", wrap=True, markup=True, highlight=True)
            yield RichLog(id="tool-log", wrap=True, markup=True, highlight=True)
        yield Input(
            placeholder="Ask a research question and press Enter...", id="user-input"
        )
        yield Footer()

    def on_mount(self) -> None:
        chat = self.query_one("#chat-log", RichLog)
        chat.write("[bold cyan]Research Desk[/bold cyan]")
        chat.write(f"[dim]Session {self.agent.session_id}: {self.agent.title}[/dim]")
        chat.write(
            "Ask a research question. I can search the web, search and read papers, "
            "and save findings to notes/.\n"
        )

        tool_log = self.query_one("#tool-log", RichLog)
        tool_log.write("[bold]Tool Activity[/bold]")
        tool_log.write("[dim]Tool calls and results will appear here.[/dim]\n")

        self.query_one("#user-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        user_text = event.value.strip()
        if not user_text:
            return

        input_box = self.query_one("#user-input", Input)
        input_box.value = ""
        input_box.disabled = True

        chat = self.query_one("#chat-log", RichLog)
        chat.write(f"\n[bold green]You:[/bold green] {user_text}")
        chat.write("[dim]Thinking...[/dim]")

        self.run_research(user_text)

    @work(thread=True)
    def run_research(self, user_text: str) -> None:
        chat = self.query_one("#chat-log", RichLog)
        input_box = self.query_one("#user-input", Input)

        try:
            answer = self.agent.chat(user_text)
        except Exception as e:
            answer = f"Something went wrong while researching: {e}"
            self.call_from_thread(self.log_tool_result, "error", str(e))

        self.call_from_thread(
            chat.write, f"\n[bold magenta]Research Desk:[/bold magenta] {answer}"
        )
        self.call_from_thread(setattr, input_box, "disabled", False)
        self.call_from_thread(input_box.focus)

    # -----------------------------------------------------------------------
    # _emit hooks -- called from TUIAgent._emit, which may run on the worker
    # thread, so these go through call_from_thread to touch widgets safely.
    # -----------------------------------------------------------------------

    def log_tool_call(self, name: str, arguments) -> None:
        tool_log = self.query_one("#tool-log", RichLog)
        self.call_from_thread(tool_log.write, f"[bold]-> {name}[/bold]({arguments})")

    def log_tool_result(self, name: str, result) -> None:
        tool_log = self.query_one("#tool-log", RichLog)
        preview = str(result)[:300].replace("\n", " ")
        if len(str(result)) > 300:
            preview += " ..."
        self.call_from_thread(tool_log.write, f"[dim]<- {name}: {preview}[/dim]\n")

    # -----------------------------------------------------------------------
    # Key binding actions
    # -----------------------------------------------------------------------

    def action_clear_display(self) -> None:
        """Ctrl+L: clear what's on screen. Conversation history is untouched."""
        self.query_one("#chat-log", RichLog).clear()
        self.query_one("#tool-log", RichLog).clear()

    def action_clear_history(self) -> None:
        """
        Ctrl+K: clear history AND display, same session id (Week 2 behavior).

        Note: this overwrites the *same* session file on next save -- the
        prior turns in this session are not recoverable afterward. If you
        want to keep this conversation accessible later, prefer starting a
        genuinely new session instead of clearing this one.
        """
        self.agent.messages = [
            {"role": "system", "content": self.agent.messages[0]["content"]}
        ]

        chat = self.query_one("#chat-log", RichLog)
        tool_log = self.query_one("#tool-log", RichLog)
        chat.clear()
        tool_log.clear()
        chat.write("[bold yellow]History cleared.[/bold yellow]\n")

        chat = self.query_one("#chat-log", RichLog)
        tool_log = self.query_one("#tool-log", RichLog)
        chat.clear()
        tool_log.clear()
        chat.write(
            f"[bold cyan]New session started: {self.agent.session_id}[/bold cyan]\n"
        )

    def action_save_notes(self) -> None:
        """Ctrl+S: save the conversation transcript as a markdown file in notes/."""
        os.makedirs("notes", exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join("notes", f"session-{ts}.md")

        lines = [f"# Research Session {self.agent.session_id}", ""]
        for msg in self.agent.messages:
            role = msg.get("role")
            content = msg.get("content")
            if not content:
                continue
            if role == "user":
                lines.append(f"## You\n\n{content}\n")
            elif role == "assistant":
                lines.append(f"## Research Desk\n\n{content}\n")

        with open(path, "w") as f:
            f.write("\n".join(lines))

        self.query_one("#chat-log", RichLog).write(
            f"\n[dim]Saved transcript to {path}[/dim]"
        )
