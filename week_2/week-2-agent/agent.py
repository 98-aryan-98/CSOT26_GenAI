"""
ResearchBot: Week 2 Project Starter
======================================
This file currently makes a basic single-turn call to OpenRouter.
Your job is to evolve it into a full research agent with:
  - Web search and web fetch tools (using OpenAI SDK tool calling)
  - An agent loop that iterates until the model stops requesting tools
  - A Textual TUI with a chat panel and a tool activity log
  - Keyboard shortcuts: Ctrl+L (clear display), Ctrl+K (clear history), Ctrl+Q (quit),
    and at least one more of your choice

Start by getting this file working, then add tools, then add the TUI.
Don't try to build everything at once.
"""

import os
import json
import asyncio  
from contextlib import asynccontextmanager
import requests
import trafilatura
from openai import OpenAI
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

load_dotenv()

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.environ["OPENROUTER_API_KEY"],
)

MODEL = "deepseek/deepseek-v4-flash"
SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "")

MAX_ITERATIONS = 10
MAX_CHARS = 8000

ALPHAXIV_MCP_URL = "https://api.alphaxiv.org/mcp/v1"

SYSTEM_PROMPT = """You are ResearchBot, a research assistant that answers questions \
by searching the web and the academic literature, then synthesising what you find \
into a clear, sourced answer.
 
Tools available to you:
- web_search: search the web for current information. Use for general facts, news,
  products, people, or anything you're unsure about.
- web_fetch: read the full text of a specific web page. Use after web_search to read
  a promising result in detail.
- discover_papers: find relevant academic papers on arXiv/alphaXiv for a research topic.
- get_paper_content: get the text/summary of a specific paper given its arXiv/alphaXiv URL.
- answer_pdf_queries: ask targeted questions about a specific paper's PDF.
- read_files_from_github_repository: read code from a paper's GitHub repo.
 
Guidelines:
- For questions about research, methods, models, or papers, prefer discover_papers and
  get_paper_content over a generic web search.
- For current events, products, or general facts, use web_search and web_fetch.
- Don't call more tools than you need. A couple of well-chosen searches beat ten.
- Always cite your sources in the final answer (URLs, paper titles, or arXiv IDs).
- If your tools don't turn up a good answer, say so honestly instead of guessing.
"""

def web_search(query: str, num_results: int = 5) -> list[dict]:
    if not SERPER_API_KEY:
        return [{"error": "SERPER_API_KEY is not set in the environment."}]
    """Search the web. Returns a list of {title, link, snippet} dicts."""
    response = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        json={"q": query, "num": num_results},
        timeout=10,
    )
    response.raise_for_status()
    data = response.json()
 
    results = []
    for item in data.get("organic", []):
        results.append({
            "title": item.get("title", ""),
            "link": item.get("link", ""),
            "snippet": item.get("snippet", ""),
        })
    return results

def web_fetch(url: str) -> str:
    """Fetch the content of a URL and return clean, truncated text."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ResearchBot/1.0)"}
    response = requests.get(url, headers=headers, allow_redirects=True, timeout=10)
    response.raise_for_status()
 
    text = trafilatura.extract(response.text, include_comments=False, include_tables=True)
    if not text:
        text = response.text
 
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n[...truncated]"
    return text

WEB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the web for current information. Use this when the user asks "
                "about recent events, specific facts, or anything you are uncertain about. "
                "Returns a list of search results with titles, URLs, and snippets."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query. Be specific and targeted.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": (
                "Fetch and read the full content of a web page. Use this after web_search "
                "to read a specific result in detail. Prefer this for documentation, articles, "
                "and pages where the snippet is not enough."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The full URL to fetch, including https://",
                    }
                },
                "required": ["url"],
            },
        },
    },
]

def dispatch_local_tool(name: str, arguments: dict) -> str:
    """Run one of the local (non-MCP) tools and return a JSON string result."""
    try:
        if name == "web_search":
            return json.dumps(web_search(arguments["query"]))
        if name == "web_fetch":
            content = web_fetch(arguments["url"])
            return json.dumps({"url": arguments["url"], "content": content})
        return json.dumps({"error": f"Unknown tool: {name}"})
    except Exception as e:
        return json.dumps({"error": str(e)})

def _mcp_server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command="npx",
        args=["-y", "mcp-remote", ALPHAXIV_MCP_URL],
    )
 
@asynccontextmanager
async def mcp_connection():
    """
    Try to connect to the AlphaXiv MCP server.
    Yields (session, tools) on success, or (None, []) if anything goes wrong.
    """
    try:
        server_params = _mcp_server_params()
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=60)
                tools_result = await session.list_tools()
                yield session, tools_result.tools
    except Exception as e:
        yield None, [_MCPError(str(e))]
 
class _MCPError:
    """Sentinel object so we can surface a connection error without crashing."""
    def __init__(self, message: str):
        self.error = message

async def run_agent_loop(messages: list[dict], on_event=None) -> str:
    def emit(event_type, data=None):
        if on_event:
            on_event(event_type, data or {})
 
    async with mcp_connection() as (session, mcp_tools):
        if session is None:
            mcp_tool_names = set()
            mcp_openai_tools = []
            error = getattr(mcp_tools[0], "error", "unknown error") if mcp_tools else "unknown error"
            emit("mcp_status", {"connected": False, "error": error})
        else:
            mcp_tool_names = {t.name for t in mcp_tools}
            mcp_openai_tools = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": t.inputSchema,
                    },
                }
                for t in mcp_tools
            ]
            emit("mcp_status", {"connected": True, "tools": sorted(mcp_tool_names)})
 
        all_tools = WEB_TOOLS + mcp_openai_tools
        for _ in range(MAX_ITERATIONS):
            response = await asyncio.to_thread(
                client.chat.completions.create,
                model=MODEL,
                messages=messages,
                tools=all_tools,
            )
            message = response.choices[0].message
            messages.append(message.model_dump(exclude_none=True))
 
            if not message.tool_calls:
                return message.content or ""
 
            for tool_call in message.tool_calls:
                name = tool_call.function.name
                try:
                    args = json.loads(tool_call.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
 
                emit("tool_call", {"name": name, "arguments": args})
 
                if session is not None and name in mcp_tool_names:
                    try:
                        result = await session.call_tool(name, args)
                        content = "\n".join(
                            block.text for block in result.content
                            if hasattr(block, "text")
                        )
                        if not content:
                            content = "[no content returned]"
                    except Exception as e:
                        content = json.dumps({"error": str(e)})
                else:
                    content = dispatch_local_tool(name, args)
 
                if len(content) > MAX_CHARS:
                    content = content[:MAX_CHARS] + "\n\n[...truncated]"
 
                emit("tool_result", {"name": name, "result": content})
 
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": content,
                })
 
    return "I hit my iteration limit before reaching a final answer. "

def _print_event(event_type: str, data: dict):
    if event_type == "mcp_status":
        if data.get("connected"):
            print(f"  [MCP connected — tools: {', '.join(data['tools'])}]")
        else:
            print(f"  [MCP not connected: {data.get('error')}]")
    elif event_type == "tool_call":
        print(f"  -> {data['name']}({json.dumps(data['arguments'])})")
    elif event_type == "tool_result":
        preview = data["result"][:200].replace("\n", " ")
        print(f"  <- {data['name']}: {preview}{'...' if len(data['result']) > 200 else ''}")

async def main():
    print("ResearchBot CLI. Type 'exit' to quit.")
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    while True:
        user_input = input("[YOU] ").strip()
        if user_input.lower() in ("exit", "quit"):
            break
        if not user_input:
            continue
 
        messages.append({"role": "user", "content": user_input})
        answer = await run_agent_loop(messages, on_event=_print_event)
        print(f"\n[BOT] {answer}\n")


if __name__ == "__main__":
    asyncio.run(main())
