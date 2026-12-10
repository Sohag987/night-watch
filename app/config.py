"""Constants for the Night Watch service.

Read from the environment where a value may change per deployment; everything
else is a fixed business constant for the problem statement.
"""

from __future__ import annotations

import os
from zoneinfo import ZoneInfo

# --- Timezones ---------------------------------------------------------------

DHAKA_TZ = ZoneInfo("Asia/Dhaka")
UTC_TZ = ZoneInfo("UTC")

# --- Ingest / ordering -------------------------------------------------------

# How long we wait for a missing `seq` before giving up and releasing the
# events that arrived after it (a "gap").
GAP_TIMEOUT_MS = int(os.getenv("GAP_TIMEOUT_MS", "2000"))

# Upper bound on events buffered per session while waiting for a gap.
MAX_PENDING_EVENTS = int(os.getenv("MAX_PENDING_EVENTS", "500"))

# --- Rules / decisions -------------------------------------------------------

# Default per-session hold capacity, per Dhaka hour, in minor units.
DEFAULT_HOLD_CAPACITY = int(os.getenv("DEFAULT_HOLD_CAPACITY", "1000000"))

# Minimum amount (minor units) that a transfer must exceed to be "large".
LARGE_AMOUNT_THRESHOLD = int(os.getenv("LARGE_AMOUNT_THRESHOLD", "50000"))

# --- HTTP --------------------------------------------------------------------

APP_TITLE = "Night Watch"
APP_VERSION = "0.1.0"

# --- Storage -----------------------------------------------------------------

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./nightwatch.db")
