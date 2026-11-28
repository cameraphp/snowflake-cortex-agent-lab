"""Gated live checks (REQ-LIVE-*). Deselected by default (`-m 'not live'` in pyproject).

They run only when ALL hold: `-m live` is passed, .env/env holds complete live config, and
SNOWLAB_LIVE_APPROVAL equals the digest printed by `snowlab snowflake plan`. Each test makes
real Snowflake calls counted against the plan's caps. Not executed in this build (LIVE_NOT_RUN).
"""

import os

import pytest

from snowlab import cli

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def approval():
    digest = os.environ.get("SNOWLAB_LIVE_APPROVAL")
    if not digest:
        pytest.skip("LIVE_NOT_RUN: SNOWLAB_LIVE_APPROVAL not set")
    return digest


def test_preflight(approval):
    assert cli.main(["snowflake", "preflight", "--approve-plan", approval]) == 0


def test_validate_objects_and_role_boundaries(approval):
    assert cli.main(["snowflake", "validate", "--approve-plan", approval]) == 0


def test_pilot_cases(approval):
    code = cli.main(
        ["evaluate", "--mode", "snowflake_live", "--case-set", "pilot", "--approve-plan", approval]
    )
    assert code in (0, 8)  # 8 = executed with FAIL cases; recorded, not hidden


def test_suspend(approval):
    assert cli.main(["snowflake", "suspend", "--approve-plan", approval]) == 0
