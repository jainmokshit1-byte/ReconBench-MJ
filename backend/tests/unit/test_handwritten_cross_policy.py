"""handwritten_cross_auto is a workspace policy, off by default; it reaches MappingConfig."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pydantic import ValidationError
from reconbench_app.configuration import ConfigurationBody
from reconbench_app.db.seed_data import DEFAULT_CONFIG
from reconbench_app.mapping_service import mapping_config_from_body


def _body(**policy: Any) -> dict[str, Any]:
    body = copy.deepcopy(DEFAULT_CONFIG)
    body["engine"]["policies"].update(policy)
    return body


def test_off_by_default_without_a_seed_entry() -> None:
    assert "handwritten_cross_auto" not in DEFAULT_CONFIG["engine"]["policies"]
    parsed = ConfigurationBody.model_validate(copy.deepcopy(DEFAULT_CONFIG))
    assert parsed.engine.policies.handwritten_cross_auto == "off"
    assert mapping_config_from_body(DEFAULT_CONFIG).handwritten_cross_auto is False


def test_on_reaches_the_mapping_config() -> None:
    body = _body(handwritten_cross_auto="on")
    assert ConfigurationBody.model_validate(body).engine.policies.handwritten_cross_auto == "on"
    assert mapping_config_from_body(body).handwritten_cross_auto is True


def test_off_reaches_the_mapping_config() -> None:
    assert (
        mapping_config_from_body(_body(handwritten_cross_auto="off")).handwritten_cross_auto
        is False
    )


def test_unknown_value_is_rejected_by_validation_and_mapped_to_false() -> None:
    with pytest.raises(ValidationError):
        ConfigurationBody.model_validate(_body(handwritten_cross_auto="maybe"))
    assert (
        mapping_config_from_body(_body(handwritten_cross_auto="maybe")).handwritten_cross_auto
        is False
    )


def test_config_without_policies_is_false() -> None:
    assert mapping_config_from_body({"engine": {}}).handwritten_cross_auto is False
    assert mapping_config_from_body({}).handwritten_cross_auto is False
