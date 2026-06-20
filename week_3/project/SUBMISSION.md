# SUBMISSION.md

## What I built

Research Desk: a research agent with persistent memory. `Agent` holds the loop,
tools, and session I/O; `REPLAgent` and `TUIAgent` inherit it unchanged and only
add their own `run()` and `_emit()`. Eight tools total — `web_search`/`web_fetch`,
`paper_search`/`read_paper` (hand-written against the Hugging Face Papers API,
replacing Week 2's AlphaXiv MCP), and four sandboxed file tools. Conversations save
to `.agent/sessions/*.json` after every turn and can be resumed with
`--session <id>`. `AGENTS.md` is loaded into the system prompt and actually steers
the model — papers questions go to `paper_search`, current-events questions go to
`web_search`.

## Errors I ran into

**`resolve_path` returning the wrong variable.** I computed the sandboxed absolute
path (`full`), checked it stayed inside `WORKSPACE_ROOT`, then accidentally
`return`ed the original unresolved `path` instead of `full`. It only "worked" by
coincidence because I was running from the same directory as `WORKSPACE_ROOT`.

**The agent loop never saved its own final answer.** `_run_loop` appended messages
to history when the model made a tool call, but when `finish_reason == "stop"` it
returned the answer directly without appending it first. Every saved session was
missing the agent's last reply. Resuming a session would jump straight from the
tool result to my next question with no record of what the agent had actually said.
I only caught this because I checked the literal contents of the saved JSON file
instead of just trusting that `chat()` returned the right string.

**The Hugging Face Papers API nests the id where I didn't expect.** `paper_search`
results don't have a top-level `id` field — the real arxiv id is at
`result["paper"]["id"]`. My first version read `p.get("id")`, which silently
returned `None` for every result instead of erroring, and that `None` only blew up
two function calls later inside `read_paper`. This is exactly what Lesson 3 warned
about ("search results may wrap paper data in a paper key or not") — I just didn't
expect it to actually happen on the first real test.

## What I'd improve

Compaction for long sessions, auto-generated session
titles from the first question, and the `/sessions` + `/resume` REPL commands as a
bonus.