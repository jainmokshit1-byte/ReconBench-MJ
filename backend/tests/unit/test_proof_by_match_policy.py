"""Verify-by-match is a workspace policy, on by default (owner's decision, 16 Nov 2026)."""

from __future__ import annotations

import copy
from datetime import date

import pytest
from pydantic import ValidationError
from reconbench_app.configuration import ConfigurationBody
from reconbench_app.db.seed_data import DEFAULT_CONFIG
from reconbench_app.reconciliation_service import reconciliation_config
from reconbench_core.recon.types import ReconciliationConfig


def _config(body: dict) -> ReconciliationConfig:
    return reconciliation_config(body, effective_date=date(2026, 10, 1))


def test_new_workspaces_prove_by_match() -> None:
    assert DEFAULT_CONFIG["engine"]["policies"]["proof_by_match"] == "on"
    assert _config(copy.deepcopy(DEFAULT_CONFIG)).proof_by_match == "on"


def test_older_workspace_config_without_the_key_is_on() -> None:
    body = copy.deepcopy(DEFAULT_CONFIG)
    del body["engine"]["policies"]["proof_by_match"]
    ConfigurationBody.model_validate(body)
    assert _config(body).proof_by_match == "on"


def test_a_workspace_can_switch_it_off() -> None:
    body = copy.deepcopy(DEFAULT_CONFIG)
    body["engine"]["policies"]["proof_by_match"] = "off"
    assert _config(body).proof_by_match == "off"
    body["engine"]["policies"]["proof_by_match"] = "maybe"
    with pytest.raises(ValidationError):
        ConfigurationBody.model_validate(body)


def test_the_pure_engine_default_stays_off() -> None:
    # Callers must choose; only the app's workspace policy turns it on.
    assert ReconciliationConfig().proof_by_match == "off"
