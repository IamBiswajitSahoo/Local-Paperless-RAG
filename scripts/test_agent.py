"""Test the LangGraph agent pipeline end-to-end.

Usage: uv run python scripts/test_agent.py "What warranty do I have for my dishwasher?"
"""

import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Add pipelines/ to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipelines"))

# ANSI colors
DIM = "\033[2m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _handle_event(event: dict) -> str | None:
    """Process a stream event and print it. Returns final_answer if found."""
    kind = event["event"]
    name = event.get("name", "")

    if kind == "on_chain_start" and name in (
        "search_agent", "parse_search_results", "select_document",
        "tier1_routing", "tier2_navigation", "tier3_extraction",
        "paperless_fallback",
    ):
        print(f"\n{BOLD}{CYAN}>> {name}{RESET}")

    elif kind == "on_chat_model_stream":
        chunk = event.get("data", {}).get("chunk")
        if chunk and hasattr(chunk, "content") and chunk.content:
            text = chunk.content
            if isinstance(text, str) and text.strip():
                print(f"{DIM}{text}{RESET}", end="", flush=True)

    elif kind == "on_chat_model_end":
        output = event.get("data", {}).get("output")
        if output and hasattr(output, "content") and output.content:
            if isinstance(output.content, str) and output.content.strip():
                print()

    elif kind == "on_tool_start":
        tool_input = event.get("data", {}).get("input", {})
        print(f"   {YELLOW}Tool:{RESET} {name}({json.dumps(tool_input, default=str)[:200]})")

    elif kind == "on_tool_end":
        output = event.get("data", {}).get("output", "")
        print(f"   {GREEN}Result:{RESET} {str(output)[:300]}")

    elif kind == "on_chain_end" and name in (
        "tier1_routing", "tier2_navigation", "tier3_extraction",
    ):
        output = event.get("data", {}).get("output", {})
        if isinstance(output, dict):
            if "tier1_reasoning" in output:
                print(f"\n   {BOLD}Tier 1 reasoning:{RESET} {output['tier1_reasoning'][:300]}")
                print(f"   {BOLD}Selected docs:{RESET} {output.get('selected_doc_ids', [])}")
            if "tier2_reasoning" in output:
                print(f"\n   {BOLD}Tier 2 reasoning:{RESET} {output['tier2_reasoning'][:300]}")
                print(f"   {BOLD}Selected sections:{RESET} {output.get('selected_section_ids', [])}")
            if "final_answer" in output:
                return output["final_answer"]

    return None


def _prompt_user_selection(interrupt_data: dict) -> str:
    """Present document candidates and get user's choice."""
    candidates = interrupt_data.get("candidates", [])
    message = interrupt_data.get("message", "Please select a document:")

    print(f"\n{BOLD}{MAGENTA}{'=' * 60}{RESET}")
    print(f"{BOLD}{MAGENTA}{message}{RESET}\n")

    for c in candidates:
        print(
            f"  {BOLD}{c['option']}.{RESET} [{c['id']}] {c['title']}"
            f"\n     Type: {c.get('type', '?')} | From: {c.get('correspondent', '?')}"
            f" | Pages: {c.get('page_count', '?')} | Created: {c.get('created', '?')}"
            f"\n     Tags: {c.get('tags', '—')}"
        )

    print()
    while True:
        choice = input(f"{BOLD}Enter option number (1-{len(candidates)}): {RESET}").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(candidates):
            return choice
        print(f"  Invalid choice. Please enter 1-{len(candidates)}.")


def _prompt_user_clarification(interrupt_data: dict) -> dict:
    """Present clarification questions and collect user input for each field."""
    question = interrupt_data.get("question", "I need more information.")
    prefilled = interrupt_data.get("prefilled", {})

    print(f"\n{BOLD}{MAGENTA}{'=' * 60}{RESET}")
    print(f"{BOLD}{MAGENTA}The agent needs more information:{RESET}")
    print(f"  {question}\n")

    fields = {
        "document_name": "Document name/title",
        "document_type": "Document type (e.g. Invoice, Bill, Manual, Certificate)",
        "correspondent": "From/Issued by (e.g. Amazon, TATA Power)",
        "tags": "Tags (comma-separated, e.g. Home, Bills)",
    }

    result = {}
    for key, label in fields.items():
        prefill = prefilled.get(key)
        if prefill:
            if isinstance(prefill, list):
                prefill = ", ".join(prefill)
            prompt_text = f"  {BOLD}{label}{RESET} [{DIM}{prefill}{RESET}]: "
        else:
            prompt_text = f"  {BOLD}{label}{RESET}: "

        user_val = input(prompt_text).strip()

        if user_val:
            result[key] = user_val
        elif prefill:
            result[key] = prefill if not isinstance(prefill, list) else prefill

    print()
    return result


async def main(query: str) -> None:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command

    from agent.graph import compile_graph

    checkpointer = MemorySaver()
    graph = compile_graph(checkpointer=checkpointer)

    config = {"configurable": {"thread_id": "test-session"}}

    print(f"{BOLD}Query:{RESET} {query}\n")
    print("=" * 60)

    final_answer = None
    graph_input = {"query": query, "chat_history": []}

    while True:
        interrupted = False

        async for event in graph.astream_events(graph_input, config=config, version="v2"):
            answer = _handle_event(event)
            if answer:
                final_answer = answer

        # Check if the graph was interrupted (human-in-the-loop)
        state = await graph.aget_state(config)
        if state.tasks and any(
            hasattr(t, "interrupts") and t.interrupts for t in state.tasks
        ):
            for task in state.tasks:
                if hasattr(task, "interrupts") and task.interrupts:
                    for intr in task.interrupts:
                        interrupt_data = intr.value
                        if not isinstance(interrupt_data, dict):
                            continue

                        itype = interrupt_data.get("type")
                        if itype == "document_selection":
                            user_choice = _prompt_user_selection(interrupt_data)
                            graph_input = Command(resume=user_choice)
                            interrupted = True
                        elif itype == "clarification":
                            user_response = _prompt_user_clarification(interrupt_data)
                            graph_input = Command(resume=user_response)
                            interrupted = True

                        if interrupted:
                            break

        if not interrupted:
            break

    if final_answer:
        print(f"\n{'=' * 60}")
        print(f"{BOLD}{GREEN}ANSWER:{RESET}\n{final_answer}")
    else:
        print(f"\n{BOLD}No answer generated.{RESET}")

    # Print reasoning trace
    state = await graph.aget_state(config)
    trace = state.values.get("reasoning_trace", [])
    if trace:
        print(f"\n{'=' * 60}")
        print(f"{BOLD}REASONING TRACE:{RESET}")
        for entry in trace:
            tier = entry.get("tier", "?")
            print(f"  {DIM}Tier {tier}: {json.dumps(entry, default=str, indent=2)[:500]}{RESET}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: uv run python scripts/test_agent.py \"your question here\"")
        sys.exit(1)

    asyncio.run(main(sys.argv[1]))
