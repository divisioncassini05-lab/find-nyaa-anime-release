#!/usr/bin/env python3
"""Portable runtime paths for the release finder."""

from __future__ import annotations

import os
from pathlib import Path


def default_state_path() -> Path:
    override = os.environ.get("ANIME_TRACKING_STATE")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Downloads" / "Anime_Tracking" / "airing_watch_state.json"


DEFAULT_STATE = default_state_path()
