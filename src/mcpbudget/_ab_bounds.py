"""Necessary byte bounds for jointly successful A/B full projections.

This is not another assertion evaluator, a response reconstruction, or a token
estimator. A path trie shares object keys once and only adds disjoint fields.
The page model never assigns unordered records to a particular page.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import accumulate
from typing import Any

from .inspection import canonical_json


@dataclass(frozen=True, slots=True)
class ByteBound:
    """Necessary total, per-page minima, and minimum largest observed page."""

    total: int
    pages: tuple[int, ...]
    largest: int


def minimum_raw_json_bytes(value: Any) -> int:
    """A minimum textual spelling, without assuming canonical binary64 lexemes.

    JSON integer tokens must use base-10 integer syntax to decode as int, not
    an exponent or decimal (float). A finite float needs at least a three-byte
    spelling such as 0e0; its negative sign, including -0.0, is significant.
    String quoting and required escapes take their shortest legal spelling;
    optional Unicode escaping or whitespace cannot shorten that spelling.
    """
    if value is None:
        return 4
    if isinstance(value, bool):
        return 4 if value else 5
    if isinstance(value, int):
        return len(str(value))
    if isinstance(value, float):
        return 3 + int(math.copysign(1.0, value) < 0)
    if isinstance(value, str):
        return len(canonical_json(value).encode("utf-8"))
    if isinstance(value, list):
        return 2 + max(0, len(value) - 1) + sum(minimum_raw_json_bytes(v) for v in value)
    if isinstance(value, dict):
        return (
            2
            + max(0, len(value) - 1)
            + sum(
                minimum_raw_json_bytes(k) + 1 + minimum_raw_json_bytes(v) for k, v in value.items()
            )
        )
    raise ValueError("Not a supported JSON value")


def record_pages(
    sizes: Sequence[int], counts: Sequence[int], *, ordered: bool, brackets: int, commas: bool
) -> ByteBound:
    """Bound the selected array/line source over the required count vector.

    With ordered full records the concatenated positions define each segment.
    Otherwise a page containing n records costs at least the n cheapest
    records. The largest record must appear somewhere, but no particular page
    is assigned. Both facts are necessary, not a reconstruction of placement.
    For flattened trees leave out derived fields and unverifiable delimiters.
    """
    if not counts or sum(counts) != len(sizes) or any(c < 0 for c in counts):
        raise ValueError("Inconsistent full projection count vector")
    prefix = list(accumulate(sizes if ordered else sorted(sizes), initial=0))
    pages = []
    start = 0
    for count in counts:
        overhead = brackets + (max(0, count - 1) if commas else 0)
        if ordered:
            pages.append(overhead + prefix[start + count] - prefix[start])
            start += count
        else:
            pages.append(overhead + prefix[count])
    total = sum(sizes) + brackets * len(counts)
    if commas:
        total += sum(max(0, c - 1) for c in counts)
    if ordered:
        largest = max(pages)
    else:
        largest = max(max(pages), brackets + max(sizes, default=0))
    return ByteBound(total, tuple(pages), largest)


def overlapping(bounds: Sequence[ByteBound]) -> ByteBound:
    """Multiple views of potentially the same bytes: only a maximum is required."""
    if not bounds or len({len(v.pages) for v in bounds}) != 1:
        raise ValueError("Incompatible page bounds")
    pages = tuple(max(values) for values in zip(*(v.pages for v in bounds), strict=True))
    largest = max(max(pages), max(v.largest for v in bounds))
    return ByteBound(
        max(max(v.total for v in bounds), sum(pages) + largest - max(pages)), pages, largest
    )


def disjoint(bounds: Sequence[ByteBound], *, overhead: int = 0) -> ByteBound:
    """Independent fields of the same serialized document, page by page.

    A child's largest necessary page exists, but for unordered records its
    index may be unknown. Minimize the joint cost over all possible indices,
    then take the maximum necessary consequence over children. Do not assume
    that independently maximal branches occur on the same page.
    """
    if not bounds or len({len(v.pages) for v in bounds}) != 1:
        raise ValueError("Incompatible page bounds")
    pages = tuple(overhead + sum(values) for values in zip(*(v.pages for v in bounds), strict=True))
    largest = max(pages)
    for child in bounds:
        largest = max(
            largest,
            min(
                whole - child_min + max(child_min, child.largest)
                for whole, child_min in zip(pages, child.pages, strict=True)
            ),
        )
    return ByteBound(
        max(
            sum(b.total for b in bounds) + overhead * len(pages), sum(pages) + largest - max(pages)
        ),
        pages,
        largest,
    )


@dataclass(slots=True)
class _PathNode:
    terminal: ByteBound | None = None
    children: dict[str, _PathNode] = field(default_factory=dict)


def path_bound(obligations: Sequence[tuple[Sequence[str], ByteBound]]) -> ByteBound:
    """Share common path components; add only distinct dictionary branches.

    Each successful JSON extractor traverses an object key path on every
    call and ends in a list. A trie adds mandatory quotes/key bytes, colons,
    object wrappers and sibling separators once per page. Repeated paths use
    max; if an ancestor and descendant may overlap, max is conservative too.
    An iterative fold avoids recursion on deep configured key paths.
    """
    if not obligations:
        raise ValueError("No path obligations")
    root = _PathNode()
    nodes = [root]
    for path, bound in obligations:
        current = root
        for key in path:
            if key not in current.children:
                current.children[key] = _PathNode()
                nodes.append(current.children[key])
            current = current.children[key]
        current.terminal = (
            bound if current.terminal is None else overlapping((current.terminal, bound))
        )
    finished: dict[int, ByteBound] = {}
    for node in reversed(nodes):
        pieces = []
        if node.terminal is not None:
            pieces.append(node.terminal)
        if node.children:
            # Strings have the same minimum key spelling in canonical and
            # alternate text JSON. The colon and commas must actually exist.
            overhead = (
                2
                + len(node.children)
                - 1
                + sum(minimum_raw_json_bytes(key) + 1 for key in node.children)
            )
            pieces.append(
                disjoint(
                    [finished.pop(id(child)) for child in node.children.values()], overhead=overhead
                )
            )
        finished[id(node)] = overlapping(pieces)
    return finished[id(root)]
