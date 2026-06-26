"""
wiki-memory — Writable procedural memory for AI agents with human-in-the-loop approval.

A lightweight, file-based knowledge management system that gives AI agents
read/write access to Markdown documentation — but writes require explicit
human approval via a 2-phase commit (prepare → confirm).

Basic usage:

    from wiki_memory import WikiMemory

    memory = WikiMemory(wiki_dir="./knowledge")

    # Read
    pages = memory.list_pages()
    content = memory.read_page("MySQL_Schema")
    results = memory.search("conversion rate")

    # Write (2-phase commit)
    result = memory.prepare_update("Rules", "New rule text", "User requested")
    # ... show preview to user, wait for approval ...
    memory.confirm_update(result.token)

With LangChain/LangGraph:

    from wiki_memory import WikiMemory, create_tools
    from langgraph.prebuilt import create_react_agent

    memory = WikiMemory(wiki_dir="./knowledge")
    agent = create_react_agent(llm, create_tools(memory))
"""

from wiki_memory.core import WikiMemory, PrepareResult, ConfirmResult

__version__ = "0.1.0"

__all__ = [
    "WikiMemory",
    "PrepareResult",
    "ConfirmResult",
    "__version__",
]

# Optional: LangChain integration (only if langchain-core is installed)
try:
    from wiki_memory.tools import create_tools

    __all__.append("create_tools")
except ImportError:
    pass
