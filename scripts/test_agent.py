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
BOLD = "\033[1m"
RESET = "\033[0m"


def _handle_event(event: dict) -> None:
    """Process a stream event and print it."""
    kind = event["event"]
    name = event.get("name", "")

    if kind == "on_chain_start" and name in ("agent_node", "tool_node"):
        print(f"\n{BOLD}{CYAN}>> {name}{RESET}")

    elif kind == "on_chat_model_stream":
        chunk = event.get("data", {}).get("chunk")
        if chunk and hasattr(chunk, "content") and chunk.content:
            text = chunk.content
            if isinstance(text, str) and text.strip():
                print(f"{text}", end="", flush=True)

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
        print(f"   {GREEN}Result:{RESET} {str(output)[:500]}")


async def main(query: str) -> None:
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command

    from agent.graph import compile_graph
    from agent.prompts.decomposition import AGENT_SYSTEM_PROMPT

    checkpointer = MemorySaver()
    graph = compile_graph(checkpointer=checkpointer)

    config = {"configurable": {"thread_id": "test-session"}, "recursion_limit": 50}

    print(f"{BOLD}Query:{RESET} {query}\n")
    print("=" * 60)

    graph_input = {
        "messages": [
            SystemMessage(content=AGENT_SYSTEM_PROMPT),
            HumanMessage(content=query),
        ]
    }

    async for event in graph.astream_events(graph_input, config=config, version="v2"):
        _handle_event(event)

    # Handle interrupts (AskUser tool)
    while True:
        state = await graph.aget_state(config)
        if not state.next:
            break

        for task in state.tasks:
            if hasattr(task, "interrupts") and task.interrupts:
                payload = task.interrupts[0].value
                print(f"\n{YELLOW}AGENT ASKS:{RESET} {payload['question']}")
                if payload.get("options"):
                    for i, opt in enumerate(payload["options"]):
                        print(f"  {i + 1}. {opt}")
                answer = input(f"\n{BOLD}Your answer:{RESET} ")
                print("=" * 60)

                async for event in graph.astream_events(
                    Command(resume=answer), config=config, version="v2"
                ):
                    _handle_event(event)
                break

    # Print final answer
    state = await graph.aget_state(config)
    msgs = state.values.get("messages", [])
    if msgs:
        last = msgs[-1]
        if isinstance(last, AIMessage) and last.content:
            print(f"\n{'=' * 60}")
            print(f"{BOLD}{GREEN}ANSWER:{RESET}\n{last.content}")
        else:
            print(f"\n{BOLD}No text answer generated.{RESET}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: uv run python scripts/test_agent.py \"your question here\"")
        sys.exit(1)

    asyncio.run(main(sys.argv[1]))
