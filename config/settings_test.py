"""Settings used by pytest. They work without a .env file."""
import os

os.environ.setdefault("SECRET_KEY", "test-only-secret-key")

from .settings import *  # noqa: E402,F401,F403

EXTRACTION_RUN_SYNC = True  # run jobs inline so tests are deterministic
MAX_RETRIES = 2
