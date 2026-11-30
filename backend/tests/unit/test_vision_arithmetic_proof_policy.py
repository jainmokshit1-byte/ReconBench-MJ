"""Vision arithmetic proof is a workspace policy, off by default; it only changes checking."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from pydantic import ValidationError
from reconbench_app.ai import vision
from reconbench_app.ai.contracts import VisionOutput, parse_output
from reconbench_app.ai.prompts import QWEN_EXAMPLE
from reconbench_app.ai.vision import VisionContext, validate_vision
from reconbench_app.configuration import ConfigurationBody
from reconbench_app.db.seed_data import DEFAULT_CONFIG


def _body(**policy: Any) -> dict[str, Any]:
    body = copy.deepcopy(DEFAULT_CONFIG)
    body["engine"]["policies"].update(policy)
    return body


def test_the_policy_is_off_by_default_without_a_seed_entry() -> None:
    assert "vision_arithmetic_proof" not in DEFAULT_CONFIG["engine"]["policies"]
    parsed = ConfigurationBody.model_validate(copy.deepcopy(DEFAULT_CONFIG))
    assert parsed.engine.policies.vision_arithmetic_proof == "off"


def test_a_workspace_can_switch_it_on() -> None:
    parsed = ConfigurationBody.model_validate(_body(vision_arithmetic_proof="on"))
    assert parsed.engine.policies.vision_arithmetic_proof == "on"


def test_an_unknown_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ConfigurationBody.model_validate(_body(vision_arithmetic_proof="maybe"))


def test_the_context_defaults_to_off() -> None:
    assert VisionContext("invoice", {}).arithmetic_proof is False


@pytest.mark.parametrize("flag", [False, True])
def test_validate_vision_passes_the_flag_to_check_reading(
    monkeypatch: pytest.MonkeyPatch, flag: bool
) -> None:
    seen: dict[str, Any] = {}

    def spy(reading: object, **kwargs: Any) -> object:
        seen.update(kwargs)
        raise RuntimeError("stop after the call")

    monkeypatch.setattr(vision, "check_reading", spy)
    parsed = parse_output("h6_vision", json.dumps(dict(QWEN_EXAMPLE)))
    assert isinstance(parsed, VisionOutput)
    with pytest.raises(RuntimeError, match="stop after the call"):
        validate_vision(parsed, VisionContext("invoice", {}, arithmetic_proof=flag))
    assert seen["arithmetic_proof"] is flag
