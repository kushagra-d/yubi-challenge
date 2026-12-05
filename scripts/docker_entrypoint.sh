#!/bin/sh
set -e

python scripts/seed_demo_data.py --count 1500

uvicorn src.api.app:app --host 0.0.0.0 --port 8000 &
API_PID=$!

streamlit run src/dashboard/app.py --server.address 0.0.0.0 --server.port 8501 &
DASHBOARD_PID=$!

trap "kill $API_PID $DASHBOARD_PID 2>/dev/null" TERM INT
wait $API_PID $DASHBOARD_PID
