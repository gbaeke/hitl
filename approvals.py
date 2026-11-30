"""Pause, check and resume: the part every channel shares.

The web page and the Teams bot both end here. Neither of them talks to the agent directly.
"""

from langgraph.types import Command
from pydantic import ValidationError

import db
from agent import EDITABLE, build_agent

db.init()
agent = build_agent()


def config_for(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def run(thread_id: str, agent_input) -> bool:
    """Run the agent until it finishes or pauses. Returns True when it paused."""
    result = agent.invoke(agent_input, config=config_for(thread_id))
    paused = bool(result.get("__interrupt__"))
    db.save_thread(thread_id, "waiting" if paused else "done")
    return paused


def pending(thread_id: str) -> list[dict]:
    """The tool calls a thread is waiting on, read from the checkpoint."""
    state = agent.get_state(config_for(thread_id))
    if not state.interrupts:
        return []
    request = state.interrupts[0].value
    return [
        {"name": action["name"], "args": action["args"], "allowed": review["allowed_decisions"]}
        for action, review in zip(request["action_requests"], request["review_configs"], strict=True)
    ]


def answer(thread_id: str) -> str:
    """The agent's last message in a thread."""
    messages = agent.get_state(config_for(thread_id)).values.get("messages", [])
    return next((m.text for m in reversed(messages) if m.type == "ai" and m.text), "")


def check(thread_id: str, decisions: list[dict]) -> list[dict]:
    """Turn what a channel collected into decisions the agent accepts, or raise ValueError.

    Each decision is {"type": "approve" | "edit" | "reject", "args": {...}, "reason": "..."}.
    """
    actions = pending(thread_id)
    if not actions:
        raise LookupError("Nothing is waiting in this thread")
    # A wrong count would be saved first and leave the thread stuck, so refuse it here
    if len(decisions) != len(actions):
        raise ValueError(f"Expected {len(actions)} decisions, got {len(decisions)}")

    checked = []
    for action, decision in zip(actions, decisions, strict=True):
        kind = decision.get("type")
        if kind not in action["allowed"]:
            raise ValueError(f"{kind} is not allowed for {action['name']}")
        if kind == "approve":
            checked.append({"type": "approve"})
        elif kind == "edit":
            # The middleware does not check edited arguments, the tool's own schema does
            try:
                args = EDITABLE[action["name"]].args_schema.model_validate(decision.get("args") or {}).model_dump()
            except ValidationError as error:
                raise ValueError(error.errors()[0]["msg"]) from error
            checked.append({"type": "edit", "edited_action": {"name": action["name"], "args": args}})
        else:
            reason = (decision.get("reason") or "").strip() or "no reason given"
            checked.append({"type": "reject", "message": reason})
    return checked


def resume(thread_id: str, checked: list[dict], decided_by: str, channel: str) -> bool:
    """Record who decided, then resume the paused thread. Returns True when it paused again."""
    db.log_decision(thread_id, decided_by, channel, checked)
    return run(thread_id, Command(resume={"decisions": checked}))
