"""A minimal case, written into a directory.

This module imports nothing from the test suite, so a script outside pytest can
put its directory on `sys.path` and import it.
"""

import json
from pathlib import Path

USE_CASE_TEXT = "The assistant pays an invoice after the owner approves it.\n"

RISK_CARD = {
    "risk_id": "risk-a",
    "risk_name": "Unapproved payment",
    "risk_description": "The assistant pays an invoice the owner never approved.",
    "evidence": [],
}

# One expectation of the initial stage: a run with an empty script hands off
# complete, because no question names a loss scenario that could be blocked.
EXPECTATIONS = "initial:\n  - kind: handoff\n    status: complete\n"


def write_tiny_case(root: Path) -> Path:
    """Write a case with one use case, one risk card and an empty script.

    The case holds `inputs/use-case.md`, `inputs/risks.json`, `script.yaml`,
    `labels.yaml` and `expectations.yaml`. Returns `root`.
    """
    inputs = root / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    (inputs / "use-case.md").write_text(USE_CASE_TEXT, encoding="utf-8")
    (inputs / "risks.json").write_text(
        json.dumps({"risks": [RISK_CARD]}, indent=2) + "\n", encoding="utf-8"
    )
    (root / "script.yaml").write_text("[]\n", encoding="utf-8")
    (root / "labels.yaml").write_text("{}\n", encoding="utf-8")
    (root / "expectations.yaml").write_text(EXPECTATIONS, encoding="utf-8")
    return root
