"""Optional local-only observer. Import performs no measurement or runtime write.

One history owner; a separate bounded frame mailbox; consumer-owned cursors.
No network, mail, model invocation, filesystem crawl, or driver installation.
"""

from __future__ import annotations
import collections
import contextlib
import ctypes
import dataclasses
import hashlib
import importlib.util
import json
import math
import os
import pathlib
import sqlite3
import statistics
import threading
import time

try:
    import archive_history
except ModuleNotFoundError as exc:
    if exc.name != "archive_history":
        raise
    archive_history = None

CADENCE = 10.0
ROOT = (
    pathlib.Path(os.environ.get("LOCALAPPDATA", str(pathlib.Path.home())))
    / "AlgorithmicArts"
    / "local-health"
)
DB = ROOT / "history.sqlite3"
FRAME_DB = ROOT / "frames.sqlite3"
CONTEXT_DB = archive_history.CONTEXT_DB if archive_history else None
SENSOR_FILE = pathlib.Path(__file__).with_name("noadmin_temperature_sources.py")
# Git checkouts can use LF or CRLF. Verify and execute exactly the normalized source.
SENSOR_SHA256 = "a8d6369a99967ed89cfd90ada7a92d004b8d231953cc5a07ff65ffb47a5237c4"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def finite(value):
    return isinstance(value, (float, int)) and math.isfinite(value)


@dataclasses.dataclass(frozen=True)
class Fact:
    proposition: str
    component: str
    unit: str
    window: str
    truth: str  # true / false / unknown / conflicting
    observed: float
    evidence: tuple[str, ...]
    lineage: tuple[str, ...]
    coverage: float = 1.0

    def known(self, now):
        return (
            self.truth in ("true", "false")
            and 0 <= now - self.observed <= 25
            and self.coverage >= 0.8
        )


def logical(a, b, kind, now, *, independent=False):
    """XOR compares one proposition; AND/implication require an explicit rule."""
    aligned = (a.component, a.unit, a.window) == (b.component, b.unit, b.window)
    if aligned and "conflicting" in (a.truth, b.truth):
        return "conflicting"
    if not aligned or not a.known(now) or not b.known(now):
        return "unknown"
    av, bv = a.truth == "true", b.truth == "true"
    if kind == "xor":
        return (
            "unknown"
            if a.proposition != b.proposition
            else ("true" if av != bv else "false")
        )
    if kind == "forbidden_and":
        return "true" if av and bv else "false"
    if kind == "implication_break":
        return "true" if av and not bv else "false"
    if kind == "corroboration":
        separate = not set(a.lineage).intersection(b.lineage)
        return "true" if av and bv and independent and separate else "false"
    raise ValueError("undeclared operator")


class Hypotheses:
    def __init__(self):
        self.by_key = collections.OrderedDict()
        self.seen = collections.OrderedDict()

    def record(self, fact):
        key = (fact.proposition, fact.component, fact.unit, fact.window)
        if any(eid in self.seen for eid in fact.evidence):
            return self.by_key.get(key)
        for eid in fact.evidence:
            self.seen[eid] = fact.observed
        old = self.by_key.get(key)
        if old and (
            old.truth == "conflicting"
            or old.truth in ("true", "false")
            and fact.truth in ("true", "false")
            and old.truth != fact.truth
        ):
            fact = dataclasses.replace(
                fact,
                truth="conflicting",
                evidence=tuple(dict.fromkeys(old.evidence + fact.evidence)),
                lineage=tuple(dict.fromkeys(old.lineage + fact.lineage)),
            )
        self.by_key[key] = fact
        self.by_key.move_to_end(key)
        while len(self.by_key) > 256:
            self.by_key.popitem(last=False)
        while len(self.seen) > 2048:
            self.seen.popitem(last=False)
        return fact


class Baseline:
    """Previous baseline only; anomaly samples do not immediately train it."""

    def __init__(self, floor, tau=300):
        self.values = collections.deque(maxlen=120)
        self.floor, self.tau, self.ewma, self.last = floor, tau, None, None

    def score(self, value, mono):
        if not finite(value):
            return None
        if self.last is not None and mono - self.last > 25:
            self.values.clear()
            self.ewma = None
        score = None
        if len(self.values) >= 6:
            median = statistics.median(self.values)
            mad = statistics.median(abs(v - median) for v in self.values)
            scale = max(self.floor, 1.4826 * mad)
            center = (median + self.ewma) / 2
            score = max(0.0, min(100.0, 25.0 * (value - center) / scale))
        if score is None or score < 50:
            delta = CADENCE if self.last is None else max(0.001, mono - self.last)
            alpha = 1 - math.exp(-delta / self.tau)
            self.ewma = (
                value if self.ewma is None else self.ewma + alpha * (value - self.ewma)
            )
            self.values.append(value)
        self.last = mono
        return score


@contextlib.contextmanager
def ro_db(path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def volume_identity(label, total):
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = kernel.GetVolumeNameForVolumeMountPointW
    fn.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    fn.restype = ctypes.c_int
    buf = ctypes.create_unicode_buffer(1024)
    if not fn(label, buf, len(buf)):
        return None
    # Letter is a label; capacity changes open another segment.
    return digest([buf.value, int(total)])[:24]


class History:
    def __init__(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(DB, timeout=1)
        self.archive = (
            archive_history.load_archive_history()
            if archive_history
            else {"status": "unavailable", "forecast_eligible": False}
        )
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript("""
          CREATE TABLE IF NOT EXISTS latest(k TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS buckets(kind TEXT, component TEXT, start INTEGER,
            payload TEXT NOT NULL, PRIMARY KEY(kind,component,start));
          CREATE INDEX IF NOT EXISTS bucket_age ON buckets(kind,start);
          CREATE TABLE IF NOT EXISTS incidents(seq INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id TEXT NOT NULL, observed REAL NOT NULL, domain TEXT NOT NULL,
            severity INTEGER NOT NULL, summary TEXT NOT NULL, evidence TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS incident_time ON incidents(observed);
          CREATE TABLE IF NOT EXISTS incident_state(k TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        if archive_history:
            self.conn.execute(
                "INSERT OR IGNORE INTO latest VALUES(?,?)",
                (
                    "user_estimate",
                    json.dumps(archive_history.USER_ESTIMATE, ensure_ascii=False),
                ),
            )
        self.conn.commit()
        estimate = self.conn.execute(
            "SELECT value FROM latest WHERE k='user_estimate'"
        ).fetchone()
        self.user_estimate = json.loads(estimate[0]) if estimate else None

    def _bucket(self, kind, component, start, child_key, child):
        row = self.conn.execute(
            "SELECT payload FROM buckets WHERE kind=? AND component=? AND start=?",
            (kind, component, start),
        ).fetchone()
        data = json.loads(row[0]) if row else {"children": {}}
        data["children"][str(child_key)] = child
        items = list(data["children"].values())
        data.update(
            n=sum(x["n"] for x in items),
            min_free=min(x["min_free"] for x in items),
            median_free=statistics.median(x["median_free"] for x in items),
            last_free=items[-1]["last_free"],
            label=child["label"],
            total=child["total"],
            last_observed=child["last_observed"],
            worst=max(x["worst"] for x in items),
            median_method="median_of_lower_bucket_representatives",
        )
        self.conn.execute(
            "INSERT OR REPLACE INTO buckets VALUES(?,?,?,?)",
            (kind, component, start, json.dumps(data, separators=(",", ":"))),
        )
        return {k: v for k, v in data.items() if k != "children"}

    def volume(self, value, now, state):
        component, minute = value["segment"], int(now // 60) * 60
        child = {
            "n": 1,
            "min_free": value["free"],
            "median_free": value["free"],
            "last_free": value["free"],
            "label": value["label"],
            "total": value["total"],
            "last_observed": now,
            "worst": state,
        }
        minute_summary = self._bucket(
            "minute", component, minute, int(now // CADENCE), child
        )
        hour = int(now // 3600) * 3600
        hour_summary = self._bucket("hour", component, hour, minute, minute_summary)
        self._bucket("day", component, int(now // 86400) * 86400, hour, hour_summary)

    def forecast(self, value, now):
        current_hour = int(now // 3600) * 3600
        rows = self.conn.execute(
            "SELECT start,payload FROM buckets WHERE kind='hour' AND component=? AND start<? ORDER BY start DESC LIMIT 72",
            (value["segment"], current_hour),
        ).fetchall()
        points = sorted((start, json.loads(payload)) for start, payload in rows)
        points = [
            (start, p["last_free"])
            for start, p in points
            if p["n"] * CADENCE / 3600 >= 0.6
        ]
        # A weekend can separate valid workday readings. A longer outage starts
        # a new series, even when all the old readings are still on disk.
        newer_hour = current_hour
        for index in range(len(points) - 1, -1, -1):
            hour = points[index][0]
            if newer_hour - hour > 72 * 3600:
                points = points[index + 1 :]
                break
            newer_hour = hour
        coverage = {
            "covered_hours": len(points),
            "span_hours": (points[-1][0] - points[0][0]) / 3600
            if len(points) > 1
            else 0.0,
            "first_hour_utc": points[0][0] if points else None,
            "latest_hour_utc": points[-1][0] if points else None,
        }
        if len(points) < 36 or points[-1][0] - points[0][0] < 48 * 3600:
            return {"status": "insufficient_measured_history", **coverage}
        slopes = [
            (b[1] - a[1]) / (b[0] - a[0]) * 86400
            for i, a in enumerate(points)
            for b in points[i + 1 :]
            if b[0] - a[0] >= 6 * 3600
        ]
        slope = statistics.median(slopes)
        scatter = statistics.median(abs(s - slope) for s in slopes)
        burn_low, burn_high = (
            max(0.0, -slope - 1.4826 * scatter),
            max(0.0, -slope + 1.4826 * scatter),
        )
        headroom = max(0, value["free"] - max(5 * 2**30, value["total"] * 0.05))
        return {
            "status": "measured",
            **coverage,
            "net_bytes_per_day": slope,
            "days_low": headroom / burn_high if burn_high > 0 else None,
            "days_high": headroom / burn_low if burn_low > 0 else None,
            "conditional": "observed net consumption continues; not causal",
            "range_method": "Theil-Sen pair slopes and MAD dispersion; not confidence interval",
        }

    def publish(self, snapshot):
        self.conn.execute(
            "INSERT OR REPLACE INTO latest VALUES(?,?)",
            ("snapshot", json.dumps(snapshot, ensure_ascii=False)),
        )
        now = snapshot["observed"]
        for kind, age in (
            ("minute", 72 * 3600),
            ("hour", 120 * 86400),
            ("day", 365 * 86400),
        ):
            self.conn.execute(
                "DELETE FROM buckets WHERE kind=? AND start<?", (kind, now - age)
            )
        self.conn.execute("DELETE FROM incidents WHERE observed<?", (now - 30 * 86400,))
        self.conn.execute(
            "DELETE FROM incidents WHERE seq NOT IN (SELECT seq FROM incidents ORDER BY seq DESC LIMIT 2048)"
        )
        self.conn.execute(
            "DELETE FROM incident_state WHERE k NOT IN (SELECT k FROM incident_state ORDER BY rowid DESC LIMIT 64)"
        )
        self.conn.commit()
        text = (
            "# Local health\n\n"
            + snapshot["text"]
            + "\n\nObserved: "
            + str(now)
            + "; collector progress="
            + str(snapshot["progress"])
            + ".\n"
        )
        temporary = ROOT / "LOCAL_HEALTH_CONTEXT.tmp"
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(ROOT / "LOCAL_HEALTH_CONTEXT.md")

    def incident(self, key, domain, severity, summary, evidence, now):
        row = self.conn.execute(
            "SELECT value FROM incident_state WHERE k=?", (key,)
        ).fetchone()
        old = json.loads(row[0]) if row else {}
        if now - old.get("last", 0) < 900 or severity <= old.get("severity", -1):
            return
        incident_id = old.get("incident_id", digest([key, now])[:20])
        self.conn.execute(
            "INSERT INTO incidents(incident_id,observed,domain,severity,summary,evidence) VALUES(?,?,?,?,?,?)",
            (
                incident_id,
                now,
                domain,
                severity,
                summary,
                json.dumps(evidence, ensure_ascii=False),
            ),
        )
        self.conn.execute(
            "INSERT OR REPLACE INTO incident_state VALUES(?,?)",
            (
                key,
                json.dumps(
                    {"last": now, "severity": severity, "incident_id": incident_id}
                ),
            ),
        )
        self.conn.commit()
        self._context_event(incident_id, domain, summary, now)

    def resolve(self, key):
        self.conn.execute("DELETE FROM incident_state WHERE k=?", (key,))

    @staticmethod
    def _context_event(incident_id, domain, summary, now):
        # Existing event schema only; never invoke remote/mail/debate adapters.
        if CONTEXT_DB is None or not CONTEXT_DB.is_file():
            return
        try:
            with sqlite3.connect(CONTEXT_DB, timeout=0.25) as conn:
                ref = json.dumps(
                    {"incident_id": incident_id, "domain": domain}, ensure_ascii=False
                )
                stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
                conn.execute(
                    "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,NULL)",
                    (
                        digest(["local_performance", incident_id, summary]),
                        "local_performance",
                        stamp,
                        ref,
                        summary[:350],
                    ),
                )
        except sqlite3.Error:
            pass  # Alarm persistence is independent of context-event delivery.


class Observer:
    def __init__(self):
        try:
            import psutil
        except ImportError:
            psutil = None
        self.ps = psutil
        self.history = History()
        self.hypotheses = Hypotheses()
        self.baselines, self.processes, self.io_previous, self.streaks = {}, {}, {}, {}
        self.progress, self.last_mono = 0, None
        self.sensor_module, self.sensors, self.sensor_discovered = None, [], 0
        if self.ps:
            self.ps.cpu_percent(interval=None)  # First delta is discarded.

    def baseline(self, key, floor):
        if key not in self.baselines:
            if len(self.baselines) >= 64:
                self.baselines.pop(next(iter(self.baselines)))
            self.baselines[key] = Baseline(floor)
        return self.baselines[key]

    def temperatures(self, now):
        try:
            if self.sensor_module is None and os.name == "nt" and SENSOR_FILE.is_file():
                source = SENSOR_FILE.read_bytes().replace(b"\r\n", b"\n")
                if hashlib.sha256(source).hexdigest() != SENSOR_SHA256:
                    return [], {}
                spec = importlib.util.spec_from_file_location(
                    "_existing_health_ssd_reader", SENSOR_FILE
                )
                module = importlib.util.module_from_spec(spec)
                exec(compile(source, str(SENSOR_FILE), "exec"), module.__dict__)
                self.sensor_module = module
            if self.sensor_module is None:
                return [], {}
            if now - self.sensor_discovered >= 300:
                self.sensors = self.sensor_module.discover(max_disks=16)
                self.sensor_discovered = now
            mapping = self.sensor_module._letters_by_disk()
            readings = []
            for sensor in self.sensors:
                try:
                    readings.append(
                        {
                            "physical": f"PhysicalDrive{sensor.number}",
                            "source_id": sensor.source_id,
                            "celsius": sensor.read(),
                            "role": sensor.role,
                            "observed": now,
                        }
                    )
                except (OSError, ValueError):
                    pass
            return readings, {
                letter + "\\": f"PhysicalDrive{number}"
                for number, letters in mapping.items()
                for letter in letters
            }
        except Exception:
            return [], {}

    def process_sample(self):
        current, contributors = {}, []
        count = self.ps.cpu_count() or 1
        for proc in self.ps.process_iter(
            ["pid", "ppid", "name", "create_time", "cpu_times", "memory_info"]
        ):
            if proc.pid == 0:
                continue
            try:
                info, stamp = proc.info, time.monotonic()
                cpu = info["cpu_times"].user + info["cpu_times"].system
                key = (proc.pid, info["create_time"])
                current[key] = (cpu, stamp)
                prior = self.processes.get(key)
                if prior and 0 < stamp - prior[1] <= 25:
                    value = max(
                        0.0,
                        min(100.0, (cpu - prior[0]) / (stamp - prior[1]) / count * 100),
                    )
                    contributors.append(
                        {
                            "pid": proc.pid,
                            "created": info["create_time"],
                            "parent": info["ppid"],
                            "name": info["name"],
                            "cpu_machine_percent": value,
                            "rss": info["memory_info"].rss,
                            "kind": "attribution_only",
                        }
                    )
            except (
                self.ps.NoSuchProcess,
                self.ps.AccessDenied,
                TypeError,
                AttributeError,
            ):
                continue
        self.processes = current
        return sorted(contributors, key=lambda item: -item["cpu_machine_percent"])[:5]

    def frames(self, now):
        if not FRAME_DB.is_file() or not self.ps:
            return None
        try:
            with ro_db(FRAME_DB) as conn:
                row = conn.execute(
                    "SELECT pid,created,payload FROM frames ORDER BY observed DESC LIMIT 1"
                ).fetchone()
            if not row:
                return None
            value = json.loads(row["payload"])
            if (
                not 0 <= now - value["observed"] <= 5
                or value["samples"] < 20
                or value["window_start"] < now - 12
                or value.get("coverage", 0) < 0.8
            ):
                return None
            if abs(self.ps.Process(row["pid"]).create_time() - row["created"]) > 0.01:
                return None
            return value
        except (sqlite3.Error, ValueError, KeyError, self.ps.Error):
            return None

    def sustained(self, key, truth, gap):
        if key not in self.streaks and len(self.streaks) >= 64:
            self.streaks.pop(next(iter(self.streaks)))
        state = self.streaks.setdefault(key, {"bad": 0, "good": 0, "active": False})
        if gap or truth in ("unknown", "conflicting"):
            state["bad"] = state["good"] = 0
            return "unknown"
        if truth == "true":
            state["bad"] += 1
            state["good"] = 0
            if state["bad"] >= 3:
                state["active"] = True
        else:
            state["good"] += 1
            state["bad"] = 0
            if state["good"] >= 6:
                state["active"] = False
                self.history.resolve(key)
        return "true" if state["active"] else "false"

    def sample(self):
        started, now = time.monotonic(), time.time()
        gap = self.last_mono is None or started - self.last_mono > 25
        self.last_mono = started
        self.progress += 1
        snapshot = {
            "observed": now,
            "progress": self.progress,
            "cadence_seconds": CADENCE,
            "cpu": None,
            "memory": None,
            "volumes": [],
            "temperatures": [],
            "indicator_states": {},
            "contributors": [],
            "state": "unknown",
            "hypotheses": [],
            "archive_storage_history": self.history.archive,
            "user_estimate": self.history.user_estimate,
        }
        if self.ps is None:
            snapshot["text"] = "Локални показатели: unknown (psutil не е наличен)."
            self.history.publish(snapshot)
            return
        cpu = None if gap else self.ps.cpu_percent(interval=None)
        if gap:
            self.ps.cpu_percent(interval=None)
        memory = self.ps.virtual_memory()
        snapshot.update(
            cpu=cpu,
            memory={
                "percent": memory.percent,
                "available": memory.available,
                "total": memory.total,
            },
            contributors=self.process_sample(),
        )
        readings, physical_by_volume = self.temperatures(now)
        snapshot["temperatures"] = readings
        frame, frame_score = self.frames(now), None
        if frame:
            key = (
                "frame",
                frame["run"],
                frame["epoch"],
                frame["scene"],
                tuple(frame["size"]),
            )
            render_score = self.baseline(key, 3.0).score(frame["render_ms"], started)
            lag_score = self.baseline(("lag",) + key[1:], 5.0).score(
                frame["excess_ms"], started
            )
            scores = [v for v in (render_score, lag_score) if v is not None]
            frame_score = max(scores) if scores else None
        window = str(int(now // CADENCE))
        symptom = Fact(
            "ui_slow",
            "machine",
            "condition",
            window,
            "unknown"
            if frame_score is None
            else ("true" if frame_score >= 50 else "false"),
            now,
            (digest(["frame", frame]),),
            ("frame-timing",),
        )
        levels = []
        cpu_score = self.baseline(("cpu",), 5.0).score(cpu, started)
        for domain, known, bad, detail, group in (
            (
                "cpu",
                cpu is not None,
                cpu is not None
                and (
                    cpu >= 90 or cpu >= 50 and cpu_score is not None and cpu_score >= 75
                ),
                f"CPU {cpu:.0f}%" if cpu is not None else "CPU unknown",
                "system-cpu",
            ),
            (
                "memory",
                True,
                memory.available / memory.total <= 0.10,
                f"Достъпна RAM {memory.available / 2**30:.1f} GiB",
                "system-memory",
            ),
        ):
            pressure = Fact(
                domain + "_pressure",
                "machine",
                "condition",
                window,
                "unknown" if not known else ("true" if bad else "false"),
                now,
                (digest([domain, window, detail]),),
                (group,),
            )
            self.hypotheses.record(pressure)
            self.hypotheses.record(symptom)
            truth = logical(pressure, symptom, "corroboration", now, independent=True)
            active = self.sustained(domain, truth, gap)
            level = 2 if active == "true" else (1 if bad else 0)
            levels.append(level)
            snapshot["indicator_states"][domain] = level if known else None
            if active == "true":
                self.history.incident(
                    domain,
                    domain,
                    75,
                    detail + "; наблюдавано забавяне на графиката.",
                    [dataclasses.asdict(pressure), dataclasses.asdict(symptom)],
                    now,
                )
        io_witness = {}
        for physical, counter in (self.ps.disk_io_counters(perdisk=True) or {}).items():
            # Accept exact physical identity; unproved native naming is not guessed.
            if not physical.startswith("PhysicalDrive") or not physical[13:].isdigit():
                continue
            previous = self.io_previous.get(physical)
            self.io_previous[physical] = (counter, started)
            if (
                previous
                and 0 < started - previous[1] <= 25
                and counter.write_bytes >= previous[0].write_bytes
            ):
                operations = (
                    counter.read_count
                    + counter.write_count
                    - previous[0].read_count
                    - previous[0].write_count
                )
                duration = (
                    counter.read_time
                    + counter.write_time
                    - previous[0].read_time
                    - previous[0].write_time
                )
                io_witness[physical] = {
                    "write_bytes_per_s": (counter.write_bytes - previous[0].write_bytes)
                    / (started - previous[1]),
                    "latency_ms": duration / operations
                    if operations > 0 and duration >= 0
                    else None,
                    "observed": now,
                }
        for label in ("C:\\", "D:\\"):
            try:
                usage = self.ps.disk_usage(label)
                segment = volume_identity(label, usage.total)
                if segment is None:
                    continue
                value = {
                    "label": label[:2],
                    "segment": segment,
                    "total": usage.total,
                    "free": usage.free,
                    "physical": physical_by_volume.get(label),
                    "observed": now,
                }
                forecast = self.history.forecast(value, now)
                value["forecast"] = forecast
                low = usage.free < max(5 * 2**30, usage.total * 0.05)
                io = io_witness.get(value["physical"])
                trend = forecast["status"] == "measured" and forecast[
                    "net_bytes_per_day"
                ] < -(2**30)
                eligible = (
                    trend
                    and io is not None
                    and io["write_bytes_per_s"] > 1024
                    and forecast.get("days_low") is not None
                    and forecast["days_low"] <= 7
                )
                key = "storage:" + segment
                active = self.sustained(
                    key,
                    "true"
                    if eligible
                    else (
                        "false"
                        if io is not None and forecast["status"] == "measured"
                        else "unknown"
                    ),
                    gap,
                )
                state = 2 if active == "true" else (1 if low or trend else 0)
                value["state"] = state
                self.history.volume(value, now, state)
                snapshot["volumes"].append(value)
                levels.append(state)
                if active == "true":
                    self.history.incident(
                        key,
                        "storage",
                        80,
                        f"{label[:2]}: измерено устойчиво намаляване; {usage.free / 2**30:.1f} GiB свободни, кратък условен хоризонт.",
                        {
                            "volume": value,
                            "same_device_io": io,
                            "attribution": "unknown",
                        },
                        now,
                    )
            except (OSError, self.ps.Error):
                continue
        for value in readings:
            io = io_witness.get(value["physical"])
            score = self.baseline(("thermal", value["source_id"]), 2.0).score(
                value["celsius"], started
            )
            hot = value["celsius"] >= 70 and score is not None and score >= 50
            eligible = (
                hot
                and io is not None
                and io["latency_ms"] is not None
                and io["latency_ms"] >= 20
            )
            key = "thermal:" + value["source_id"]
            active = self.sustained(
                key,
                "true"
                if eligible
                else ("false" if io is not None and score is not None else "unknown"),
                gap,
            )
            level = 2 if active == "true" else (1 if hot else 0)
            levels.append(level)
            value["state"] = level
            if active == "true":
                self.history.incident(
                    key,
                    "thermal",
                    80,
                    f"{value['role']}: {value['celsius']:.1f}°C и наблюдавана IO latency на същия диск.",
                    {"sensor": value, "same_device_io": io, "attribution": "unknown"},
                    now,
                )
        snapshot["state"] = ("normal", "observation", "alarm")[max(levels, default=0)]
        snapshot["hypotheses"] = [
            dataclasses.asdict(f)
            for f in self.hypotheses.by_key.values()
            if f.window == window
        ]
        text = f"CPU {'?' if cpu is None else format(cpu, '.0f') + '%'}   RAM {memory.percent:.0f}%"
        for value in snapshot["volumes"]:
            forecast = value["forecast"]
            horizon = (
                f"серия {forecast['covered_hours']} ч / {forecast['span_hours']:.0f} ч обхват; "
                "прогноза чака 36 ч / 48 ч обхват"
            )
            if forecast["status"] == "measured":
                lo, hi = forecast["days_low"], forecast["days_high"]
                horizon = (
                    f"условно ≥{lo:.0f} дни"
                    if lo is not None and hi is None
                    else f"условно {lo:.0f}–{hi:.0f} дни"
                    if lo is not None
                    else "няма устойчиво намаляване"
                )
            text += f"\n{value['label']} {value['free'] / 2**30:.0f} GiB · {horizon}"
        archive = self.history.archive
        if archive["status"] == "available":
            text += (
                f"\nАрхив C: {archive['session_count']} сесии / {archive['span_days_logged']:.0f} дни · "
                f"{archive['first_date_label']}–{archive['latest_date_label']} · последно {archive['latest_date_label']}"
            )
            text += "\n" + archive["quality"]
        else:
            text += "\nАрхив C: няма прочетен източник."
        estimate = self.history.user_estimate
        if isinstance(estimate, dict) and estimate.get("measured_history") is False:
            text += f"\nЗаявено {estimate.get('from', '?')} → {estimate.get('to', '?')}: потребителска оценка, не измерване."
        if readings:
            text += "\n" + " · ".join(
                f"{v['role']} {v['celsius']:.1f}°C" for v in readings
            )
        snapshot["text"] = text
        self.history.publish(snapshot)


def _mutex():
    if os.name != "nt":
        raise RuntimeError("Windows ownership mutex required")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(
        None, False, "Local\\AlgorithmicArtsLocalHealth_20261007"
    )
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)
        return None
    return handle


def run(stop=None):
    stop = stop or threading.Event()
    # A resident logon observer and a running saver can overlap. When the
    # owner closes, the remaining process resumes collection on its next check.
    while not stop.is_set():
        handle = _mutex()
        if handle is not None:
            break
        stop.wait(CADENCE)
    else:
        return
    observer = None
    try:
        observer = Observer()
        while not stop.is_set():
            began = time.monotonic()
            try:
                observer.sample()
            except Exception as exc:
                # Visibly unknown; never manufacture a healthy zero.
                observer.history.publish(
                    {
                        "observed": time.time(),
                        "progress": observer.progress,
                        "state": "unknown",
                        "text": "Локално наблюдение: unknown ("
                        + type(exc).__name__
                        + ").",
                    }
                )
            stop.wait(max(0.05, CADENCE - (time.monotonic() - began)))
    finally:
        if observer is not None:
            observer.history.conn.close()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)


def start_observer():
    stop = threading.Event()
    thread = threading.Thread(
        target=run, args=(stop,), name="local-health-observer", daemon=True
    )
    thread.start()
    return stop, thread


if __name__ == "__main__":
    run()
