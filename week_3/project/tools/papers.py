"""
Paper search and read tools — Hugging Face Papers API (arXiv index).

Implement:
  - paper_search(query, limit) -> {papers: [{arxiv_id, title, abstract, url}, ...]}
  - read_paper(arxiv_id) -> {title, abstract, content, url, ...}

API docs: week_3/3_paper_tools.md
"""

import re
import requests
import os

HF_BASE_URL = "https://huggingface.co"
HF_TOKEN = os.environ.get("HF_TOKEN", "")
MAX_PAPER_CHARS = 12_000

_HEADERS = {}
if HF_TOKEN:
    _HEADERS["Authorization"] = f"Bearer {HF_TOKEN}"


def normalize_arxiv_id(raw_id: str) -> str:
    """
    Accepts a bare id ('2205.14135'), a versioned id ('2205.14135v2'),
    or a full URL ('https://arxiv.org/abs/2205.14135' or '.../pdf/2205.14135.pdf')
    and returns the bare id with version suffix stripped.

    Normalization strategy: always strip the version suffix. HF's endpoints
    generally accept either form, but picking one consistently avoids
    "exists vs doesn't" surprises caused by version mismatches.
    """
    raw_id = raw_id.strip()
    match = re.search(r"(\d{4}\.\d{4,5})(v\d+)?", raw_id)
    if not match:
        return raw_id
    return match.group(1)


def paper_search(query: str, limit: int = 5) -> dict:
    """
    Search huggingface.co/papers for papers matching `query`.
    Returns {"results": [{"id", "title"}, ...]} or {"error": ...}.

    Note: results have no abstract/snippet -- call read_paper on a promising
    id to get actual content.
    """
    try:
        response = requests.get(
            f"{HF_BASE_URL}/api/papers/search",
            params={"q": query},
            headers=_HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        if isinstance(data, dict):
            papers = data.get("papers") or data.get("results") or []
        else:
            papers = data

        results = []
        for p in papers[:limit]:
            nested_paper = p.get("paper") or {}
            paper_id = nested_paper.get("id") or p.get("id")
            results.append({"id": paper_id, "title": p.get("title", "")})
        return {"results": results, "count": len(results)}

    except requests.HTTPError as e:
        return {"error": f"HTTP error from HF papers search: {e}"}
    except Exception as e:
        return {"error": str(e)}


def read_paper(arxiv_id: str) -> dict:
    """
    Fetch metadata + content for a paper by arxiv id (or URL -- will be normalized).
    Returns {"id", "title", "authors", "summary", "content", "content_truncated"}
    or {"error": ...} if the paper isn't indexed on HF (caller should fall back
    to web_fetch on arxiv.org directly).
    """
    paper_id = normalize_arxiv_id(arxiv_id)

    try:
        meta_response = requests.get(
            f"{HF_BASE_URL}/api/papers/{paper_id}",
            headers=_HEADERS,
            timeout=10,
        )
        if meta_response.status_code == 404:
            return {
                "error": (
                    f"Paper {paper_id} is not indexed on Hugging Face Papers. "
                    f"Try web_fetch('https://arxiv.org/abs/{paper_id}') instead."
                )
            }
        meta_response.raise_for_status()
        meta = meta_response.json()
        if isinstance(meta, dict) and "paper" in meta and "summary" not in meta:
            meta = meta["paper"]

    except requests.HTTPError as e:
        return {"error": f"HTTP error fetching paper metadata: {e}"}
    except Exception as e:
        return {"error": str(e)}

    content = meta.get("summary", "")
    content_truncated = False
    try:
        md_response = requests.get(
            f"{HF_BASE_URL}/papers/{paper_id}.md",
            headers=_HEADERS,
            timeout=10,
        )
        if md_response.status_code == 200 and md_response.text.strip():
            content = md_response.text
    except Exception:
        pass

    if len(content) > MAX_PAPER_CHARS:
        content = content[:MAX_PAPER_CHARS] + "\n\n[...truncated]"
        content_truncated = True

    return {
        "id": paper_id,
        "title": meta.get("title", ""),
        "authors": meta.get("authors", []),
        "published_at": meta.get("publishedAt", ""),
        "summary": meta.get("summary", ""),
        "content": content,
        "content_truncated": content_truncated,
        "url": f"https://arxiv.org/abs/{paper_id}",
    }


PAPER_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "paper_search",
            "description": (
                "Search for academic papers indexed on huggingface.co/papers "
                "(a large subset of ML/CS arXiv papers). Use this for questions about "
                "ML research, model architectures, or papers by name/topic. "
                "Results have no abstract -- call read_paper on a promising id next."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search keywords, e.g. 'FlashAttention' or 'RLHF'",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max results to return. Default 5.",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_paper",
            "description": (
                "Get the full content (or abstract, if full text isn't available) of a "
                "specific paper by arXiv id or URL. Use after paper_search to read a "
                "paper in detail. If this returns an error (paper not indexed on HF), "
                "fall back to web_fetch on the paper's arxiv.org/abs/ URL instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "arxiv_id": {
                        "type": "string",
                        "description": "The arXiv id, e.g. '2205.14135', or a full arxiv.org URL",
                    },
                },
                "required": ["arxiv_id"],
            },
        },
    },
]
