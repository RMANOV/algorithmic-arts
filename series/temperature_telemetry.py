"""Temperature line for 10_screensaver: real sensors readable without admin, smoothed, no GUI work.

Sources are discovered at runtime (noadmin_temperature_sources). On this PC they are the NVMe SSD (C:)
and the SATA SSD (D:). CPU package, iGPU and motherboard have no live sensor readable without admin,
so the line says n/a for them instead of showing an invented value.

Display contract: no spikes, but sustained heating shows within seconds.
  * Time-aware EMA, tau 4 s: alpha = 1 - exp(-dt/tau), so polling jitter does not change the filter.
  * Whole degrees with 0.75 C hysteresis. A 1 C flicker lasting one 2 s poll moves the EMA by
    1 - exp(-2/4) = 0.39 C, and a steady 1 C alternation keeps it within x.5 +/- 0.12 C. Both stay under
    0.75 C, so neither reaches the screen. A sustained +1 C step shows on the third poll (6-8 s). A +5 C
    jump shows +2 C on the next poll and is within 1 C of the new value after 6 s.
  * A source with no new sample for more than 5 s, or with a failing read, shows n/a. It never shows 0 or
    an old value as current.
"""

from dataclasses import dataclass
import datetime
import math
import threading
import time
from types import MappingProxyType

TAU_S = 4.0
POLL_S = 2.0
STALE_S = 5.0
HYSTERESIS_C = 0.75
NOT_AVAILABLE_NOTE = "CPU/GPU/board: n/a (no admin)"


@dataclass
class State:
    raw: float | None = None
    filtered: float | None = None
    shown: int | None = None
    sampled_at: float | None = None
    source_timestamp: str | None = None
    error: str | None = None


class TemperatureCache:
    def __init__(
        self, bindings=None, tau=TAU_S, stale_after=STALE_S, hysteresis=HYSTERESIS_C
    ):
        if not all(math.isfinite(v) and v > 0 for v in (tau, stale_after, hysteresis)):
            raise ValueError("Positive finite constants required")
        self.bindings = MappingProxyType(
            dict(bindings or {})
        )  # role -> source id, display order
        self.roles = tuple(self.bindings)
        self.tau, self.stale_after, self.hysteresis = tau, stale_after, hysteresis
        self.states = {role: State() for role in self.roles}
        self._lock = threading.RLock()

    def ingest(self, role, source_id, celsius, sampled_at, source_timestamp):
        """Receive one genuinely new provider sample; sampled_at is monotonic seconds.

        A value from another source, a repeated source timestamp or an older time is rejected.
        """
        with self._lock:
            if role not in self.states or source_id != self.bindings[role]:
                return False
            s = self.states[role]
            try:
                raw, stamp = float(celsius), float(sampled_at)
                if (
                    not math.isfinite(raw)
                    or not math.isfinite(stamp)
                    or not source_timestamp
                ):
                    raise ValueError("Invalid sample")
            except (TypeError, ValueError):
                s.error = "invalid sample"
                return False
            if s.sampled_at is not None and (
                stamp <= s.sampled_at or str(source_timestamp) == s.source_timestamp
            ):
                return False
            # A stale gap restarts at the new real value; old heat is not carried across an outage.
            restart = s.sampled_at is None or stamp - s.sampled_at > self.stale_after
            if restart:
                filtered = raw
            else:
                alpha = -math.expm1(-(stamp - s.sampled_at) / self.tau)
                filtered = (1.0 - alpha) * s.filtered + alpha * raw
            if restart or abs(filtered - s.shown) >= self.hysteresis:
                s.shown = round(filtered)
            s.raw, s.filtered, s.sampled_at = raw, filtered, stamp
            s.source_timestamp, s.error = str(source_timestamp), None
            return True

    def mark_error(self, role, message):
        with self._lock:
            if role in self.states:
                self.states[role].error = str(message)

    def snapshot(self, now=None):
        now = time.monotonic() if now is None else float(now)
        with self._lock:
            out = {}
            for role in self.roles:
                s = self.states[role]
                age = None if s.sampled_at is None else now - s.sampled_at
                if s.raw is None:
                    status = "unavailable"
                elif s.error:
                    status = "invalid"
                elif age < 0:
                    status = "invalid time"
                elif age > self.stale_after:
                    status = "stale"
                else:
                    status = "fresh"
                out[role] = {
                    "status": status,
                    "shown_celsius": s.shown,
                    "filtered_celsius": s.filtered,
                    "raw_celsius": s.raw,
                    "age_seconds": age,
                    "source_id": self.bindings[role],
                    "source_timestamp": s.source_timestamp,
                    "error": s.error,
                }
            return out

    def format(self, now=None):
        if not self.roles:
            return "temperatures: no sensor readable without admin"
        parts = [
            f"{role} {v['shown_celsius']}°C"
            if v["status"] == "fresh"
            else f"{role} n/a"
            for role, v in self.snapshot(now).items()
        ]
        return "   ".join(parts + [NOT_AVAILABLE_NOTE])


def _utc_now():
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def poll_once(cache, sources):
    for source in sources:
        try:
            celsius = source.read()
        except Exception as exc:  # one failing sensor must never stop the poller
            cache.mark_error(source.role, type(exc).__name__)
            continue
        cache.ingest(
            source.role, source.source_id, celsius, time.monotonic(), _utc_now()
        )


def run_poller(cache, sources, period=POLL_S, stop=None):
    """Poll on a fixed cadence until stop is set (forever in the screensaver)."""
    stop = stop or threading.Event()
    next_at = time.monotonic()
    while not stop.is_set():
        poll_once(cache, sources)
        next_at += period
        delay = next_at - time.monotonic()
        if delay < 0:
            next_at, delay = time.monotonic(), 0.0
        stop.wait(delay)


_runtime = {"cache": None, "started": False}
_runtime_lock = threading.Lock()


def _boot():
    try:
        import noadmin_temperature_sources

        sources = noadmin_temperature_sources.discover()
    except Exception:
        sources = []
    cache = TemperatureCache({s.role: s.source_id for s in sources})
    _runtime["cache"] = cache
    if sources:
        run_poller(cache, sources)


def format_temperatures():
    """Text for the stats overlay. The first call starts discovery + polling in one daemon thread."""
    with _runtime_lock:
        if not _runtime["started"]:
            _runtime["started"] = True
            threading.Thread(
                target=_boot, name="temperature-poller", daemon=True
            ).start()
    cache = _runtime["cache"]
    return cache.format() if cache is not None else ""
