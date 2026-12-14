#!/usr/bin/env python3
"""Encode a human-readable datetime as an Apple SEGB timestamp (hex).

This is the companion to SEGB_timestamp_convert.py: it reverses the
conversion, taking a date/time string and returning the 8-byte value
that SEGB stores, hex-encoded.
"""

import argparse
from argparse import RawDescriptionHelpFormatter
import json
import struct
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

SEGB_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse and return the command-line arguments as an argparse.Namespace."""
    parser = argparse.ArgumentParser(
        formatter_class=RawDescriptionHelpFormatter,
        prog="SEGB_timestamp_encoder.py",
        description=(
            "Encode one or more human-readable datetimes as SEGB "
            "timestamps (hex). Naive inputs (no offset) are interpreted "
            "in the timezone given by --timezone (UTC by default); "
            "inputs with an explicit offset (e.g. '+02:00') are honored "
            "as written and converted to UTC. To round-trip a value "
            "decoded by SEGB_timestamp_convert.py, keep the default "
            "timezone of UTC."
        ),
    )
    parser.add_argument(
        "-d",
        "--datetime",
        required=True,
        nargs="+",
        help=(
            "One or more datetime strings. Preferred: ISO 8601 "
            "(e.g. '2025-07-23T14:30:00' or '2025-07-23T14:30:00+02:00'). "
            "Also accepted: '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f', "
            "'%Y/%m/%d %H:%M:%S', '%d/%m/%Y %H:%M:%S'."
        )
    )
    parser.add_argument(
        "-tz",
        "--timezone",
        default="UTC",
        metavar="TZ",
        help=(
            "Timezone to assume for inputs that lack an explicit "
            "offset. Use 'UTC' (default), 'local' for the system's "
            "local timezone, or an IANA name such as "
            "'America/New_York' or 'Europe/Zurich'. Ignored for "
            "inputs that include their own offset. Note: values "
            "decoded by SEGB_timestamp_convert.py are UTC, so use the "
            "default when re-encoding them."
        )
    )
    parser.add_argument(
        "-i",
        "--interpret",
        choices=("float", "int"),
        default="float",
        help=(
            "Encode as a float64 of absolute seconds since 2001-01-01 "
            "UTC (default) or as an int64 of microseconds since the "
            "same epoch."
        )
    )
    parser.add_argument(
        "-l",
        "--lowercase",
        action="store_true",
        help="Output the hex value in lowercase instead of uppercase."
    )
    parser.add_argument(
        "-j",
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of formatted text."
    )

    return parser.parse_args(argv)


def format_utc_offset(offset) -> str:
    """Format a timedelta UTC offset as a '+HH:MM'-style string."""
    total_seconds = int(offset.total_seconds())
    sign = "+" if total_seconds >= 0 else "-"
    hours, remainder = divmod(abs(total_seconds), 3600)
    minutes = remainder // 60
    return f"UTC{sign}{hours:02d}:{minutes:02d}"


def resolve_timezone(name: str) -> tuple:
    """Resolve a timezone name to (tzinfo, human-readable label).

    Accepts 'UTC', 'local', or an IANA name. Raises ValueError with a
    user-friendly message for unknown zones.
    """
    if name.lower() == "utc":
        return timezone.utc, "UTC"
    if name.lower() == "local":
        local_now = datetime.now().astimezone()
        label = f"local ({local_now.tzname()}, {format_utc_offset(local_now.utcoffset())})"
        return local_now.tzinfo, label
    try:
        return ZoneInfo(name), name
    except Exception:
        raise ValueError(
            f"Unknown timezone '{name}'. Use 'UTC', 'local', or an "
            "IANA name such as 'America/New_York'."
        ) from None


def parse_datetime(datetime_string: str, assumed_tz) -> datetime:
    """Parse a datetime string, returning a timezone-aware UTC datetime.

    Naive strings (no offset) are interpreted in assumed_tz. Strings
    with an explicit offset are honored and converted to UTC. Raises
    ValueError with a user-friendly message if no supported format
    matches.
    """
    stripped = datetime_string.strip()
    candidate = stripped.replace(" ", "T", 1) \
        if " " in stripped and "T" not in stripped \
        else stripped

    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        parsed = None

    if parsed is None:
        for fmt in (
            "%Y-%m-%d %H:%M:%S.%f",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
            "%Y/%m/%d %H:%M:%S",
            "%d/%m/%Y %H:%M:%S",
        ):
            try:
                parsed = datetime.strptime(stripped, fmt)
                break
            except ValueError:
                continue

    if parsed is None:
        raise ValueError(
            f"'{datetime_string}' does not match any supported format. "
            "Preferred form: 'YYYY-MM-DDTHH:MM:SS' (ISO 8601)."
        )

    if parsed.tzinfo is None:
        # No offset in the input: apply the assumed timezone.
        parsed = parsed.replace(tzinfo=assumed_tz)

    return parsed.astimezone(timezone.utc)


def encode_timestamp(
        datetime_string: str, 
        interpret: str, 
        assumed_tz, 
        tz_label: str
) -> dict:
    """Encode a single datetime string as a hex-encoded SEGB timestamp.

    Raises ValueError with a user-friendly message on unparsable input
    or values outside the representable range.
    """
    parsed = parse_datetime(datetime_string, assumed_tz)

    elapsed = parsed - SEGB_EPOCH
    total_seconds = round(elapsed.total_seconds(), 6)

    try:
        if interpret == "float":
            packed = struct.pack("<d", total_seconds)
        else:  # interpret == "int"
            packed = struct.pack(
                "<q", round(total_seconds * 1_000_000)
            )
    except (OverflowError, OSError, ValueError):
        raise ValueError(
            f"'{datetime_string}': value is outside the representable "
            "SEGB timestamp range."
        ) from None

    return {
        "input_datetime": datetime_string,
        "parsed_utc": parsed.isoformat().replace("+00:00", "Z"),
        "assumed_timezone": tz_label,
        "interpretation": interpret,
        "seconds_since_epoch": total_seconds,
        "hex_value": packed.hex().upper(),
    }


def print_record(record: dict, lowercase: bool) -> None:
    """Print an encoded timestamp record in human-readable form."""
    print("\n--- SEGB Datetime Encoder ---")
    for key, value in record.items():
        if key == "hex_value" and lowercase:
            value = value.lower()
        print(f"{key.replace('_', ' ').title():<22}: {value}")


def main() -> None:
    """Encode every provided datetime, exiting non-zero on any failure."""
    args = parse_args()

    try:
        assumed_tz, tz_label = resolve_timezone(args.timezone)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(2)

    results: list[dict] = []
    had_error = False

    for datetime_string in args.datetime:
        try:
            record = encode_timestamp(
                datetime_string, args.interpret, assumed_tz, tz_label
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            had_error = True
            continue

        results.append(record)
        if not args.json:
            print_record(record, args.lowercase)

    if args.json:
        if args.lowercase:
            for record in results:
                record["hex_value"] = record["hex_value"].lower()
        print(json.dumps(results, indent=2))

    sys.exit(1 if had_error else 0)


if __name__ == "__main__":
    main()
