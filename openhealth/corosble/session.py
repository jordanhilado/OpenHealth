"""One watch connection: control exchanges and read-only file blocks over a link.

`Session` speaks the protocol over anything with `write(channel, data)`, `max_write` and
`listen(callback)`; `BleakLink` is that link over the computer's Bluetooth (bleak is an
optional dependency, imported only when a real connection is opened).
"""

import asyncio
import sys
import time

from . import protocol
from .protocol import ProtocolError

CHANNELS = {"control": "6e400001-b5a3-f393-e0a9-77656c6f6f70", "bulk": "6e400001-b5a3-f393-e0a9-e50e24dcca9e"}
DEVICE_INFO = {"model": "2a24", "serial": "2a25", "firmware": "2a26", "hardware": "2a27", "software": "2a28",
               "manufacturer": "2a29", "battery": "2a19"}


class Disconnected(ProtocolError):
    """The link to the watch is gone; asking again on it cannot help."""


class Session:
    def __init__(self, link, capture=None):
        self.link = link
        self.capture = capture  # A list that receives every frame except the sign-in exchange.
        self.queue = None
        self.started = time.monotonic()
        link.listen(self._received)

    def _received(self, channel, data):
        if self.queue is not None and not self.queue.full():
            self.queue.put_nowait((channel, data))

    def _record(self, direction, channel, data, private):
        if self.capture is not None and not private:
            self.capture.append({"d": direction, "c": channel, "t": int((time.monotonic() - self.started) * 1000),
                                 "x": bytes(data).hex()})

    async def _next(self, private):
        channel, data = await self.queue.get()
        if data is None:
            raise Disconnected("The watch disconnected.")
        self._record("rx", channel, data, private)
        return channel, data

    async def exchange(self, opcode, payload, maximum=20, timeout=15, private=False):
        """Send one control message and return the watch's reply to the same opcode."""
        reply = protocol.Reply(opcode)
        self.queue = asyncio.Queue(maxsize=512)
        try:
            for frame in protocol.frames(opcode, payload, min(maximum, self.link.max_write, 255)):
                self._record("tx", "control", frame, private)
                await self.link.write("control", frame)

            async def receive():
                while True:
                    channel, data = await self._next(private)
                    result = reply.accept(data) if channel == "control" else None
                    if result is not None:
                        return result
            try:
                return await asyncio.wait_for(receive(), timeout)
            except asyncio.TimeoutError:
                raise ProtocolError(f"The watch did not answer request 0x{opcode:02X}.") from None
        finally:
            self.queue = None

    async def block(self, file_index, offset, selector=0, timeout=30):
        """(bytes remaining from `offset`, block) for one verified, unacknowledged block."""
        receiver = protocol.BlockReceiver(file_index, offset, selector)
        self.queue = asyncio.Queue(maxsize=512)
        try:
            for frame in receiver.request:
                self._record("tx", "control", frame, False)
                await self.link.write("control", frame)

            async def receive():
                while True:
                    channel, data = await self._next(False)
                    step = receiver.accept(data, channel == "control")
                    if step and step[0] == "done":
                        return receiver.remaining, step[1]
                    if step:
                        self._record("tx", "bulk", step[1], False)
                        await self.link.write("bulk", step[1])
            try:
                return await asyncio.wait_for(receive(), timeout)
            except asyncio.TimeoutError:
                raise ProtocolError(f"The watch did not send file {file_index}.") from None
        finally:
            self.queue = None


def _uuid(short):
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


ACCESSORIES = ("HEART RATE", "POD", "DURA")  # COROS devices that are not watches and do not sign in like one.


def is_watch(label):
    """Whether an advertised name is a COROS watch, not a heart rate strap, a pod or a bike computer."""
    label = (label or "").upper()
    return label.startswith("COROS") and not any(word in label for word in ACCESSORIES)


async def scan(seconds=25, settle=2):
    """COROS watches advertising nearby: [(device, name, rssi)], strongest first.
    Stops `settle` seconds after the first one appears."""
    from bleak import BleakScanner
    found = {}
    seen = asyncio.Event()

    def report(device, advertisement):
        label = advertisement.local_name or device.name or ""
        if is_watch(label):
            found[device.address] = (device, label, advertisement.rssi)
            seen.set()
    async with BleakScanner(report):
        try:
            await asyncio.wait_for(seen.wait(), seconds)
            await asyncio.sleep(settle)
        except asyncio.TimeoutError:
            pass
    return sorted(found.values(), key=lambda row: -row[2])


async def held():
    """COROS watches this computer is already connected to. A connected watch does not advertise."""
    try:
        from bleak import BleakAdapter
        adapter = await BleakAdapter.get()
        return [(device, device.name, 0) for device in await adapter.get_connected_devices([CHANNELS["control"]])
                if is_watch(device.name)]
    except Exception:  # Not every platform can list them; an empty answer only skips this shortcut.
        return []


class BleakLink:
    def __init__(self):
        self.client = None
        self.callback = None
        self.writers = {}
        self.info = {}
        self.max_write = 20

    def listen(self, callback):
        self.callback = callback

    def _gone(self, _client):
        if self.callback:
            self.callback("control", None)

    async def open(self, device):
        from bleak import BleakClient
        # BlueZ pairs while connecting; macOS and Windows connect unpaired, as the phone link does.
        self.client = BleakClient(device, disconnected_callback=self._gone, pair=sys.platform.startswith("linux"), timeout=60)
        await asyncio.wait_for(self.client.connect(), 75)
        services = self.client.services
        for label, short in DEVICE_INFO.items():
            char = services.get_characteristic(_uuid(short))
            if char is None or "read" not in char.properties:
                continue
            try:
                data = await asyncio.wait_for(self.client.read_gatt_char(char), 15)
                self.info[label] = data[0] if label == "battery" else data.decode("utf-8", "replace").rstrip("\0").strip()
            except Exception:  # Optional reads: a watch may refuse one without affecting the rest.
                continue
        for name, base in CHANNELS.items():
            write = services.get_characteristic(base.replace("0001", "0002", 1))
            notify = services.get_characteristic(base.replace("0001", "0003", 1))
            if write is None or notify is None:
                raise ProtocolError(f"This watch does not expose the COROS {name} channel.")
            self.writers[name] = write
            await asyncio.wait_for(self.client.start_notify(
                notify, lambda _sender, data, name=name: self.callback and self.callback(name, bytes(data))), 30)
        self.max_write = min(w.max_write_without_response_size for w in self.writers.values())
        return self

    async def write(self, channel, data):
        try:
            await self.client.write_gatt_char(self.writers[channel], data, response=False)
        except Exception:
            if self.client.is_connected:
                raise
            raise Disconnected("The watch disconnected.") from None

    async def close(self):
        if self.client and self.client.is_connected:
            await self.client.disconnect()
