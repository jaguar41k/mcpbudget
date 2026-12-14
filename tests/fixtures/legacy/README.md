# Historical negative controls

Byte-for-byte copies from the independent retest archive, data/legacy/bool.
The synthetic tool returned true where exact_records required integer 1.
The expected result when reading any file in this directory is exit 2.

| File | Producer |
| --- | --- |
| old-raw.json | PyPI mcpbudget-cli 0.1.0 |
| rc.json | c1a8b28 |
| h-raw.json | 7e28eee |
| f-raw.json | db12ab8 |

The separate filesystem-v2.json fixture is a fresh upstream 2.4.3 run
against the repository's synthetic Filesystem manifest. It includes timing
to exercise timing validation. Preserve the format 1 research files.
