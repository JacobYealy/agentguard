import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from agentguard.alerts import detect_bursts


def event(second, actor="reader-a", outcome="deny"):
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=second)
    return json.dumps({
        "timestamp": timestamp.isoformat(),
        "actor_id": actor,
        "outcome": outcome,
        "tool": "read_document",
        "reason_code": "document_not_allowed" if outcome == "deny" else "document_allowed",
    })


def test_alerts_once_at_inclusive_threshold_and_orders_records():
    alerts, skipped = detect_bursts([event(s) for s in (60, 0, 30, 60)])
    assert skipped == 0
    assert alerts == [{
        "type": "repeated_denials",
        "actor_id": "reader-a",
        "timestamp": "2026-01-01T00:01:00+00:00",
        "denial_count": 3,
        "window_seconds": 60,
    }]


def test_does_not_combine_actors_allows_or_stale_denials():
    alerts, skipped = detect_bursts([
        event(0), event(60), event(61), event(61, actor="reader-b"),
        event(61, outcome="allow"), event(62, outcome="allow"),
    ])
    assert (alerts, skipped) == ([], 0)


def test_rearms_after_a_burst_ages_out():
    alerts, _ = detect_bursts([event(s) for s in (0, 1, 2, 3, 90, 91, 92)])
    assert [alert["timestamp"] for alert in alerts] == [
        "2026-01-01T00:00:02+00:00", "2026-01-01T00:01:32+00:00",
    ]


def test_cli_reports_bad_rows_without_echoing_input():
    invalid_rows = [
        "private-input",
        "{}",
        '{"outcome":"deny","actor_id":"reader-a","timestamp":"2026-01-01T00:00:01"}',
    ]
    run = subprocess.run(
        [sys.executable, "-m", "agentguard.alerts"],
        input="\n".join([event(1), *invalid_rows, "", event(2), event(3)]),
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(run.stdout)["actor_id"] == "reader-a"
    assert run.stderr == "Ignored 3 invalid audit row(s).\n"
    assert "private-input" not in run.stdout + run.stderr


def test_mixed_audit_stream_keeps_legacy_denial_count():
    new_deny = {**json.loads(event(2)), "event": "authorization_decision", "request_id": "demo-id"}
    results = [
        json.dumps({"event": "read_result", "actor_id": "reader-a", "tool": "read_document",
                    "timestamp": "2026-01-01T00:00:01Z", "request_id": "another-id", "result": status})
        for status in ("completed", "unavailable", "failed")
    ]
    alerts, skipped = detect_bursts([event(0), *results, json.dumps(new_deny), event(3)])
    assert skipped == 0
    assert [alert["denial_count"] for alert in alerts] == [3]
    assert detect_bursts([*results, event(0), event(1)]) == ([], 0)
