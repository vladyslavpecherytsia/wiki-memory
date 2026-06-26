# wiki-memory

**Writable procedural memory for AI agents with human-in-the-loop approval.**

[![PyPI version](https://badge.fury.io/py/wiki-memory.svg)](https://pypi.org/project/wiki-memory/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

A lightweight, file-based knowledge management system that gives AI agents read/write access to Markdown documentation — but writes require explicit human approval via a **2-phase commit** (`prepare` → `confirm`).

## Why?

Every major AI memory framework (Mem0, Zep, Letta) lets agents write to memory **automatically**. This is dangerous in production:

- **Mem0** — Automatic fact extraction. No human approval.
- **Zep** — Automatic entity/summary extraction. No human approval.
- **Letta (MemGPT)** — Agent calls `core_memory_replace()`. No human approval.

**wiki-memory** is different: the agent proposes a change, shows a preview to the user, and writes **only after explicit approval**.

```
Agent proposes → User reviews preview → User says "Yes" → Agent writes
```

## Installation

```bash
# Core (zero dependencies)
pip install wiki-memory

# With LangChain/LangGraph integration
pip install wiki-memory[langchain]
```

## Quick Start

### Basic Usage (no framework needed)

```python
from wiki_memory import WikiMemory

# Initialize with a directory of Markdown files
memory = WikiMemory(
    wiki_dir="./knowledge",
    subdirs=["guidelines", "sop"],  # optional subdirectories to scan
)

# Read
pages = memory.list_pages()
content = memory.read_page("MySQL_Schema")
results = memory.search("conversion rate")

# Write — Phase 1: Prepare (does NOT write to disk)
result = memory.prepare_update(
    topic="ClickHouse_Rules",
    content="Always filter by EventDate first in WHERE clauses.",
    reason="Performance optimization discovered during analysis",
)
print(result.preview)  # Show this to the user
print(result.token)    # e.g. "a1b2c3d4"

# Write — Phase 2: Confirm (ONLY after user says "Yes")
confirm = memory.confirm_update(result.token)
print(confirm.message)  # "✅ Successfully saved to ClickHouse_Rules.md!"
```

### With LangChain / LangGraph

```python
from wiki_memory import WikiMemory, create_tools
from langgraph.prebuilt import create_react_agent
from langchain_openai import ChatOpenAI

memory = WikiMemory(wiki_dir="./knowledge", subdirs=["guidelines", "sop"])
tools = create_tools(memory)

llm = ChatOpenAI(model="gpt-4o")
agent = create_react_agent(llm, tools)

# The agent now has 5 tools:
# - list_wiki_pages
# - read_wiki_page
# - search_wiki
# - prepare_wiki_update  (Phase 1 — preview only)
# - confirm_wiki_update  (Phase 2 — write after approval)
```

## How the 2-Phase Commit Works

```
User: "Remember that for ClickHouse, always filter by EventDate first"
         │
         ▼
┌────────────────────────────┐
│  Agent: prepare_update()    │
│  • Generates preview        │
│  • Creates SHA256 token     │
│  • Sets 10-min TTL          │
│  • Does NOT write to disk   │
└────────┬───────────────────┘
         │
         ▼
┌────────────────────────────┐
│  Agent shows preview:       │
│  "Here's what I'll save..." │
│  Token: a1b2c3d4            │
│  "Shall I save it?"         │
└────────┬───────────────────┘
         │
         ▼  (HARD STOP — waits for user)
         │
  User: "Yes, save it"
         │
         ▼
┌────────────────────────────┐
│  Agent: confirm_update()    │
│  • Validates token          │
│  • Checks TTL (10 min)      │
│  • Writes to MD file        │
│  • One-time use (consumed)  │
└────────────────────────────┘
```

**Key safety properties:**

- Token expires after 10 minutes (configurable)
- Token is single-use — can't be replayed
- The agent physically cannot call `prepare` and `confirm` in the same LLM turn
- File-based storage means full `git diff` / `git blame` audit trail

## Configuration

```python
memory = WikiMemory(
    wiki_dir="./knowledge",        # Root directory for MD files
    ttl_seconds=600,               # Token TTL (default: 10 min)
    subdirs=["guidelines", "sop"], # Extra subdirectories to scan
    file_extension=".md",          # File extension filter
    content_template=(             # Custom write template
        "\n\n---\n"
        "## Added by Agent\n"
        "**Reason:** {reason}\n\n"
        "{content}\n"
    ),
)
```

## When to Use wiki-memory

**Use wiki-memory if:**
- Your agent modifies rules that affect future sessions
- You're in a regulated industry (finance, healthcare, legal)
- Your knowledge base needs audit trails (git-friendly MD files)
- You need SOC2/HIPAA compliance for AI-generated content
- Multiple users share the same agent

**Stick with Mem0/Zep if:**
- Memory is user-scoped (personal preferences)
- Wrong memories are low-risk (recommendations, casual chat)
- You need automatic fact extraction at scale

## API Reference

### `WikiMemory`

| Method | Description |
|---|---|
| `list_pages()` | List all available page names |
| `read_page(topic)` | Read full content of a page |
| `search(query)` | Keyword search with context |
| `prepare_update(topic, content, reason)` | Phase 1: Generate preview + token |
| `confirm_update(token)` | Phase 2: Write after approval |
| `pending_count()` | Number of unconfirmed updates |

### `create_tools(memory)` (requires `langchain-core`)

Returns 5 LangChain tools: `list_wiki_pages`, `read_wiki_page`, `search_wiki`, `prepare_wiki_update`, `confirm_wiki_update`.

## License

MIT — see [LICENSE](LICENSE).
