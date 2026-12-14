## SEGB Timestamp Tools

Two companion Python scripts for working with Apple SEGB timestamps:

  - SEGB_timestamp_convert.py (decoder) — converts raw SEGB hex values into human-readable UTC datetimes.

  - SEGB_datetime_encode.py (encoder) — converts human-readable datetimes back into the raw SEGB hex value.

Together they let you decode timestamps found in SEGB structures and re-encode known datetimes, e.g. to search for records matching a specific time.

### Background

SEGB timestamps are 8-byte values interpreted as seconds since **2001-01-01 00:00:00 UTC** (the Apple Absolute Time / CFAbsoluteTime epoch), stored as a little-endian 64-bit float.  Scripts in this pair assume the timestamp is entered as hex exactly as stored, byte order preserved.

### Requirements

  - Python 3.10+ (uses zoneinfo and modern `datetime.fromisoformat` behavior).

  - Windows : ensure the tzdata package is available (`pip install tzdata`) if IANA timezone names fail to resolve.

  - No other third-party dependencies.

### Decoder : `SEGB_timestamp_decoder.py`

Converts one or more SEGB hex values to human-readable UTC datetimes.

#### Usage


```python
python SEGB_timestamp_decoder.py -t <HEX> [<HEX> ...] [-i {float,int}] [-j]
```

#### Arguments

| Argument | Description|
| -------- | ---------- |
|`-t`, `--timestamp` (required) | One or more hex values, exactly as stored.  Values may be separated by spaces or commas; empty entries are ignored. |
|`-i`, `--interpret` | How to interpret the 8 bytes : float (float64 seconds since 2001-01-01 UTC [default]) or int (int64 microseconds since the same epoch). |
|`-j`, `--json` | Emit machine-readable JSON instead of formatted text.|

#### Examples

Single value

```python
python SEGB_timestamp_decoder.py -t 69AB60494B83C541
```

Multiple values, comma-separated (identical to space-separated)

```python
python SEGB_timestamp_decoder.py -t 69AB60494B83C541,13999539419EC541
```

JSON output for pipeline use

```python
python SEGB_timestamp_decoder.py -t 69AB60494B83C541 -j
```

#### Sample Output

```text
--- SEGB Timestamp Decoder ---

Input Hex             : 13999539419EC541
Int64 Value           : 4678365061489821697
Float64 Value         : 725403843.168734
Interpreted Seconds   : 725403843.168734
Iso8601 Utc           : 2023-12-27T16:04:03.168734Z
```

#### Notes

  - Output is always UTC, in ISO 8601 with a `Z` suffix.

  - Conversion rounds to whole microseconds to avoid float artifacts (e.g. ...234.9999999).

  - Both the int64 and float64 views of the bytes are always shown, so you can identify which interpretation a given record uses.

### Encoder : `SEGB_timestamp_encoder.py`

Encodes one or more human-readable datetimes as SEGB hex values — the reverse of the decoder.

#### Usage

```python
python SEGB_timestamp_encoder.py -d <DATETIME> [<DATETIME> ...] [-tz TZ] [-i {float,int}] [-l] [-j]
```

#### Arguments

| Argument | Description |
| -------- | ----------- |
| `-d`, `--datetime` (required) | One or more datetime strings.  Preferred : ISO 8601 (2023-12-27T16:04:03.168734).  Also accepted : `YYYY-MM-DD HH:MM:SS[.ffffff]`, `YYYY-MM-DD`, `YYYY/MM/DD HH:MM:SS`, or `DD/MM/YYYY HH:MM:SS`. |
| `-tz`, `--timezone` | Timezone assumed for inputs without an explicit offset.  `UTC` (default), `local` (system timezone), or an IANA name such as `America/New_York`.  Inputs with their own offset (e.g. ...+02:00) are honored as written; `-tz` is ignored for those. |
| `-i`, `--interpret` | Encode as float (float64 seconds — default) or int (int64 microseconds).  Should match how the target records are stored. |
| `-l`, `--lowercase` | Output hex in lowercase.|
| `-j`, `--json` | Emit machine-readable JSON instead of formatted text. |

#### Examples

Round-tripping a decoded value (use the default UTC)

```python
python SEGB_timestamp_encoder.py -d 2023-12-27T16:04:03.168734

# Output => Hex Value: 13999539419EC541
```

Encoding local wall-clock time

```python
python SEGB_timestamp_encoder.py -d 2023-12-27T11:04:03 -tz America/New_York

# Output => same instant as 16:04:03 UTC
```

With an explicit offset embedded in the input

```python
python SEGB_timestamp_encoder.py -d 2023-12-27T11:04:03-05:00
```

Multiple values

```python
python SEGB_timestamp_encoder.py -d 2023-12-27T16:04:03 2024-01-01T00:00:00
```

#### Sample Output

```text
--- SEGB Datetime Encoder ---

Input Datetime        : 2023-12-27T16:04:03.168734
Parsed Utc            : 2023-12-27T16:04:03.168734Z
Assumed Timezone      : UTC
Interpretation        : float
Seconds Since Epoch   : 725403843.168734
Hex Value             : 13999539419EC541
```

### Round-Tripping

Decoded values are always UTC.  To re-encode one and get the identical hex back, run the encoder with the default timezone:

```python
python SEGB_timestamp_decoder.py -t 13999539419EC541
# Iso8601 Utc : 2023-12-27T16:04:03.168734Z
```

```python
python SEGB_timestamp_encoder.py -d 2023-12-27T16:04:03.168734
# Hex Value : 13999539419EC541
```

If you pass `-tz` local (or any non-UTC zone) with a decoded value, the encoder will treat that wall-clock time as being in the specified zone and produce a different hex value by design — the shift equals the zone's UTC offset.  This is useful when encoding times originally observed in local time, but is a common source of confusion when round-tripping.

Verify a suspect interpretation quickly : the encoder's Hex Value should match the decoder's Input Hex byte-for-byte.

### Error Handling and Exit Codes

Both scripts validate input before processing and report failures cleanly on stderr:

| Exit code | Meaning                                                |
| --------- | ------------------------------------------------------ |
| 0         | All values processed successfully                      |
| 1         | At least one value failed (others are still processed) |
| 2         | (Encoder only) Invalid timezone argument               |

Caught error conditions include invalid hex strings, values that are not 8 bytes, unrecognized datetime formats, and values outside the representable datetime range.

### Caveats

  - `--interpret int` assumes microseconds.  The int64 mode assumes the stored value is microseconds since the 2001-01-01 epoch.  Validate this against a known sample from your data before relying on it; if your records use milliseconds or nanoseconds, adjust the divisor accordingly (e.g. 1_000_000 → 1_000).

  - `-tz` local uses the current offset.  The offset is resolved from the system clock at runtime, so encoding a date in a different DST period than today may apply the wrong offset.  For dates far from the present, prefer an explicit IANA name.

  - **Timezone interpretation matters in casework**.  Every encoder output records the assumed timezone in the `Assumed Timezone` field; keep it with your results to document the basis of each hex value.
