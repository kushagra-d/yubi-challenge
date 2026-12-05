"""Central configuration. No external services, no API keys (Section 9)."""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = os.environ.get("VOXSENTINEL_DB_PATH", str(DATA_DIR / "voxsentinel.db"))
DATABASE_URL = f"sqlite:///{DB_PATH}"

# Risk score thresholds mapping severity -> enforcement action when no
# mandatory rule fires directly (Section 2D / 2C). Mandatory high-severity
# policies always escalate/block regardless of these thresholds -- see
# src/enforcement/engine.py.
RISK_THRESHOLD_FLAG = 25.0
RISK_THRESHOLD_ESCALATE = 55.0
RISK_THRESHOLD_BLOCK = 80.0

# Incidents are persisted for any decision at or above this severity.
INCIDENT_SEVERITY_FLOOR = "low"

CURRENT_POLICY_VERSION_FILE = DATA_DIR / "current_policy_version.txt"
