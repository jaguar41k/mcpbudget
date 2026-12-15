"""Generate deterministic synthetic Federal Register API v1 fixtures and manifest.

Produces synthetic, non-sensitive ASCII fixtures modeled on the exact dataset sizes
cited in cyanheads/federal-regulations-mcp-server#102:
  - 131 public-inspection filings (regulations_list_public_inspection)
  - 1,051 open-comment documents across PRORULE, RULE, and NOTICE
    (regulations_list_open_comments)

Writes frozen JSON fixtures to benchmarks/federal-regulations/.fixtures/ and
computes canonical SHA-256 fixture_fingerprint + exact_records in manifest.json.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = BENCH_DIR / ".fixtures"
MANIFEST_PATH = BENCH_DIR / "manifest.json"

PUBLIC_INSPECTION_COUNT = 131
OPEN_COMMENTS_COUNT = 1051
PAGE_SIZE = 100

AGENCIES: tuple[tuple[str, str, str], ...] = (
    ("Environmental Protection Agency", "environmental-protection-agency", "EPA"),
    ("Federal Aviation Administration", "federal-aviation-administration", "FAA"),
    ("Food and Drug Administration", "food-and-drug-administration", "FDA"),
    ("Securities and Exchange Commission", "securities-and-exchange-commission", "SEC"),
    ("Federal Communications Commission", "federal-communications-commission", "FCC"),
    ("Department of Energy", "energy-department", "DOE"),
    ("Department of Transportation", "transportation-department", "DOT"),
    ("Centers for Medicare & Medicaid Services", "centers-for-medicare-medicaid-services", "CMS"),
)

PI_TYPES: tuple[str, ...] = ("Rule", "Proposed Rule", "Notice", "Presidential Document")
OC_TYPES: tuple[str, ...] = ("Proposed Rule", "Rule", "Notice")


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _build_public_inspection() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw_results: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    for idx in range(1, PUBLIC_INSPECTION_COUNT + 1):
        agency_name, agency_slug, acronym = AGENCIES[(idx - 1) % len(AGENCIES)]
        doc_type = PI_TYPES[(idx - 1) % len(PI_TYPES)]
        doc_num = f"2026-{90000 + idx}"
        filing_type = "special" if idx % 17 == 0 else "regular"
        docket = f"{acronym}-2026-{idx:04d}"
        title = (
            f"Synthetic Regulatory Filing {idx:03d}: "
            f"{doc_type} on Compliance Reporting Standards for {agency_name}"
        )
        filed_at = f"2026-12-14T{8 + (idx % 3):02d}:{idx % 60:02d}:00-05:00"
        pub_date = "2026-12-15"
        pdf_url = f"https://public-inspection.federalregister.gov/{doc_num}.pdf"
        html_url = f"https://www.federalregister.gov/d/{doc_num}"
        num_pages = 2 + (idx % 19)
        dockets = [docket] if idx % 5 != 0 else []

        raw_results.append(
            {
                "document_number": doc_num,
                "title": title,
                "type": doc_type,
                "agencies": [{"name": agency_name, "slug": agency_slug}],
                "filing_type": filing_type,
                "filed_at": filed_at,
                "publication_date": pub_date,
                "docket_numbers": dockets,
                "pdf_url": pdf_url,
                "html_url": html_url,
                "num_pages": num_pages,
            }
        )
        expected_records.append(
            {
                "documentNumber": doc_num,
                "title": title,
                "type": doc_type,
                "agencies": [{"name": agency_name, "slug": agency_slug}],
                "filingType": filing_type,
                "filedAt": filed_at,
                "publicationDate": pub_date,
                "docketNumbers": dockets,
                "pdfUrl": pdf_url,
                "htmlUrl": html_url,
                "numPages": num_pages,
            }
        )

    payload = {
        "regular_filings_updated_at": "2026-12-14T08:45:00-05:00",
        "special_filings_updated_at": "2026-12-14T11:15:00-05:00",
        "results": raw_results,
    }
    return payload, expected_records


def _build_open_comments() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw_results: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    # Future 2027 close dates so comments_close_on stays open and sorting by
    # (commentsCloseOn, documentNumberOrder) matches ascending idx order.
    base_close = date(2027, 1, 15)
    base_pub = date(2026, 11, 1)

    for idx in range(1, OPEN_COMMENTS_COUNT + 1):
        agency_name, agency_slug, acronym = AGENCIES[(idx - 1) % len(AGENCIES)]
        doc_type = OC_TYPES[(idx - 1) % len(OC_TYPES)]
        doc_num = f"2026-{80000 + idx}"
        # Monotonically non-decreasing close dates (10 documents per close date)
        # so sort(commentsCloseOn, documentNumberOrder) is strictly idx=1..1051.
        close_date = (base_close + timedelta(days=(idx - 1) // 10)).isoformat()
        pub_date = (base_pub + timedelta(days=(idx - 1) % 40)).isoformat()
        docket_id = f"{acronym}-2026-{idx:04d}"
        reg_doc_id = f"{docket_id}-0001"
        comment_count = (idx * 7) % 450
        comment_url = f"https://www.regulations.gov/commenton/{reg_doc_id}"
        title = (
            f"Synthetic Open Comment Document {idx:04d}: "
            f"{doc_type} Requesting Public Comment on {agency_name} Information Collection"
        )

        raw_results.append(
            {
                "document_number": doc_num,
                "title": title,
                "type": doc_type,
                "agencies": [{"name": agency_name, "slug": agency_slug}],
                "publication_date": pub_date,
                "comments_close_on": close_date,
                "docket_ids": [docket_id],
                "comment_url": comment_url,
                "regulations_dot_gov_info": {
                    "docket_id": docket_id,
                    "document_id": reg_doc_id,
                    "comments_count": comment_count,
                    "comments_url": comment_url,
                },
            }
        )
        # Omit wall-clock-dependent daysRemaining from exact_records; verified
        # separately as non-null via required_fields.
        expected_records.append(
            {
                "documentNumber": doc_num,
                "title": title,
                "type": doc_type,
                "agencies": [{"name": agency_name, "slug": agency_slug}],
                "publicationDate": pub_date,
                "commentsCloseOn": close_date,
                "docketIds": [docket_id],
                "regulationsGovDocketId": docket_id,
                "regulationsGovDocumentId": reg_doc_id,
                "commentCount": comment_count,
                "commentUrl": comment_url,
            }
        )

    payload = {
        "count": OPEN_COMMENTS_COUNT,
        "total_pages": 1,
        "next_page_url": None,
        "results": raw_results,
    }
    return payload, expected_records


def _page_manifest_entries(
    prefix: str, records: list[dict[str, Any]], page_size: int
) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    total = len(records)
    num_pages = (total + page_size - 1) // page_size
    for page_num in range(1, num_pages + 1):
        start = (page_num - 1) * page_size
        chunk = records[start : start + page_size]
        ids = [r["documentNumber"] for r in chunk]
        entries[f"{prefix}_p{page_num}"] = {
            str(len(chunk)): {
                "expected_count": len(chunk),
                "expected_ids": ids,
                "expected_total_ids": ids,
                "exact_records": chunk,
            }
        }
    return entries


def main() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    pi_payload, pi_expected = _build_public_inspection()
    oc_payload, oc_expected = _build_open_comments()
    agencies_payload: list[dict[str, Any]] = []

    pi_bytes = _canonical_json(pi_payload).encode("utf-8")
    oc_bytes = _canonical_json(oc_payload).encode("utf-8")
    ag_bytes = _canonical_json(agencies_payload).encode("utf-8")

    (FIXTURES_DIR / "public-inspection-current.json").write_bytes(pi_bytes)
    (FIXTURES_DIR / "open-comments.json").write_bytes(oc_bytes)
    (FIXTURES_DIR / "agencies.json").write_bytes(ag_bytes)

    files_digest = {
        "agencies.json": hashlib.sha256(ag_bytes).hexdigest(),
        "open-comments.json": hashlib.sha256(oc_bytes).hexdigest(),
        "public-inspection-current.json": hashlib.sha256(pi_bytes).hexdigest(),
    }
    fixture_fingerprint = hashlib.sha256(_canonical_json(files_digest).encode("utf-8")).hexdigest()

    pi_ids = [r["documentNumber"] for r in pi_expected]
    oc_ids = [r["documentNumber"] for r in oc_expected]

    scenarios: dict[str, dict[str, Any]] = {
        "public_inspection": {
            str(PUBLIC_INSPECTION_COUNT): {
                "expected_count": PUBLIC_INSPECTION_COUNT,
                "expected_ids": pi_ids,
                "expected_total_ids": pi_ids,
                "exact_records": pi_expected,
            }
        },
        "open_comments": {
            str(OPEN_COMMENTS_COUNT): {
                "expected_count": OPEN_COMMENTS_COUNT,
                "expected_ids": oc_ids,
                "expected_total_ids": oc_ids,
                "exact_records": oc_expected,
            }
        },
    }
    scenarios.update(_page_manifest_entries("public_inspection", pi_expected, PAGE_SIZE))
    scenarios.update(_page_manifest_entries("open_comments", oc_expected, PAGE_SIZE))

    manifest = {
        "fixture_id": "federal-regulations-synthetic-v1",
        "fixture_fingerprint": fixture_fingerprint,
        "files_sha256": files_digest,
        "counts": {
            "public_inspection": PUBLIC_INSPECTION_COUNT,
            "open_comments": OPEN_COMMENTS_COUNT,
        },
        "scenarios": scenarios,
    }
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"Generated synthetic Federal Register fixtures: "
        f"public_inspection={PUBLIC_INSPECTION_COUNT}, open_comments={OPEN_COMMENTS_COUNT}, "
        f"fingerprint={fixture_fingerprint}"
    )


if __name__ == "__main__":
    main()
