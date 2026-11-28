#!/usr/bin/env python3
"""Convert Apple SEGB timestamps to human-readable datetimes in UTC."""

import argparse
from argparse import RawDescriptionHelpFormatter
import json
import struct
import sys
from datetime import datetime, timedelta, timezone

SEGB_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse and return the command-line arguments as an argparse.Namespace."""
    parser = argparse.ArgumentParser(
        formatter_class=RawDescriptionHelpFormatter,
        prog="SEGB_timestamp_decoder.py",
        description=(
            "Convert one or more SEGB timestamps to human-readable "
            "datetimes in UTC. Timestamps may be separated by spaces "
            "or commas (e.g. '-t 69AB60494B83C541,13999539419EC541')."
        ),
    )
    parser.add_argument(
        "-t",
        "--timestamp",
        required=True,
        nargs="+",
        help=(
            "One or more timestamp values (hex, entered exactly as "
            "stored). Values may be separated by spaces or commas."
        )
    )
    parser.add_argument(
        "-i",
        "--interpret",
        choices=("float", "int"),
        default="float",
        help=(
            "Interpret the 8 bytes as a float64 of absolute seconds "
            "(default) or as an int64 of microseconds since 2001-01-01 UTC."
        )
    )
    parser.add_argument(
        "-j",
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of formatted text."
    )

    args = parser.parse_args(argv)

    # Allow values to be supplied either space-separated (nargs="+"
    # collects them individually) or comma-separated (they arrive as
    # single strings that need splitting). Whitespace around commas
    # and empty entries are tolerated.
    normalized: list[str] = []
    for value in args.timestamp:
        normalized.extend(
            token for token in (item.strip() for item in value.split(",")) if token
        )
    args.timestamp = normalized

    return args


def decode_timestamp(hex_string: str, interpret: str) -> dict:
    """Decode a single hex-encoded SEGB timestamp.

    Raises ValueError with a user-friendly message on invalid hex, wrong
    byte length, or values outside the representable datetime range.
    """
    try:
        raw = bytes.fromhex(hex_string)
    except ValueError:
        raise ValueError(f"'{hex_string}' is not a valid hex string.") from None

    if len(raw) != 8:
        raise ValueError(
            f"'{hex_string}': expected 8 bytes (16 hex characters), "
            f"got {len(raw)}."
        )

    # as_int64, as_float64 = struct.unpack("<qd", raw)
    as_int64 = struct.unpack("<q", raw)[0]
    as_float64 = struct.unpack("<d", raw)[0]

    if interpret == "float":
        seconds = as_float64
    else:  # interpret == "int"
        seconds = as_int64 / 1_000_000

    # Round to whole microseconds to avoid float artifacts like
    # "...234.9999999" in the output.
    try:
        dt = SEGB_EPOCH + timedelta(microseconds=round(seconds * 1_000_000))
    except (OverflowError, OSError, ValueError):
        raise ValueError(
            f"'{hex_string}': value {seconds!r} is outside the "
            "representable datetime range."
        ) from None

    return {
        "input_hex": hex_string,
        "int64_value": as_int64,
        "float64_value": as_float64,
        "interpreted_seconds": seconds,
        "iso8601_utc": dt.isoformat().replace("+00:00", "Z"),
    }


def print_record(record: dict) -> None:
    """Print a decoded timestamp record in human-readable form."""
    print("\n--- SEGB Timestamp Decoder ---\n")
    for key, value in record.items():
        print(f"{key.replace('_', ' ').title():<22}: {value}")


def main() -> None:
    """Convert every provided timestamp, exiting non-zero on any failure."""
    args = parse_args()

    results: list[dict] = []
    had_error = False

    for hex_string in args.timestamp:
        try:
            record = decode_timestamp(hex_string, args.interpret)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            had_error = True
            continue

        results.append(record)
        if not args.json:
            print_record(record)

    if args.json:
        print(json.dumps(results, indent=2))

    sys.exit(1 if had_error else 0)


if __name__ == "__main__":
    main()
