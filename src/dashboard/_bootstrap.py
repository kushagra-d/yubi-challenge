"""Imported first by every dashboard page so `from src...` resolves
regardless of how `streamlit run` was invoked (its default sys.path
behavior varies by Streamlit version and working directory)."""
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
