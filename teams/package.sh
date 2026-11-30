#!/usr/bin/env bash
# Build the Teams app package (a zip with the manifest and two icons) for the bot in ../.env
set -euo pipefail
cd "$(dirname "$0")"
app_id=$(grep '^CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID=' ../.env | cut -d= -f2)
mkdir -p build
sed "s/__APP_ID__/$app_id/g" manifest.template.json > build/manifest.json
cp color.png outline.png build/
rm -f expenses-approver.zip
(cd build && zip -q ../expenses-approver.zip manifest.json color.png outline.png)
echo "teams/expenses-approver.zip (bot $app_id)"
