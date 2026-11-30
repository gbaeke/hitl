"""The whole flow without the web app: ask, pause, decide, resume.

uv run try_cli.py
"""

import uuid

from dotenv import load_dotenv
from langgraph.types import Command

load_dotenv()

import db
from agent import build_agent

db.init()
agent = build_agent()
config = {"configurable": {"thread_id": str(uuid.uuid4())}}

question = "Book these: lunch with a customer, 45 euro, and a train ticket to Paris, 320 euro."
print("user:", question)
result = agent.invoke({"messages": [{"role": "user", "content": question}]}, config=config)

while result.get("__interrupt__"):
    request = result["__interrupt__"][0].value
    decisions = []
    for action, review in zip(request["action_requests"], request["review_configs"], strict=True):
        print(f"\nneeds a decision: {action['name']} {action['args']}")
        print("allowed:", ", ".join(review["allowed_decisions"]))
        answer = input("approve / reject? [approve] ").strip() or "approve"
        if answer == "reject":
            reason = input("reason: ")
            decisions.append({"type": "reject", "message": f"The approver rejected this: {reason}"})
        else:
            decisions.append({"type": "approve"})

    # Same thread, one decision per action, in the same order
    result = agent.invoke(Command(resume={"decisions": decisions}), config=config)

print("\nagent:", result["messages"][-1].text)
