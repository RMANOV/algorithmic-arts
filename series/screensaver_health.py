"""Live screen metrics with optional alert levels and history from the observer."""

from datetime import datetime
from importlib.util import find_spec
import os
import shutil
import threading
import time

from temperature_telemetry import POLL_S, STALE_S, TemperatureCache, poll_once

if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    from noadmin_temperature_sources import discover

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (name, ctypes.c_uint64)
            for name in (
                "total",
                "available",
                "total_page",
                "free_page",
                "total_virtual",
                "free_virtual",
                "free_extended",
            )
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MemoryStatus)]
    kernel.GetSystemTimes.argtypes = [ctypes.POINTER(ctypes.c_uint64)] * 3
    kernel.GetLogicalDrives.restype = wintypes.DWORD
    kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]

    def _system_metrics(previous):
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        memory = None
        if kernel.GlobalMemoryStatusEx(ctypes.byref(status)) and status.total:
            memory = {
                "total": status.total,
                "available": status.available,
                "percent": 100 * (status.total - status.available) / status.total,
            }
        cpu, ticks = None, None
        idle, system, user = (ctypes.c_uint64() for _ in range(3))
        if kernel.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user)
        ):
            # Windows includes idle time in the kernel counter.
            ticks = idle.value, system.value + user.value
            if previous and ticks[1] > previous[1]:
                cpu = 100 * (1 - (ticks[0] - previous[0]) / (ticks[1] - previous[1]))
        mask = kernel.GetLogicalDrives()
        mounts = []
        for index in range(26):
            root = f"{chr(65 + index)}:\\"
            if mask & (1 << index) and kernel.GetDriveTypeW(root) == 3:
                mounts.append(root)
        return cpu, memory, mounts, ticks

else:
    try:
        import psutil
    except ImportError:
        psutil = None

    def discover():
        return []

    def _system_metrics(previous):
        if psutil is None:
            return None, None, [os.path.abspath(os.sep)], None
        vm = psutil.virtual_memory()
        memory = {"total": vm.total, "available": vm.available, "percent": vm.percent}
        cpu = psutil.cpu_percent()
        mounts = [volume.mountpoint for volume in psutil.disk_partitions()]
        return cpu if previous else None, memory, mounts or [os.sep], True


class ScreenHealthClient:
    def __init__(self):
        self._observer_stop = None
        self._history = None
        if os.name == "nt":
            from health_client import HealthClient
            from local_health import start_observer

            self._history = HealthClient()
            if find_spec("psutil") is not None:
                self._observer_stop, _ = start_observer()
        self._live = {}
        self.stop = threading.Event()
        self._sampling_thread = threading.Thread(
            target=self._sample_loop, name="screen-live-metrics", daemon=True
        )
        self._sampling_thread.start()

    def frame(self, *args):
        if self._history is not None:
            self._history.frame(*args)

    def close(self):
        self.stop.set()
        if self._observer_stop is not None:
            self._observer_stop.set()
        if self._history is not None:
            self._history.close()

    def _sample_loop(self):
        sources, temperatures = [], TemperatureCache()
        rediscover_at = 0
        previous = None
        while not self.stop.is_set():
            now = time.monotonic()
            if now >= rediscover_at:
                rediscover_at = now + 60
                try:
                    sources = discover()
                except OSError:
                    sources = []
                bindings = {source.role: source.source_id for source in sources}
                if bindings != temperatures.bindings:
                    temperatures = TemperatureCache(bindings)
            sample = {
                "observed": time.time(),
                "memory": None,
                "volumes": [],
                "temperatures": [],
            }
            try:
                sample["cpu"], sample["memory"], mounts, previous = _system_metrics(
                    previous
                )
            except OSError:
                mounts, previous = [], None
            for mount in mounts:
                try:
                    usage = shutil.disk_usage(mount)
                except OSError:
                    continue
                sample["volumes"].append(
                    {
                        "label": mount.rstrip("\\") if os.name == "nt" else mount,
                        "total": usage.total,
                        "free": usage.free,
                    }
                )
            poll_once(temperatures, sources)
            for role, reading in temperatures.snapshot().items():
                if reading["status"] == "fresh":
                    sample["temperatures"].append(
                        {
                            "role": role,
                            "source_id": reading["source_id"],
                            "celsius": reading["shown_celsius"],
                        }
                    )
            self._live = sample
            self.stop.wait(POLL_S)

    def snapshot(self):
        history = self._history.snapshot() if self._history is not None else {}
        # Only the observer can supply alert levels; fresh gauges alone cannot.
        history = {**history, "alerts_ready": bool(history.get("indicator_states"))}
        live = self._live
        if not 0 <= time.time() - live.get("observed", 0) <= STALE_S:
            return history
        result = {**history, "observed": live["observed"]}
        for key in ("cpu", "memory"):
            if live.get(key) is not None:
                result[key] = live[key]
        # Preserve each observer's alarm state and forecast only for its own device.
        for key, identity in (("volumes", "label"), ("temperatures", "source_id")):
            history_rows = {row[identity]: row for row in history.get(key, [])}
            rows = []
            for row in live[key]:
                previous = history_rows.get(row[identity], {})
                rows.append({**previous, **row})
            result[key] = rows
        return result

    def details_snapshot(self):
        history = self._history.details_snapshot() if self._history is not None else {}
        current = self.snapshot()
        if not self._live or not 0 <= time.time() - self._live["observed"] <= STALE_S:
            return history
        lines = []
        memory = current.get("memory")
        if memory:
            used = (memory["total"] - memory["available"]) / 2**30
            lines.append(
                f"RAM {used:.1f} / {memory['total'] / 2**30:.1f} GiB ({memory['percent']:.0f}%)"
            )
        for volume in current["volumes"]:
            lines.append(
                f"{volume['label']} {volume['free'] / 2**30:.1f} / "
                f"{volume['total'] / 2**30:.1f} GiB свободни"
            )
        for sensor in current["temperatures"]:
            lines.append(f"{sensor['role']} {sensor['celsius']:.0f} °C")
        if history.get("observed") and history.get("text"):
            when = datetime.fromtimestamp(history["observed"]).strftime(
                "%d.%m.%Y %H:%M:%S"
            )
            lines.extend(
                ["", f"Последен запис от наблюдателя · {when}", history["text"]]
            )
        return {**current, "text": "\n".join(lines)}
