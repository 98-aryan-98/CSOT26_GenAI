"""
ResearchBot TUI
================
Textual front-end for the agent loop defined in agent.py.

Layout:
  - Left panel:  chat log (conversation with the agent)
  - Right panel: tool activity log (every tool call + result, live)
  - Bottom:      input box

Key bindings:
  Ctrl+L : clear the displayed log (history is kept -- the agent still
           remembers the conversation, you've just cleared the screen)
  Ctrl+K : clear history AND display (fresh conversation)
  Ctrl+S : save the conversation so far to notes/research_<timestamp>.md
  Ctrl+Q : quit

Non-blocking calls: `run_research` is an async Textual worker. The blocking
OpenAI call inside agent.run_agent_loop is wrapped in asyncio.to_thread, and
the AlphaXiv MCP session is awaited directly -- so the UI stays responsive
(you can keep scrolling/typing) while a research request is in flight.
"""

import json
import os
from datetime import datetime

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Header, Footer, Input, RichLog

import agent


class ResearchApp(App):
    """A terminal research agent: chat panel + tool activity panel."""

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
        Binding("ctrl+l", "clear_display", "Clear display", priority=True),
        Binding("ctrl+k", "clear_history", "New chat", priority=True),
        Binding("ctrl+s", "save_notes", "Save notes", priority=True),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    TITLE = "ResearchBot"
    SUB_TITLE = "web + arXiv research agent"

    def __init__(self):
        super().__init__()
        self.messages = [{"role": "system", "content": agent.SYSTEM_PROMPT}]

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="panels"):
            yield RichLog(id="chat-log", wrap=True, markup=True, highlight=True)
            yield RichLog(id="tool-log", wrap=True, markup=True, highlight=True)
        yield Input(placeholder="Ask a research question and press Enter...", id="user-input")
        yield Footer()

    def on_mount(self) -> None:
        chat = self.query_one("#chat-log", RichLog)
        chat.write("[bold cyan]ResearchBot[/bold cyan]")
        chat.write(
            "Ask a research question. I can search the web, read pages, "
            "and look up papers via AlphaXiv.\n"
        )

        tool_log = self.query_one("#tool-log", RichLog)
        tool_log.write("[bold]Tool Activity[/bold]")
        tool_log.write("[dim]Tool calls and results will appear here.[/dim]\n")

        self.query_one("#user-input", Input).focus()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        user_text = event.value.strip()
        if not user_text:
            return

        input_box = self.query_one("#user-input", Input)
        input_box.value = ""
        input_box.disabled = True

        chat = self.query_one("#chat-log", RichLog)
        chat.write(f"\n[bold green]You:[/bold green] {user_text}")

        self.messages.append({"role": "user", "content": user_text})
        self.run_research()

    @work(exclusive=True)
    async def run_research(self) -> None:
        chat = self.query_one("#chat-log", RichLog)
        tool_log = self.query_one("#tool-log", RichLog)
        input_box = self.query_one("#user-input", Input)

        chat.write("[dim]Researching...[/dim]")

        def on_event(event_type: str, data: dict) -> None:
            if event_type == "mcp_status":
                if data.get("connected"):
                    tool_log.write(
                        f"[green]MCP connected[/green] -- tools: "
                        f"{', '.join(data.get('tools', []))}\n"
                    )
                else:
                    tool_log.write(
                        f"[yellow]AlphaXiv MCP unavailable:[/yellow] "
                        f"{data.get('error', 'unknown error')}"
                    )
                    tool_log.write("[dim]Continuing with web tools only.[/dim]\n")
            elif event_type == "tool_call":
                tool_log.write(
                    f"[bold]-> {data['name']}[/bold]({json.dumps(data['arguments'])})"
                )
            elif event_type == "tool_result":
                preview = data["result"][:300].replace("\n", " ")
                if len(data["result"]) > 300:
                    preview += " ..."
                tool_log.write(f"[dim]<- {data['name']}: {preview}[/dim]\n")

        try:
            answer = await agent.run_agent_loop(self.messages, on_event=on_event)
        except Exception as e:
            answer = f"Something went wrong while researching: {e}"
            tool_log.write(f"[red]Error:[/red] {e}")

        chat.write(f"\n[bold magenta]ResearchBot:[/bold magenta] {answer}")

        input_box.disabled = False
        input_box.focus()

    def action_clear_display(self) -> None:
        """Ctrl+L: clear what's on screen. Conversation history is untouched."""
        self.query_one("#chat-log", RichLog).clear()
        self.query_one("#tool-log", RichLog).clear()

    def action_clear_history(self) -> None:
        """Ctrl+K: wipe conversation history and the display. Fresh start."""
        self.messages = [{"role": "system", "content": agent.SYSTEM_PROMPT}]
        chat = self.query_one("#chat-log", RichLog)
        tool_log = self.query_one("#tool-log", RichLog)
        chat.clear()
        tool_log.clear()
        chat.write("[bold cyan]New conversation started.[/bold cyan]\n")

    def action_save_notes(self) -> None:
        """Ctrl+S: save the conversation so far as a markdown file in notes/."""
        os.makedirs("notes", exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join("notes", f"research_{ts}.md")

        lines = ["# Research Session", ""]
        for msg in self.messages:
            role = msg.get("role")
            content = msg.get("content")
            if not content:
                continue
            if role == "user":
                lines.append(f"## You\n\n{content}\n")
            elif role == "assistant":
                lines.append(f"## ResearchBot\n\n{content}\n")

        with open(path, "w") as f:
            f.write("\n".join(lines))

        self.query_one("#chat-log", RichLog).write(f"\n[dim]Saved notes to {path}[/dim]")


if __name__ == "__main__":
    ResearchApp().run()
