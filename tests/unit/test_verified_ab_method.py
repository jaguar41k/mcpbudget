"""Independent serializer/numeric oracles and generated A/B decision properties."""

from __future__ import annotations

import json
from fractions import Fraction
from typing import Any, Literal

import pytest
import tiktoken
from hypothesis import given, settings
from hypothesis import strategies as st
from mcp.types import CallToolResult

from mcpbudget import suite
from mcpbudget._ab_decision import DecisionFacts, resolve_decision
from mcpbudget.assertions import ExtractConfig, _values_equal
from mcpbudget.config import TokenizerConfig
from mcpbudget.models import InspectionError
from mcpbudget.tokenizers import Tiktoken


def independent_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def independent_metrics(raw: dict[str, Any], encoder: Any) -> dict[str, int]:
    body = {k: v for k, v in raw.items() if k != "_meta"}

    def nt(text: str) -> int:
        return len(encoder.encode_ordinary(text))

    return {
        "response_bytes": len(independent_json(body).encode("utf-8")),
        "response_tokens": nt(independent_json(body)),
        "structured_bytes": len(independent_json(raw["structuredContent"]).encode("utf-8")),
        "structured_tokens": nt(independent_json(raw["structuredContent"])),
        "text_tokens": sum(nt(block["text"]) for block in raw["content"]),
    }


@pytest.mark.parametrize("encoding", ["o200k_base", "cl100k_base"])
def test_M01_M02_M03_M04_M05_independent_sdk_serializer(
    encoding: Literal["o200k_base", "cl100k_base"],
) -> None:
    enc = tiktoken.get_encoding(encoding)
    tok = Tiktoken(TokenizerConfig(encoding=encoding))
    extract = ExtractConfig(adapter="structured_json", path=["rows"])
    body = {"rows": [{"id": "Пример 😺", "v": -0.0, "quoted": '"x"\n<|endoftext|>'}]}

    def observe(blocks: list[str], **Extra: Any) -> dict[str, int]:
        raw: dict[str, Any] = {
            "content": [{"type": "text", "text": t} for t in blocks],
            "structuredContent": body,
            **Extra,
        }
        result = CallToolResult.model_validate(raw)
        n = len(independent_json(raw).encode("utf-8"))
        with pytest.raises(InspectionError, match="max_response_bytes"):
            suite._measure_call_result(result, n - 1, tok, extract)
        metrics, rows, errors = suite._measure_call_result(result, n, tok, extract)
        assert metrics == independent_metrics(raw, enc) and rows == body["rows"] and not errors
        assert metrics["response_tokens"] != metrics["text_tokens"] + metrics["structured_tokens"]
        return metrics

    a = observe(["hello"])
    assert a == observe(["hello"], _meta={"large": "m" * 240})
    split = observe(["hel", "lo"])
    assert (
        split["text_tokens"] != a["text_tokens"]
        and split["response_tokens"] != a["response_tokens"]
    )
    assert observe(["hello"], isError=False, resultType="complete") != a
    body["_meta"] = {"nested": True}  # type: ignore[assignment]
    assert observe(["hello"]) != a
    observe(["<|endoftext|> 😺\n'\"", "кириллица"])


def test_M12_signed_zero_and_binary64() -> None:
    for a, b, want in [
        (0.0, -0.0, False),
        (1, True, False),
        (1, 1.0, False),
        (json.loads("1.00000000000000001"), json.loads("1.0"), True),
        ("é", "e\u0301", False),
        ({"a": 1, "b": [2, 3]}, {"b": [2, 3], "a": 1}, True),
    ]:
        assert _values_equal(a, b) is want


def actual_facts(row: tuple[Any, ...]) -> DecisionFacts:
    a, b, ok_a, ok_b, stable_a, stable_b, n, cap, growth, percent, useful = row
    x, y = suite.nearest_rank_int(a, 50.0), suite.nearest_rank_int(b, 50.0)
    budget = suite.WorkloadBudget(
        max_response_tokens=cap,
        max_growth_tokens=growth,
        max_growth_percent=percent,
        max_tokens_per_useful_result=useful,
    )
    exact = suite._exact_tokens_per_useful(y, n, correct=ok_b)
    violations = suite._evaluate_relative_budgets(x, y, exact, budget)
    return DecisionFacts(
        ok_a,
        ok_b,
        stable_a and min(a) == max(a),
        stable_b and min(b) == max(b),
        x,
        y,
        not violations,
    )


@pytest.mark.parametrize(
    "x,y,cap,g,p,u,n,expected",
    [
        (10000, 10001, None, 1, 0.01, None, 3, True),
        (10000, 10001, None, 0, 0.01, None, 3, False),
        (10000, 10001, None, None, 0.009999999999, None, 3, False),
        (10000, 10001, None, None, 0.010000000001, None, 3, True),
        (3, 1, None, None, None, 0.3333333333333333, 3, False),
        (3, 1, None, None, None, 0.3333333333333334, 3, True),
        (666, 250, 250, None, None, 62.5, 4, True),
        (666, 250, 249, None, None, 62.5, 4, False),
        (666, 250, None, None, None, 62.4999999999, 4, False),
    ],
)
def test_B01_B03_B04_exact_policy_boundaries(
    x: int,
    y: int,
    cap: int | None,
    g: int | None,
    p: float | None,
    u: float | None,
    n: int,
    expected: bool,
) -> None:
    fact = actual_facts(([x], [y], True, True, True, True, n, cap, g, p, u))
    assert fact.policy_passed is expected
    outcome, rc = resolve_decision((fact,), False)
    assert outcome == ("reduced" if y < x else "increased") and rc == int(not expected)


def test_B07_B12_B14_and_M11_small_exact_models() -> None:
    assert suite.nearest_rank_int([250, 666], 50.0) == 250
    assert (
        suite.nearest_rank_int([4 + 200, 100 + 1, 60 + 60], 50.0) == 120
    )  # pages sum before ranking
    a = actual_facts(([3], [2], True, True, True, True, 1, None, None, None, None))
    b = actual_facts(([3], [3], True, True, True, True, 1, None, None, None, None))
    assert resolve_decision((a, b), True) == ("reduced", 0)
    invalid = actual_facts(([3], [1], True, False, True, True, 1, None, None, None, 1.0))
    assert not invalid.policy_passed and resolve_decision((invalid,), False) == ("invalid", 1)
    assert suite._exact_tokens_per_useful(5, 2, correct=False) is None
    assert suite._exact_tokens_per_useful(5, 0, correct=True) is None


@settings(max_examples=300, deadline=None)
@given(
    st.lists(st.integers(1, 1000000), min_size=1, max_size=8),
    st.lists(st.integers(1, 1000000), min_size=1, max_size=8),
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.integers(1, 1000),
    st.integers(1, 1000000),
    st.integers(0, 1000000),
    st.integers(0, 1000000),
    st.integers(1, 1000000),
)
def test_generated_numeric_oracle(
    a: list[int],
    b: list[int],
    ok_a: bool,
    ok_b: bool,
    required: bool,
    n: int,
    cap: int,
    growth: int,
    p: int,
    u: int,
) -> None:
    x, y = sorted(a)[(len(a) - 1) // 2], sorted(b)[(len(b) - 1) // 2]
    percentage = p / 1000
    unit = u / 1000
    expected_policy = (
        y <= cap
        and (y <= x or (y - x <= growth and 100 * (y - x) <= x * Fraction(str(percentage))))
        and ok_b
        and Fraction(y, n) <= Fraction(str(unit))
    )
    expected_outcome = (
        "invalid"
        if not (ok_a and ok_b)
        else "inconclusive"
        if min(a) != max(a) or min(b) != max(b)
        else "reduced"
        if y < x
        else "increased"
        if y > x
        else "unchanged"
    )
    fact = actual_facts((a, b, ok_a, ok_b, True, True, n, cap, growth, percentage, unit))
    assert (
        fact.policy_passed == expected_policy
        and fact.reference_tokens == x
        and fact.candidate_tokens == y
    )
    assert resolve_decision((fact,), required) == (
        expected_outcome,
        int(
            expected_outcome == "invalid"
            or not expected_policy
            or (required and expected_outcome != "reduced")
        ),
    )
    swapped = actual_facts((b, a, ok_b, ok_a, True, True, n, None, None, None, None))
    assert swapped.candidate_tokens - swapped.reference_tokens == -(
        fact.candidate_tokens - fact.reference_tokens
    )
    swapped_out = resolve_decision((swapped,), False)[0]
    assert swapped_out == {"reduced": "increased", "increased": "reduced"}.get(
        expected_outcome, expected_outcome
    )


def test_M11_real_page_sums(tmp_path: Any) -> None:
    # Independent use of the SDK: observe each page directly, then compare the
    # arithmetic to a separate actual workload run. No product estimator in oracle.
    import anyio
    from mcp import Client, StdioServerParameters, stdio_client

    from examples.verified_ab import prepare
    from mcpbudget._ab_plan import prepare_pair

    pa, pb = prepare(tmp_path / "inputs", repetitions=2, warmups=1)
    plan = prepare_pair(pa, pb).candidate
    enc = tiktoken.get_encoding(plan.encoding)
    connection = plan.connection.thaw()
    assert connection.transport == "stdio"

    async def direct() -> list[dict[str, int]]:
        values = []
        async with Client(
            stdio_client(StdioServerParameters(command=connection.command, args=connection.args)),
            cache=None,
        ) as client:
            for call in plan.scenarios[0].size_plans[0].materialize_calls():
                res = await client.session.call_tool("list_items", call)
                values.append(
                    independent_metrics(
                        res.model_dump(mode="json", by_alias=True, exclude_unset=True), enc
                    )
                )
        return values

    expected = anyio.run(direct)
    artifact = suite.execute_workload(plan, allow_calls=True, omit_timing=True)
    result = artifact["scenarios"][0]["results"][0]
    for key in expected[0]:
        assert result[key] == sum(page[key] for page in expected)
        assert all(trial[key] == result[key] for trial in result["trials"])
    assert result["sample_count"] == 2 and result["warmup_runs"] == 1
