"""Supervised single-account browser agent.

Human-in-the-loop automation for ONE Instagram account that the operator owns.
No detection evasion, no challenge solving, no fleet support. Live actions
require an explicit typed approval at run time and are rate-capped per day.
"""

from .policy import PolicyViolation, load_state, record_action, check_can_act, kill_switch_active
from .audit import append_audit

__all__ = [
    "PolicyViolation",
    "load_state",
    "record_action",
    "check_can_act",
    "kill_switch_active",
    "append_audit",
]
