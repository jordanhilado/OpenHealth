"""COROS control framing, read-only file blocks and the record walk. No Bluetooth, no credentials."""

import binascii
import struct
import time
from datetime import datetime

MOBILE_EPOCH = 1_388_534_400  # Watch times count seconds from 2014-01-01 UTC.
SPORT_FILE = 14
DAILY_FILE = 5
READ_ONLY_FILES = frozenset({SPORT_FILE, DAILY_FILE})  # Never a file the watch writes or deletes.
MAX_BLOCK = 12_288
MAX_FILE = 64 * 1024**2
PAGE = 4096
KIND_PADDING = 0x1E
KIND_MARKER = 0x1F
BIND = 0xA5
PEDOMETER = 0x90
SYNC = 0x7C


class ProtocolError(Exception):
    """A watch reply this code cannot continue from. Messages never quote key material."""


def frames(opcode, payload, maximum=20):
    """Split one control message: [opcode][frames left][chunk], with a sum byte after the payload."""
    if not 0 <= opcode <= 255 or not 3 <= maximum <= 255 or len(payload) > 4096:
        raise ProtocolError("Invalid COROS control request.")
    logical = bytes(payload) + bytes([sum(payload) & 255])
    size = maximum - 2
    count = (len(logical) + size - 1) // size
    if count > 256:
        raise ProtocolError("COROS control request is too large.")
    return [bytes([opcode, count - i - 1]) + logical[o:o + size] for i, o in enumerate(range(0, len(logical), size))]


class Reply:
    """Reassembles one sum-checked control reply for a single opcode."""

    def __init__(self, opcode, limit=4096):
        self.opcode = opcode
        self.limit = limit
        self.remaining = None
        self.data = bytearray()

    def accept(self, frame):
        if not frame or frame[0] != self.opcode:
            return None
        if len(frame) < 3 or not (self.remaining is None or (self.remaining > 0 and frame[1] == self.remaining - 1)):
            raise ProtocolError("Invalid watch reply frame sequence.")
        self.remaining = frame[1]
        self.data.extend(frame[2:])
        if len(self.data) > self.limit:
            raise ProtocolError("The watch reply is too large.")
        if self.remaining:
            return None
        if sum(self.data[:-1]) & 255 != self.data[-1]:
            raise ProtocolError("The watch reply failed its checksum.")
        payload = bytes(self.data[:-1])
        self.data = bytearray()
        self.remaining = None
        return payload


def sync_request(file_index, offset, selector=0, now=None, utc_offset=None):
    """The 20-byte request for one block of a read-only file, as the phone app sends it."""
    if file_index not in READ_ONLY_FILES or not 0 <= offset < MAX_FILE or not 0 <= selector <= 0xFFFFFFFF:
        raise ProtocolError("The watch file request is invalid.")
    seconds = int(time.time() if now is None else now) - MOBILE_EPOCH
    if utc_offset is None:
        utc_offset = int(datetime.now().astimezone().utcoffset().total_seconds())
    zone = int(utc_offset / 900)  # Fifteen-minute units, truncated toward zero.
    return (bytes([file_index]) + struct.pack("<I", offset) + b"\0" + struct.pack("<I", seconds & 0xFFFFFFFF)
            + bytes([zone & 255, 3]) + bytes(4) + struct.pack("<I", selector))


class BlockReceiver:
    """Header, bulk windows, then one verified block. It never acknowledges: the watch's
    sync pointer moves only on the phone app's 0x7D, which this code cannot send."""

    def __init__(self, file_index, offset, selector=0, now=None, utc_offset=None):
        self.file_index = file_index
        self.offset = offset
        self.request = frames(SYNC, sync_request(file_index, offset, selector, now, utc_offset), 20)
        self.window = bytes([SYNC, 0, file_index])  # Sent on the bulk channel, without a sum byte.
        self.control = Reply(SYNC, 512)
        self.header = b""
        self.block = bytearray()
        self.sequence = 0
        self.remaining = 0

    def accept(self, data, control):
        """Returns ("window", frame) to re-arm the bulk channel, ("done", block) or None."""
        data = bytes(data)
        if control:
            payload = self.control.accept(data)
            if payload is None:
                return None
            if self.header or len(payload) < 19 or payload[12] != 0 or payload[15] != self.file_index or payload[16] != 3:
                raise ProtocolError(f"Unexpected file header from the watch ({payload[:24].hex()}).")
            size = int.from_bytes(payload[4:6], "little")
            remaining = int.from_bytes(payload[6:10], "little")
            if not (0 < size <= MAX_BLOCK and size <= remaining <= MAX_FILE and self.offset + remaining <= MAX_FILE
                    and payload[13] >= 20 and payload[14] > 0):
                raise ProtocolError(f"Unexpected file header from the watch ({payload[:24].hex()}).")
            self.header = payload
            self.remaining = remaining
            return "window", self.window
        if len(data) < 3 or data[0] != SYNC or data[2] != self.file_index:
            return None
        size = int.from_bytes(self.header[4:6], "little") if self.header else 0
        if not (self.header and len(data) > 3 and data[1] == self.sequence and len(data) <= self.header[13]
                and len(self.block) + len(data) - 3 <= size):
            raise ProtocolError("Unexpected file data from the watch.")
        self.block.extend(data[3:])
        self.sequence += 1
        if len(self.block) == size:
            if binascii.crc_hqx(bytes(self.block), 0xFFFF) != int.from_bytes(self.header[10:12], "little"):
                raise ProtocolError("A file block from the watch failed its checksum.")
            return "done", bytes(self.block)
        if self.sequence == self.header[14]:
            self.sequence = 0
            return "window", self.window
        return None


def pedometer(payload):
    """Today's running totals: int32 steps, distance (cm), small calories, active seconds, month, day."""
    if not 12 <= len(payload) <= 64:
        raise ProtocolError(f"Unexpected step summary from the watch ({len(payload)} bytes).")
    steps, centimetres, calories = struct.unpack_from("<iii", payload, 0)
    if not (0 <= steps <= 500_000 and 0 <= centimetres <= 50_000_000 and 0 <= calories <= 100_000_000):
        raise ProtocolError("The watch returned an implausible step summary.")
    totals = {"steps": steps, "distance_m": centimetres / 100, "kcal": round(calories / 1000)}
    if len(payload) >= 18:
        active = struct.unpack_from("<i", payload, 12)[0]
        if 0 <= active <= 86_400:
            totals["active_seconds"] = active
        if 1 <= payload[16] <= 12 and 1 <= payload[17] <= 31:
            totals["month"], totals["day"] = payload[16], payload[17]
    return totals


def _header(data, position):
    first = data[position]
    if not first & 1:
        return (first & 0xF) >> 1, first >> 4, 1
    if position + 2 > len(data):
        return None
    value = data[position] | data[position + 1] << 8
    return ((value & 0xF) >> 1) | ((value >> 5) & 0x18), ((value >> 4) & 0xF) | ((value >> 6) & 0xFFF0), 2


def _marker(data, position):
    header = _header(data, position) if position + 4 <= len(data) else None
    return bool(header and header[2] == 2 and header[0] == KIND_MARKER and 5 <= header[1] < 15
                and data[position + 2] == 0xA5 and data[position + 3] == 0x5A)


def walk_records(data):
    """(offset, kind, body) for every record after a page marker; `markers` counts the pages found.
    Scanning resumes at the next 4 KB page when a record does not fit."""
    records = []
    position = unit = markers = 0
    while position < len(data):
        if unit == 0:
            if not _marker(data, position):
                position += 1
                continue
            unit = -1
        header = _header(data, position)
        if not header:
            break
        kind, length, size = header
        if kind not in (KIND_MARKER, KIND_PADDING):
            length *= max(unit, 0)
        start = position + size
        if start + length > len(data):
            unit = 0
            position = (position // PAGE + 1) * PAGE
            continue
        body = bytes(data[start:start + length])
        if kind == KIND_MARKER:
            if body[:2] != b"\xa5\x5a" or len(body) < 5:
                unit = 0
                position += 1
                continue
            unit = body[4]
            markers += 1
        if length:
            records.append((position, kind, body))
        position = start + length
    return records, markers
