"""Pure, independent numerical and output controls for Explain; no external calls."""

from __future__ import annotations

import os
import statistics
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from markdown_it import MarkdownIt
from pydantic import ValidationError

from mcpbudget import _cost_io, suite
from mcpbudget._cost_model import (
    Coordinate,
    Metric,
    Observation,
    ProjectionReceipt,
    ProjectionShape,
    RowShape,
    TextBlock,
    TrialReceipt,
    p50,
)
from mcpbudget._cost_report import delta, relation, trial_median
from mcpbudget.models import InspectionError


def metric(tokens: int, byte_count: int | None = None, second: int | None = None) -> Metric:
    return Metric(
        utf8_bytes=tokens if byte_count is None else byte_count,
        primary_tokens=tokens,
        compare_tokens=second,
    )


def observation(tokens: int, *, stage: str = "measured", page: int = 1) -> Observation:
    c = Coordinate.model_validate(
        {"scenario": 1, "size": 4, "phase": stage, "trial": 1, "page": page}
    )
    value = metric(tokens, max(14, tokens * 2))
    return Observation(
        coordinate=c,
        raw=value,
        response=value,
        top_meta=False,
        content_present=True,
        content_count=0,
        structured_state="absent",
        structured=None,
        text_blocks=[],
        text_joined=None,
    )


@given(st.lists(st.integers(min_value=0, max_value=10**9), min_size=1, max_size=50))
@settings(max_examples=150, deadline=None)
def test_lower_nearest_rank_against_stdlib(samples: list[int]) -> None:
    assert p50(samples) == statistics.median_low(samples)


@given(st.lists(st.tuples(st.integers(1, 200), st.integers(1, 200)), min_size=1, max_size=10))
@settings(max_examples=150, deadline=None)
def test_pages_summed_before_independent_median(trials: list[tuple[int, int]]) -> None:
    measured = [[observation(a, page=1), observation(b, page=2)] for a, b in trials]
    result, count = trial_median(measured, "response", False)
    assert result is not None
    assert result.primary_tokens == statistics.median_low([a + b for a, b in trials])
    assert result.utf8_bytes == statistics.median_low(
        [max(14, 2 * a) + max(14, 2 * b) for a, b in trials]
    )
    assert count == len(trials) * 2
    assert trial_median(measured, "text_joined", False) == (None, 0)


def test_page_medians_not_additive() -> None:
    trials = [
        [observation(1), observation(100)],
        [observation(100), observation(1)],
        [observation(100), observation(100)],
    ]
    result, _ = trial_median(trials, "response", False)
    assert result is not None and result.primary_tokens == 101
    separate = [trial_median([[p[i]] for p in trials], "response", False)[0] for i in (0, 1)]
    assert sum(p.primary_tokens for p in separate if p is not None) == 200


@pytest.mark.parametrize(
    "a,b,c,d,expected",
    [
        (14, 13, 13, 14, "opposite"),
        (14, 14, 13, 14, "equal_primary_only"),
        (14, 13, 13, 13, "equal_compare_only"),
        (14, 14, 13, 13, "equal_both"),
        (14, 13, 13, 12, "same_direction"),
        (14, 15, 13, 14, "same_direction"),
    ],
)
def test_direction_numeric_witnesses(a: int, b: int, c: int, d: int, expected: str) -> None:
    assert relation(delta(a, b), delta(c, d), True) == expected
    assert relation(delta(a, b), None, False) == "not_requested"
    assert relation(delta(a, b), None, True) == "unavailable"
    assert delta(a, b).difference == b - a
    assert delta(a, b).relative_percent_rounded == round(100 * (b - a) / a, 2)


def test_zero_base_and_ordinary_byte_floor() -> None:
    assert delta(0, 0).relative_percent_rounded is None
    assert delta(0, 1).relative_percent_rounded is None
    assert metric(2, 256, 2).utf8_bytes == 256
    for args in ((2, 257, 2), (2, 256, 1), (0, 1, None), (1, 0, None)):
        with pytest.raises(ValidationError):
            metric(*args)


def test_one_text_block_identity_multi_block_join_and_null() -> None:
    c = Coordinate(scenario=1, size=4, phase="warmup", trial=1, page=1)
    whole = metric(20, 200, 21)
    one = metric(9, 20, 8)
    base: dict[str, Any] = dict(
        coordinate=c,
        raw=whole,
        response=whole,
        top_meta=False,
        content_present=True,
        content_count=1,
        structured_state="null",
        structured=None,
        text_blocks=[TextBlock(index=1, metric=one)],
        text_joined=one,
    )
    good = Observation.model_validate(base)
    assert good.structured is None and good.structured_state == "null"
    with pytest.raises(ValidationError, match="One text block"):
        Observation.model_validate({**base, "text_joined": metric(9, 20, 7)})
    many = Observation.model_validate(
        {
            **base,
            "content_count": 2,
            "text_blocks": [TextBlock(index=1, metric=one), TextBlock(index=2, metric=one)],
            "text_joined": metric(13, 41, 12),
        }
    )
    assert many.separate() == metric(18, 40, 16)
    assert many.text_joined != many.separate()
    with pytest.raises(ValidationError, match="Joined LF byte"):
        Observation.model_validate({**many.model_dump(), "text_joined": metric(13, 40, 12)})
    with pytest.raises(ValidationError, match="Absent top metadata"):
        Observation.model_validate({**base, "raw": metric(21, 200, 21)})


@pytest.mark.parametrize("failure", ["write", "interrupt", "stdout"])
def test_output_batch_rolls_back_old_files_in_separate_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    directories = [tmp_path / "left", tmp_path / "right"]
    for directory in directories:
        directory.mkdir()
    previous = directories[0] / "previous.json"
    absent = directories[1] / "new.json"
    last = directories[1] / "previous.md"
    previous.write_bytes(b"old evidence")
    last.write_bytes(b"old markdown")
    original_inode = previous.stat().st_ino
    real = os.replace

    def replace(src: Any, dst: Any) -> None:
        if Path(src).name == "new" and Path(dst) == last:
            if failure == "write":
                raise OSError("synthetic write failure")
            if failure == "interrupt":
                real(src, dst)
                raise KeyboardInterrupt
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(_cost_io, "emit_stdout", lambda _data: failure != "stdout")
    outputs = [(previous, b"new evidence"), (absent, b"new file"), (last, b"new markdown")]
    if failure == "write":
        with pytest.raises(InspectionError, match="previous outputs retained"):
            _cost_io.publish(outputs, b"success report", 0, [])
    elif failure == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            _cost_io.publish(outputs, b"success report", 0, [])
    else:
        assert _cost_io.publish(outputs, b"success report", 0, []) == 2
    assert previous.read_bytes() == b"old evidence"
    assert previous.stat().st_ino == original_inode
    assert last.read_bytes() == b"old markdown"
    assert not absent.exists()
    assert not list(tmp_path.rglob(".mcpbudget-cost-*"))


def test_output_complete_measured_fail_and_exact_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "cost.md"
    recorded: list[bytes] = []

    def stdout(raw: bytes) -> bool:
        recorded.append(raw)
        return True

    monkeypatch.setattr(_cost_io, "emit_stdout", stdout)
    text = b"| A | B |\n| --- | --- |\n| 1 | 2 |\n"
    assert _cost_io.publish([(target, text)], b"complete observed failure", 1, []) == 1
    assert target.read_bytes() == text and recorded == [b"complete observed failure"]
    tokens = MarkdownIt("commonmark").enable("table").parse(text.decode())
    assert sum(t.type == "tr_open" for t in tokens) == 2


def proof_page(
    *, structured: int | None, text: int | None, nontext: bool = False, index: int = 1
) -> Observation:
    """Independent necessary-bound fixture, not a purported live measurement."""
    whole = metric(20, 200)
    structured_metric = None if structured is None else metric(structured)
    text_metric = None if text is None else metric(text)
    return Observation(
        coordinate=Coordinate(scenario=1, size=2, phase="measured", trial=1, page=index),
        raw=whole,
        response=whole,
        top_meta=False,
        content_present=True,
        content_count=int(text is not None or nontext),
        structured_state="absent" if structured is None else "value",
        structured=structured_metric,
        text_blocks=[] if text_metric is None else [TextBlock(index=1, metric=text_metric)],
        text_joined=text_metric,
    )


def proof_receipt(
    pages: list[Observation],
    adapter: str,
    counts: list[int],
    *,
    failed: bool = False,
    parity: bool = False,
    parity_failed: bool = False,
    secondary: bool = False,
) -> tuple[RowShape, TrialReceipt]:
    # A primary successful structured projection uses positive records; a
    # secondary projection may validly be empty, including an empty text block.
    primary_counts = [1] * len(pages)
    primary_shape = ProjectionShape(
        adapter="structured_json",
        flattened=False,
        ordered=True,
        expected_count=sum(primary_counts),
        expected_page_counts=primary_counts,
    )
    shape = ProjectionShape.model_validate(
        dict(
            adapter=adapter,
            flattened=False,
            ordered=True,
            expected_count=sum(counts),
            expected_page_counts=counts,
        )
    )
    projection = ProjectionReceipt(records=sum(counts), page_counts=counts, failed=failed)
    primary_receipt = ProjectionReceipt(
        records=sum(primary_counts), page_counts=primary_counts, failed=False
    )
    row = RowShape(
        scenario=1,
        size=2,
        pages=len(pages),
        projections=[primary_shape, shape] if secondary else [shape],
        parity_required=parity,
        candidate_budget=suite.WorkloadBudget(),
    )
    receipt = TrialReceipt(
        response_tokens=sum(p.response.primary_tokens for p in pages),
        response_bytes=sum(p.response.utf8_bytes for p in pages),
        structured_tokens=sum(
            p.structured.primary_tokens for p in pages if p.structured is not None
        ),
        structured_bytes=sum(p.structured.utf8_bytes for p in pages if p.structured is not None),
        text_tokens=sum(b.metric.primary_tokens for p in pages for b in p.text_blocks),
        valid_primary_records=sum(primary_counts) if secondary else sum(counts),
        projections=[primary_receipt, projection] if secondary else [projection],
        parity_failed=parity_failed,
        content_group=0,
    )
    return row, receipt


@pytest.mark.parametrize(
    "label,adapter,counts,channels,failed,secondary,parity,parity_failed,valid",
    [
        (
            "structured missing",
            "structured_json",
            [1, 1],
            [(12, 5, False), (None, 5, False)],
            False,
            False,
            False,
            False,
            False,
        ),
        (
            "text missing",
            "text_json",
            [1, 1],
            [(12, 5, False), (12, None, False)],
            False,
            False,
            False,
            False,
            False,
        ),
        (
            "zero page still missing",
            "text_json",
            [1, 0],
            [(12, 5, False), (12, None, False)],
            False,
            False,
            False,
            False,
            False,
        ),
        (
            "scalar cannot extract array",
            "structured_json",
            [1, 0],
            [(12, 5, False), (1, 5, False)],
            False,
            False,
            False,
            False,
            False,
        ),
        (
            "secondary missing empty",
            "text_lines",
            [0],
            [(12, None, False)],
            False,
            True,
            False,
            False,
            False,
        ),
        (
            "secondary empty line channel",
            "text_lines",
            [0],
            [(12, 0, False)],
            False,
            True,
            False,
            False,
            True,
        ),
        (
            "secondary one byte JSON",
            "text_json",
            [0],
            [(12, 1, False)],
            False,
            True,
            False,
            False,
            False,
        ),
        (
            "secondary empty JSON",
            "structured_json",
            [0],
            [(12, None, False)],
            False,
            True,
            False,
            False,
            True,
        ),
        (
            "JSON object count exceeds channel bytes",
            "structured_json",
            [2],
            [(5, 5, False)],
            True,
            False,
            False,
            False,
            False,
        ),
        (
            "failed page impossible records",
            "structured_json",
            [1, 1],
            [(12, 5, False), (None, 5, False)],
            True,
            False,
            False,
            False,
            False,
        ),
        (
            "failed page partial records",
            "structured_json",
            [1, 0],
            [(12, 5, False), (None, 5, False)],
            True,
            False,
            False,
            False,
            True,
        ),
        (
            "failed receipt count exceeds text bytes",
            "text_lines",
            [2],
            [(12, 1, False)],
            True,
            False,
            False,
            False,
            False,
        ),
        (
            "technical nontext failure",
            "text_json",
            [0],
            [(12, None, True)],
            True,
            True,
            False,
            False,
            False,
        ),
        (
            "missing parity",
            "structured_json",
            [1, 1],
            [(12, 5, False), (12, None, False)],
            False,
            False,
            True,
            False,
            False,
        ),
        (
            "empty text cannot be parity JSON",
            "structured_json",
            [1],
            [(12, 0, False)],
            False,
            False,
            True,
            False,
            False,
        ),
        (
            "failed parity is informative",
            "structured_json",
            [1],
            [(12, None, False)],
            False,
            False,
            True,
            True,
            True,
        ),
    ],
)
def test_projection_and_parity_receipt_page_feasibility(
    label: str,
    adapter: str,
    counts: list[int],
    channels: list[tuple[int | None, int | None, bool]],
    failed: bool,
    secondary: bool,
    parity: bool,
    parity_failed: bool,
    valid: bool,
) -> None:
    pages = [
        proof_page(structured=s, text=t, nontext=n, index=i)
        for i, (s, t, n) in enumerate(channels, 1)
    ]
    row, receipt = proof_receipt(
        pages,
        adapter,
        counts,
        failed=failed,
        parity=parity,
        parity_failed=parity_failed,
        secondary=secondary,
    )
    if valid:
        receipt.check_trial(row, pages)
    else:
        with pytest.raises(ValueError):
            receipt.check_trial(row, pages)


def test_single_page_record_bound_without_page_vector() -> None:
    page = proof_page(structured=12, text=1)
    row, receipt = proof_receipt([page], "text_lines", [2], failed=True)
    row = RowShape.model_validate(
        {
            **row.model_dump(),
            "projections": [{**row.projections[0].model_dump(), "expected_page_counts": None}],
        }
    )
    receipt = TrialReceipt.model_validate(
        {
            **receipt.model_dump(),
            "projections": [{**receipt.projections[0].model_dump(), "page_counts": None}],
        }
    )
    with pytest.raises(ValueError, match="Impossible projected channel record count"):
        receipt.check_trial(row, [page])


def block_page(lengths: list[int], structured: int | None, *, page: int = 1) -> Observation:
    """Synthetic numeric feasibility fixture; not a claimed SDK measurement."""
    whole = metric(100, 8192)
    return Observation(
        coordinate=Coordinate(scenario=1, size=2, phase="measured", trial=1, page=page),
        raw=whole,
        response=whole,
        top_meta=False,
        content_present=True,
        content_count=len(lengths),
        structured_state="value" if structured is not None else "absent",
        structured=metric(structured) if structured is not None else None,
        text_blocks=[TextBlock(index=i, metric=metric(n)) for i, n in enumerate(lengths, 1)],
        text_joined=metric(sum(lengths) + len(lengths) - 1) if lengths else None,
    )


@pytest.mark.parametrize("secondary", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_corrective_lf_bytes_cannot_supply_json_records(secondary: bool, failed: bool) -> None:
    page = block_page([0] * 12, 40)
    row, receipt = proof_receipt([page], "text_json", [4], failed=failed, secondary=secondary)
    with pytest.raises(ValueError, match="Impossible projected channel record count"):
        receipt.check_trial(row, [page])


@pytest.mark.parametrize("secondary", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_corrective_empty_page_still_needs_json_array(secondary: bool, failed: bool) -> None:
    pages = [block_page([4], 20), block_page([0] * 12, 20, page=2)]
    row, receipt = proof_receipt(pages, "text_json", [1, 0], failed=failed, secondary=secondary)
    if failed:
        # Genuine failed extraction gives zero records for the LF-only page.
        receipt.check_trial(row, pages)
    else:
        with pytest.raises(ValueError, match="Successful projection lacks"):
            receipt.check_trial(row, pages)


@pytest.mark.parametrize(
    "adapter,flattened,byte_count,count,valid",
    [
        ("text_json", False, 6, 2, False),
        ("text_json", False, 7, 2, True),
        ("structured_json", False, 6, 2, False),
        ("structured_json", False, 7, 2, True),
        ("text_json", True, 18, 2, False),
        ("text_json", True, 19, 2, True),
        ("structured_json", True, 18, 2, False),
        ("structured_json", True, 19, 2, True),
    ],
)
def test_corrective_json_structural_record_floor(
    adapter: str, flattened: bool, byte_count: int, count: int, valid: bool
) -> None:
    page = block_page([byte_count], byte_count)
    row, receipt = proof_receipt([page], adapter, [count], failed=True)
    row = RowShape.model_validate(
        {
            **row.model_dump(),
            "projections": [{**row.projections[0].model_dump(), "flattened": flattened}],
        }
    )
    if valid:
        receipt.check_trial(row, [page])
    else:
        with pytest.raises(ValueError, match="Impossible projected channel record count"):
            receipt.check_trial(row, [page])


def test_corrective_empty_secondary_and_line_whitespace_are_distinct() -> None:
    lf_only = block_page([0] * 12, 20)
    row, receipt = proof_receipt([lf_only], "text_json", [0], secondary=True)
    with pytest.raises(ValueError, match="Successful projection lacks"):
        receipt.check_trial(row, [lf_only])
    # The brackets are actual source bytes; inserted LFs may legally be whitespace.
    empty_array = block_page([1, 0, 1], 20)
    row, receipt = proof_receipt([empty_array], "text_json", [0], secondary=True)
    receipt.check_trial(row, [empty_array])
    # text_lines with preserve/ignore_blank=false may return a record per LF.
    row, receipt = proof_receipt([lf_only], "text_lines", [11], secondary=True)
    receipt.check_trial(row, [lf_only])


@pytest.mark.parametrize("lengths", [[], [0], [0] * 12, [1]])
def test_corrective_parity_requires_possible_json_value(lengths: list[int]) -> None:
    page = block_page(lengths, 20)
    row, receipt = proof_receipt([page], "structured_json", [1], parity=True)
    with pytest.raises(ValueError, match="Successful parity lacks"):
        receipt.check_trial(row, [page])
    # A complete negative parity receipt is informative, not malformed.
    row, receipt = proof_receipt([page], "structured_json", [1], parity=True, parity_failed=True)
    receipt.check_trial(row, [page])


def test_corrective_successful_parity_requires_records_to_fit_each_json_channel() -> None:
    for adapter in ("structured_json", "text_json"):
        # Three source bytes can spell a float whose canonical representation
        # grows. The generic parity value bound therefore does not rule this
        # out; the extracted two-object array cannot fit that JSON channel.
        page = block_page([3], 40) if adapter == "structured_json" else block_page([40], 2)
        row, receipt = proof_receipt([page], adapter, [2], parity=True)
        with pytest.raises(ValueError, match="Impossible projected channel record count"):
            receipt.check_trial(row, [page])
        row, receipt = proof_receipt([page], adapter, [2], parity=True, parity_failed=True)
        receipt.check_trial(row, [page])
    # JSON parity admits one-byte scalar numbers; it is not itself an array extractor.
    page = block_page([1], 1)
    row, receipt = proof_receipt([page], "text_lines", [1], parity=True)
    receipt.check_trial(row, [page])


def test_corrective_nontext_required_keys_are_disjoint_from_other_channels() -> None:
    whole, structural, text = metric(132, 397), metric(45, 123), metric(60, 142)
    fields: dict[str, Any] = {
        "coordinate": Coordinate(scenario=1, size=4, phase="measured", trial=1, page=1),
        "raw": whole,
        "response": whole,
        "top_meta": False,
        "content_present": True,
        "content_count": 1,
        "structured_state": "value",
        "structured": structural,
        "text_blocks": [TextBlock(index=1, metric=text)],
        "text_joined": text,
    }
    Observation.model_validate(fields)
    # Even the generic six-byte mandatory object floor yields 458 bytes.
    # New schema-derived key accounting is conservative but stronger still.
    with pytest.raises(ValidationError, match="Serialized response cannot contain"):
        Observation.model_validate({**fields, "content_count": 22})
    # The locked SDK's shortest concrete non-text object has two required
    # string members (20 bytes). Five added blocks require 5*21 bytes with
    # commas; even a conservative 14-byte floor incorrectly admits this.
    from importlib.metadata import version

    if version("mcp") == version("mcp-types") == "2.3.0":
        Observation.model_validate({**fields, "content_count": 5})
        with pytest.raises(ValidationError, match="Serialized response cannot contain"):
            Observation.model_validate({**fields, "content_count": 6})


@given(
    st.lists(st.sampled_from(["text", "image", "audio", "link", "resource", "blob"]), max_size=25),
    st.text(alphabet=st.characters(codec="utf-8"), max_size=55),
    st.booleans(),
)
@settings(max_examples=250, deadline=None)
def test_corrective_sdk_required_field_bound_accepts_valid_serialization(
    kinds: list[str], text: str, metadata: bool
) -> None:
    import json

    from mcp.types import (
        AudioContent,
        BlobResourceContents,
        CallToolResult,
        ContentBlock,
        EmbeddedResource,
        ImageContent,
        ResourceLink,
        TextContent,
        TextResourceContents,
    )

    from mcpbudget._cost_model import sdk_nontext_minimum_bytes

    def num(value: str) -> Metric:
        # Independent byte witness, not a purported token measurement.
        return metric(len(value.encode("utf-8")))

    def compact(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    content: list[ContentBlock] = []
    for kind in kinds:
        if kind == "text":
            content.append(TextContent(text=text))
        elif kind == "image":
            content.append(ImageContent(data="AA==", mime_type="image/png"))
        elif kind == "audio":
            content.append(AudioContent(data="AA==", mime_type="audio/wav"))
        elif kind == "link":
            content.append(ResourceLink(name=text, uri="file:///synthetic"))
        elif kind == "resource":
            content.append(EmbeddedResource(resource=TextResourceContents(uri="", text=text)))
        else:
            content.append(EmbeddedResource(resource=BlobResourceContents(uri="", blob="")))
    result = CallToolResult(content=content, structured_content={"rows": [], "text": text})
    if metadata:
        result.meta = {"synthetic": {"nested": text}}
    dumped = result.model_dump(by_alias=True, mode="json", exclude_unset=True)
    assert all("type" not in block for block in dumped["content"])
    assert len(dumped["content"]) == len(content)
    for kind, block in zip(kinds, dumped["content"], strict=True):
        if kind != "text":
            assert len(compact(block).encode("utf-8")) >= sdk_nontext_minimum_bytes() >= 6
    blocks = [
        TextBlock(index=i, metric=num(b.text)) for i, b in enumerate(content, 1) if b.type == "text"
    ]
    joined = "\n".join(b.text for b in content if b.type == "text")
    filtered = {k: v for k, v in dumped.items() if k != "_meta"}
    observation = Observation(
        coordinate=Coordinate(scenario=1, size=1, phase="measured", trial=1, page=1),
        raw=num(compact(dumped)),
        response=num(compact(filtered)),
        top_meta="_meta" in dumped,
        content_present=True,
        content_count=len(content),
        structured_state="value",
        structured=num(compact(result.structured_content)),
        text_blocks=blocks,
        text_joined=num(joined) if blocks else None,
    )
    assert observation.content_count == len(kinds)


@given(
    st.lists(
        st.recursive(
            st.builds(lambda n: {"name": n}, st.text(min_size=1, max_size=10, alphabet="abé🙂")),
            lambda children: st.builds(
                lambda n, c: {"name": n, "children": c},
                st.text(min_size=1, max_size=10, alphabet="abé🙂"),
                st.lists(children, max_size=3),
            ),
            max_leaves=15,
        ),
        max_size=4,
    ),
    st.booleans(),
)
@settings(max_examples=300, deadline=None)
def test_corrective_generated_actual_json_array_and_tree_never_overbound(
    tree: list[dict[str, Any]], flattened: bool
) -> None:
    import json

    from mcpbudget._cost_model import projection_page_bound

    def nodes(items: list[dict[str, Any]]) -> int:
        return sum(1 + nodes(item.get("children", [])) for item in items)

    expected = nodes(tree) if flattened else len(tree)
    payload = json.dumps({"rows": tree}, ensure_ascii=False, separators=(",", ":"))
    # Split between punctuation, never in a JSON string; LF is legitimate whitespace.
    lengths = [1, len(payload[1:].encode("utf-8"))]
    page = block_page(lengths, len(payload.encode("utf-8")))
    for adapter in ("structured_json", "text_json"):
        shape = ProjectionShape.model_validate(
            {
                "adapter": adapter,
                "flattened": flattened,
                "ordered": True,
                "expected_count": expected,
                "expected_page_counts": [expected],
            }
        )
        present, bound = projection_page_bound(page, shape, parity_matched=True)
        assert present and bound >= expected


def test_corrective_rejects_unsupported_sdk_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    import copy
    from typing import Literal

    from mcp.types import CallToolResult, TextContent
    from pydantic import BaseModel

    from mcpbudget._cost_model import _sdk_content_schema, sdk_nontext_minimum_bytes

    class NoRequiredContent(BaseModel):
        type: Literal["other"] = "other"

    replacement = copy.copy(CallToolResult.model_fields["content"])
    replacement.annotation = list[TextContent | NoRequiredContent]
    _sdk_content_schema.cache_clear()
    try:
        with monkeypatch.context() as scoped:
            scoped.setitem(CallToolResult.model_fields, "content", replacement)
            with pytest.raises(ValueError, match="no required serialized field"):
                sdk_nontext_minimum_bytes()
    finally:
        _sdk_content_schema.cache_clear()
    assert sdk_nontext_minimum_bytes() >= 6


@pytest.mark.parametrize("source_bytes,structured_bytes", [(2, 3), (3, 351), (4, 352)])
def test_corrective_parity_capacity_also_applies_without_json_projection(
    source_bytes: int, structured_bytes: int
) -> None:
    from mcpbudget._cost_model import parity_canonical_capacity

    if source_bytes >= 3 and parity_canonical_capacity(source_bytes) is None:
        pytest.skip("General floating-point capacity is not claimed on this runtime.")
    page = block_page([source_bytes], structured_bytes)
    row, receipt = proof_receipt([page], "text_lines", [1], parity=True)
    with pytest.raises(ValueError, match="Successful parity lacks"):
        receipt.check_trial(row, [page])
    # Without successful JSON parity the ordinary lines adapter is unaffected.
    row, receipt = proof_receipt([page], "text_lines", [1], parity=True, parity_failed=True)
    receipt.check_trial(row, [page])


@pytest.mark.parametrize(
    "text",
    [
        "[]",
        "{}",
        "0",
        "-1",
        "1e9",
        "1e15",
        "1e-4",
        "5e-324",
        "-0e0",
        "[1e9,1e15,-0e0]",
        '{"x":"\\u0000","v":1e15}',
    ],
)
def test_corrective_parity_capacity_conservatively_allows_actual_json(text: str) -> None:
    import json

    from mcpbudget._cost_model import parity_canonical_capacity

    parsed = json.loads(text)
    canonical = json.dumps(
        parsed, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    cap = parity_canonical_capacity(len(text.encode("utf-8")))
    assert cap is None or len(canonical.encode("utf-8")) <= cap
    page = block_page([len(text.encode("utf-8"))], len(canonical.encode("utf-8")))
    row, receipt = proof_receipt([page], "text_lines", [1], parity=True)
    receipt.check_trial(row, [page])


def test_corrective_sdk_concrete_minimum_without_default_type() -> None:
    import json
    from importlib.metadata import version

    from mcp.types import (
        AudioContent,
        BlobResourceContents,
        EmbeddedResource,
        ImageContent,
        ResourceLink,
        TextResourceContents,
    )

    from mcpbudget._cost_model import sdk_nontext_minimum_bytes

    if version("mcp") != "2.3.0" or version("mcp-types") != "2.3.0":
        pytest.skip("The exact five-variant witness is bound to SDK/types 2.3.0.")
    values = [
        ImageContent(data="", mime_type=""),
        AudioContent(data="", mime_type=""),
        ResourceLink(name="", uri=""),
        EmbeddedResource(resource=TextResourceContents(uri="", text="")),
        EmbeddedResource(resource=BlobResourceContents(uri="", blob="")),
    ]
    dumps = [value.model_dump(mode="json", by_alias=True, exclude_unset=True) for value in values]
    assert all("type" not in x for x in dumps)
    sizes = [
        len(
            json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        for x in dumps
    ]
    assert sizes == [25, 25, 20, 33, 33]
    assert sdk_nontext_minimum_bytes() == min(sizes) == 20
