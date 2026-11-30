"""Approvals in Microsoft Teams, for runs that nobody is watching.

An event starts a run in the background. When it pauses, the approver gets an Adaptive Card in Teams.
A click on the card comes back to this bot, which checks the decision and resumes the thread.

Needs an Azure Bot registration and the Microsoft 365 Agents SDK settings in .env (see teams/README.md).
Without them the rest of the app works as before.
"""

import asyncio
import logging
import os
import uuid

from fastapi import APIRouter, Request
from microsoft_agents.activity import Activity, Attachment, ContentTypes, load_configuration_from_env
from microsoft_agents.authentication.msal import MsalConnectionManager
from microsoft_agents.hosting.core import AgentApplication, Authorization, MemoryStorage, TurnContext, TurnState
from microsoft_agents.hosting.core.app.adaptive_card import factory
from microsoft_agents.hosting.core.app.proactive import Conversation, ProactiveOptions
from microsoft_agents.hosting.fastapi import CloudAdapter, jwt_authorization_decorator, start_agent_process
from pydantic import BaseModel

import approvals
import db

log = logging.getLogger("hitl.teams")
ENABLED = bool(os.environ.get("CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID"))
router = APIRouter()
tasks: set[asyncio.Task] = set()  # keeps background runs alive until they finish


class Expense(BaseModel):
    description: str
    amount: float


class Event(BaseModel):
    employee: str
    expenses: list[Expense]


# --- The background agent: an event comes in, nobody waits for the answer ---


@router.post("/api/events", status_code=202)
async def receive_event(event: Event) -> dict:
    """Start a run for a batch of expenses and return right away."""
    thread_id = str(uuid.uuid4())
    title = f"{event.employee}: {len(event.expenses)} expense{'s' if len(event.expenses) != 1 else ''}"
    db.save_thread(thread_id, "done", title=title)
    lines = "\n".join(f"- {expense.description}, {expense.amount:.2f} euro" for expense in event.expenses)
    prompt = f"Book these expenses of {event.employee}:\n{lines}"
    start(run_and_report(thread_id, title, {"messages": [{"role": "user", "content": prompt}]}))
    return {"thread_id": thread_id}


def start(coroutine) -> None:
    task = asyncio.create_task(coroutine)
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def run_and_report(thread_id: str, title: str, agent_input, resume: tuple | None = None) -> None:
    """Run or resume the thread in a worker thread, then tell the approver what happened."""
    try:
        if resume:
            paused = await asyncio.to_thread(approvals.resume, thread_id, *resume)
        else:
            paused = await asyncio.to_thread(approvals.run, thread_id, agent_input)
        if paused:
            await send(card=approval_card(thread_id, title, approvals.pending(thread_id)))
        else:
            await send(text=f"**{title}**\n\n{approvals.answer(thread_id)}")
    except Exception:
        log.exception("Run %s failed", thread_id)


# --- The card ---


def approval_card(thread_id: str, title: str, actions: list[dict]) -> dict:
    """One card per paused thread, one block per tool call that waits."""
    body: list[dict] = [
        {"type": "TextBlock", "text": "Approval needed", "weight": "Bolder", "size": "Large"},
        {"type": "TextBlock", "text": title, "isSubtle": True, "spacing": "None", "wrap": True},
    ]
    several = len(actions) > 1
    for index, action in enumerate(actions):
        args = action["args"]
        heading = args.get("description") or f"Delete expense #{args.get('expense_id')}"
        facts = [{"title": name.replace("_", " ").capitalize(), "value": str(value)} for name, value in args.items()]
        body.append(
            {
                "type": "Container",
                "separator": True,
                "spacing": "Medium",
                "items": [
                    {"type": "TextBlock", "text": heading, "weight": "Bolder", "wrap": True},
                    {"type": "TextBlock", "text": action["name"], "isSubtle": True, "spacing": "None"},
                    {"type": "FactSet", "facts": facts},
                ],
            }
        )
        if "edit" in action["allowed"] and "amount" in args:
            body.append(
                {"type": "Input.Number", "id": f"amount_{index}", "label": "Amount to book", "value": args["amount"]}
            )
        if several:
            body.append({"type": "Input.Toggle", "id": f"approve_{index}", "title": "Approve", "value": "true"})
    body.append({"type": "Input.Text", "id": "reason", "label": "Reason, when you reject", "isMultiline": False})

    def button(text: str, choice: str, style: str = "default") -> dict:
        data = {"thread_id": thread_id, "title": title, "choice": choice}
        return {"type": "Action.Execute", "title": text, "verb": "decide", "data": data, "style": style}

    buttons = (
        [button("Send decisions", "each", "positive")]
        if several
        else [button("Approve", "approve", "positive"), button("Reject", "reject", "destructive")]
    )
    return card(body, buttons)


def result_card(title: str, lines: list[str], who: str) -> dict:
    """What replaces the approval card once somebody decided."""
    body = [
        {"type": "TextBlock", "text": f"Decided by {who}", "weight": "Bolder", "size": "Large"},
        {"type": "TextBlock", "text": title, "isSubtle": True, "spacing": "None", "wrap": True},
        *({"type": "TextBlock", "text": line, "wrap": True} for line in lines),
        {"type": "TextBlock", "text": "The agent continues. You get its answer here.", "isSubtle": True, "wrap": True},
    ]
    return card(body, [])


def card(body: list[dict], actions: list[dict]) -> dict:
    return {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.5",
        "body": body,
        "actions": actions,
    }


def decisions_from(data: dict, actions: list[dict]) -> tuple[list[dict], list[str]]:
    """Read the card's inputs into one decision per waiting call, with a line of text for each."""
    decisions, lines = [], []
    for index, action in enumerate(actions):
        args = action["args"]
        label = args.get("description") or f"expense #{args.get('expense_id')}"
        approved = data.get("choice") == "approve" or (
            data.get("choice") == "each" and str(data.get(f"approve_{index}", "true")).lower() == "true"
        )
        amount = data.get(f"amount_{index}")
        if not approved:
            reason = (data.get("reason") or "").strip() or "no reason given"
            decisions.append({"type": "reject", "reason": reason})
            lines.append(f"❌ {label}: rejected ({reason})")
        elif amount not in (None, "") and float(amount) != float(args.get("amount", 0)):
            decisions.append({"type": "edit", "args": {**args, "amount": float(amount)}})
            lines.append(f"✏️ {label}: approved for {float(amount):.2f} euro")
        else:
            decisions.append({"type": "approve"})
            lines.append(f"✅ {label}: approved")
    return decisions, lines


# --- The bot ---

if ENABLED:
    config = load_configuration_from_env(os.environ)
    storage = MemoryStorage()
    connections = MsalConnectionManager(**config)
    adapter = CloudAdapter(connection_manager=connections)
    bot = AgentApplication[TurnState](
        storage=storage,
        authorization=Authorization(storage, connections, **config),
        proactive=ProactiveOptions(storage=storage),
    )

    @bot.activity("message")
    async def on_message(context: TurnContext, _state: TurnState) -> None:
        """Whoever writes to the bot becomes the approver: the bot keeps their chat to post cards in."""
        sender = context.activity.from_property
        conversation = Conversation.from_turn_context(context)
        db.set_setting(
            "approver",
            {"id": sender.aad_object_id, "name": sender.name, "conversation": conversation.store_item_to_json()},
        )
        await context.send_activity(
            f"Hi {sender.name}. You are the approver now. I post a card here when an expense needs your decision."
        )

    @bot.adaptive_card.action_execute("decide")
    async def on_decide(context: TurnContext, _state: TurnState, data: dict):
        """A click on the card. Teams wants an answer within seconds, so the agent resumes in the background."""
        sender = context.activity.from_property
        approver = db.get_setting("approver")
        if not approver or sender.aad_object_id != approver["id"]:
            return factory.message("Only the approver can decide on this.")

        thread_id, title = data.get("thread_id", ""), data.get("title", "")
        actions = approvals.pending(thread_id)
        if not actions:
            return factory.adaptive_card(result_card(title, ["This request was already handled."], "somebody else"))
        decisions, lines = decisions_from(data, actions)
        try:
            checked = approvals.check(thread_id, decisions)
        except (ValueError, LookupError) as problem:
            return factory.message(str(problem))

        start(run_and_report(thread_id, title, None, resume=(checked, sender.name, "teams")))
        return factory.adaptive_card(result_card(title, lines, sender.name))

    @router.post("/api/messages")
    @jwt_authorization_decorator
    async def messages(request: Request):
        """The only endpoint Teams calls. The decorator checks the token of the Bot Service."""
        return await start_agent_process(request, bot, adapter)


def setup(app) -> None:
    """Add the routes to the FastAPI app."""
    if ENABLED:
        app.state.agent_configuration = connections.get_default_connection_configuration()
    app.include_router(router)


async def send(text: str | None = None, card: dict | None = None) -> None:
    """Post a message or a card in the approver's chat."""
    approver = db.get_setting("approver")
    if not ENABLED or not approver:
        log.warning("No Teams approver yet; the request waits on the approvals page")
        return
    activity = Activity(type="message", text=text)
    if card:
        activity.attachments = [Attachment(content_type=ContentTypes.adaptive_card, content=card)]
    conversation = Conversation.from_json_to_store_item(approver["conversation"])
    await bot.proactive.send_activity(adapter, conversation, activity)
