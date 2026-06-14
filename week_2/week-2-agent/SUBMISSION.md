# SUBMISSION.md

## What I built and how the agent loop works

I built ResearchBot, a terminal research agent that can search the web, read pages in
full, and look up academic papers, then synthesise everything into a sourced answer.
It runs as a full-screen Textual app with three parts: a chat panel on the left, a
"tool activity" panel on the right that shows every tool call and result as it
happens, and an input box at the bottom.

The core of the project is `run_agent_loop()` in `agent.py`. It's an async loop that:
sends the conversation to the model with the available tools attached, checks whether
the response contains `tool_calls`, and if so runs each tool and appends the result
back into the message list with `role: "tool"`. This repeats (capped at 10 iterations)
until the model responds with no tool calls, which I treat as the final answer. The
tools available are `web_search` (Serper) and `web_fetch` (requests + trafilatura),
plus whatever tools the AlphaXiv MCP server exposes (`discover_papers`,
`get_paper_content`, etc.), which I fetch dynamically via `tools/list` and merge into
the same tool list the model sees. The loop doesn't care whether a tool is "local" or
"MCP" -- it just dispatches based on which set the tool name came from.

## A design decision: how I connected to AlphaXiv

The lesson's MCP example assumes a plain SSE server, but AlphaXiv's actual MCP server
uses Streamable HTTP with OAuth 2.0 -- their own docs say custom clients should bridge
through `npx mcp-remote <url>`, which handles the OAuth login and re-exposes the
server over stdio. I connected to that bridge using the same `stdio_client` pattern
the lesson used for a _local_ server, since from my code's perspective it looks
identical to a local process.

I also decided the MCP connection should be allowed to fail gracefully. If `npx`
isn't available, or the OAuth login hasn't happened, the agent logs that in the tool
panel and just continues with `web_search`/`web_fetch` only, instead of crashing the
whole app. Given that this depends on an external service and a one-time browser
login, I didn't want the entire TUI to be unusable if that one piece wasn't working.

## Something that surprised me

The thing that actually broke for me wasn't the agent logic at all -- it was the
keyboard shortcuts. `Ctrl+K` is supposed to clear the conversation, but in VS Code's
integrated terminal, pressing it just showed "waiting for second key of chord"
because VS Code intercepts `Ctrl+K` as a keybinding prefix before it even reaches the
terminal. Separately, even once I ran it in a standalone terminal, `Ctrl+K` _still_
didn't work the way I expected at first, because Textual's `Input` widget has its own
built-in `Ctrl+K` binding ("delete to end of line") that grabbed the key before my
app-level binding could. I had to mark my bindings as `priority=True` so the app-level
shortcuts win over the focused widget's own bindings. I hadn't thought about keyboard
shortcuts having this many layers (OS/editor -> terminal -> framework -> widget) all
able to intercept the same keypress.

## What I'd improve given more time

I'd add streaming so the model's answer appears token-by-token instead of all at once,
which would make the wait for multi-tool queries feel much shorter. I'd also keep the
AlphaXiv MCP session open across the whole conversation instead of reconnecting on
every message, since spawning the `mcp-remote` bridge each time adds noticeable
startup latency. Finally, I'd add a politeness delay between consecutive `web_fetch`
calls so the agent doesn't hammer the same site if it decides to read several pages in
a row.
