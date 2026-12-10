# Tests

Run `python3 -m unittest discover -v` from the project directory. The suite opens temporary stores and does not require the deployed API.

`tests/test_west.py` covers the west hall recommendation, original-certificate validity after identical rechecks, idempotent mounting and late sample sealing; `tests/test_performance.py` enforces that at least 95 of 100 `recommend-pad` calls on the same slot finish within 2 milliseconds. The timing test warms the connection pool first; run it on an otherwise idle machine when evaluating absolute latency.

Where pytest is already available, `pytest -q` may run the same unittest-compatible suite. Deployment and the standard-library test runner require no package installation. Use `python3 -m app demo` to replay the domain example and `python3 -m app west` to replay the west hall scenario, both as JSON documents.
