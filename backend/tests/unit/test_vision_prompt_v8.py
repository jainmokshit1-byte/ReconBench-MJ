"""vision.prompt.v8.qwen (KI-006, latency): v4.qwen plus two output-size rules only."""

from __future__ import annotations

import difflib
import hashlib

import pytest
from reconbench_app.ai.prompts import VISION_PROMPT_VARIANTS, vision_prompt
from reconbench_app.ai.provider import ProviderImage
from reconbench_app.extraction.vision import vision_reader

DOC_TYPES = ("invoice", "po", "grn")


def _system(variant: str, doc_type: str) -> str:
    data = b"synthetic-page"
    image = ProviderImage("Page 1", "image/jpeg", data, hashlib.sha256(data).hexdigest(), "high")
    payload = vision_prompt(
        doc_type,  # type: ignore[arg-type]
        [image],
        variant=variant,
        dialect="openai_json_schema",
    )
    return payload.system_instruction


@pytest.mark.parametrize("doc_type", DOC_TYPES)
def test_v8_only_adds_the_two_output_size_rules(doc_type: str) -> None:
    v4, v8 = _system("qwen", doc_type).split("\n"), _system("qwen_v8", doc_type).split("\n")
    added = [line[2:] for line in difflib.ndiff(v4, v8) if line.startswith("+ ")]
    removed = [line for line in difflib.ndiff(v4, v8) if line.startswith("- ")]
    assert removed == []
    assert len(added) == 2
    assert added[0].startswith("10. Each field name at most once.")
    assert added[1].startswith("11. Write the JSON on one line")


def test_v8_is_registered_but_not_the_default_reader() -> None:
    assert VISION_PROMPT_VARIANTS["qwen_v8"] == "vision.prompt.v8.qwen"
    reader = vision_reader("vision_openai_compat")
    assert reader is not None and reader.prompt_variant == "qwen"


@pytest.mark.parametrize("doc_type", DOC_TYPES)
def test_v9_only_adds_the_one_line_json_rule(doc_type: str) -> None:
    v4, v9 = _system("qwen", doc_type).split("\n"), _system("qwen_v9", doc_type).split("\n")
    added = [line[2:] for line in difflib.ndiff(v4, v9) if line.startswith("+ ")]
    assert [line for line in difflib.ndiff(v4, v9) if line.startswith("- ")] == []
    assert len(added) == 1 and added[0].startswith("10. Write the JSON on one line")


@pytest.mark.parametrize("doc_type", DOC_TYPES)
def test_v4c_is_the_v4_text_under_its_own_version(doc_type: str) -> None:
    assert _system("qwen_v4c", doc_type) == _system("qwen", doc_type)
    assert VISION_PROMPT_VARIANTS["qwen_v4c"] != VISION_PROMPT_VARIANTS["qwen"]
