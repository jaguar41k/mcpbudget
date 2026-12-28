"""Real official stdio, explicit old A/B parity and independent cost oracles."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import pytest
from markdown_it import MarkdownIt

from examples.verified_ab import prepare, write_config
from mcpbudget import suite
from mcpbudget._cost_io import decode
from mcpbudget.models import InspectionError

PEER = Path(__file__).resolve().parents[1] / "fixtures" / "explain_peer.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")


def canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _vocab_cache() -> str:
    # The SDK filters the child environment, including TMPDIR on macOS.
    # Pass the parent tokenizer's actual cache to the network-disabled oracle.
    for name in ("TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR"):
        if name in os.environ:
            value = os.environ[name]
            return str(Path(value).absolute()) if value else ""
    return str(Path(tempfile.gettempdir()) / "data-gym-cache")


def generate(
    root: Path,
    a: str = "padded",
    b: str = "normal",
    *,
    sizes: tuple[int, ...] = (4,),
    pages: int = 2,
    repeats: int = 3,
    warmups: int = 1,
    scenarios: int = 1,
    primary: str = "structured_json",
    secondary: str = "structured_json",
    parity: bool = True,
    ordered: bool = True,
    encoding: str = "o200k_base",
    growth: int | None = None,
    oracle: bool = True,
    marker: str = "",
    padding: tuple[str, str] = ("", ""),
    max_response_bytes: int = 524288,
    raw_legacy: bool = False,
) -> None:
    root.mkdir()
    peer = root / "peer.py"
    peer.write_bytes(PEER.read_bytes())
    # Declared full records independent from the product and from peer generation.
    manifest: dict[str, Any] = {"scenarios": {"rows": {}, "audit": {}}}
    for size in sizes:
        manifest["scenarios"]["rows"][str(size)] = {
            "exact_records": [
                {
                    "id": str(i),
                    "nested": {"text": 'é🙂 <|endoftext|> \\ " Ω', "null": None},
                    "truth": True,
                    "float": 1.0,
                    "negative_zero": -0.0,
                    "value": i,
                }
                for i in range(1, size + 1)
            ],
            "expected_page_counts": [
                size * i // pages - size * (i - 1) // pages for i in range(1, pages + 1)
            ],
        }
        manifest["scenarios"]["audit"][str(size)] = {
            "exact_records": [{"id": "a" + str(p), "active": True} for p in range(1, pages + 1)],
            "expected_page_counts": [1] * pages,
        }
    (root / "manifest.json").write_bytes(canonical(manifest))
    for role, variant, pad in (("A", a, padding[0]), ("B", b, padding[1])):
        cfg: dict[str, Any] = {
            "version": 1,
            "server_id": "explain-local",
            "revision": role,
            "synthetic": True,
            "server": {
                "transport": "stdio",
                "command": sys.executable,
                "args": [
                    str(peer),
                    "--variant",
                    variant,
                    "--journal",
                    str(root / (role + ".journal")),
                    "--pages",
                    str(pages),
                    "--marker",
                    marker,
                    "--padding",
                    pad,
                    "--vocab-cache",
                    _vocab_cache(),
                    *(["--oracle"] if oracle else []),
                    *(["--raw-legacy"] if raw_legacy else []),
                ],
                "timeout_seconds": 30.0,
            },
            "tokenizer": {"encoding": encoding},
            "workload": {
                "fixture_id": "explain-local",
                "fixture_manifest": "manifest.json",
                "allowed_tools": ["list_items" + marker],
                "repetitions": repeats,
                "warmup_runs": warmups,
                "request_timeout_seconds": 30.0,
                "max_response_bytes": max_response_bytes,
            },
            "budgets": {} if growth is None else {"max_growth_tokens": growth},
            "scenarios": [
                {
                    "name": f"scenario-{i}",
                    "tool": "list_items" + marker,
                    "sizes": list(sizes),
                    "size_arg": "limit",
                    "arguments": {"scenario": i, "label": marker},
                    "pages": [{"page": p} for p in range(1, pages + 1)],
                    "extract": {"adapter": primary, "path": ["rows"]},
                    "assert": {
                        "manifest_key": "rows",
                        "exact_records_mode": "full",
                        "ordered": ordered,
                    },
                    "checks": [
                        {
                            "name": "aux",
                            "extract": {"adapter": secondary, "path": ["audit"]},
                            "assert": {"manifest_key": "audit", "exact_records_mode": "full"},
                        },
                    ],
                    "require_text_structured_equivalence": parity,
                }
                for i in range(1, scenarios + 1)
            ],
        }
        write_config(root / (role + ".toml"), cfg)


def test_peer_uses_parent_tokenizer_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TIKTOKEN_CACHE_DIR", raising=False)
    monkeypatch.delenv("DATA_GYM_CACHE_DIR", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    root = tmp_path / "peer"
    generate(root)
    for role in ("A", "B"):
        args = tomllib.loads((root / f"{role}.toml").read_text(encoding="utf-8"))["server"]["args"]
        assert args[args.index("--vocab-cache") + 1] == str(tmp_path / "data-gym-cache")
    monkeypatch.setenv("DATA_GYM_CACHE_DIR", "fallback")
    assert _vocab_cache() == str(Path.cwd() / "fallback")
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "preferred")
    assert _vocab_cache() == str(Path.cwd() / "preferred")


def test_peer_guards_network_after_event_loop_startup(tmp_path: Path) -> None:
    # A Windows event loop opens a local wakeup socket pair before serving.
    # Simulate its audit event on every OS, without opening a network connection.
    wrapper = """
import runpy, socket, sys
original = socket.socketpair
def pair(*args, **kwargs):
    sys.audit("socket.connect", None, ("127.0.0.1", 0))
    return original(*args, **kwargs)
socket.socketpair = pair
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
for event in ("socket.connect", "socket.getaddrinfo"):
    try:
        sys.audit(event, None, ("127.0.0.1", 0))
    except RuntimeError as exc:
        if str(exc) != "Fixture networking is disabled.":
            raise
    else:
        raise AssertionError(event)
"""
    subprocess.run(
        [
            sys.executable,
            "-c",
            wrapper,
            str(PEER),
            "--variant",
            "normal",
            "--journal",
            str(tmp_path / "events.jsonl"),
            "--pages",
            "2",
        ],
        input=b"",
        capture_output=True,
        check=True,
        timeout=30,
    )


def test_legacy_peer_writes_utf8_on_legacy_pipes(tmp_path: Path) -> None:
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"arguments": {"scenario": 1, "limit": 4, "page": 1}},
    }
    result = subprocess.run(
        [
            sys.executable,
            str(PEER),
            "--variant",
            "normal",
            "--journal",
            str(tmp_path / "calls.jsonl"),
            "--raw-legacy",
            "--pages",
            "2",
        ],
        env=dict(os.environ, PYTHONIOENCODING="cp1252"),
        input=canonical(request) + b"\n",
        capture_output=True,
        check=True,
        timeout=30,
    )
    rows = json.loads(result.stdout.decode("utf-8"))["result"]["structuredContent"]["rows"]
    assert rows[0]["nested"]["text"].startswith("é🙂")


def cli(
    root: Path, *args: str, rc: int = 0, json_result: bool = True
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        [str(CLI), "workload", "ab", *args], cwd=root, capture_output=True, timeout=100
    )
    assert result.returncode == rc, (args, rc, result.returncode, result.stdout, result.stderr)
    assert b"Traceback" not in result.stderr
    if rc == 2 and json_result:
        assert set(json.loads(result.stdout)) == {"error"}
    return result


RUN = (
    "run",
    "--reference-config",
    "A.toml",
    "--candidate-config",
    "B.toml",
    "--allow-calls",
    "--json",
)


def live(root: Path, *extra: str, rc: int = 0) -> dict[str, Any]:
    cli(root, *RUN, "--save-evidence", "pair.json", "--explain-out", "cost.json", *extra, rc=rc)
    return json.loads((root / "cost.json").read_bytes())  # type: ignore[no-any-return]


def journal(root: Path, role: str) -> list[dict[str, Any]]:
    path = root / (role + ".journal")
    return (
        [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        if path.exists()
        else []
    )


def expected_metric(metric: dict[str, Any] | None, primary: str, secondary: str | None) -> Any:
    if metric is None:
        return None
    return {
        "utf8_bytes": metric["utf8_bytes"],
        "primary_tokens": metric[primary],
        "compare_tokens": metric[secondary] if secondary is not None else None,
    }


def oracle_check(root: Path, data: dict[str, Any]) -> None:
    f = data["facts"]
    primary, secondary = f["profile"]["encoding"], f["compare_encoding"]
    channels = ("response", "raw", "structured", "text_separate", "text_joined")
    metric_keys = ("utf8_bytes", "primary_tokens", "compare_tokens")
    all_peer: dict[str, dict[tuple[int, int, str, int, int], dict[str, Any]]] = {}
    peer_args: dict[str, dict[tuple[int, int], dict[str, Any]]] = {}
    cfg = tomllib.loads((root / "A.toml").read_text(encoding="utf-8"))
    assert f["repetitions"] == cfg["workload"]["repetitions"]
    assert f["warmups"] == cfg["workload"]["warmup_runs"]
    assert [(r["scenario"], r["size"], r["pages"]) for r in f["rows"]] == [
        (i, s, len(sc["pages"])) for i, sc in enumerate(cfg["scenarios"], 1) for s in sc["sizes"]
    ]

    def channel_metric(want: dict[str, Any], channel: str) -> dict[str, Any] | None:
        if channel != "text_separate":
            return expected_metric(want[channel], primary, secondary)  # type: ignore[no-any-return]
        if not want["text_blocks"]:
            return None
        values = [expected_metric(x["metric"], primary, secondary) for x in want["text_blocks"]]
        return {
            key: sum(v[key] for v in values)
            if key != "compare_tokens" or secondary is not None
            else None
            for key in metric_keys
        }

    def aggregate(
        side: str, scenario: int, size: int, pages: list[int], channel: str
    ) -> tuple[dict[str, Any] | None, int]:
        samples: list[dict[str, Any]] = []
        observed = 0
        for t in range(1, f["repetitions"] + 1):
            values = [
                channel_metric(all_peer[side][scenario, size, "measured", t, p], channel)
                for p in pages
            ]
            present = [v for v in values if v is not None]
            observed += len(present)
            if len(present) == len(pages):
                samples.append(
                    {
                        key: sum(v[key] for v in present)
                        if key != "compare_tokens" or secondary is not None
                        else None
                        for key in metric_keys
                    }
                )
        if len(samples) != f["repetitions"]:
            return None, observed
        return {
            key: int(statistics.median_low([v[key] for v in samples]))
            if key != "compare_tokens" or secondary is not None
            else None
            for key in metric_keys
        }, observed

    def compare(
        channel: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        ca: int,
        cb: int,
        needed: int,
    ) -> dict[str, Any]:
        def change(key: str) -> dict[str, Any] | None:
            if before is None or after is None or before[key] is None or after[key] is None:
                return None
            a, b = before[key], after[key]
            diff = b - a
            return {
                "difference": diff,
                "direction": "increased" if diff > 0 else "decreased" if diff < 0 else "equal",
                "relative_percent_rounded": round(100 * diff / a, 2) if a else None,
            }

        primary_delta, secondary_delta = change("primary_tokens"), change("compare_tokens")
        if secondary is None:
            relation = "not_requested"
        elif primary_delta is None or secondary_delta is None:
            relation = "unavailable"
        else:
            p, q = primary_delta["difference"], secondary_delta["difference"]
            relation = (
                "equal_both"
                if p == q == 0
                else "equal_primary_only"
                if p == 0
                else "equal_compare_only"
                if q == 0
                else "opposite"
                if p * q < 0
                else "same_direction"
            )
        return {
            "channel": channel,
            "required_per_side": needed,
            "observed_a": ca,
            "observed_b": cb,
            "a": before,
            "b": after,
            "bytes_delta": change("utf8_bytes"),
            "primary_delta": primary_delta,
            "compare_delta": secondary_delta,
            "direction_relation": relation,
        }

    for role in ("A", "B"):
        side = role.lower()
        events = journal(root, role)
        assert events[0] == {"event": "start"}
        assert sum(e["event"] == "start" for e in events) == 1
        assert sum(e["event"] == "list" for e in events) == 1
        catalog = [e["measurement"] for e in events if e["event"] == "catalog_oracle"]
        assert len(catalog) == 1 and f[side]["catalog"] == expected_metric(
            catalog[0], primary, secondary
        )
        peer_args[side] = {
            (e["scenario"], e["size"]): expected_metric(e["measurement"], primary, secondary)
            for e in events
            if e["event"] == "arguments_oracle"
        }
        assert f[side]["arguments"] == [
            peer_args[side][r["scenario"], r["size"]] for r in f["rows"]
        ]
        calls = [e for e in events if e["event"] == "call"]
        expected = [e["measurement"] for e in events if e["event"] == "oracle"]
        observed = f[side]["observations"]
        assert len(calls) == len(expected) == len(observed)
        assert f[side]["planned"] == f[side]["started"] == f[side]["completed"] == len(calls)
        all_peer[side] = {}
        for actual, want, call in zip(observed, expected, calls, strict=True):
            c = actual["coordinate"]
            phase = "warmup" if call["attempt"] <= f["warmups"] else "measured"
            trial = call["attempt"] if phase == "warmup" else call["attempt"] - f["warmups"]
            assert c == {
                "scenario": call["scenario"],
                "size": call["size"],
                "page": call["page"],
                "phase": phase,
                "trial": trial,
            }
            key = (call["scenario"], call["size"], phase, trial, call["page"])
            assert key not in all_peer[side]
            all_peer[side][key] = want
            for name in ("raw", "response", "structured", "text_joined"):
                assert actual[name] == expected_metric(want[name], primary, secondary), (
                    role,
                    c,
                    name,
                )
            for name in ("top_meta", "content_present", "content_count", "structured_state"):
                assert actual[name] == want[name], (role, c, name)
            assert actual["text_blocks"] == [
                {"index": x["index"], "metric": expected_metric(x["metric"], primary, secondary)}
                for x in want["text_blocks"]
            ]
    report = data["report"]
    assert report["catalog"] == compare("catalog", f["a"]["catalog"], f["b"]["catalog"], 1, 1, 1)
    assert report["raw_response_bytes_observed"] == sum(
        x["raw"]["utf8_bytes"] for side in all_peer.values() for x in side.values()
    )
    assert report["measured_calls"] == sum(
        key[2] == "measured" for side in all_peer.values() for key in side
    )
    assert report["warmup_calls"] == sum(
        key[2] == "warmup" for side in all_peer.values() for key in side
    )
    details = []
    for row in report["rows"]:
        sc, size, pages = row["scenario"], row["size"], row["pages"]
        assert row["arguments"] == compare(
            "arguments", peer_args["a"][sc, size], peer_args["b"][sc, size], 1, 1, 1
        )
        expected_rows = []
        for channel in channels:
            va, ca = aggregate("a", sc, size, list(range(1, pages + 1)), channel)
            vb, cb = aggregate("b", sc, size, list(range(1, pages + 1)), channel)
            expected_rows.append(compare(channel, va, vb, ca, cb, pages * f["repetitions"]))
            for page in range(1, pages + 1):
                va, ca = aggregate("a", sc, size, [page], channel)
                vb, cb = aggregate("b", sc, size, [page], channel)
                details.append(
                    {
                        "scenario": sc,
                        "size": size,
                        "page": page,
                        "comparison": compare(channel, va, vb, ca, cb, f["repetitions"]),
                    }
                )
        assert row["channels"] == expected_rows

    def sort_key(d: dict[str, Any]) -> tuple[bool, int, int, int, int, int]:
        change = d["comparison"]["primary_delta"]
        return (
            change is None,
            -abs(change["difference"]) if change is not None else 0,
            d["scenario"],
            d["size"],
            d["page"],
            channels.index(d["comparison"]["channel"]),
        )

    details.sort(key=sort_key)
    assert report["detail_total"] == len(details)
    assert report["detail_comparable"] == sum(
        d["comparison"]["primary_delta"] is not None for d in details
    )
    assert report["detail_shown"] == min(24, len(details))
    assert report["page_details"] == details[:24]


@pytest.mark.parametrize("negative", [False, True])
def test_existing_example_ordinary_outputs_unchanged(tmp_path: Path, negative: bool) -> None:
    root = tmp_path / "example"
    prepare(root, b="loss" if negative else "compact", repetitions=2, warmups=1)
    rc = int(negative)
    off = cli(root, *RUN, "--save-evidence", "off.json", "--markdown", "off.md", rc=rc)
    traces = [(root / (role + ".trace")).read_bytes() for role in ("A", "B")]
    for role in ("A", "B"):
        (root / (role + ".trace")).unlink()
    on = cli(
        root,
        *RUN,
        "--save-evidence",
        "pair.json",
        "--explain-out",
        "cost.json",
        "--compare-encoding",
        "cl100k_base",
        "--markdown",
        "on.md",
        rc=rc,
    )
    assert off.stdout == on.stdout
    assert (root / "off.json").read_bytes() == (root / "pair.json").read_bytes()
    assert (root / "off.md").read_bytes() == (root / "on.md").read_bytes()
    assert traces == [(root / (role + ".trace")).read_bytes() for role in ("A", "B")]
    d = json.loads((root / "cost.json").read_bytes())
    report = cli(root, "explain", "--input", "cost.json", "--markdown", "cost.md", "--json", rc=rc)
    assert json.loads(report.stdout) == d["report"]
    matched = cli(
        root,
        "explain",
        "--input",
        "cost.json",
        "--pair",
        "pair.json",
        "--reference-config",
        "A.toml",
        "--candidate-config",
        "B.toml",
        "--json",
        rc=rc,
    )
    assert report.stdout == matched.stdout
    assert d["report"]["original"]["outcome"] == ("invalid" if negative else "reduced")
    assert traces == [(root / (role + ".trace")).read_bytes() for role in ("A", "B")]
    md = (root / "cost.md").read_text(encoding="utf-8")
    assert (
        md.splitlines()[0] == f"**Verified A/B: {'FAIL' if negative else 'PASS'}; "
        f"outcome {d['report']['original']['outcome']}; exit {rc}.**"
    )
    parsed = MarkdownIt("commonmark").enable("table").parse(md)
    assert sum(t.type == "table_open" for t in parsed) == 4


@pytest.mark.parametrize(
    "a,b,pages,repeats,warmups,primary,secondary,parity,ordered,encoding,other,rc,outcome",
    [
        (
            "padded",
            "normal",
            1,
            1,
            0,
            "structured_json",
            "structured_json",
            True,
            True,
            "o200k_base",
            None,
            0,
            "reduced",
        ),
        (
            "normal",
            "split",
            2,
            2,
            1,
            "text_json",
            "structured_json",
            True,
            True,
            "cl100k_base",
            "o200k_base",
            0,
            "increased",
        ),
        (
            "normal",
            "split-inside",
            2,
            3,
            0,
            "structured_json",
            "text_json",
            True,
            True,
            "o200k_base",
            "cl100k_base",
            1,
            "invalid",
        ),
        (
            "padded",
            "reverse",
            4,
            5,
            1,
            "structured_json",
            "structured_json",
            True,
            False,
            "o200k_base",
            None,
            0,
            "reduced",
        ),
        (
            "normal",
            "empty-content",
            2,
            1,
            0,
            "structured_json",
            "structured_json",
            False,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "reduced",
        ),
        (
            "empty-block",
            "empty-blocks",
            1,
            2,
            1,
            "structured_json",
            "structured_json",
            False,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "increased",
        ),
        (
            "nontext",
            "mixed-blocks",
            1,
            1,
            0,
            "structured_json",
            "structured_json",
            False,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "increased",
        ),
        (
            "absent",
            "null",
            1,
            1,
            1,
            "text_json",
            "text_json",
            False,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "increased",
        ),
        (
            "scalar",
            "empty-object",
            1,
            1,
            0,
            "text_json",
            "text_json",
            False,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "unchanged",
        ),
        (
            "normal",
            "meta-null",
            1,
            1,
            0,
            "structured_json",
            "structured_json",
            True,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "unchanged",
        ),
        (
            "meta",
            "normal",
            2,
            2,
            1,
            "structured_json",
            "structured_json",
            True,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "unchanged",
        ),
        (
            "normal",
            "partial-text",
            2,
            1,
            0,
            "structured_json",
            "structured_json",
            False,
            True,
            "o200k_base",
            None,
            0,
            "reduced",
        ),
        (
            "normal",
            "swap",
            2,
            1,
            0,
            "structured_json",
            "structured_json",
            True,
            True,
            "o200k_base",
            "cl100k_base",
            1,
            "invalid",
        ),
        (
            "normal",
            "unstable",
            2,
            3,
            1,
            "structured_json",
            "structured_json",
            True,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "inconclusive",
        ),
        (
            "mixed-a",
            "mixed-b",
            2,
            2,
            1,
            "structured_json",
            "structured_json",
            True,
            True,
            "o200k_base",
            "cl100k_base",
            0,
            "mixed",
        ),
    ],
)
def test_real_sdk_independent_observations(
    tmp_path: Path,
    a: str,
    b: str,
    pages: int,
    repeats: int,
    warmups: int,
    primary: str,
    secondary: str,
    parity: bool,
    ordered: bool,
    encoding: str,
    other: str | None,
    rc: int,
    outcome: str,
) -> None:
    root = tmp_path / "peer"
    generate(
        root,
        a,
        b,
        pages=pages,
        repeats=repeats,
        warmups=warmups,
        primary=primary,
        secondary=secondary,
        parity=parity,
        ordered=ordered,
        encoding=encoding,
        sizes=(4, 8) if a == "mixed-a" else (4,),
        scenarios=2 if a == "mixed-a" else 1,
        raw_legacy=a == "absent" or b == "meta-null",
    )
    data = live(root, *("--compare-encoding", other) if other else (), rc=rc)
    oracle_check(root, data)
    assert data["report"]["original"]["outcome"] == outcome
    assert data["report"]["original"]["candidate_policy_state"] == "not_configured"
    assert data["report"]["original"]["reduction_goal_state"] == "not_configured"
    if repeats == 1:
        assert all(
            row["contract"]["stability_a"]
            == row["contract"]["stability_b"]
            == "single_observation_only"
            for row in data["report"]["rows"]
        )
    if b == "swap":
        assert data["report"]["rows"][0]["channels"][0]["primary_delta"]["difference"] == 0
    if b == "empty-content" or b == "partial-text":
        text = data["report"]["rows"][0]["channels"][3]
        assert text["b"] is None and text["primary_delta"] is None
    if a == "empty-block":
        text = data["report"]["rows"][0]["channels"][3]
        assert text["a"]["primary_tokens"] == text["b"]["primary_tokens"] == 0
        assert text["primary_delta"]["relative_percent_rounded"] is None
    if a in ("meta", "normal") and b in ("meta-null", "normal") and a != b:
        d = data["report"]["rows"][0]["channels"]
        assert d[0]["primary_delta"]["difference"] == 0
        assert d[1]["bytes_delta"]["difference"] != 0


def rebind(data: dict[str, Any]) -> bytes:
    data["facts_sha256"] = hashlib.sha256(canonical(data["facts"])).hexdigest()
    return canonical(data)


@pytest.fixture(scope="module")
def numeric_trace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    root = tmp_path_factory.mktemp("cost-trace") / "peer"
    generate(root, "meta", "split", pages=2, repeats=3, warmups=1)
    data = live(root, "--compare-encoding", "cl100k_base")
    oracle_check(root, data)
    return root, data


@pytest.mark.parametrize(
    "name",
    [
        "missing_page",
        "duplicate_coordinate",
        "swap_roles",
        "out_of_order",
        "stage",
        "start_count",
        "warmup_metric",
        "warmup_joined",
        "nonmedian_primary",
        "one_block_compare",
        "two_block_collapse",
        "top_meta",
        "structured_state",
        "content_array",
        "text_position",
        "argument",
        "catalog",
        "profile_encoding",
        "unknown_protocol",
        "compare_alias",
        "receipt_count",
        "receipt_status",
        "group",
        "original_decision",
        "original_outcome",
        "original_policy_state",
        "original_goal_state",
        "budget",
        "negative",
        "response_limit",
        "bool_coordinate",
        "float_coordinate",
        "bool_version",
        "unknown_version",
        "extra_key",
        "report_delta",
        "report_status",
        "report_relation",
        "report_policy_limit",
        "report_details",
        "checksum",
    ],
)
def test_corrupt_numeric_evidence(numeric_trace: tuple[Path, dict[str, Any]], name: str) -> None:
    _, original = numeric_trace
    data = copy.deepcopy(original)
    f = data["facts"]
    a, b = f["a"], f["b"]
    warm = a["observations"][0]
    measured = a["observations"][-1]
    two = b["observations"][-1]
    if name == "missing_page":
        a["observations"].pop()
    elif name == "duplicate_coordinate":
        a["observations"][1]["coordinate"] = copy.deepcopy(warm["coordinate"])
    elif name == "swap_roles":
        f["a"], f["b"] = b, a
    elif name == "out_of_order":
        a["observations"][0], a["observations"][1] = a["observations"][1], a["observations"][0]
    elif name == "stage":
        warm["coordinate"]["phase"] = "measured"
    elif name == "start_count":
        a["started"] -= 1
    elif name == "warmup_metric":
        warm["raw"]["primary_tokens"] = 0
    elif name == "warmup_joined":
        warm["text_joined"]["primary_tokens"] += 1
    elif name == "nonmedian_primary":
        measured["response"]["primary_tokens"] += 1
    elif name == "one_block_compare":
        measured["text_blocks"][0]["metric"]["compare_tokens"] += 1
    elif name == "two_block_collapse":
        assert len(two["text_blocks"]) == 2
        two["text_blocks"].pop()
    elif name == "top_meta":
        warm["top_meta"] = False
    elif name == "structured_state":
        warm["structured_state"] = "absent"
    elif name == "content_array":
        warm["content_present"] = False
    elif name == "text_position":
        warm["text_blocks"][0]["index"] = 2
    elif name == "argument":
        a["arguments"][0]["primary_tokens"] += 1
    elif name == "catalog":
        a["catalog_tools"] = 50000
    elif name == "profile_encoding":
        f["profile"]["encoding"], f["compare_encoding"] = (
            f["compare_encoding"],
            f["profile"]["encoding"],
        )
    elif name == "unknown_protocol":
        f["profile"]["protocol_version"] = "2030-01-01"
    elif name == "compare_alias":
        f["compare_encoding"] = f["profile"]["encoding"]
    elif name == "receipt_count":
        a["trials"][0][0]["projections"][0]["records"] += 1
    elif name == "receipt_status":
        a["trials"][0][0]["projections"][0]["failed"] = True
    elif name == "group":
        a["trials"][0][0]["content_group"] = 2
    elif name == "original_decision":
        f["original"]["decision"] = "fail"
    elif name == "original_outcome":
        f["original"]["outcome"] = "unchanged"
    elif name == "original_policy_state":
        f["original"]["candidate_policy_state"] = "passed"
    elif name == "original_goal_state":
        f["original"]["reduction_goal_state"] = "passed"
    elif name == "budget":
        # The split candidate has a larger serialized response, so a zero
        # growth policy cannot retain the original pass.
        f["rows"][0]["candidate_budget"]["max_growth_tokens"] = 0
    elif name == "negative":
        warm["raw"]["utf8_bytes"] = -1
    elif name == "response_limit":
        a["response_limit"] = 1
    elif name == "bool_coordinate":
        warm["coordinate"]["scenario"] = True
    elif name == "float_coordinate":
        warm["coordinate"]["page"] = 1.0
    elif name == "bool_version":
        data["evidence_version"] = True
    elif name == "unknown_version":
        data["evidence_version"] = 2
    elif name == "extra_key":
        warm["payload"] = "CANARY_NOT_A_VALID_FIELD"
    elif name == "report_delta":
        data["report"]["rows"][0]["channels"][0]["primary_delta"]["difference"] += 1
    elif name == "report_status":
        data["report"]["rows"][0]["contract"]["correct_a"] = False
    elif name == "report_relation":
        data["report"]["rows"][0]["channels"][0]["direction_relation"] = "opposite"
    elif name == "report_policy_limit":
        data["report"]["rows"][0]["contract"]["candidate_budget"]["max_growth_tokens"] = 9999
    elif name == "report_details":
        data["report"]["detail_shown"] += 1
    elif name == "checksum":
        warm["raw"]["compare_tokens"] += 1
    raw = canonical(data) if name == "checksum" else rebind(data)
    with pytest.raises(InspectionError):
        decode(raw)
    # Stronger negative control: the meaningful semantic mutations must fail
    # at the facts gate itself, not only because the derived report changed.
    if name not in (
        "bool_version",
        "unknown_version",
        "bool_coordinate",
        "float_coordinate",
        "report_delta",
        "report_status",
        "report_relation",
        "report_policy_limit",
        "report_details",
        "checksum",
    ):
        from pydantic import ValidationError

        from mcpbudget._cost_model import Facts

        with pytest.raises((ValidationError, InspectionError)):
            Facts.model_validate(f)


def test_replay_strict_json_and_python_optimized(
    tmp_path: Path, numeric_trace: tuple[Path, dict[str, Any]]
) -> None:
    _, data = numeric_trace
    raw = canonical(data)
    for altered in (
        raw.replace(b'"evidence_version":1', b'"evidence_version":1,"evidence_version":1', 1),
        raw.replace(b'"evidence_version":1', b'"evidence_version":NaN', 1),
        raw.replace(b'"evidence_version":1', b'"evidence_version":1e999', 1),
    ):
        assert altered != raw
        with pytest.raises(InspectionError):
            decode(altered)
    mutant = copy.deepcopy(data)
    mutant["facts"]["a"]["observations"][0]["text_joined"]["primary_tokens"] += 1
    invalid = tmp_path / "invalid.json"
    invalid.write_bytes(rebind(mutant))
    result = subprocess.run(
        [
            sys.executable,
            "-O",
            "-c",
            "from mcpbudget.cli import app; app()",
            "workload",
            "ab",
            "explain",
            "--input",
            str(invalid),
            "--json",
        ],
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 2 and set(json.loads(result.stdout)) == {"error"}
    huge = tmp_path / "oversized.json"
    with huge.open("wb") as stream:
        stream.truncate(16 * 1024 * 1024 + 1)
    cli(tmp_path, "explain", "--input", "oversized.json", "--json", rc=2)


def test_offline_pair_link_and_no_vocab_or_network(
    tmp_path: Path, numeric_trace: tuple[Path, dict[str, Any]]
) -> None:
    root, data = numeric_trace
    empty = tmp_path / "empty-vocab"
    empty.mkdir()
    wrapper = """
import sys, tiktoken
def deny(*a, **k):
    raise AssertionError('forbidden tokenizer load')
tiktoken.get_encoding = deny
def audit(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen',
                 'os.system', 'os.posix_spawn'):
        raise AssertionError('forbidden network or child')
sys.addaudithook(audit)
from mcpbudget.cli import app
app()
"""
    env = dict(os.environ, TIKTOKEN_CACHE_DIR=str(empty))
    for options in (
        [],
        ["--pair", "pair.json", "--reference-config", "A.toml", "--candidate-config", "B.toml"],
    ):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                wrapper,
                "workload",
                "ab",
                "explain",
                "--input",
                "cost.json",
                "--json",
                *options,
            ],
            cwd=root,
            env=env,
            capture_output=True,
            timeout=40,
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert json.loads(result.stdout) == data["report"]
    assert not list(empty.iterdir())
    cli(root, "explain", "--input", "pair.json", "--json", rc=2)
    cli(root, "explain", "--input", "cost.json", "--pair", "pair.json", "--json", rc=2)
    # Same exact pair bytes but changed B policy must not silently match.
    changed = root / "changed-B.toml"
    cfg = tomllib.loads((root / "B.toml").read_text(encoding="utf-8"))
    cfg["budgets"] = {"max_growth_tokens": 0}
    write_config(changed, cfg)
    cli(
        root,
        "explain",
        "--input",
        "cost.json",
        "--pair",
        "pair.json",
        "--reference-config",
        "A.toml",
        "--candidate-config",
        "changed-B.toml",
        "--json",
        rc=2,
    )


@pytest.mark.parametrize(
    "kind",
    [
        "permission",
        "missing_path",
        "same",
        "unknown",
        "contract",
        "calls",
        "response_limit",
        "config",
        "manifest",
        "outputs",
        "symlink",
        "hardlink",
    ],
)
def test_preflight_has_no_mcp_effect(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "peer"
    generate(
        root,
        oracle=False,
        pages=4 if kind == "calls" else 2,
        repeats=50 if kind == "calls" else 1,
        warmups=10 if kind == "calls" else 0,
        sizes=(4, 8) if kind == "calls" else (4,),
        scenarios=2 if kind == "calls" else 1,
        max_response_bytes=2 * 1024 * 1024 if kind == "response_limit" else 524288,
    )
    args = list(RUN)
    output = "cost.json"
    options: list[str] = []
    if kind == "permission":
        args.remove("--allow-calls")
    elif kind == "missing_path":
        cli(root, *args, "--compare-encoding", "cl100k_base", rc=2)
        assert not journal(root, "A") and not journal(root, "B")
        return
    elif kind == "same":
        options = ["--compare-encoding", "o200k_base"]
    elif kind == "unknown":
        options = ["--compare-encoding", "unsupported-encoding"]
    elif kind == "contract":
        cfg = tomllib.loads((root / "B.toml").read_text(encoding="utf-8"))
        cfg["workload"]["repetitions"] += 1
        write_config(root / "B.toml", cfg)
    elif kind == "config":
        output = "A.toml"
    elif kind == "manifest":
        output = "manifest.json"
    elif kind == "outputs":
        options = ["--save-evidence", "COST.JSON"]
    elif kind == "symlink":
        try:
            (root / output).symlink_to(root / "manifest.json")
        except OSError:
            pytest.skip("symlink not available on this filesystem")
    elif kind == "hardlink":
        try:
            os.link(root / "manifest.json", root / output)
        except OSError:
            pytest.skip("hardlink not available on this filesystem")
    before = {name: (root / name).read_bytes() for name in ("A.toml", "B.toml", "manifest.json")}
    cli(root, *args, "--explain-out", output, *options, rc=2)
    assert not journal(root, "A") and not journal(root, "B")
    assert before == {name: (root / name).read_bytes() for name in before}


@pytest.mark.parametrize(
    "a,b,b_started",
    [
        ("error", "normal", False),
        ("normal", "error", True),
        ("warmup-error", "normal", False),
        ("many-blocks", "normal", False),
        ("incomplete", "normal", False),
    ],
)
def test_execution_failure_keeps_previous_outputs(
    tmp_path: Path, a: str, b: str, b_started: bool
) -> None:
    root = tmp_path / "peer"
    generate(root, a, b, repeats=1, warmups=1, oracle=False)
    for name in ("pair.json", "cost.json", "ab.md"):
        (root / name).write_bytes(b"previous artifact")
    cli(
        root,
        *RUN,
        "--save-evidence",
        "pair.json",
        "--explain-out",
        "cost.json",
        "--markdown",
        "ab.md",
        rc=2,
    )
    assert journal(root, "A") and bool(journal(root, "B")) == b_started
    assert all(
        (root / name).read_bytes() == b"previous artifact"
        for name in ("pair.json", "cost.json", "ab.md")
    )
    assert not list(root.glob(".mcpbudget-cost-*"))


def test_wrong_actual_measurement_rejected_before_b(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from mcpbudget.cli import app

    root = tmp_path / "peer"
    generate(root, "normal", "normal", repeats=1, warmups=0, oracle=False)
    real = suite._measure_call_result_with_digest

    def corrupt(*args: Any, **kw: Any) -> Any:
        metrics, records, errors, digest = real(*args, **kw)
        # Real SDK result and real measurement happened. Perturb one plausible
        # old engine counter after the independent observer saw the call.
        metrics["response_tokens"] += 1
        return metrics, records, errors, digest

    monkeypatch.setattr(suite, "_measure_call_result_with_digest", corrupt)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "run",
            "--reference-config",
            str(root / "A.toml"),
            "--candidate-config",
            str(root / "B.toml"),
            "--allow-calls",
            "--save-evidence",
            str(root / "pair.json"),
            "--explain-out",
            str(root / "cost.json"),
            "--json",
        ],
    )
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "ab_explain"
    assert len([e for e in journal(root, "A") if e["event"] == "call"]) == 2
    assert (
        not journal(root, "B")
        and not (root / "pair.json").exists()
        and not (root / "cost.json").exists()
    )


def test_private_trace_and_closed_stdout(tmp_path: Path) -> None:
    marker = "SYNTHETIC_SECRET_MARKER_983709"
    root = tmp_path / marker
    generate(root, "meta", "normal", marker=marker, repeats=1, warmups=0, oracle=False)
    result = cli(
        root,
        *RUN,
        "--explain-out",
        "cost.json",
        "--save-evidence",
        "pair.json",
        "--markdown",
        "ab.md",
        "--compare-encoding",
        "cl100k_base",
    )
    replay = cli(root, "explain", "--input", "cost.json", "--markdown", "cost.md", "--json")
    human = cli(root, "explain", "--input", "cost.json", json_result=False)
    for raw in [
        result.stdout,
        result.stderr,
        replay.stdout,
        replay.stderr,
        human.stdout,
        human.stderr,
        *((root / n).read_bytes() for n in ("cost.json", "cost.md", "ab.md")),
    ]:
        assert marker.encode() not in raw
    assert marker.encode() in (root / "pair.json").read_bytes()  # explicitly private legacy pair
    assert not list(root.glob(".mcpbudget-cost-*"))
    previous = {n: (root / n).read_bytes() for n in ("cost.json", "pair.json", "ab.md")}
    previous_inodes = {n: (root / n).stat().st_ino for n in previous}
    changed = tomllib.loads((root / "B.toml").read_text(encoding="utf-8"))
    server_args = changed["server"]["args"]
    server_args[server_args.index("--variant") + 1] = "padded"
    write_config(root / "B.toml", changed)
    # Closed stdout is a real pipe failure; the new diagnosis must not replace
    # the previous successful files or report a new PASS.
    with subprocess.Popen(
        [
            str(CLI),
            "workload",
            "ab",
            *RUN,
            "--explain-out",
            "cost.json",
            "--save-evidence",
            "pair.json",
            "--markdown",
            "ab.md",
        ],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as p:
        assert p.stdout is not None and p.stderr is not None
        p.stdout.close()
        assert p.wait(timeout=60) == 2
        assert marker.encode() not in p.stderr.read()
    assert previous == {n: (root / n).read_bytes() for n in previous}
    assert previous_inodes == {n: (root / n).stat().st_ino for n in previous}
    assert not list(root.glob(".mcpbudget-cost-*"))


def test_real_encoding_inversion_both_primary_directions(tmp_path: Path) -> None:
    for primary, other, expected in (
        ("o200k_base", "cl100k_base", "increased"),
        ("cl100k_base", "o200k_base", "reduced"),
    ):
        root = tmp_path / primary
        # Independently selected fixed synthetic witnesses; these strings are
        # outside the required records, not an asserted universal property.
        generate(
            root,
            "normal",
            "normal",
            pages=1,
            repeats=1,
            warmups=0,
            encoding=primary,
            padding=("日本語", "🧊"),
        )
        data = live(root, "--compare-encoding", other)
        oracle_check(root, data)
        c = data["report"]["rows"][0]["channels"][0]
        assert c["direction_relation"] == "opposite"
        assert c["primary_delta"]["difference"] * c["compare_delta"]["difference"] < 0
        assert data["report"]["original"]["outcome"] == expected


def test_exact_budget_boundary_and_measured_failure(tmp_path: Path) -> None:
    root = tmp_path / "permitted"
    generate(root, "normal", "padded", pages=1, repeats=1, warmups=0, oracle=False)
    first = live(root)
    difference = first["report"]["rows"][0]["channels"][0]["primary_delta"]["difference"]
    assert difference > 0
    for limit, rc in ((difference, 0), (difference - 1, 1)):
        root = tmp_path / f"budget-{limit}"
        generate(
            root, "normal", "padded", pages=1, repeats=1, warmups=0, growth=limit, oracle=False
        )
        data = live(root, rc=rc)
        assert data["report"]["original"]["outcome"] == "increased"
        assert data["report"]["original"]["exit_code"] == rc
        expected_state = "failed" if rc else "passed"
        assert data["report"]["original"]["candidate_policy_state"] == expected_state
        contract = data["report"]["rows"][0]["contract"]
        assert contract["candidate_budget"]["max_growth_tokens"] == limit
        assert contract["candidate_policy_state"] == expected_state
    root = tmp_path / "smaller-over-cap"
    generate(root, "padded", "normal", pages=1, repeats=1, warmups=0, oracle=False)
    b = tomllib.loads((root / "B.toml").read_text(encoding="utf-8"))
    b["budgets"] = {"max_response_tokens": 1}
    write_config(root / "B.toml", b)
    data = live(root, rc=1)
    assert data["report"]["original"]["outcome"] == "reduced"
    assert data["report"]["original"]["reason"] == "budget_failed"
    root = tmp_path / "equal-goal"
    generate(root, "normal", "normal", pages=1, repeats=1, warmups=0, oracle=False)
    data = live(root, "--require-reduction", rc=1)
    assert data["report"]["original"]["outcome"] == "unchanged"
    assert data["report"]["original"]["reason"] == "reduction_not_established"
    assert data["report"]["original"]["reduction_goal_state"] == "failed"


@pytest.mark.parametrize("kind", ["timeout", "oversized", "legacy_schema"])
def test_real_technical_failure_stops_before_b(tmp_path: Path, kind: str) -> None:
    root = tmp_path / kind
    generate(
        root,
        "slow" if kind == "timeout" else "scalar" if kind == "legacy_schema" else "normal",
        "normal",
        pages=1,
        repeats=1,
        warmups=0,
        oracle=False,
        raw_legacy=kind == "legacy_schema",
        primary="text_json" if kind == "legacy_schema" else "structured_json",
        secondary="text_json" if kind == "legacy_schema" else "structured_json",
        parity=kind != "legacy_schema",
        max_response_bytes=100 if kind == "oversized" else 524288,
    )
    if kind == "timeout":
        cfg = tomllib.loads((root / "A.toml").read_text(encoding="utf-8"))
        cfg["workload"]["request_timeout_seconds"] = 0.1
        write_config(root / "A.toml", cfg)
    cli(root, *RUN, "--explain-out", "cost.json", "--save-evidence", "pair.json", rc=2)
    assert journal(root, "A") and not journal(root, "B")
    assert not (root / "cost.json").exists() and not (root / "pair.json").exists()


def test_vocabulary_requested_only_by_explicit_option(tmp_path: Path) -> None:
    root = tmp_path / "calls"
    generate(root, "normal", "normal", pages=1, repeats=1, warmups=0, oracle=False)
    wrapper = """
import os, tiktoken
from pathlib import Path
original=tiktoken.get_encoding
def track(name):
    with Path(os.environ["COST_TEST_ENCODINGS"]).open("a") as out:
        out.write(name+"\\n")
    return original(name)
tiktoken.get_encoding=track
from mcpbudget.cli import app
app()
"""
    for mode, opts, expected in (
        ("off", [], ["o200k_base"] * 2),
        ("one", ["--explain-out", "one.json"], ["o200k_base"] * 2),
        (
            "two",
            ["--explain-out", "two.json", "--compare-encoding", "cl100k_base"],
            ["cl100k_base", "o200k_base", "o200k_base"],
        ),
    ):
        log = root / (mode + ".encodings")
        env = dict(os.environ, COST_TEST_ENCODINGS=str(log))
        p = subprocess.run(
            [sys.executable, "-B", "-c", wrapper, "workload", "ab", *RUN, *opts],
            cwd=root,
            env=env,
            capture_output=True,
            timeout=100,
        )
        assert p.returncode == 0, (p.stdout, p.stderr)
        assert log.read_text(encoding="utf-8").splitlines() == expected
    assert len([e for e in journal(root, "A") if e["event"] == "call"]) == 3
    assert len([e for e in journal(root, "B") if e["event"] == "call"]) == 3


def test_explicit_observers_are_single_use_and_independent(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from mcpbudget._ab_evidence import validate_live_side
    from mcpbudget._ab_plan import prepare_pair
    from mcpbudget._cost_collect import CollectionLimits, SideCollector, prepare_shapes

    def execute(size: int) -> int:
        root = tmp_path / str(size)
        generate(
            root, "normal", "normal", sizes=(size,), pages=1, repeats=1, warmups=0, oracle=False
        )
        pair = prepare_pair(root / "A.toml", root / "B.toml")
        collector = SideCollector(
            "A", pair.reference, prepare_shapes(pair), None, CollectionLimits()
        )
        actual = suite.execute_workload(
            pair.reference, allow_calls=True, omit_timing=True, observer=collector
        )
        facts = collector.finish(validate_live_side(actual, pair.reference))
        with pytest.raises(InspectionError):
            collector.start()
        assert {o.coordinate.size for o in facts.observations} == {size}
        assert len(facts.observations) == 1
        return facts.observations[0].coordinate.size

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(execute, (4, 8))) == [4, 8]

    root = tmp_path / "error"
    generate(root, "error", "normal", pages=1, repeats=1, warmups=0, oracle=False)
    pair = prepare_pair(root / "A.toml", root / "B.toml")
    observer = SideCollector("A", pair.reference, prepare_shapes(pair), None, CollectionLimits())
    with pytest.raises(InspectionError):
        suite.execute_workload(
            pair.reference, allow_calls=True, omit_timing=True, observer=observer
        )
    assert observer.closed
    with pytest.raises(InspectionError):
        observer.start()


@pytest.mark.parametrize(
    "fault", ["duplicate", "omitted", "cancelled", "async_cancel", "system_exit"]
)
def test_callback_fault_on_real_sdk_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    from typer.testing import CliRunner

    from mcpbudget._cost_collect import SideCollector
    from mcpbudget.cli import app

    root = tmp_path / "peer"
    generate(root, "normal", "normal", repeats=1, warmups=0, oracle=False)
    actual = SideCollector.complete

    def perturb(self: SideCollector, *args: Any, **kw: Any) -> None:
        if fault == "omitted":
            return
        actual(self, *args, **kw)
        if fault == "duplicate":
            actual(self, *args, **kw)
        elif fault == "async_cancel":
            import asyncio

            raise asyncio.CancelledError
        elif fault == "system_exit":
            raise SystemExit(0)
        else:
            raise KeyboardInterrupt

    monkeypatch.setattr(SideCollector, "complete", perturb)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "run",
            "--reference-config",
            str(root / "A.toml"),
            "--candidate-config",
            str(root / "B.toml"),
            "--allow-calls",
            "--explain-out",
            str(root / "cost.json"),
            "--json",
        ],
    )
    assert result.exit_code == 2, result.stdout
    assert not journal(root, "B") and not (root / "cost.json").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX SIGINT and process-lifetime observation")
def test_real_sigint_preserves_outputs_and_terminates_peer(tmp_path: Path) -> None:
    import signal
    import time

    root = tmp_path / "sigint"
    generate(root, "slow", "normal", pages=1, repeats=1, warmups=0, oracle=False)
    cfg = tomllib.loads((root / "A.toml").read_text(encoding="utf-8"))
    pid_file = root / "peer.pid"
    cfg["server"]["args"].extend(["--pid-file", str(pid_file)])
    write_config(root / "A.toml", cfg)
    (root / "cost.json").write_bytes(b"old")
    with subprocess.Popen(
        [
            str(CLI),
            "workload",
            "ab",
            *RUN,
            "--explain-out",
            "cost.json",
            "--save-evidence",
            "pair.json",
        ],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as proc:
        deadline = time.monotonic() + 30
        while not any(e["event"] == "call" for e in journal(root, "A")):
            if time.monotonic() > deadline or proc.poll() is not None:
                proc.kill()
                pytest.fail("Synthetic peer did not begin its call.")
            time.sleep(0.02)
        pid = int(pid_file.read_text(encoding="utf-8"))
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 2 and b"Traceback" not in err
        assert set(json.loads(out)) == {"error"}
    assert not journal(root, "B") and (root / "cost.json").read_bytes() == b"old"
    assert not (root / "pair.json").exists()
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_unbounded_policy_is_not_presented_as_a_met_limit(
    numeric_trace: tuple[Path, dict[str, Any]],
) -> None:
    root, data = numeric_trace
    text = cli(root, "explain", "--input", "cost.json", json_result=False).stdout.decode()
    assert "Candidate policy: not configured." in text
    assert "Reduction goal: not configured." in text
    assert "Candidate policy: passed." not in text
    assert "contract_and_policy_passed" not in text
    assert data["facts"]["original"]["reason"] == "contract_passed_no_policy"
    assert data["report"]["original"]["reason"] == "contract_passed_no_policy"
    # The legacy bool is the ordinary no-violation receipt, not applicability.
    assert data["report"]["original"]["candidate_policy_passed"] is True
    old = copy.deepcopy(data)
    old["facts"]["original"]["reason"] = "contract_and_policy_passed"
    old["report"]["original"]["reason"] = "contract_and_policy_passed"
    with pytest.raises(InspectionError):
        decode(rebind(old))


@pytest.fixture(scope="module")
def partial_channel_trace(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("partial-channel-trace") / "peer"
    generate(root, "normal", "partial-text", pages=2, repeats=1, warmups=1, parity=False)
    data = live(root, "--compare-encoding", "cl100k_base")
    oracle_check(root, data)
    assert data["facts"]["original"]["exit_code"] == 0
    assert any(p["text_joined"] is None for p in data["facts"]["b"]["observations"])
    return data


@pytest.mark.parametrize("mutation", ["primary_text", "secondary_lines", "missing_parity"])
def test_successful_receipt_requires_actual_page_channels(
    partial_channel_trace: dict[str, Any], mutation: str
) -> None:
    from pydantic import ValidationError

    from mcpbudget._cost_model import Facts

    data = copy.deepcopy(partial_channel_trace)
    shape = data["facts"]["rows"][0]
    if mutation == "primary_text":
        shape["projections"][0]["adapter"] = "text_json"
    elif mutation == "secondary_lines":
        shape["projections"][1]["adapter"] = "text_lines"
    else:
        shape["parity_required"] = True
    # The facts gate must reject the impossible claim even before verifying
    # the independently reconstructed rendered report or optional private pair.
    with pytest.raises((ValidationError, InspectionError)):
        Facts.model_validate(data["facts"])
    with pytest.raises(InspectionError):
        decode(rebind(data))


def test_warmup_text_technical_failure_cannot_be_reported_as_completed(tmp_path: Path) -> None:
    from pydantic import ValidationError

    from mcpbudget._cost_model import Facts

    root = tmp_path / "text-warmup"
    generate(
        root,
        "normal",
        "normal",
        pages=1,
        repeats=1,
        warmups=1,
        primary="text_json",
        secondary="text_json",
        parity=False,
        oracle=False,
    )
    data = live(root)
    warm = data["facts"]["b"]["observations"][0]
    assert warm["coordinate"]["phase"] == "warmup" and warm["content_count"] > 0
    warm["text_blocks"] = []
    warm["text_joined"] = None
    # The original text adapter raises on exclusively non-text blocks even
    # during warmups, where semantic extraction errors are otherwise ignored.
    with pytest.raises((ValidationError, InspectionError)):
        Facts.model_validate(data["facts"])
    with pytest.raises(InspectionError):
        decode(rebind(data))


@pytest.mark.parametrize("kind", ["text", "structured", "parity"])
def test_actual_missing_channel_can_be_a_complete_failed_comparison(
    tmp_path: Path, kind: str
) -> None:
    root = tmp_path / kind
    generate(
        root,
        "normal",
        "absent" if kind == "structured" else "partial-text",
        pages=2,
        repeats=1,
        warmups=1,
        primary="text_json" if kind == "text" else "structured_json",
        secondary="text_json" if kind == "structured" else "structured_json",
        parity=kind == "parity",
        raw_legacy=kind == "structured",
    )
    data = live(root, "--compare-encoding", "cl100k_base", rc=1)
    oracle_check(root, data)
    assert data["facts"]["original"]["outcome"] == "invalid"
    assert data["facts"]["original"]["exit_code"] == 1
    checked = cli(root, "explain", "--input", "cost.json", "--json", rc=1)
    assert json.loads(checked.stdout) == data["report"]


LINKED = ("--pair", "pair.json", "--reference-config", "A.toml", "--candidate-config", "B.toml")


def corrective_replay(
    root: Path, filename: str, expected: int, *, linked: bool, optimized: bool = False
) -> subprocess.CompletedProcess[bytes]:
    opts = ["explain", "--input", filename, "--markdown", "replay.md", "--json"]
    if linked:
        opts.extend(LINKED)
    if optimized:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-O",
                "-c",
                "from mcpbudget.cli import app; app()",
                "workload",
                "ab",
                *opts,
            ],
            cwd=root,
            capture_output=True,
            timeout=100,
        )
        assert result.returncode == expected and b"Traceback" not in result.stderr, result.stdout
        if expected == 2:
            assert set(json.loads(result.stdout)) == {"error"}
        return result
    return cli(root, *opts, rc=expected)


def corrective_reject_both(root: Path, data: dict[str, Any], name: str) -> None:
    path = root / name
    path.write_bytes(rebind(data))
    (root / "replay.md").write_bytes(b"previous successful report")
    initial = (root / "replay.md").stat().st_ino
    with pytest.raises(InspectionError):
        decode(path.read_bytes())
    for optimized in (False, True):
        for linked in (False, True):
            corrective_replay(root, name, 2, linked=linked, optimized=optimized)
            assert (root / "replay.md").read_bytes() == b"previous successful report"
            assert (root / "replay.md").stat().st_ino == initial


@pytest.mark.parametrize(
    "mode,rc,states,reason",
    [
        ("no_limits", 0, ("not_configured", "not_configured"), "contract_passed_no_policy"),
        ("one_scenario", 0, ("not_configured", "passed"), "contract_and_policy_passed"),
        ("override_zero", 1, ("failed", "passed"), "budget_failed"),
    ],
)
def test_corrective_policy_axes_effective_scenario_overrides(
    tmp_path: Path, mode: str, rc: int, states: tuple[str, str], reason: str
) -> None:
    root = tmp_path / "policy"
    generate(root, "normal", "padded", pages=1, repeats=1, warmups=0, scenarios=2, oracle=False)
    a = tomllib.loads((root / "A.toml").read_text(encoding="utf-8"))
    b = tomllib.loads((root / "B.toml").read_text(encoding="utf-8"))
    # Historical A budget is not the current B policy.
    a["budgets"] = {"max_response_tokens": 1}
    if mode == "one_scenario":
        b["scenarios"][1]["budgets"] = {"max_growth_tokens": 10_000}
    elif mode == "override_zero":
        b["budgets"] = {"max_growth_tokens": 10_000}
        b["scenarios"][0]["budgets"] = {"max_growth_tokens": 0}
    write_config(root / "A.toml", a)
    write_config(root / "B.toml", b)
    ordinary = cli(root, *RUN, "--save-evidence", "ordinary.json", rc=rc)
    measured = cli(root, *RUN, "--save-evidence", "pair.json", "--explain-out", "cost.json", rc=rc)
    assert ordinary.stdout == measured.stdout
    assert (root / "ordinary.json").read_bytes() == (root / "pair.json").read_bytes()
    data = json.loads((root / "cost.json").read_bytes())
    original = data["report"]["original"]
    assert original["reason"] == reason and original["outcome"] == "increased"
    assert original["candidate_policy_state"] == (
        "not_configured" if mode == "no_limits" else "failed" if rc else "passed"
    )
    assert original["reduction_goal_state"] == "not_configured"
    assert tuple(r["contract"]["candidate_policy_state"] for r in data["report"]["rows"]) == states
    for linked in (False, True):
        result = corrective_replay(root, "cost.json", rc, linked=linked)
        assert json.loads(result.stdout) == data["report"]
    assert sum(e["event"] == "call" for e in journal(root, "A")) == 4
    assert sum(e["event"] == "call" for e in journal(root, "B")) == 4


@pytest.mark.parametrize("kind", ["primary", "secondary", "parity"])
def test_corrective_rebound_lf_only_real_sdk(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "lf"
    generate(root, "lf-only", "lf-only", pages=1, repeats=1, warmups=0, parity=False, growth=0)
    original = live(root, "--compare-encoding", "cl100k_base")
    oracle_check(root, original)
    for role in "ab":
        obs = original["facts"][role]["observations"][0]
        assert len(obs["text_blocks"]) == 12
        assert sum(b["metric"]["utf8_bytes"] for b in obs["text_blocks"]) == 0
        assert obs["text_joined"]["utf8_bytes"] == 11
    data = copy.deepcopy(original)
    shape = data["facts"]["rows"][0]
    if kind == "parity":
        shape["parity_required"] = True
        contract = data["report"]["rows"][0]["contract"]
        contract["parity_a"] = contract["parity_b"] = "passed"
    else:
        shape["projections"][0 if kind == "primary" else 1]["adapter"] = "text_json"
    corrective_reject_both(root, data, "impossible.json")


@pytest.mark.parametrize(
    "variant", ["text", "parity", "warmup", "empty-array", "empty-lf", "blank-lines"]
)
def test_corrective_real_sdk_negative_and_positive_channel_controls(
    tmp_path: Path, variant: str
) -> None:
    root = tmp_path / "control"
    source = (
        "lf-warmup"
        if variant == "warmup"
        else "empty-array-split"
        if variant == "empty-array"
        else "lf-only"
    )
    primary = "text_json" if variant in ("text", "warmup") else "structured_json"
    generate(
        root,
        source,
        source,
        pages=1,
        repeats=1,
        warmups=int(variant == "warmup"),
        primary=primary,
        parity=variant in ("parity", "warmup"),
    )
    if variant in ("empty-array", "empty-lf", "blank-lines"):
        manifest = json.loads((root / "manifest.json").read_bytes())
        is_lines = variant == "blank-lines"
        n = 11 if is_lines else 0
        manifest["scenarios"]["local-empty"] = {
            "4": {"exact_records": [{"id": "", "line": ""}] * n, "expected_page_counts": [n]}
        }
        (root / "manifest.json").write_bytes(canonical(manifest))
        for role in "AB":
            cfg = tomllib.loads((root / (role + ".toml")).read_text(encoding="utf-8"))
            check = cfg["scenarios"][0]["checks"][0]
            check["extract"] = (
                {"adapter": "text_lines", "ignore_blank": False, "line_whitespace": "preserve"}
                if is_lines
                else {"adapter": "text_json", "path": []}
            )
            check["assert"] = {
                "manifest_key": "local-empty",
                "exact_records_mode": "full",
                "unique_ids": False,
            }
            write_config(root / (role + ".toml"), cfg)
    rc = int(variant in ("text", "parity", "empty-lf"))
    data = live(root, "--compare-encoding", "cl100k_base", rc=rc)
    oracle_check(root, data)
    for role in "ab":
        trial = data["facts"][role]["trials"][0][0]
        if variant == "text":
            assert trial["projections"][0]["records"] == 0 and trial["projections"][0]["failed"]
        if variant == "parity":
            assert trial["parity_failed"] and not trial["projections"][0]["failed"]
        if variant in ("empty-array", "empty-lf", "blank-lines"):
            sec = trial["projections"][1]
            assert sec["records"] == (11 if variant == "blank-lines" else 0)
            assert sec["failed"] == (variant == "empty-lf")
        if variant == "warmup":
            warm, measured = data["facts"][role]["observations"]
            assert (
                warm["coordinate"]["phase"] == "warmup" and warm["text_joined"]["utf8_bytes"] == 11
            )
            assert measured["coordinate"]["phase"] == "measured" and not trial["parity_failed"]
    for linked in (False, True):
        assert (
            json.loads(corrective_replay(root, "cost.json", rc, linked=linked).stdout)
            == data["report"]
        )
    assert (
        json.loads(corrective_replay(root, "cost.json", rc, linked=False, optimized=True).stdout)
        == data["report"]
    )


@pytest.mark.parametrize("role", ["a", "b"])
def test_corrective_rebound_nontext_count_real_sdk(tmp_path: Path, role: str) -> None:
    root = tmp_path / "count"
    prepare(root, "default", "compact", repetitions=1, warmups=0)
    original = live(root, "--compare-encoding", "cl100k_base")
    data = copy.deepcopy(original)
    obs = data["facts"][role]["observations"][0]
    assert obs["content_count"] == len(obs["text_blocks"]) == 1
    old_minimum = 14 + 21 + obs["structured"]["utf8_bytes"] + 11 + obs["text_joined"]["utf8_bytes"]
    # Select a counterexample from the actual response size and disjoint field
    # sizes, not a hard-coded token count. The six-byte floor is already enough.
    slack = obs["response"]["utf8_bytes"] - old_minimum
    extra = slack // 7 + 1
    assert 0 < extra <= 127 and old_minimum + extra * 7 > obs["response"]["utf8_bytes"]
    assert old_minimum + extra * 3 <= obs["response"]["utf8_bytes"]
    obs["content_count"] += extra
    corrective_reject_both(root, data, "impossible-count.json")


@pytest.mark.parametrize("variant", ["all-kinds", "all-kinds-large", "empty-content"])
def test_corrective_sdk_all_content_types_and_metadata(tmp_path: Path, variant: str) -> None:
    root = tmp_path / "types"
    generate(root, variant, variant, pages=1, repeats=1, warmups=0, parity=False)
    data = live(root, "--compare-encoding", "cl100k_base")
    oracle_check(root, data)
    for role in "ab":
        obs = data["facts"][role]["observations"][0]
        assert obs["content_count"] == (0 if variant == "empty-content" else 6)
        assert [b["index"] for b in obs["text_blocks"]] == (
            [] if variant == "empty-content" else [2]
        )
        if variant != "empty-content":
            assert obs["top_meta"] and obs["raw"]["utf8_bytes"] > obs["response"]["utf8_bytes"]
        if variant.endswith("large"):
            assert obs["response"]["utf8_bytes"] > 100_000
    assert json.loads(corrective_replay(root, "cost.json", 0, linked=True).stdout) == data["report"]


@pytest.mark.parametrize(
    "fault",
    [
        "adapter",
        "row-policy",
        "row-parity",
        "count",
        "index",
        "metric",
        "dump",
        "dump-required",
        "dump-structured-missing",
        "dump-structured-changed",
        "dump-structured-type",
        "dump-structured-signed-zero",
        "dump-structured-extra",
        "trial-valid",
        "trial-repeated-mapper",
        "capture-index",
        "capture-raw",
        "reserve-bytes",
        "reserve-blocks",
        "side-b",
        "pair-total",
        "repeat-mapper",
    ],
)
def test_corrective_live_mapping_fault_preserves_previous_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    from mcp.types import CallToolResult
    from typer.testing import CliRunner

    from mcpbudget import _cost_cli as controller
    from mcpbudget import _cost_collect as collect
    from mcpbudget import _cost_model as model
    from mcpbudget._ab_plan import PairPlan
    from mcpbudget._cost_observation import CallCapture, TextCapture
    from mcpbudget.cli import app

    root = tmp_path / "fault"
    is_extra = fault == "dump-structured-extra"
    is_trial = fault in ("trial-valid", "trial-repeated-mapper")
    is_large = fault in (
        "dump-structured-missing",
        "dump-structured-changed",
        "dump-structured-type",
        "dump-structured-signed-zero",
    )
    variant_a = (
        "normal"
        if is_trial
        else "absent"
        if is_extra
        else "all-kinds-large"
        if is_large
        else "all-kinds"
    )
    variant_b = "swap" if is_trial else variant_a
    adapter = "text_json" if is_extra else "structured_json"
    generate(
        root,
        variant_a,
        variant_b,
        pages=1,
        repeats=1,
        warmups=0,
        parity=False,
        growth=0,
        oracle=False,
        primary=adapter,
        secondary=adapter,
        raw_legacy=is_extra,
    )
    applied: list[str] = []
    targets = [root / n for n in ("cost.json", "pair.json", "ordinary.md")]
    for path in targets:
        path.write_bytes(b"previous successful file")
    inodes = [p.stat().st_ino for p in targets]
    if fault == "adapter":

        def wrong_projection(**kw: Any) -> model.ProjectionShape:
            kw["adapter"] = "text_json"
            return model.ProjectionShape(**kw)

        monkeypatch.setattr(collect, "ProjectionShape", wrong_projection)
    elif fault in ("row-policy", "row-parity"):

        def wrong_row(**kw: Any) -> model.RowShape:
            if fault == "row-policy":
                kw["candidate_budget"] = suite.WorkloadBudget(max_growth_tokens=1)
            else:
                kw["parity_required"] = True
            return model.RowShape(**kw)

        monkeypatch.setattr(collect, "RowShape", wrong_row)
    elif fault == "count":

        def wrong_observation(**kw: Any) -> model.Observation:
            # This small change can fit in the measured bytes, so it must be
            # checked against the actual source, not only the necessary bound.
            kw["content_count"] += 1
            return model.Observation(**kw)

        monkeypatch.setattr(collect, "Observation", wrong_observation)
    elif fault == "index":

        def wrong_index(**kw: Any) -> model.TextBlock:
            kw["index"] += 1
            return model.TextBlock(**kw)

        monkeypatch.setattr(collect, "TextBlock", wrong_index)
    elif fault == "metric":

        def wrong_metric(**kw: Any) -> model.Metric:
            kw["utf8_bytes"] += 1
            return model.Metric(**kw)

        monkeypatch.setattr(collect, "Metric", wrong_metric)
    elif fault in (
        "dump",
        "dump-required",
        "dump-structured-missing",
        "dump-structured-changed",
        "dump-structured-type",
        "dump-structured-signed-zero",
        "dump-structured-extra",
    ):
        actual_dump = CallToolResult.model_dump

        def wrong_dump(self: CallToolResult, *args: Any, **kw: Any) -> dict[str, Any]:
            payload = actual_dump(self, *args, **kw)
            if kw.get("exclude_unset") is True and kw.get("mode") == "json":
                if fault == "dump":
                    payload["content"] = payload["content"][:-1]
                elif fault == "dump-required" and "data" in payload["content"][0]:
                    payload["content"][0].pop("data")
                    applied.append(fault)
                elif fault == "dump-structured-missing" and "structuredContent" in payload:
                    payload.pop("structuredContent")
                    applied.append(fault)
                elif fault == "dump-structured-changed" and isinstance(
                    payload.get("structuredContent"), dict
                ):
                    payload["structuredContent"] = {
                        **payload["structuredContent"],
                        "padding": "different serialized payload",
                    }
                    applied.append(fault)
                elif fault in (
                    "dump-structured-type",
                    "dump-structured-signed-zero",
                ) and isinstance(payload.get("structuredContent"), dict):
                    # A shallow structural copy keeps the actual SDK object
                    # untouched; Python == would equate both mutations.
                    value = payload["structuredContent"]
                    rows = [dict(record) for record in value["rows"]]
                    if fault == "dump-structured-type":
                        rows[0]["truth"] = 1
                    else:
                        rows[0]["negative_zero"] = 0.0
                    payload["structuredContent"] = {**value, "rows": rows}
                    applied.append(fault)
                elif fault == "dump-structured-extra" and self.structured_content is None:
                    payload["structuredContent"] = {"unexpected": True}
                    applied.append(fault)
            return payload

        monkeypatch.setattr(CallToolResult, "model_dump", wrong_dump)
    elif fault == "trial-valid":

        def wrong_trial(**kw: Any) -> model.TrialReceipt:
            if kw["projections"][0].failed and kw["valid_primary_records"] > 0:
                kw["valid_primary_records"] = 0
                applied.append(fault)
            return model.TrialReceipt(**kw)

        monkeypatch.setattr(collect, "TrialReceipt", wrong_trial)
    elif fault == "trial-repeated-mapper":
        actual_trial = collect._trial_receipt

        def wrong_trial_mapper(
            trial: suite._Trial, planned: suite.PlannedSize
        ) -> model.TrialReceipt:
            receipt = actual_trial(trial, planned)
            if receipt.projections[0].failed and receipt.valid_primary_records > 0:
                receipt = receipt.model_copy(update={"valid_primary_records": 0})
                applied.append(fault)
            return receipt

        monkeypatch.setattr(collect, "_trial_receipt", wrong_trial_mapper)
    elif fault == "capture-index":

        def wrong_text(index: int, text: str, tokens: int) -> TextCapture:
            return TextCapture(index + 1, text, tokens)

        monkeypatch.setattr(suite, "TextCapture", wrong_text)
    elif fault == "capture-raw":

        def wrong_capture(**kw: Any) -> CallCapture:
            # Keep bytes and a valid string, but alter the handoff value.
            before = kw["raw_serialized"]
            kw["raw_serialized"] = before.replace('"fixture":1', '"fixture":2')
            if kw["raw_serialized"] != before:
                applied.append("capture-raw")
            return CallCapture(**kw)

        monkeypatch.setattr(suite, "CallCapture", wrong_capture)
    elif fault.startswith("reserve-"):
        actual_charge = collect.CollectionLimits.charge

        def wrong_charge(self: collect.CollectionLimits, raw_bytes: int, count: int) -> None:
            actual_charge(self, raw_bytes, count)
            if fault == "reserve-bytes":
                self.raw_bytes += 1
            else:
                self.content_blocks += 1

        monkeypatch.setattr(collect.CollectionLimits, "charge", wrong_charge)
    elif fault == "side-b":
        actual_complete = collect.SideCollector.complete

        def wrong_complete(self: collect.SideCollector, *args: Any, **kw: Any) -> None:
            actual_complete(self, *args, **kw)
            if self.role == "B":
                obs = self.observations[-1]
                self.observations[-1] = obs.model_copy(
                    update={"content_count": obs.content_count + 1}
                )

        monkeypatch.setattr(collect.SideCollector, "complete", wrong_complete)
    elif fault == "repeat-mapper":
        actual_shapes = collect.prepare_shapes

        def wrong_shapes(pair: PairPlan) -> list[model.RowShape]:
            rows = actual_shapes(pair)
            return [
                r.model_copy(update={"candidate_budget": suite.WorkloadBudget(max_growth_tokens=1)})
                for r in rows
            ]

        # The old linked replay called the same mapper again; both wrong
        # results agreed. The ordinary A/B row is an independent witness.
        monkeypatch.setattr(collect, "prepare_shapes", wrong_shapes)
        monkeypatch.setattr(controller, "prepare_shapes", wrong_shapes)
    else:
        actual_finish = collect.SideCollector.finish

        def wrong_finish(
            self: collect.SideCollector, side: suite.WorkloadBaseline
        ) -> model.SideFacts:
            result = actual_finish(self, side)
            if self.role == "B":
                self.limits.content_blocks += 1
            return result

        monkeypatch.setattr(collect.SideCollector, "finish", wrong_finish)
    result = CliRunner().invoke(
        app,
        [
            "workload",
            "ab",
            "run",
            "--reference-config",
            str(root / "A.toml"),
            "--candidate-config",
            str(root / "B.toml"),
            "--allow-calls",
            "--json",
            "--compare-encoding",
            "cl100k_base",
            "--explain-out",
            str(targets[0]),
            "--save-evidence",
            str(targets[1]),
            "--markdown",
            str(targets[2]),
        ],
    )
    assert result.exit_code == 2 and set(json.loads(result.stdout)) == {"error"}, result.stdout
    assert [p.read_bytes() for p in targets] == [b"previous successful file"] * 3
    assert [p.stat().st_ino for p in targets] == inodes
    if fault in (
        "dump-required",
        "capture-raw",
        "dump-structured-missing",
        "dump-structured-changed",
        "dump-structured-type",
        "dump-structured-signed-zero",
        "dump-structured-extra",
        "trial-valid",
        "trial-repeated-mapper",
    ):
        assert fault in applied
    if fault in ("side-b", "pair-total", "repeat-mapper", "trial-valid", "trial-repeated-mapper"):
        assert sum(e["event"] == "call" for e in journal(root, "A")) == 1
        assert sum(e["event"] == "call" for e in journal(root, "B")) == 1
    else:
        assert not journal(root, "B")
        if fault in ("adapter", "row-policy", "row-parity"):
            assert not journal(root, "A")
        elif fault != "metric":
            assert sum(e["event"] == "call" for e in journal(root, "A")) == 1
