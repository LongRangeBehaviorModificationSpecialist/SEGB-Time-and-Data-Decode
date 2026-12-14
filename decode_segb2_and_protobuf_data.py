"""
This script is an edited version of the original `ccl_segb2.py` script written by CCL Forensics (see https://github.com/cclgroupltd/ccl-segb).  A large majority of the original code is untouched.  I added some output that I thought would be useful when examining SEGB (v2) files.

"""

import json
import os
import pathlib
import struct
import dataclasses
import typing
import datetime
import zlib
import enum

import blackboxprotobuf

__version__ = "0.4"
__description__ = "A python module to read SEGB v2 files found on iOS, macOS etc."


HEADER_LENGTH = 32
ENTRY_HEADER_LENGTH = 8
TRAILER_ENTRY_LENGTH = 16
MAGIC = b"SEGB"


class EntryState(enum.IntEnum):
    Written = 1
    Deleted = 3
    Unknown = 4


@dataclasses.dataclass(frozen=True)
class EntryMetadata:
    """This class relates to the trailer structures."""
    metadata_offset: int
    end_offset: int
    state: EntryState
    creation: datetime.datetime


@dataclasses.dataclass(frozen=True)
class Segb2Entry:
    metadata: EntryMetadata
    data_start_offset: int
    metadata_crc: int
    actual_crc: int
    data: bytes
    _unknown_value: int = dataclasses.field(kw_only=True, compare=False)

    @property
    def timestamp1(self) -> datetime:
        return self.metadata.creation

    @property
    def crc_passed(self):
        return self.metadata_crc == self.actual_crc

    @property
    def state(self):
        return self.metadata.state


COCOA_EPOCH = datetime.datetime(2001, 1, 1, 0, 0, 0)


def decode_cocoa_time(seconds) -> datetime.datetime:
    """
    Decodes a Cocoa/Mac Absolute timestamp.

    Args:
        seconds: the timestamp value in seconds.

    Returns:
        The decoded timestamp as a datetime.datetime
    """
    return COCOA_EPOCH + datetime.timedelta(seconds=seconds)


def bytes_to_hexview(
        b,
        width=16,
        show_offset=True,
        show_ascii=True,
        line_sep="\n",
        start_offset=0,
        max_bytes=-1
) -> str:
    """
    Generates a hexview style string for the bytes object b

    Args:
        b: The data (as a bytes object) to be presented as a hexview.

        width: The width of each line of the hexview in bytes
            (16 by default).

        show_offset: Whether to show the offset on the left of the hexview
            (True by default).

        show_ascii: Whether to show the ASCII representation of the data on
            the right of the hexview (True by default).

        line_sep: String to separate each line of the hexview
            ('\n' by default).

        start_offset: Offset to start reading the data from
            (0 by default).

        max_bytes: The maximum number of bytes to render as a hexview or -1
            for all of the data (-1 by default).

    Returns:
        A hexview style string for the bytes object b.
    """
    line_fmt = ""
    if show_offset:
        line_fmt += "{offset:08x}: "
    line_fmt += "{hex}"
    if show_ascii:
        line_fmt += " {ascii}"

    b = b[start_offset:]
    if max_bytes > -1:
        b = b[:max_bytes]

    offset = 0
    lines = []
    while offset < len(b):
        chunk = b[offset:offset + width]
        ascii = "".join(chr(x) if x >= 0x20 and x < 0x7f else "." for x in chunk)
        hex = " ".join(format(x, "02x") for x in chunk).ljust(width * 3)
        line = line_fmt.format(offset=offset, hex=hex, ascii=ascii)
        lines.append(line)
        offset += width

    return line_sep.join(lines)


def stream_matches_segbv2_signature(stream: typing.BinaryIO) -> bool:
    """
    Returns True if the stream contains data matching the SEGB v2 file
    signature.  Resets the stream to the same position before returning.

    Args:
        stream: The stream potentially containing SEGB v2 data.

    Return:
        True if the stream contains data matching the SEGB v2 file signature.
    """
    reset_offset = stream.tell()
    file_header = stream.read(HEADER_LENGTH)
    stream.seek(reset_offset, os.SEEK_SET)

    if len(file_header) != HEADER_LENGTH or file_header[0:4] != MAGIC:
        return False

    return True


def file_matches_segbv2_signature(
        path: pathlib.Path | os.PathLike | str
) -> bool:
    """
    Returns True if the file at the given path contains data matching the
    SEGB v2 file signature.  Resets the stream to the same position before
    returning.

    Args:
        path: The path of the file potentially containing SEGB v2 data

    Returns
        True if the stream contains data matching the SEGB v2 file signature.
    """
    path = pathlib.Path(path)
    with path.open("rb") as f:
        return stream_matches_segbv2_signature(f)


def read_segb2_stream(stream: typing.BinaryIO) -> typing.Iterable[Segb2Entry]:
    """
    Reads SEGB v2 data from a stream and yields an iterable of Segb2Entry
    objects

    Args:
        stream: A binary stream containing the SEGB data.
            The data is assumed to begin at the start of the stream.

    Returns:
        An iterable of Segb1Entry objects.
    """
    trailer_list: list[EntryMetadata] = []

    header_raw = stream.read(HEADER_LENGTH)
    magic_number, entries_count, creation_timestamp_raw, unknown_padding = struct.unpack("<4sid16s", header_raw)
    if magic_number != MAGIC:
        raise ValueError(f"Unexpected file magic. Expected: {MAGIC.hex()}; got: {magic_number.hex()}")

    # Nothing done with this at the moment...
    creation_date = decode_cocoa_time(creation_timestamp_raw)

    # To read the trailer we can just calculate its size and seek from end:
    trailer_reverse_offset = TRAILER_ENTRY_LENGTH * entries_count
    stream.seek(-trailer_reverse_offset, os.SEEK_END)

    for _ in range(entries_count):
        meta_offset = stream.tell()
        trailer_entry_raw = stream.read(TRAILER_ENTRY_LENGTH)
        entry_end_offset, entry_state_raw, entry_timestamp_raw = struct.unpack("<2id", trailer_entry_raw)
        try:
            entry_state = EntryState(entry_state_raw)
        except ValueError:
            # Some SEGB v2 files contain zeroed/unused trailer slots (state 0,
            # end offset 0); they reference no record data, so skip them.
            continue
        trailer_list.append(
            EntryMetadata(
                meta_offset,
                entry_end_offset,
                entry_state,
                decode_cocoa_time(entry_timestamp_raw)
            )
        )

    # To read the records, in order, get to the end of the header:
    stream.seek(HEADER_LENGTH, os.SEEK_SET)

    # Go through the trailer list in order of offset
    trailer_list.sort(key=lambda x: x.end_offset)
    previous_entry: typing.Optional[Segb2Entry] = None
    for trailer_entry in trailer_list:
        entry_offset = stream.tell()

        # State 4 is an empty record
        if trailer_entry.state == 4:
            continue

        # Two trailer entries can share an end offset (e.g. a record that was
        # written and later marked deleted); both reference the same data
        # region, which has already been read from the stream.
        if previous_entry is not None and trailer_entry.end_offset == previous_entry.metadata.end_offset:
            yield dataclasses.replace(previous_entry, metadata=trailer_entry)
            continue

        # NB end offset is relative to the start of entry area
        entry_length = trailer_entry.end_offset - stream.tell() + HEADER_LENGTH

        # Stale trailer entries (e.g. left behind after the data area was
        # reused) can point inside a region already consumed by a newer
        # record; their original data is gone, so they cannot be read.
        if entry_length < ENTRY_HEADER_LENGTH:
            continue

        entry_raw = stream.read(entry_length)
        data = entry_raw[ENTRY_HEADER_LENGTH:]
        crc32_stored, unknown_raw = struct.unpack(
            "Ii",
            entry_raw[:ENTRY_HEADER_LENGTH]
        )
        crc32_calculated = calculated_crc = zlib.crc32(data)

        # Align to 4 bytes
        if (remainder := trailer_entry.end_offset % 4) != 0:
            stream.seek(4 - remainder, os.SEEK_CUR)

        previous_entry = Segb2Entry(
            trailer_entry,
            entry_offset,
            crc32_stored,
            calculated_crc,
            data,
            _unknown_value=unknown_raw,
        )
        yield previous_entry


def read_segb2_file(
        path: pathlib.Path | os.PathLike | str
) -> typing.Iterable[Segb2Entry]:
    """
    Reads SEGB v2 data from a file and yields an iterable of Segb2Entry
    objects.

    Args:
        path: The path of the file to be opened.

    Returns:
        An iterable of Segb1Entry objects.
    """
    path = pathlib.Path(path)
    with path.open("rb") as f:
        yield from read_segb2_stream(f)


def try_decode_protobuf(
        data: bytes
) -> tuple[typing.Any, typing.Any, typing.Optional[str]]:
    """
    Attempts to decode raw protobuf bytes using blackboxprotobuf.

    Args:
        data: data to be decoded (in bytes).

    Returns:
        decoded_message, typedef, error_message.
    """
    if not data:
        return None, None, "Empty payload"

    try:
        message, typedef = blackboxprotobuf.decode_message(data)
        return message, typedef, None
    except Exception as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def run_command(
        file_path: pathlib.Path | os.PathLike | str,
        show_typedef: bool = False
) -> None:

    for record in read_segb2_file(file_path):
        if record.metadata.state.name == "Written":
            print("=" * 72)
            print(f"Entry Start Offset: {record.data_start_offset}")
            print(f"Data Start Offset: {record.data_start_offset + 8}")
            print(f"Record Length: {len(record.data)}")
            print(
                f"End Offset: {int(record.data_start_offset) + int(len(record.data)) + 7}"
            )
            print(f"Creation Timestamp: {record.metadata.creation}")
            print(f"State: {record.metadata.state.name}")
            print(f"Metadata CRC: {record.metadata_crc}")
            print(f"Actual CRC: {record.actual_crc}")
            if record.metadata.state == 1:
                print(f"CRC Passed: {'True' if record.crc_passed else 'False'}")
            print()
            print(bytes_to_hexview(record.data))
            print()

            decoded, typedef, err = try_decode_protobuf(record.data)
            print("Decoded Protobuf:")
            if err:
                print(f"  [Could not decode as protobuf: {err}]")
            else:
                # default=str handles any raw bytes inside decoded fields
                print(json.dumps(decoded, indent=2, default=str))
                if show_typedef:
                    print("\nInferred Typedef:")
                    print(json.dumps(typedef, indent=2, default=str))
            print()

    print("End of records")



if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print(
            f"USAGE: {pathlib.Path(sys.argv[0]).name} <SEGB2 file> [--typedef]"
        )
        print()
        sys.exit(1)

    include_typedef = "--typedef" in sys.argv[2:]
    run_command(sys.argv[1], show_typedef=include_typedef)
    print()
