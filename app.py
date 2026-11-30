"""Web app around the expenses agent: a chat, an approvals inbox and the ledger.

uv run uvicorn app:app --port 8000
"""

import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

import approvals
import db
import teams
from agent import LIMIT
from approvals import agent, config_for, pending

app = FastAPI(title="Expenses with a human in the loop")
teams.setup(app)  # /api/events, and /api/messages when the Teams bot is configured
STATIC = Path(__file__).parent / "static"


def view(thread_id: str) -> dict:
    """A thread as the chat shows it: messages, tool results and what it waits on."""
    state = agent.get_state(config_for(thread_id))
    messages = []
    for message in state.values.get("messages", []):
        if message.type == "human":
            messages.append({"role": "user", "text": message.text})
        elif message.type == "ai" and message.text:
            messages.append({"role": "agent", "text": message.text})
        elif message.type == "tool" and message.name in ("book_expense", "delete_expense"):
            # After an edit the middleware puts a note for the model in front of the tool's answer
            note, edited, answer = message.text.partition("Tool response:\n")
            text = f"{answer} (changed by the approver)" if edited else note
            # A rejection comes back as an error message that holds the approver's reason
            _, rejected, reason = text.partition(" with reason: ")
            text = f"Rejected by the approver: {reason}" if rejected else text
            messages.append({"role": "tool", "text": text, "status": message.status})
    return {"id": thread_id, "messages": messages, "pending": pending(thread_id)}


class Message(BaseModel):
    text: str


class Decision(BaseModel):
    type: str  # approve, edit or reject
    args: dict | None = None  # the changed arguments, for edit
    reason: str = ""  # why, for reject


class Decisions(BaseModel):
    decisions: list[Decision]


@app.post("/api/threads")
def new_thread() -> dict:
    return {"id": str(uuid.uuid4())}


@app.get("/api/threads/{thread_id}")
def get_thread(thread_id: str) -> dict:
    return view(thread_id)


@app.post("/api/threads/{thread_id}/messages")
def send_message(thread_id: str, message: Message) -> dict:
    if pending(thread_id):
        raise HTTPException(409, "This chat is waiting for an approval")
    db.save_thread(thread_id, "done", title=message.text[:80])
    approvals.run(thread_id, {"messages": [{"role": "user", "content": message.text}]})
    return view(thread_id)


@app.get("/api/approvals")
def list_approvals() -> list[dict]:
    """Every paused thread with the tool calls it waits on."""
    items = []
    for thread in db.waiting_threads():
        actions = pending(thread["id"])
        if actions:
            items.append(
                {"thread_id": thread["id"], "title": thread["title"], "since": thread["updated_at"], "actions": actions}
            )
    return items


@app.post("/api/approvals/{thread_id}")
def decide(thread_id: str, body: Decisions) -> dict:
    """Check the decisions, then resume the paused thread with them."""
    try:
        checked = approvals.check(thread_id, [decision.model_dump() for decision in body.decisions])
    except LookupError as problem:
        raise HTTPException(404, str(problem)) from problem
    except ValueError as problem:
        raise HTTPException(422, str(problem)) from problem
    approvals.resume(thread_id, checked, decided_by="web page", channel="web")
    return view(thread_id)


@app.get("/api/expenses")
def expenses() -> dict:
    return {"limit": LIMIT, "expenses": db.list_expenses()}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
