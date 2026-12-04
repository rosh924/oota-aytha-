"""LangGraph wiring.

    parse_needs -> load_profile -> plan -> start_subtask -> search_places -> retrieve_evidence -> grade
    grade --relax-->       relax_soft  -> search_places
    grade --reformulate--> reformulate -> retrieve_evidence
    grade --synthesize-->  synthesize  -> guard
    guard --retry--> synthesize            (once, with feedback)
    guard --next-->  start_subtask | actions -> update_profile -> respond -> END

Every loop is bounded by counters in ``state["attempts"]``, so the graph always terminates.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agent.deps import AgentDeps
from app.agent.nodes.act import make_actions, make_respond, make_update_profile
from app.agent.nodes.search import (
    make_grade, make_reformulate, make_relax, make_retrieve, make_search, make_start_subtask,
)
from app.agent.nodes.synthesize import make_guard, make_synthesize
from app.agent.nodes.understand import make_load_profile, make_parse, make_plan
from app.agent.state import AgentState


def build_graph(deps: AgentDeps):
    g = StateGraph(AgentState)
    g.add_node("parse_needs", make_parse(deps))
    g.add_node("load_profile", make_load_profile(deps))
    g.add_node("plan", make_plan(deps))
    g.add_node("start_subtask", make_start_subtask(deps))
    g.add_node("search_places", make_search(deps))
    g.add_node("retrieve_evidence", make_retrieve(deps))
    g.add_node("grade", make_grade(deps))
    g.add_node("relax_soft", make_relax(deps))
    g.add_node("reformulate", make_reformulate(deps))
    g.add_node("synthesize", make_synthesize(deps))
    g.add_node("guard", make_guard(deps))
    g.add_node("actions", make_actions(deps))
    g.add_node("update_profile", make_update_profile(deps))
    g.add_node("respond", make_respond(deps))

    g.add_edge(START, "parse_needs")
    g.add_edge("parse_needs", "load_profile")
    g.add_edge("load_profile", "plan")
    g.add_edge("plan", "start_subtask")
    g.add_edge("start_subtask", "search_places")
    g.add_edge("search_places", "retrieve_evidence")
    g.add_edge("retrieve_evidence", "grade")
    g.add_conditional_edges("grade", lambda s: s["route"],
                            {"relax": "relax_soft", "reformulate": "reformulate", "synthesize": "synthesize"})
    g.add_edge("relax_soft", "search_places")
    g.add_edge("reformulate", "retrieve_evidence")
    g.add_edge("synthesize", "guard")

    def after_guard(s: AgentState) -> str:
        if s["route"] == "retry":
            return "synthesize"
        return "start_subtask" if s["cursor"] < len(s["plan"].subtasks) else "actions"

    g.add_conditional_edges("guard", after_guard,
                            {"synthesize": "synthesize", "start_subtask": "start_subtask", "actions": "actions"})
    g.add_edge("actions", "update_profile")
    g.add_edge("update_profile", "respond")
    g.add_edge("respond", END)
    return g.compile()


def mermaid(deps: AgentDeps) -> str:
    """Mermaid source of the compiled graph (for the README / demo)."""
    return build_graph(deps).get_graph().draw_mermaid()
