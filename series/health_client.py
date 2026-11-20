"""Screen-side cache. Tk calls only frame() and snapshot(): bounded queue/memory."""

from __future__ import annotations
import collections
import json
import math
import os
import queue
import sqlite3
import statistics
import threading
import time
import uuid

from local_health import DB, FRAME_DB, ROOT, ro_db


class HealthClient:
    def __init__(self):
        self.queue = queue.Queue(maxsize=120)
        self.cached = {"state": "unknown", "text": "", "observed": 0}
        self.run_id = uuid.uuid4().hex
        self.stop = threading.Event()
        self.dropped = 0
        self.thread = threading.Thread(
            target=self._worker, name="screen-health-cache", daemon=True
        )
        self.thread.start()

    def frame(self, scene, size, epoch, started, rendered, spacing, excess):
        try:
            self.queue.put_nowait(
                (scene, tuple(size), epoch, started, rendered, spacing, excess)
            )
        except queue.Full:
            self.dropped += 1

    def snapshot(self):
        value = self.cached
        observed = value.get("observed") if isinstance(value, dict) else None
        if (
            type(observed) not in (int, float)
            or not math.isfinite(observed)
            or not 0 <= time.time() - observed <= 25
        ):
            return {
                "state": "unknown",
                "text": "Наблюдение: няма свежи данни.",
                "observed": observed,
                "cpu": None,
                "memory": None,
                "volumes": [],
                "temperatures": [],
                "indicator_states": {},
            }
        return value

    def details_snapshot(self):
        # Historical detail stays available; details_text labels stale timestamps.
        return self.cached if isinstance(self.cached, dict) else {}

    def close(self):
        self.stop.set()  # No join or IO in Tk.

    def _worker(self):
        created = None
        try:
            import psutil

            created = psutil.Process(os.getpid()).create_time()
        except Exception:
            pass
        conn = None
        samples = collections.deque(maxlen=120)
        key, last_dropped = None, 0
        try:
            while not self.stop.is_set():
                now = time.time()
                try:
                    if DB.is_file():
                        with ro_db(DB) as reader:
                            row = reader.execute(
                                "SELECT value FROM latest WHERE k='snapshot'"
                            ).fetchone()
                        if row:
                            value = json.loads(row["value"])
                            if isinstance(value, dict):
                                self.cached = value
                except (sqlite3.Error, OSError, ValueError, KeyError):
                    pass
                while True:
                    try:
                        item = self.queue.get_nowait()
                    except queue.Empty:
                        break
                    current_key = item[:3]
                    if current_key != key or samples and item[3] - samples[-1][3] > 2:
                        samples.clear()
                        key = current_key
                    samples.append(item)
                if samples and created is not None:
                    recent = [
                        s for s in samples if 0 <= time.perf_counter() - s[3] <= 3
                    ]
                    if len(recent) >= 20 and self.dropped == last_dropped:
                        payload = {
                            "run": self.run_id,
                            "scene": key[0],
                            "size": key[1],
                            "epoch": key[2],
                            "samples": len(recent),
                            "observed": now,
                            "window_start": now - (recent[-1][3] - recent[0][3]),
                            "render_ms": statistics.median(s[4] * 1000 for s in recent),
                            "spacing_ms": statistics.median(
                                s[5] * 1000 for s in recent
                            ),
                            "excess_ms": statistics.median(s[6] * 1000 for s in recent),
                            "coverage": 1.0,
                            "dropped": self.dropped,
                        }
                        try:
                            if conn is None:
                                ROOT.mkdir(parents=True, exist_ok=True)
                                conn = sqlite3.connect(FRAME_DB, timeout=0.25)
                                conn.execute("PRAGMA journal_mode=WAL")
                                conn.execute(
                                    "CREATE TABLE IF NOT EXISTS frames(pid INTEGER,created REAL,observed REAL,payload TEXT,PRIMARY KEY(pid,created))"
                                )
                            conn.execute(
                                "INSERT OR REPLACE INTO frames VALUES(?,?,?,?)",
                                (os.getpid(), created, now, json.dumps(payload)),
                            )
                            conn.execute(
                                "DELETE FROM frames WHERE observed<?", (now - 60,)
                            )
                            conn.execute(
                                "DELETE FROM frames WHERE rowid NOT IN (SELECT rowid FROM frames ORDER BY observed DESC LIMIT 8)"
                            )
                            conn.commit()
                        except (sqlite3.Error, OSError):
                            if conn:
                                conn.close()
                                conn = None
                last_dropped = self.dropped
                self.stop.wait(2.0)
        finally:
            if conn:
                conn.close()
