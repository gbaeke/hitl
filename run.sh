#!/usr/bin/env bash
# Start the app on http://localhost:8000
cd "$(dirname "$0")" && exec uv run uvicorn app:app --port "${PORT:-8000}"
