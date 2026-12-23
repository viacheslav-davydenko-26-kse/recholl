"""M9 Accept: for 7 days in a row the reminder arrives at the set time ± 1 min.

    uv run python scripts/reminder_log.py recholl-2026-12-31.zip [--days 7] [--at 08:00]
        [--until 2026-12-30]

Reads an export (`/export` in the bot, or `recholl export`) and prints one line per day: when the
reminder was recorded as sent and how far that is from the set time. Only times, no note text.
Exit code 0 if the `--days` days up to `--until` (default: the last recorded one) are all on
time, else 1.

The archive has the time and zone set now, not the ones on each day: after a change in `/settings`
earlier days look wrong. `--at` checks against another time. A set time that the spring clock change
skips looks early on that one day. A time is recorded after the last message was sent, so a slow
notes pull counts as lateness.
"""

import argparse
import json
import zipfile
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from recholl.srs.day import DEFAULTS

LIMIT = 60  # seconds


def sent_times(archive: Path) -> tuple[dict[str, str], dict[date, datetime]]:
    """The settings, and when each day's reminder was sent."""
    with zipfile.ZipFile(archive) as z:
        tables = json.loads(z.read("progress.json"))["tables"]
    settings = {r["key"]: r["value"] for r in tables["settings"]}
    rows = {r["date"]: r["sent_at"] for r in tables["daily_session"] if r["sent_at"]}
    return settings, {date.fromisoformat(d): datetime.fromisoformat(s) for d, s in rows.items()}


def offset(day: date, sent: datetime, at: time, zone: ZoneInfo) -> int:
    """Seconds after the set time; negative: before it."""
    due = datetime.combine(day, at, zone).astimezone(UTC)
    return round((sent.astimezone(UTC) - due).total_seconds())


def check(
    sent: dict[date, datetime], at: time, zone: ZoneInfo, days: int, last: date
) -> tuple[bool, list]:
    """(passed, [(day, offset or None)]) for the `days` days up to `last`. A day without a
    reminder has the offset None."""
    wanted = [last - timedelta(days=n) for n in reversed(range(days))]
    rows = [(d, offset(d, sent[d], at, zone) if d in sent else None) for d in wanted]
    return all(o is not None and abs(o) <= LIMIT for _, o in rows), rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--at", help="HH:MM, if the time was changed since")
    parser.add_argument("--until", type=date.fromisoformat, help="last day to check, YYYY-MM-DD")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be at least 1")
    settings, sent = sent_times(args.archive)
    at = args.at or settings.get("notify_time")
    if not at:
        parser.error("no reminder time is set in this archive: give --at HH:MM")
    zone = ZoneInfo(settings.get("timezone") or DEFAULTS["timezone"])
    if not sent:
        parser.error("this archive has no reminders")
    last = args.until or max(sent)
    passed, rows = check(sent, time.fromisoformat(at), zone, args.days, last)
    print(f"set time {at} {zone.key}, limit ± {LIMIT} s")
    for day, seconds in rows:
        if seconds is None:
            print(f"{day}  no reminder recorded  FAIL")
            continue
        local = sent[day].astimezone(zone)
        verdict = "ok" if abs(seconds) <= LIMIT else "FAIL"
        print(f"{day}  sent {local:%Y-%m-%d %H:%M:%S}  {seconds:+d} s  {verdict}")
    on_time = sum(s is not None and abs(s) <= LIMIT for _, s in rows)
    print(f"{'PASS' if passed else 'NOT YET'}: {on_time} of {args.days} days up to {last} on time")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
