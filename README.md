# Human in the loop with Deep Agents

A small expenses app around a [LangChain Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) agent
that asks a human before it books anything of 100 euro or more, and before it deletes anything.

![One approval from pause to resume: ask, tool call, pause, decide, resume, with a checkpointer that saves the paused run](docs/flow.png)

## What it looks like

An employee tells the agent what they spent. The lunch of 45 euro is booked right away. The train ticket of 320 euro
pauses the run and shows up under Approve, where the approver can approve it, change it or reject it:

![The web page with a chat, an approval card for the train ticket and the ledger](docs/web-paused.png)

Later in the same chat: the approver changed the train ticket to 280 euro and rejected a hotel with a reason, and a
delete request waits with only Approve and Reject:

![The chat after an edited approval and a rejection, with a delete request waiting](docs/web-decisions.png)

The same agent also works in the background. `POST /api/events` starts a run that nobody watches, and the approval
request arrives as an Adaptive Card in Microsoft Teams:

![An approval card in a Teams chat with an amount field, a reason field and Approve and Reject buttons](docs/teams-card.png)

After a click, the card changes at once and the agent's answer follows as a message when the run is done:

![The Teams chat after the click: a "Decided by" card and the agent's answer with the booked expenses](docs/teams-decided.png)

How the Teams part fits together ([teams/README.md](teams/README.md) has the setup):

![Architecture of an approval in Teams: the app on a local machine, Azure Bot Service and the approver's chat, with seven numbered steps](docs/teams-architecture.png)

## The code

- `agent.py`: the agent, its three tools and the `interrupt_on` policy
- `app.py`: FastAPI app with a chat, an approvals inbox and the ledger
- `db.py`: the app's own tables (expenses, chats) in SQLite
- `static/index.html`: the page
- `try_cli.py`: the same pause and resume flow in the terminal, without the web app
- `approvals.py`: read what waits, check the decisions and resume; the web page and the Teams bot share it
- `teams.py`: an agent that works in the background and asks for approval in Microsoft Teams ([teams/README.md](teams/README.md))

The paused runs live in `hitl.db` (LangGraph's SQLite checkpointer), so you can stop the app while an approval is
waiting and answer it after a restart.

## Run it

You need [uv](https://docs.astral.sh/uv/) and an OpenAI-compatible endpoint that supports the Responses API.

```bash
cp .env.example .env   # set OPENAI_BASE_URL, OPENAI_API_KEY and MODEL
./run.sh               # http://localhost:8000
```

`.env.example` points to a local [agentgateway](https://agentgateway.dev) on port 4000 that routes to a model in
Microsoft Foundry. With plain OpenAI, remove `OPENAI_BASE_URL`, set your key and a model name.

Try these in the chat:

- `Lunch with a customer, 45 euro`: booked right away
- `Train to Paris 320 euro and a taxi for 28 euro`: pauses, the train shows up under Approve
- `Delete expense 1`: always pauses, and the approver can only approve or reject

`uv run try_cli.py` does the same in the terminal.

## API

| Call | What it does |
| - | - |
| `POST /api/threads` | new chat, returns its id |
| `POST /api/threads/{id}/messages` | run the agent until it answers or pauses |
| `GET /api/threads/{id}` | messages and the tool calls the chat waits on |
| `GET /api/approvals` | every paused chat |
| `POST /api/approvals/{id}` | the decisions; resumes the chat |
| `GET /api/expenses` | the ledger |
| `POST /api/events` | a batch of expenses for the background agent; approvals go to Teams |
| `POST /api/messages` | the Teams bot's endpoint (only with the bot settings in `.env`) |

It is a demo: no sign-in, so anybody who reaches the page can approve.
