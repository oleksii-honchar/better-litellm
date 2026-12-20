"""ADHOC-5 quiet fail-open log-shape test (owner ruling 2026-12-20).

A guardrail fail-open must emit exactly ONE log line with no multi-line
traceback, keeping guardrail_name, api_base, input_type, litellm_call_id and
litellm_trace_id inline and carrying the exception class and its first message
line inline.

The assertions run against the REAL rendered logging output (a live handler on
the proxy logger), so the test proves the observable log shape, not logger
mock interactions.

Standalone runnable inside the gateway image:
    /app/.venv/bin/python tests/guardrails_tests/test_quiet_fail_open_log_shape.py
Exit code 0 = PASS, 1 = FAIL. Also collectable by pytest.
"""

import io
import logging
import sys
from types import SimpleNamespace

EXPECTED_CALL_ID = "adhoc5-call-id"
EXPECTED_TRACE_ID = "adhoc5-trace-id"
EXPECTED_API_BASE = "http://dead-guard.invalid:9/beta/litellm_basic_guardrail_api"


def render_fail_open() -> tuple[str, object]:
    from litellm._logging import verbose_proxy_logger
    from litellm.proxy.guardrails.guardrail_hooks.generic_guardrail_api.generic_guardrail_api import (
        GenericGuardrailAPI,
    )

    # Construct BEFORE attaching the capture handler so the __init__ debug
    # record cannot leak into the asserted output.
    guardrail = GenericGuardrailAPI(
        api_base="http://dead-guard.invalid:9",
        guardrail_name="prompt-guard",
    )
    logging_obj = SimpleNamespace(litellm_call_id=EXPECTED_CALL_ID, litellm_trace_id=EXPECTED_TRACE_ID)
    # A RAISED exception carries a real traceback, so the pre-patch exc_info
    # rendering includes the traceback header and frame lines (the realistic
    # RED shape); the patched build must collapse all of it to one line.
    try:
        raise ConnectionRefusedError("[Errno 111] Connection refused")
    except ConnectionRefusedError as exc:
        error = exc

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))

    logger = verbose_proxy_logger
    logger.addHandler(handler)
    prev_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        returned = guardrail._fail_open_passthrough(
            inputs={"texts": ["hello adhoc5"]},
            input_type="request",
            logging_obj=logging_obj,
            error=error,
        )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(prev_level)

    return stream.getvalue(), returned


def main() -> int:
    try:
        text, returned = render_fail_open()
    except Exception as exc:  # import/construction failure is itself a failure
        print(f"FAIL: could not render fail-open record: {type(exc).__name__}: {exc}")
        return 1

    failures: list[str] = []
    lines = text.splitlines()
    if len(lines) != 1:
        failures.append(f"expected exactly 1 rendered line, got {len(lines)}")
    if "Traceback" in text or 'File "' in text:
        failures.append("traceback markers present in rendered output")
    for field in (
        "guardrail_name=prompt-guard",
        f"api_base={EXPECTED_API_BASE}",
        "input_type=request",
        f"litellm_call_id={EXPECTED_CALL_ID}",
        f"litellm_trace_id={EXPECTED_TRACE_ID}",
    ):
        if field not in text:
            failures.append(f"missing inline field: {field!r}")
    if "ConnectionRefusedError" not in text:
        failures.append("exception class not carried inline")
    if "[Errno 111] Connection refused" not in text:
        failures.append("first message line not carried inline")
    if returned != {"texts": ["hello adhoc5"]}:
        failures.append(f"passthrough returned mutated inputs: {returned!r}")

    print("--- rendered fail-open output ---")
    print(text if text else "(empty)")
    print("--- end rendered output ---")
    if failures:
        print(f"FAIL: {len(failures)} assertion(s) failed:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("PASS: fail-open renders as exactly one line, no traceback, required fields inline")
    return 0


def test_quiet_fail_open_log_shape() -> None:
    assert main() == 0, "quiet fail-open log-shape assertions failed"


if __name__ == "__main__":
    sys.exit(main())