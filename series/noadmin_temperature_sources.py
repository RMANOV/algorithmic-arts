"""Temperature sources a standard (non-admin) user can read on this PC. Windows, stdlib + ctypes only.

Supported disk protocols:
  * NVMe SSD composite temperature: NVMe SMART/Health log page 0x02 through
    IOCTL_STORAGE_QUERY_PROPERTY(StorageDeviceProtocolSpecificProperty).
  * SATA SSD temperature: SMART attribute 194 through IOCTL_STORAGE_PREDICT_FAILURE.
Both IOCTLs are FILE_ANY_ACCESS and work on a disk handle opened with dwDesiredAccess = 0.

Deliberately not offered, because they are not live temperatures here:
  * ACPI thermal zone \\_TZ.TZ00: constant 27.85 C under CPU load and disk load.
  * Intel UHD 630 iGPU: the adapter performance data reports Temperature = 0.
  * NVMe "Temperature Sensor 2": rose only under heavy reads, then held its value at rest.
  * CPU package and motherboard sensors: these need a kernel driver, so they need admin.
"""

import ctypes
import ctypes.wintypes as wt
import string
import struct

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.argtypes = [
    wt.LPCWSTR,
    wt.DWORD,
    wt.DWORD,
    ctypes.c_void_p,
    wt.DWORD,
    wt.DWORD,
    wt.HANDLE,
]
_k32.CreateFileW.restype = wt.HANDLE
_k32.DeviceIoControl.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    ctypes.c_void_p,
    wt.DWORD,
    ctypes.c_void_p,
    wt.DWORD,
    ctypes.POINTER(wt.DWORD),
    ctypes.c_void_p,
]
_k32.DeviceIoControl.restype = wt.BOOL
_k32.CloseHandle.argtypes = [wt.HANDLE]
_k32.GetLogicalDrives.restype = wt.DWORD
_k32.GetDriveTypeW.argtypes = [wt.LPCWSTR]
_k32.GetDriveTypeW.restype = wt.UINT

_INVALID_HANDLE = ctypes.c_void_p(-1).value
_SHARE_READ_WRITE, _OPEN_EXISTING, _DRIVE_FIXED = 3, 3, 3
_IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
_IOCTL_STORAGE_PREDICT_FAILURE = 0x002D1100
_IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x002D1080
BUS_SATA, BUS_NVME = 11, 17
PLAUSIBLE_CELSIUS = (1.0, 125.0)


def _query(property_id, additional=b""):
    """STORAGE_PROPERTY_QUERY (PropertyStandardQuery); the struct is at least 12 bytes."""
    q = struct.pack("<II", property_id, 0) + additional
    return q + b"\0" * max(0, 12 - len(q))


# StorageDeviceProtocolSpecificProperty (50) + STORAGE_PROTOCOL_SPECIFIC_DATA: ProtocolTypeNvme (3),
# NVMeDataTypeLogPage (2), log 0x02 (SMART/Health), data at offset 40, 512 bytes.
_NVME_HEALTH_QUERY = _query(
    50, struct.pack("<10I", 3, 2, 2, 0, 40, 512, 0, 0, 0, 0) + b"\0" * 512
)


class _Disk:
    """Zero-access handle: allowed for a standard user, enough for FILE_ANY_ACCESS IOCTLs."""

    def __init__(self, path):
        self.handle = _k32.CreateFileW(
            path, 0, _SHARE_READ_WRITE, None, _OPEN_EXISTING, 0, None
        )
        if not self.handle or self.handle == _INVALID_HANDLE:
            raise ctypes.WinError(ctypes.get_last_error())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        _k32.CloseHandle(self.handle)

    def ioctl(self, code, inbuf, outsize):
        inb = ctypes.create_string_buffer(inbuf, len(inbuf)) if inbuf else None
        out = ctypes.create_string_buffer(outsize)
        got = wt.DWORD()
        if not _k32.DeviceIoControl(
            self.handle, code, inb, len(inbuf), out, outsize, ctypes.byref(got), None
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return out.raw[: got.value]


def parse_device_descriptor(raw):
    """(bus type, product id) from STORAGE_DEVICE_DESCRIPTOR."""
    product_offset = struct.unpack_from("<I", raw, 16)[0]
    bus = struct.unpack_from("<I", raw, 28)[0]
    model = ""
    if 0 < product_offset < len(raw):
        end = raw.find(b"\0", product_offset)
        model = (
            raw[product_offset : end if end >= 0 else None]
            .decode("ascii", "replace")
            .strip()
        )
    return bus, model


def parse_nvme_composite(raw):
    """Composite temperature (deg C) from STORAGE_PROTOCOL_DATA_DESCRIPTOR + NVMe health log.

    The log starts at 8 + ProtocolDataOffset; bytes 1-2 hold the composite temperature in kelvin.
    """
    offset, length = struct.unpack_from("<II", raw, 8 + 16)
    log = raw[8 + offset : 8 + offset + length]
    if len(log) < 3:
        raise ValueError("short NVMe health log")
    return struct.unpack_from("<H", log, 1)[0] - 273.15


def parse_smart_194(raw):
    """Current temperature (deg C): raw byte 0 of SMART attribute 194 in STORAGE_PREDICT_FAILURE.

    raw = DWORD PredictFailure + 512-byte SMART data (2-byte revision, then 30 x 12-byte attributes).
    """
    table = raw[4:]
    for i in range(30):
        entry = 2 + 12 * i
        if entry + 12 <= len(table) and table[entry] == 194:
            return float(table[entry + 5])
    raise ValueError("SMART attribute 194 not present")


def plausible(celsius):
    low, high = PLAUSIBLE_CELSIUS
    if not low <= celsius <= high:
        raise ValueError(f"implausible temperature {celsius!r}")
    return celsius


class DriveSensor:
    """One SSD temperature: NVMe composite or SATA SMART 194. read() returns deg C or raises."""

    def __init__(self, number, bus, model, letters):
        self.number, self.bus, self.model = number, bus, model
        self.role = "SSD " + (
            "/".join(letters) if letters else model or f"disk {number}"
        )
        kind = "nvme-composite" if bus == BUS_NVME else "sata-smart194"
        self.source_id = f"PhysicalDrive{number}/{kind}/{model}"

    def read(self):
        with _Disk(rf"\\.\PhysicalDrive{self.number}") as disk:
            if self.bus == BUS_NVME:
                raw = disk.ioctl(
                    _IOCTL_STORAGE_QUERY_PROPERTY,
                    _NVME_HEALTH_QUERY,
                    len(_NVME_HEALTH_QUERY),
                )
                return plausible(parse_nvme_composite(raw))
            return plausible(
                parse_smart_194(
                    disk.ioctl(_IOCTL_STORAGE_PREDICT_FAILURE, b"", 4 + 512)
                )
            )


def _letters_by_disk():
    """{physical disk number: ["C:", ...]} for fixed volumes (removable/empty readers are skipped)."""
    letters = {}
    mask = _k32.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask >> i & 1 or _k32.GetDriveTypeW(f"{letter}:\\") != _DRIVE_FIXED:
            continue
        try:
            with _Disk(rf"\\.\{letter}:") as volume:
                number = struct.unpack_from(
                    "<I", volume.ioctl(_IOCTL_STORAGE_GET_DEVICE_NUMBER, b"", 12), 4
                )[0]
        except (OSError, struct.error):
            continue
        letters.setdefault(number, []).append(f"{letter}:")
    return letters


def discover(max_disks=16):
    """SSD sensors that answer right now, ordered by drive letter."""
    letters = _letters_by_disk()
    found = []
    for number in range(max_disks):
        try:
            with _Disk(rf"\\.\PhysicalDrive{number}") as disk:
                bus, model = parse_device_descriptor(
                    disk.ioctl(_IOCTL_STORAGE_QUERY_PROPERTY, _query(0), 1024)
                )
        except (OSError, struct.error):
            continue
        if bus not in (BUS_NVME, BUS_SATA):
            continue
        sensor = DriveSensor(number, bus, model, letters.get(number, []))
        if any(s.role == sensor.role for s in found):
            sensor.role += f" #{number}"
        try:
            sensor.read()
        except (OSError, ValueError, struct.error):
            continue
        found.append(sensor)
    found.sort(key=lambda s: (letters.get(s.number, ["~"])[0], s.number))
    return found
