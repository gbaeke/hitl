"""The expenses agent: three tools, two of them behind a human."""

import os
import sqlite3
from typing import Literal

from deepagents import create_deep_agent
from langchain.agents.middleware import ToolCallRequest
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langgraph.checkpoint.sqlite import SqliteSaver

import db

LIMIT = 100  # euro; expenses from this amount need a human

SYSTEM_PROMPT = f"""You are the expenses assistant of a small company.
Employees tell you what they spent and you book it with book_expense, one call per expense.
Amounts are in euro. Pick the category yourself. Ask when the amount is missing.
Expenses of {LIMIT} euro or more go to a human approver first. That happens automatically, so just call the tool.
When the approver rejects an expense, do not book it again. Tell the employee what the approver said.
Keep answers short."""


@tool
def book_expense(
    description: str,
    amount: float,
    category: Literal["travel", "meals", "hotel", "other"],
) -> str:
    """Book one expense in the ledger."""
    expense_id = db.add_expense(description, amount, category)
    return f"Booked expense #{expense_id}: {description}, {amount:.2f} euro ({category})"


@tool
def delete_expense(expense_id: int) -> str:
    """Delete a booked expense from the ledger by its number."""
    if db.delete_expense(expense_id):
        return f"Deleted expense #{expense_id}"
    return f"There is no expense #{expense_id}"


@tool
def list_expenses() -> list[dict]:
    """List the booked expenses, newest first."""
    return db.list_expenses()


def over_limit(request: ToolCallRequest) -> bool:
    """Pause only for expenses of LIMIT euro or more."""
    return float(request.tool_call["args"].get("amount", 0)) >= LIMIT


# Which tools wait for a human, and what that human may decide
INTERRUPT_ON = {
    "book_expense": {"allowed_decisions": ["approve", "edit", "reject"], "when": over_limit},
    "delete_expense": {"allowed_decisions": ["approve", "reject"]},
}

# Tools the approver may edit; their argument schema checks the edited values
EDITABLE = {"book_expense": book_expense}


def build_agent():
    # The paused run lives in this SQLite file, so an approval can come after a restart
    checkpointer = SqliteSaver(sqlite3.connect(db.DB_PATH, check_same_thread=False))
    checkpointer.setup()

    return create_deep_agent(
        model=init_chat_model(f"openai:{os.environ.get('MODEL', 'azure-gpt-6-luna')}", use_responses_api=True),
        tools=[book_expense, delete_expense, list_expenses],
        system_prompt=SYSTEM_PROMPT,
        interrupt_on=INTERRUPT_ON,
        checkpointer=checkpointer,
    )
