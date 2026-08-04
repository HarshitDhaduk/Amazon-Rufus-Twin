"""Shared pytest fixtures and import-path setup.

Ensures the backend package root is importable (so `import config`,
`import services.query_planner`, etc. work) regardless of the working
directory pytest is launched from.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Provide dummy secrets so modules that read settings at import time don't fail
# in CI. Real values are never needed for the unit tests in this suite.
os.environ.setdefault("GOOGLE_API_KEY", "test-google-key")
os.environ.setdefault("VOYAGE_API_KEY", "test-voyage-key")
