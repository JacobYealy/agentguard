"""Replay trusted AgentGuard audit JSON Lines and report denial bursts."""

import json
import sys
from collections import defaultdict, deque
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

THRESHOLD = 3
WINDOW = timedelta(seconds=60)


def _denial_events(lines: Iterable[str]) -> tuple[list[tuple[datetime, str]], int]:
    events = []
    skipped = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError
            actor_id = event.get("actor_id")
            if not isinstance(actor_id, str) or not actor_id.strip():
                raise ValueError
            timestamp = datetime.fromisoformat(event["timestamp"])
            if timestamp.utcoffset() is None:
                raise ValueError
            kind = event.get("event", "authorization_decision")  # Legacy decision rows had no type.
            if kind == "read_result":
                if event.get("result") not in ("completed", "unavailable", "failed"):
                    raise ValueError
                continue
            if kind != "authorization_decision" or event.get("outcome") not in ("allow", "deny"):
                raise ValueError
        except (KeyError, TypeError, ValueError, OverflowError):
            skipped += 1
            continue
        if event["outcome"] == "deny":
            events.append((timestamp, actor_id))
    return events, skipped


def detect_bursts(lines: Iterable[str]) -> tuple[list[dict[str, str | int]], int]:
    """Return threshold-crossing alerts and the count of invalid nonblank rows."""
    events, skipped = _denial_events(lines)
    recent: dict[str, deque[datetime]] = defaultdict(lambda: deque(maxlen=THRESHOLD))
    alerts = []
    for timestamp, actor_id in sorted(events):
        denials = recent[actor_id]
        while denials and timestamp - denials[0] > WINDOW:
            denials.popleft()
        already_at_threshold = len(denials) == THRESHOLD
        denials.append(timestamp)
        if not already_at_threshold and len(denials) == THRESHOLD:
            alerts.append({
                "type": "repeated_denials",
                "actor_id": actor_id,
                "timestamp": timestamp.astimezone(timezone.utc).isoformat(),
                "denial_count": THRESHOLD,
                "window_seconds": int(WINDOW.total_seconds()),
            })
    return alerts, skipped


def main() -> None:
    alerts, skipped = detect_bursts(sys.stdin)
    for alert in alerts:
        print(json.dumps(alert))
    if skipped:
        print(f"Ignored {skipped} invalid audit row(s).", file=sys.stderr)


if __name__ == "__main__":
    main()
