"""
Example: Using wiki-memory with LangGraph to create a ReAct agent
with persistent, human-approved procedural memory.

Requirements:
    pip install wiki-memory[langchain] langgraph langchain-openai

Usage:
    export OPENAI_API_KEY=sk-...
    python examples/langgraph_agent.py
"""

from pathlib import Path

from wiki_memory import WikiMemory, create_tools


def main():
    # 1. Set up the knowledge base directory
    knowledge_dir = Path("./example_knowledge")
    knowledge_dir.mkdir(exist_ok=True)

    # Create a sample page if it doesn't exist
    rules_file = knowledge_dir / "Rules.md"
    if not rules_file.exists():
        rules_file.write_text(
            "# Project Rules\n\n"
            "## Database Queries\n"
            "- Always use parameterized queries\n"
            "- Include LIMIT for large tables\n",
            encoding="utf-8",
        )

    # 2. Initialize WikiMemory
    memory = WikiMemory(
        wiki_dir=knowledge_dir,
        ttl_seconds=600,  # 10 minute token TTL
    )

    print(f"WikiMemory initialized: {memory}")
    print(f"Available pages: {memory.list_pages()}")

    # 3. Demonstrate read operations
    print("\n--- Reading Rules page ---")
    print(memory.read_page("Rules"))

    print("\n--- Searching for 'LIMIT' ---")
    print(memory.search("LIMIT"))

    # 4. Demonstrate 2-phase write
    print("\n--- Prepare update (Phase 1) ---")
    result = memory.prepare_update(
        topic="Rules",
        content="Always filter ClickHouse queries by EventDate in WHERE clause.",
        reason="Performance optimization: unfiltered queries scan entire dataset",
    )
    print(result.preview)
    print(f"\nToken: {result.token}")

    # In a real agent, you would wait for user approval here.
    # For this demo, we auto-confirm:
    user_input = input("\nApprove this update? (yes/no): ").strip().lower()

    if user_input in ("yes", "y"):
        print("\n--- Confirm update (Phase 2) ---")
        confirm = memory.confirm_update(result.token)
        print(confirm.message)

        print("\n--- Reading updated page ---")
        print(memory.read_page("Rules"))
    else:
        print("Update cancelled.")
        print(f"Pending updates: {memory.pending_count()}")

    # 5. (Optional) Create LangGraph agent
    # Uncomment below if you have langchain + langgraph installed:
    #
    # from langgraph.prebuilt import create_react_agent
    # from langchain_openai import ChatOpenAI
    #
    # llm = ChatOpenAI(model="gpt-4o")
    # tools = create_tools(memory)
    # agent = create_react_agent(llm, tools)
    #
    # response = agent.invoke({
    #     "messages": [{"role": "user", "content": "What rules do we have?"}]
    # })
    # print(response)


if __name__ == "__main__":
    main()
