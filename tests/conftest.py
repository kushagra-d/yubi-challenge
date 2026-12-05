"""The DB engine is created at import time from an env var, so the temp-DB
path must be set before `src.core.db` (or anything importing it) is ever
imported in the test process -- hence this runs at collection time via
pytest's special `conftest.py` loading order, before test modules import
`src`.
"""
import os
import tempfile

_tmp_dir = tempfile.mkdtemp(prefix="voxsentinel-test-")
os.environ["VOXSENTINEL_DB_PATH"] = os.path.join(_tmp_dir, "test.db")

import pytest  # noqa: E402

from src.core.db import get_engine, init_db  # noqa: E402
from src.core.models import Base  # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    """Every test starts with empty tables -- full isolation, no ordering
    dependence between tests."""
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
