"""Small native Tk overlay. No sensor, history, filesystem, or network work."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
import tkinter.font as tkfont


PULSE_SECONDS = 0.125
RED, BLACK = "#ff0000", "#000000"
AMBER = "#996600"


@dataclass(frozen=True)
class Indicator:
    key: str
    name: str
    value: str
    state: str


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def state(level, known=True):
    if not known or type(level) is not int or level not in (0, 1, 2):
        return "UNKNOWN"
    return ("NORMAL", "OBSERVATION", "DANGER")[level]


def indicators(snapshot, *, show_capacity=False):
    """Use each producer's typed level; global state and prose never classify rows."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    levels = snapshot.get("indicator_states", {})
    levels = levels if isinstance(levels, dict) else {}
    cpu = number(snapshot.get("cpu"))
    memory = snapshot.get("memory")
    ram = number(memory.get("percent")) if isinstance(memory, dict) else None
    ram_display = "?" if ram is None else f"{ram:.0f}%"
    if show_capacity and isinstance(memory, dict):
        total = number(memory.get("total"))
        available = number(memory.get("available"))
        if ram is not None and total and available is not None:
            ram_display = f"{(total - available) / 2**30:.1f}/{total / 2**30:.1f} GiB ({ram:.0f}%)"
    rows = [
        Indicator(
            "cpu",
            "CPU",
            "?" if cpu is None else f"{cpu:.0f}%",
            state(levels.get("cpu"), cpu is not None),
        ),
        Indicator(
            "memory",
            "RAM",
            ram_display,
            state(levels.get("memory"), ram is not None),
        ),
    ]
    volumes = snapshot.get("volumes", [])
    volumes = volumes if isinstance(volumes, list) else []
    labels = (
        [v["label"] for v in volumes if isinstance(v, dict) and v.get("label")]
        if show_capacity
        else ("C:", "D:")
    )
    for label in labels:
        volume = next(
            (v for v in volumes if isinstance(v, dict) and v.get("label") == label), {}
        )
        free = number(volume.get("free"))
        total = number(volume.get("total"))
        volume_display = "?" if free is None else f"{free / 2**30:.0f} GiB"
        if show_capacity and free is not None and total:
            volume_display = f"{free / 2**30:.1f}/{total / 2**30:.1f} GiB своб."
        rows.append(
            Indicator(
                "volume:" + label,
                label,
                volume_display,
                state(volume.get("state"), free is not None),
            )
        )
    temperatures = snapshot.get("temperatures", [])
    temperatures = temperatures if isinstance(temperatures, list) else []
    for index, sensor in enumerate(temperatures):
        if not isinstance(sensor, dict):
            continue
        value = number(sensor.get("celsius"))
        name = sensor.get("role")
        name = name if isinstance(name, str) and name else "Температура"
        key = sensor.get("source_id")
        key = key if isinstance(key, str) and key else str(index)
        rows.append(
            Indicator(
                "thermal:" + key,
                name,
                "?" if value is None else f"{value:.0f} °C",
                state(sensor.get("state"), value is not None),
            )
        )
    # Native inventory on this workstation maps C: and D: to separate SSDs.
    # A missing measurement stays unknown; never copy the other drive temperature.
    if show_capacity:
        if snapshot.get("alerts_ready") is False:
            rows.append(
                Indicator("alerts", "Аларми", "няма текуща оценка", "OBSERVATION")
            )
        if not temperatures:
            rows.append(
                Indicator("thermal:unknown", "Температура", "няма данни", "UNKNOWN")
            )
        return rows
    for role in ("SSD C:", "SSD D:"):
        if not any(row.name == role for row in rows):
            rows.append(Indicator("thermal:unknown:" + role, role, "?", "UNKNOWN"))
    return rows


def details_text(snapshot, scene, now):
    """Existing archive/forecast prose and hypotheses are available on demand."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    observed = number(snapshot.get("observed"))
    try:
        when = (
            datetime.fromtimestamp(observed).strftime("%d.%m.%Y %H:%M:%S")
            if observed is not None and observed > 0
            else "неизвестно"
        )
    except (OverflowError, OSError, ValueError):
        when = "неизвестно"
    freshness = (
        "актуални"
        if observed is not None and 0 <= now - observed <= 25
        else "няма свежи данни"
    )
    lines = [f"Анимация: {scene}", f"Последно наблюдение: {when} · {freshness}", ""]
    original = snapshot.get("text")
    lines.append(
        original
        if isinstance(original, str) and original
        else "Няма събрани подробности."
    )
    hypotheses = snapshot.get("hypotheses", [])
    labels = {
        "cpu_pressure": "Натоварване CPU",
        "memory_pressure": "Натоварване RAM",
        "ui_slow": "Забавяне на анимацията",
    }
    truths = {
        "true": "да",
        "false": "не",
        "unknown": "неизвестно",
        "conflicting": "противоречиви данни",
    }
    if isinstance(hypotheses, list) and hypotheses:
        lines.extend(["", "Текущ анализ:"])
        for fact in hypotheses:
            if isinstance(fact, dict):
                proposition = fact.get("proposition", "Показател")
                lines.append(
                    f"{labels.get(proposition, proposition)}: {truths.get(fact.get('truth'), 'неизвестно')}"
                )
    return "\n".join(lines)


class CompactOverlay:
    """Pooled name/value cells; only their own DANGER background can pulse."""

    show_capacity = False

    def __init__(self, canvas, width, height):
        self.canvas = canvas
        self.width, self.height = max(1, width), max(1, height)
        self.top_offset = 14
        self.rows, self.items, self.backgrounds = [], [], []
        self.font = tkfont.Font(root=canvas, family="Consolas", size=12, weight="bold")
        self.set_snapshot({})

    def set_snapshot(self, snapshot):
        rows = indicators(snapshot, show_capacity=self.show_capacity)
        if rows == self.rows:
            return
        self.rows = rows
        while len(self.items) < len(rows):
            background = self.canvas.create_rectangle(
                0, 0, 0, 0, fill="", outline="", tags=("compact_metrics",)
            )
            name = self.canvas.create_text(
                0,
                0,
                text="",
                fill="#ffffff",
                anchor="w",
                font=self.font,
                tags=("compact_metrics",),
            )
            value = self.canvas.create_text(
                0,
                0,
                text="",
                fill="#ffffff",
                anchor="e",
                font=self.font,
                tags=("compact_metrics",),
            )
            self.items.append((background, name, value))
            self.backgrounds.append(None)
        self.resize(self.width, self.height, self.top_offset)

    def _shorten(self, text, limit):
        if self.font.measure(text) <= limit:
            return text
        while text and self.font.measure(text + "…") > limit:
            text = text[:-1]
        return text + "…" if text else "…"

    def resize(self, width, height, top_offset=14):
        self.width, self.height = max(1, width), max(1, height)
        self.top_offset = max(14, top_offset)
        available_width = max(1, self.width - 28)
        available_height = max(1, min(260, self.height - self.top_offset - 14))
        max_rows = max(1, int(available_height // 26))
        preferred_width = 340 if self.show_capacity else 220
        max_columns = max(1, int((available_width + 12) // (preferred_width + 12)))
        columns = min(max_columns, max(1, math.ceil(len(self.rows) / max_rows)))
        per_column = max(1, math.ceil(len(self.rows) / columns))
        row_height = min(26, available_height / per_column)
        cell_width = min(
            preferred_width, (available_width - (columns - 1) * 12) / columns
        )
        self.font.configure(size=max(7, min(12, int(row_height / 2))))
        for index, (background, name, value) in enumerate(self.items):
            if index >= len(self.rows):
                for item in (background, name, value):
                    self.canvas.itemconfigure(item, state="hidden")
                self.backgrounds[index] = None
                continue
            row = self.rows[index]
            column, within = divmod(index, per_column)
            left, top = (
                14 + column * (cell_width + 12),
                self.top_offset + within * row_height,
            )
            right, bottom = left + cell_width, top + row_height
            self.canvas.coords(background, left, top, right, bottom)
            self.canvas.coords(name, left + 6, (top + bottom) / 2)
            self.canvas.coords(value, right - 6, (top + bottom) / 2)
            self.canvas.itemconfigure(
                name,
                text=self._shorten(
                    row.name, max(1, cell_width - self.font.measure(row.value) - 24)
                ),
            )
            self.canvas.itemconfigure(value, text=row.value)
            for item in (background, name, value):
                self.canvas.itemconfigure(item, state="normal")
        self.canvas.tag_raise("compact_metrics")

    def paint(self, monotonic_time):
        phase = RED if int(monotonic_time / PULSE_SECONDS) % 2 == 0 else BLACK
        for index, row in enumerate(self.rows):
            fill = (
                phase
                if row.state == "DANGER"
                else (AMBER if row.state == "OBSERVATION" else "")
            )
            if self.backgrounds[index] != fill:
                self.canvas.itemconfigure(self.items[index][0], fill=fill)
                self.backgrounds[index] = fill
        self.canvas.tag_raise("compact_metrics")
