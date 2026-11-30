#!/usr/bin/env bash
# Create what the Teams bot needs in Azure: an app registration with a secret, and an Azure Bot
# with the Teams channel that points at your public URL. Writes the settings to ../.env.
#
#   teams/setup.sh https://<your-public-host>/api/messages [resource-group] [bot-name]
set -euo pipefail
cd "$(dirname "$0")"
endpoint=${1:?usage: setup.sh https://<public-host>/api/messages [resource-group] [bot-name]}
group=${2:-rg-hitl}
name=${3:-hitl-expenses-bot}

tenant=$(az account show --query tenantId -o tsv)
app_id=$(az ad app create --display-name "$name" --sign-in-audience AzureADMyOrg --query appId -o tsv)
az ad sp create --id "$app_id" -o none
secret=$(az ad app credential reset --id "$app_id" --display-name local --years 1 --query password -o tsv)

az group create -n "$group" -l westeurope -o none
az bot create -g "$group" -n "$name" --app-type SingleTenant --appid "$app_id" --tenant-id "$tenant" \
  --endpoint "$endpoint" --sku F0 -o none
az bot msteams create -g "$group" -n "$name" -o none

cat >> ../.env <<ENV

# Teams bot (Microsoft 365 Agents SDK)
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE=ClientSecret
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID=$app_id
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET=$secret
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__TENANTID=$tenant
ENV
echo "Bot $name ($app_id) created. Now run teams/package.sh and upload the zip in Teams."
