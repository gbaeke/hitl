# Approvals in Teams

The second half of the demo: an agent that works in the background and asks for approval in Microsoft Teams.

1. `POST /api/events` with a batch of expenses starts a run. Nobody waits for it.
2. When the run pauses, the bot posts an Adaptive Card in the approver's chat.
3. A click on Approve or Reject comes back to `POST /api/messages`. The bot checks who clicked, runs the same checks
   as the web page (`approvals.py`) and resumes the thread in the background.
4. When the run finishes, the bot posts the agent's answer in the same chat.

The code is in `../teams.py`. It uses the [Microsoft 365 Agents SDK](https://learn.microsoft.com/microsoft-365/agents-sdk/)
for Python.

## Set it up

You need the Azure CLI (signed in), a tenant where you may upload custom Teams apps, and a public HTTPS URL that
reaches port 8000 on your machine. Only `/api/messages` has to be public. With Tailscale Funnel:

```bash
tailscale funnel --bg --https=8443 --set-path /api/messages http://127.0.0.1:8000/api/messages
```

Then create the bot and the app package:

```bash
teams/setup.sh https://<your-machine>.<tailnet>.ts.net:8443/api/messages   # app registration, Azure Bot (free), .env
teams/package.sh                                                          # teams/expenses-approver.zip
./run.sh
```

## Install the app in Teams

1. Open Teams and select **Apps** in the bar on the left.
2. At the bottom of the Apps page, select **Manage your apps**, then **Upload an app**.
3. Choose **Upload a custom app** and pick `teams/expenses-approver.zip`.
4. In the dialog that opens, select **Add**. A chat with "Expenses approver" opens.
5. Send it a message, for example `hi`. The bot answers that you are the approver now. It needs that first message:
   a bot can only write to a chat it has seen.

## Try it

```bash
curl -X POST localhost:8000/api/events -H 'content-type: application/json' -d '{
  "employee": "Anna",
  "expenses": [
    {"description": "Taxi to the airport", "amount": 38},
    {"description": "Flight to Lisbon", "amount": 412}
  ]
}'
```

The flight shows up as a card in Teams. Approve it, change the amount first, or reject it with a reason. The same
request is also on the approvals page at http://localhost:8000, because both channels read the same checkpoint.

## Clean up

```bash
az group delete -n rg-hitl
az ad app delete --id <app id from .env>
tailscale funnel --https=8443 off
```
