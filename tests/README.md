# Tests

One pytest test per acceptance criterion in `SPEC.md`, named `test_A1_...` to `test_A13_...`.
Expected values come from `SPEC.md`, never from the code. Tests are in `test_api.py`; the clock is fixed so times like "08:00" are exact.

Run: `python -m pytest -q`
