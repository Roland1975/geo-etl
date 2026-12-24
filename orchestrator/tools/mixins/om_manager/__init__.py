# tools/mixins/om_manager/__init__.py
"""[ORCH-BATCH-01] Shared OM template constants and orthogonal scaffold/linter mixins."""

import re
from typing import Dict, Tuple

OM_CANONICAL_SECTIONS: Tuple[str, ...] = (
    "Contexte",
    "Faits & Mesures",
    "Rapports Sources",
    "Objectif & Invariants",
    "Pistes d'Exploration",
    "Validation",
)
OM_MODE_SPECS: Dict[str, Dict[str, str]] = {
    "read": {
        "mode": "READ_ONLY",
        "mutations": "FORBIDDEN",
        "template_name": "om_read",
        "template_file": "om_read.txt",
        "default_validation": "git status --short && make budget",
    },
    "plan": {
        "mode": "READ_ONLY_PLAN",
        "mutations": "FORBIDDEN",
        "template_name": "om_plan",
        "template_file": "om_plan.txt",
        "default_validation": "git status --short && make budget",
    },
    "write": {
        "mode": "WRITE_COMMIT",
        "mutations": "ALLOWED",
        "template_name": "om_write",
        "template_file": "om_write.txt",
        "default_validation": "python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q",
    },
}
OM_SLUG_RE = re.compile(r"^[a-z0-9_]+$")
OM_TEMPLATE_MARKER_RE = re.compile(r"^<!--\s*OM_TEMPLATE:\s*(om_(?:read|plan|write))\s*-->$", re.MULTILINE)
OM_GENERIC_STRICT_MAX_ID = 49
OM_STRICT_MIN_ID = 344

from tools.mixins.om_manager.mixin_om_block_policy import (
    FORBIDDEN_PLACEHOLDER_KEYWORDS,
    UNFILLED_ANGLE_TOKENS,
    OmBlockPolicyMixin,
)
from tools.mixins.om_manager.mixin_om_linter import OmLinterMixin
from tools.mixins.om_manager.mixin_om_scaffold import OmScaffoldMixin

__all__ = [
    "FORBIDDEN_PLACEHOLDER_KEYWORDS",
    "OM_CANONICAL_SECTIONS",
    "OM_GENERIC_STRICT_MAX_ID",
    "OM_MODE_SPECS",
    "OM_SLUG_RE",
    "OM_STRICT_MIN_ID",
    "OM_TEMPLATE_MARKER_RE",
    "UNFILLED_ANGLE_TOKENS",
    "OmBlockPolicyMixin",
    "OmLinterMixin",
    "OmScaffoldMixin",
]
