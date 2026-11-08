"""Research-only test dependencies (requirements-research.txt).

The main CI job installs requirements.txt only, so these tests skip there,
and the skip reason says so. The `research` CI job installs the extra and
sets COURTGEEK_REQUIRE_LIGHTGBM=1, which turns a missing package into an
import error instead of a skip: the research tests cannot pass by not running.
"""
from __future__ import annotations

import os

import pytest

ENV = "COURTGEEK_REQUIRE_LIGHTGBM"


def require_lightgbm():
    if os.environ.get(ENV) == "1":
        import lightgbm  # noqa: F401  - fails loudly in the research job
        return lightgbm
    return pytest.importorskip("lightgbm", reason="research extra not installed (pip install -r "
                                                  "requirements-research.txt); CI runs these in the research job")
