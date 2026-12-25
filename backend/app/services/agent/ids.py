"""Stable IDs for agent executions, subquestions, and actions."""

from __future__ import annotations

import hashlib
import re
import uuid


def new_execution_id() -> str:
    return uuid.uuid4().hex


def stable_subquestion_id(execution_id: str, index: int, text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    payload = f"sq_v1|{execution_id}|{index}|{norm}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def new_action_id(execution_id: str, iteration: int, seq: int) -> str:
    payload = f"act_v1|{execution_id}|{iteration}|{seq}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
