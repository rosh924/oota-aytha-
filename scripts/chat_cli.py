"""Talk to the agent from the terminal.

    python -m scripts.chat_cli "I'm a Jain student near CHRIST Central. Need dinner under Rs 100, open after 9:30 PM ..."
    python -m scripts.chat_cli --user asha            # interactive, remembers asha's preferences
    python -m scripts.chat_cli --reset-profile --user asha
    python -m scripts.chat_cli --mermaid              # print the agent graph as Mermaid
"""

from __future__ import annotations

import argparse
import logging
import sys

from app.agent.runner import FoodAgent
from app.agent.trace import Tracer
from app.memory.profile import reset_profile


def print_trace(tracer: Tracer) -> None:
    print("\n--- agent trace " + "-" * 60)
    for e in tracer.events:
        ms = f"{e.ms / 1000:5.1f}s" if e.ms else "      "
        print(f"{e.step:02d} {ms} {e.kind:8s} {e.node:17s} {e.summary[:110]}")
    if tracer.path:
        print(f"(full trace: {tracer.path})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("message", nargs="?")
    ap.add_argument("--user", default="demo")
    ap.add_argument("--no-trace", action="store_true")
    ap.add_argument("--reset-profile", action="store_true")
    ap.add_argument("--mermaid", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # ₹ and emoji on Windows consoles

    agent = FoodAgent.from_settings()
    try:
        if a.reset_profile:
            reset_profile(agent.conn, a.user)
            print(f"profile for {a.user!r} cleared")
            return
        if a.mermaid:
            from app.agent.deps import AgentDeps
            from app.agent.graph import mermaid
            print(mermaid(AgentDeps(agent.conn, agent.retriever, agent.llm, agent.settings)))
            return
        msgs = [a.message] if a.message else iter(lambda: input("\nyou> ").strip(), "")
        for m in msgs:
            answer, tracer = agent.ask(m, a.user)
            print("\n" + answer.markdown)
            if not a.no_trace:
                print_trace(tracer)
    finally:
        agent.close()


if __name__ == "__main__":
    main()
