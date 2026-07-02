#!/usr/bin/env python3
# airflow_simulator.py
# Simulatore relativo di airflow per Fractal Define 7 XL con 9 ventole.
# Dipendenze: solo Python standard library + tkinter.
#
# Uso:
#   1) Tieni airflow_simulator.py e fan_config.ini nella stessa cartella.
#   2) Avvia: python airflow_simulator.py
#
# Nota:
#   Non è una simulazione CFD. Calcola pressione relativa usando RPM e coefficienti
#   "restriction" configurabili nel fan_config.ini.

from __future__ import annotations

import configparser
import itertools
import math
import os
import sys
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk, messagebox
from typing import Dict, List, Tuple


@dataclass
class Fan:
    name: str
    header: str
    position: str
    direction: str
    sources: List[str]
    curve: List[Tuple[float, float]]
    restriction: float
    kind: str = "fan"
    fixed_label: str = ""
    fixed_rpm: float = 0.0
    count_airflow: bool = True

    def source_temperature(self, temps: Dict[str, float]) -> float:
        if not self.sources:
            return 0.0
        return max(float(temps.get(src, 0.0)) for src in self.sources)

    def rpm(self, temps: Dict[str, float]) -> float:
        if self.kind == "pump":
            return self.fixed_rpm
        t = self.source_temperature(temps)
        points = sorted(self.curve, key=lambda x: x[0])
        if not points:
            return 0.0
        if t <= points[0][0]:
            return points[0][1]
        if t >= points[-1][0]:
            return points[-1][1]
        for (t0, r0), (t1, r1) in zip(points, points[1:]):
            if t0 <= t <= t1:
                if t1 == t0:
                    return r1
                ratio = (t - t0) / (t1 - t0)
                return r0 + ratio * (r1 - r0)
        return points[-1][1]


def parse_curve(value: str) -> List[Tuple[float, float]]:
    points: List[Tuple[float, float]] = []
    for chunk in value.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" not in chunk:
            raise ValueError(f"Curva non valida: {chunk!r}. Usa temp:rpm.")
        temp, rpm = chunk.split(":", 1)
        points.append((float(temp.strip()), float(rpm.strip())))
    return sorted(points, key=lambda x: x[0])


def parse_bool(value: str, default: bool = True) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "yes", "true", "on", "si", "sì"}


def load_config(path: str) -> tuple[Dict[str, float], List[Fan], Dict[str, str]]:
    cfg = configparser.ConfigParser()
    cfg.optionxform = str
    if not cfg.read(path, encoding="utf-8"):
        raise FileNotFoundError(f"Config non trovato: {path}")

    global_cfg = dict(cfg["GLOBAL"]) if cfg.has_section("GLOBAL") else {}
    sources: Dict[str, float] = {}
    if cfg.has_section("SOURCES"):
        for key, value in cfg["SOURCES"].items():
            sources[key.strip()] = float(value)

    fans: List[Fan] = []
    for section in cfg.sections():
        if section.startswith("FAN:"):
            name = section.split(":", 1)[1].strip()
            s = cfg[section]
            fan = Fan(
                name=name,
                header=s.get("header", "").strip(),
                position=s.get("position", "").strip(),
                direction=s.get("direction", "intake").strip().lower(),
                sources=[x.strip() for x in s.get("sources", "").split(",") if x.strip()],
                curve=parse_curve(s.get("curve", "")),
                restriction=float(s.get("restriction", "1.0")),
            )
            fans.append(fan)
        elif section.startswith("PUMP:"):
            name = section.split(":", 1)[1].strip()
            s = cfg[section]
            fan = Fan(
                name=name,
                header=s.get("header", "").strip(),
                position=s.get("position", "none").strip(),
                direction="none",
                sources=[],
                curve=[],
                restriction=0.0,
                kind="pump",
                fixed_label=s.get("fixed_label", "FULL SPEED").strip(),
                fixed_rpm=float(s.get("fixed_rpm", "0")),
                count_airflow=parse_bool(s.get("count_airflow", "no"), default=False),
            )
            fans.append(fan)

    return sources, fans, global_cfg


def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def default_config_path() -> str:
    if getattr(sys, "frozen", False):
        external_config = os.path.join(os.path.dirname(sys.executable), "fan_config.ini")
        if os.path.exists(external_config):
            return external_config
        return resource_path("fan_config.ini")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "fan_config.ini")


class AirflowApp(tk.Tk):
    def __init__(self, config_path: str):
        super().__init__()
        self.config_path = config_path
        self.source_defaults, self.fans, self.global_cfg = load_config(config_path)

        self.max_fan_rpm = float(self.global_cfg.get("max_fan_rpm", "1500"))
        self.title("Airflow simulator")
        self.geometry("1280x820")
        self.minsize(1180, 760)

        self.temp_vars: Dict[str, tk.DoubleVar] = {}
        self.temp_labels: Dict[str, ttk.Label] = {}
        self.canvas_items: List[int] = []
        self.arrow_phase = 0
        self.pressure_audit = self._audit_pressure_range()

        self._build_ui()
        self._maximize_window()
        self.after(0, self._maximize_window)
        self.after(80, self._animate)

    def _maximize_window(self):
        try:
            self.state("zoomed")
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def _build_ui(self):
        root = ttk.Frame(self, padding=8)
        root.pack(fill="both", expand=True)

        left = ttk.Frame(root)
        left.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(left, text="Temperature sources", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 6))

        for source, default in self.source_defaults.items():
            frame = ttk.Frame(left)
            frame.pack(fill="x", pady=4)
            var = tk.DoubleVar(value=default)
            self.temp_vars[source] = var

            label = ttk.Label(frame, text=f"{source}: {default:.0f}°C", width=24)
            label.pack(anchor="w")
            self.temp_labels[source] = label

            def make_cmd(v=var, lbl=label, src=source):
                def cmd(_):
                    lbl.configure(text=f"{src}: {v.get():.0f}°C")
                    self.draw()
                return cmd

            scale = ttk.Scale(frame, from_=20, to=90, orient="horizontal", variable=var, command=make_cmd())
            scale.pack(fill="x")

        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=(12, 8))
        ttk.Button(btns, text="Ricarica fan_config.ini", command=self.reload_config).pack(fill="x", pady=2)
        ttk.Button(btns, text="CPU stress preset", command=lambda: self.set_preset(cpu=75, vrm=55, mb=42, chipset=48)).pack(fill="x", pady=2)
        ttk.Button(btns, text="Gaming preset", command=lambda: self.set_preset(cpu=58, vrm=62, mb=45, chipset=54)).pack(fill="x", pady=2)
        ttk.Button(btns, text="Idle preset", command=lambda: self.set_preset(cpu=32, vrm=34, mb=30, chipset=34)).pack(fill="x", pady=2)

        right = ttk.Frame(root)
        right.pack(side="right", fill="both", expand=True)

        self.canvas = tk.Canvas(right, bg="white", width=890, height=690, highlightthickness=1, highlightbackground="#aaa")
        self.canvas.pack(fill="both", expand=True)

        self.draw()

    def set_preset(self, cpu: float, vrm: float, mb: float, chipset: float):
        mapping = {
            "CPU Package": cpu,
            "VRM": vrm,
            "MotherBoard": mb,
            "Chipset": chipset,
        }
        for src, value in mapping.items():
            if src in self.temp_vars:
                self.temp_vars[src].set(value)
        self._refresh_temp_labels()
        self.draw()

    def reload_config(self):
        try:
            current_temps = self.current_temps()
            self.source_defaults, self.fans, self.global_cfg = load_config(self.config_path)
            for src, default in self.source_defaults.items():
                if src in self.temp_vars:
                    self.temp_vars[src].set(current_temps.get(src, default))
            self.max_fan_rpm = float(self.global_cfg.get("max_fan_rpm", "1500"))
            self.pressure_audit = self._audit_pressure_range()
            self._refresh_temp_labels()
            self.draw()
        except Exception as exc:
            messagebox.showerror("Errore config", str(exc))

    def current_temps(self) -> Dict[str, float]:
        return {src: var.get() for src, var in self.temp_vars.items()}

    def fan_by_position(self) -> Dict[str, Fan]:
        return {fan.position: fan for fan in self.fans if fan.position and fan.position != "none"}

    def _refresh_temp_labels(self):
        for source, var in self.temp_vars.items():
            label = self.temp_labels.get(source)
            if label:
                label.configure(text=f"{source}: {var.get():.0f}°C")

    def _fan_layout(self) -> Dict[str, Tuple[int, int, str]]:
        return {
            "front_top": (807, 175, "vertical"),
            "front_mid": (807, 295, "vertical"),
            "front_bottom": (807, 415, "vertical"),
            "top_left": (350, 120, "horizontal"),
            "top_mid": (530, 120, "horizontal"),
            "top_right": (710, 120, "horizontal"),
            "bottom_left": (390, 530, "horizontal"),
            "bottom_right": (590, 530, "horizontal"),
            "rear": (230, 310, "vertical"),
        }

    def _airflow_totals(self, temps: Dict[str, float]):
        intake, exhaust = 0.0, 0.0
        fan_rows = []

        for fan in self.fans:
            rpm = fan.rpm(temps)
            effective = (rpm / max(self.max_fan_rpm, 1)) * fan.restriction if fan.count_airflow and fan.kind == "fan" else 0.0
            if fan.direction == "intake":
                intake += effective
            elif fan.direction == "exhaust":
                exhaust += effective

            src_temp = fan.source_temperature(temps) if fan.kind == "fan" else None
            fan_rows.append((fan, rpm, effective, src_temp))

        pressure = intake - exhaust
        pressure_pct = (pressure / max(exhaust, 0.01)) * 100.0
        pressure_text = "POSITIVA" if pressure > 0.05 else ("NEUTRA" if abs(pressure) <= 0.05 else "NEGATIVA")
        return fan_rows, intake, exhaust, pressure, pressure_pct, pressure_text

    def _pressure_for_temps(self, temps: Dict[str, float]):
        _, intake, exhaust, pressure, pressure_pct, pressure_text = self._airflow_totals(temps)
        return intake, exhaust, pressure, pressure_pct, pressure_text

    def _audit_pressure_range(self):
        source_names = list(self.source_defaults.keys())
        if not source_names:
            return {
                "always_positive": True,
                "min_pressure": 0.0,
                "min_temps": {},
                "checked": 0,
                "points": 0,
            }

        temp_points = {20.0, 90.0}
        for default in self.source_defaults.values():
            if 20.0 <= default <= 90.0:
                temp_points.add(float(default))
        for fan in self.fans:
            if fan.kind != "fan":
                continue
            for temp, _ in fan.curve:
                if 20.0 <= temp <= 90.0:
                    temp_points.add(float(temp))

        points = sorted(temp_points)
        if len(points) ** len(source_names) > 160000:
            points = [float(x) for x in range(20, 91, 5)]

        min_pressure = float("inf")
        min_temps: Dict[str, float] = {}
        checked = 0
        for combo in itertools.product(points, repeat=len(source_names)):
            temps = dict(zip(source_names, combo))
            _, _, pressure, _, _ = self._pressure_for_temps(temps)
            checked += 1
            if pressure < min_pressure:
                min_pressure = pressure
                min_temps = temps

        return {
            "always_positive": min_pressure > 0.05,
            "min_pressure": min_pressure,
            "min_temps": min_temps,
            "checked": checked,
            "points": len(points),
        }

    @staticmethod
    def _pressure_color(pressure_text: str) -> str:
        if pressure_text == "POSITIVA":
            return "#178f4c"
        if pressure_text == "NEUTRA":
            return "#b87900"
        return "#c43d32"

    @staticmethod
    def _short_source_name(source: str) -> str:
        return {
            "CPU Package": "CPU",
            "MotherBoard": "MB",
            "Chipset": "PCH",
        }.get(source, source)

    def draw(self):
        c = self.canvas
        c.delete("all")
        temps = self.current_temps()
        pos_map = self.fan_by_position()
        fan_rows, intake, exhaust, pressure, pressure_pct, pressure_text = self._airflow_totals(temps)
        pressure_color = self._pressure_color(pressure_text)

        # Case geometry
        x0, y0, x1, y1 = 220, 105, 820, 550
        c.create_text((x0+x1)//2, 40, text="PARTE SOPRA DEL CASE", font=("Arial", 26, "bold"))
        c.create_text(105, 245, text="RETRO\nDEL CASE", font=("Arial", 24, "bold"), justify="center")
        c.create_text(930, 285, text="FRONTALE\nCASE", font=("Arial", 24, "bold"), justify="center")
        c.create_text((x0+x1)//2, 610, text="PARTE SOTTO DEL CASE", font=("Arial", 24, "bold"))

        case_fill = {
            "POSITIVA": "#f3fbf6",
            "NEUTRA": "#fffaf0",
            "NEGATIVA": "#fff5f2",
        }[pressure_text]
        c.create_rectangle(x0, y0, x1, y1, fill=case_fill, outline=pressure_color, width=4)
        self._draw_airflow_field((x0, y0, x1, y1), fan_rows, pressure, pressure_text)

        c.create_rectangle(365, 205, 460, 285, fill="#ffffff", width=3)
        c.create_text(412, 245, text="CPU", font=("Arial", 24, "bold"))
        c.create_rectangle(300, 350, 590, 410, fill="#ffffff", width=3)
        c.create_text(445, 380, text="SCHEDA VGA", font=("Arial", 24, "bold"))

        # radiator at front
        c.create_rectangle(790, 130, 815, 520, fill="#eef0f2", width=2)
        for y in range(145, 510, 20):
            c.create_line(792, y, 813, y + 12, fill="#c3c7cb")

        self._draw_pressure_panel((x0, y0, x1, y1), intake, exhaust, pressure, pressure_pct, pressure_text, pressure_color)

        c.create_text(520, 650, text=f"Pressione relativa: {pressure_text}   Intake={intake:.2f}   Exhaust={exhaust:.2f}   Delta={pressure:.2f} ({pressure_pct:+.0f}%)",
                      font=("Segoe UI", 14, "bold"), fill=pressure_color)

        # Draw fans
        fan_positions = self._fan_layout()
        for position, (x, y, orient) in fan_positions.items():
            fan = pos_map.get(position)
            if not fan:
                continue
            rpm = fan.rpm(temps)
            norm = min(max(rpm / max(self.max_fan_rpm, 1), 0.0), 1.2)
            width = int(2 + 7 * min(norm, 1.0))
            fill = "#eaf4fb" if fan.direction == "intake" else "#fbefe8"

            if orient == "vertical":
                c.create_rectangle(x-14, y-52, x+14, y+52, fill=fill, width=2)
            else:
                c.create_rectangle(x-55, y-14, x+55, y+14, fill=fill, width=2)

            c.create_text(x, y, text=f"{int(round(rpm))}\nRPM", font=("Segoe UI", 9, "bold"))

            self._draw_air_arrow(position, fan.direction, norm, width)

            c.create_text(x, y+68 if orient == "vertical" else y+32,
                          text=f"{fan.header}\n{fan.name.replace('Ventola ', '')}",
                          font=("Segoe UI", 8), justify="center")

    def _draw_airflow_field(self, box: Tuple[int, int, int, int], fan_rows, pressure: float, pressure_text: str):
        intake = sum(effective for fan, _, effective, _ in fan_rows if fan.direction == "intake")
        exhaust = sum(effective for fan, _, effective, _ in fan_rows if fan.direction == "exhaust")

        for fan, rpm, effective, _ in fan_rows:
            if fan.kind != "fan" or not fan.count_airflow or effective <= 0.02:
                continue
            norm = min(max(rpm / max(self.max_fan_rpm, 1), 0.0), 1.2)
            self._draw_fan_streams(fan.position, fan.direction, norm, effective, box)

        front_flow = sum(effective for fan, _, effective, _ in fan_rows if fan.position.startswith("front"))
        bottom_flow = sum(effective for fan, _, effective, _ in fan_rows if fan.position.startswith("bottom"))
        top_flow = sum(effective for fan, _, effective, _ in fan_rows if fan.position.startswith("top"))
        rear_flow = sum(effective for fan, _, effective, _ in fan_rows if fan.position == "rear")

        cpu_swirl = min((front_flow + top_flow + rear_flow) / 4.0, 1.0)
        gpu_swirl = min((front_flow + bottom_flow + top_flow) / 4.2, 1.0)
        center_swirl = min((intake + exhaust) / 6.0, 1.0)

        if cpu_swirl > 0.08:
            self._draw_swirl(535, 250, 44, cpu_swirl, "#2f8fc5", clockwise=pressure >= 0)
        if gpu_swirl > 0.08:
            self._draw_swirl(520, 430, 56, gpu_swirl, "#1f9d76", clockwise=pressure < 0)
        if center_swirl > 0.08:
            self._draw_swirl(655, 335, 66, center_swirl, "#7c8a99", clockwise=True)

        self._draw_pressure_leaks(box, pressure, pressure_text)

    def _draw_fan_streams(self, position: str, direction: str, norm: float, effective: float, box: Tuple[int, int, int, int]):
        vector = self._flow_vector(position, direction)
        base = self._fan_air_point(position)
        if not vector or not base:
            return

        vx, vy = vector
        px, py = -vy, vx
        speed = min(norm, 1.0)
        length = 90 + 175 * speed + 30 * min(effective, 1.0)
        if position.startswith("front") and direction == "intake":
            length += 45
        elif position.startswith("bottom"):
            length -= 25

        if direction == "intake":
            start_base = base
            end_base = (base[0] + vx * length, base[1] + vy * length)
        else:
            end_base = base
            start_base = (base[0] - vx * length, base[1] - vy * length)

        lane_count = 5 if speed > 0.38 else 3
        lane_spacing = 13 + 12 * speed
        color = "#1976bf" if direction == "intake" else "#d36b2d"
        width = max(1, int(1 + 4 * speed))
        amplitude = 4 + 13 * speed

        for index in range(lane_count):
            lane = index - (lane_count - 1) / 2
            offset = lane * lane_spacing
            start = (start_base[0] + px * offset, start_base[1] + py * offset)
            end = (end_base[0] + px * offset * 0.48, end_base[1] + py * offset * 0.48)
            phase = self.arrow_phase * 0.34 + index * 1.9 + len(position) * 0.3
            self._draw_stream(start, end, amplitude, phase, color, width, box, index)

    def _flow_vector(self, position: str, direction: str):
        if direction not in {"intake", "exhaust"}:
            return None
        if position.startswith("front"):
            return (-1.0, 0.0) if direction == "intake" else (1.0, 0.0)
        if position == "rear":
            return (1.0, 0.0) if direction == "intake" else (-1.0, 0.0)
        if position.startswith("top"):
            return (0.0, 1.0) if direction == "intake" else (0.0, -1.0)
        if position.startswith("bottom"):
            return (0.0, -1.0) if direction == "intake" else (0.0, 1.0)
        return None

    def _fan_air_point(self, position: str):
        layout = self._fan_layout()
        if position not in layout:
            return None
        x, y, _ = layout[position]
        if position.startswith("front"):
            return (784, y)
        if position == "rear":
            return (255, y)
        if position.startswith("top"):
            return (x, 145)
        if position.startswith("bottom"):
            return (x, 520)
        return (x, y)

    def _draw_stream(self, start, end, amplitude: float, phase: float, color: str, width: int, box: Tuple[int, int, int, int], lane_index: int):
        x0, y0 = start
        x1, y1 = end
        dx, dy = x1 - x0, y1 - y0
        distance = max(math.hypot(dx, dy), 1.0)
        nx, ny = -dy / distance, dx / distance
        coords = []

        for step in range(9):
            t = step / 8
            taper = math.sin(math.pi * t)
            wiggle = math.sin(t * math.pi * 3.0 + phase) * amplitude * taper
            wiggle += math.sin(t * math.pi * 7.0 + phase * 0.7) * amplitude * 0.32 * taper
            x = x0 + dx * t + nx * wiggle
            y = y0 + dy * t + ny * wiggle
            x, y = self._clamp_to_case(x, y, box, pad=10)
            coords.extend((x, y))

        self.canvas.create_line(
            *coords,
            fill=color,
            width=width,
            arrow=tk.LAST,
            smooth=True,
            splinesteps=18,
            dash=(10, 8),
            dashoffset=(self.arrow_phase + lane_index * 5) % 22,
            arrowshape=(12, 14, 5),
        )

    def _draw_swirl(self, cx: float, cy: float, radius: float, strength: float, color: str, clockwise: bool):
        sign = 1 if clockwise else -1
        phase = self.arrow_phase / 24 * math.tau
        turns = 1.15 + 0.85 * min(strength, 1.0)
        coords = []

        for step in range(38):
            t = step / 37
            theta = sign * (phase + t * turns * math.tau)
            r = radius * (0.22 + 0.78 * t)
            coords.extend((cx + math.cos(theta) * r, cy + math.sin(theta) * r * 0.72))

        self.canvas.create_line(
            *coords,
            fill=color,
            width=max(1, int(1 + 3 * min(strength, 1.0))),
            arrow=tk.LAST,
            smooth=True,
            splinesteps=20,
            dash=(7, 7),
            dashoffset=self.arrow_phase % 14,
            arrowshape=(11, 13, 5),
        )

    def _draw_pressure_leaks(self, box: Tuple[int, int, int, int], pressure: float, pressure_text: str):
        if pressure_text == "NEUTRA":
            return

        x0, y0, x1, y1 = box
        color = self._pressure_color(pressure_text)
        width = max(1, int(1 + 4 * min(abs(pressure) / 2.0, 1.0)))
        arrows = [
            (x1 - 115, y0 + 75, x1 - 12, y0 + 75),
            (x0 + 105, y1 - 75, x0 + 12, y1 - 75),
            (x0 + 420, y0 + 92, x0 + 420, y0 + 12),
            (x0 + 430, y1 - 55, x0 + 430, y1 - 12),
        ]
        if pressure_text == "NEGATIVA":
            arrows = [(xb, yb, xa, ya) for xa, ya, xb, yb in arrows]

        for xa, ya, xb, yb in arrows:
            self.canvas.create_line(
                xa,
                ya,
                xb,
                yb,
                fill=color,
                width=width,
                arrow=tk.LAST,
                dash=(5, 6),
                dashoffset=self.arrow_phase % 16,
                arrowshape=(10, 12, 4),
            )

    def _draw_pressure_panel(
        self,
        box: Tuple[int, int, int, int],
        intake: float,
        exhaust: float,
        pressure: float,
        pressure_pct: float,
        pressure_text: str,
        pressure_color: str,
    ):
        x0, y0, _, _ = box
        px0, py0, px1, py1 = x0 + 36, y0 + 38, x0 + 360, y0 + 101
        audit = self.pressure_audit
        audit_ok = bool(audit.get("always_positive"))
        audit_color = "#178f4c" if audit_ok else "#c43d32"
        min_temps = audit.get("min_temps", {})
        min_combo = " / ".join(f"{self._short_source_name(src)} {temp:.0f}" for src, temp in min_temps.items())
        if len(min_combo) > 42:
            min_combo = min_combo[:39] + "..."

        self.canvas.create_rectangle(px0, py0, px1, py1, fill="#ffffff", outline=pressure_color, width=2)
        self.canvas.create_text(
            px0 + 12,
            py0 + 10,
            anchor="nw",
            text=f"ORA: {pressure_text}   Delta {pressure:+.2f} ({pressure_pct:+.0f}%)",
            fill=pressure_color,
            font=("Segoe UI", 10, "bold"),
        )
        self.canvas.create_text(
            px0 + 12,
            py0 + 31,
            anchor="nw",
            text=f"Range slider 20-90: {'SEMPRE POSITIVA' if audit_ok else 'NON SEMPRE POSITIVA'}",
            fill=audit_color,
            font=("Segoe UI", 9, "bold"),
        )
        self.canvas.create_text(
            px0 + 12,
            py0 + 49,
            anchor="nw",
            text=f"Min delta {audit.get('min_pressure', 0.0):+.2f} @ {min_combo}",
            fill="#333333",
            font=("Segoe UI", 8),
        )

    @staticmethod
    def _clamp_to_case(x: float, y: float, box: Tuple[int, int, int, int], pad: int = 8):
        x0, y0, x1, y1 = box
        return min(max(x, x0 + pad), x1 - pad), min(max(y, y0 + pad), y1 - pad)

    def _draw_air_arrow(self, position: str, direction: str, norm: float, width: int):
        c = self.canvas
        speed = min(norm, 1.0)
        extra = int(18 * speed)
        arrow_width = max(2, min(width, 4))
        color = "#1976bf" if direction == "intake" else "#d36b2d"

        def line(xa, ya, xb, yb):
            c.create_line(
                xa,
                ya,
                xb,
                yb,
                fill=color,
                width=arrow_width,
                arrow=tk.LAST,
                arrowshape=(12, 14, 5),
            )

        if position.startswith("front"):
            y = {"front_top": 175, "front_mid": 295, "front_bottom": 415}[position]
            if direction == "intake":
                line(910 + extra, y, 850, y)
            else:
                line(850, y, 910 + extra, y)

        elif position == "rear":
            if direction == "exhaust":
                line(184, 310, 118 - extra, 310)
            else:
                line(118 - extra, 310, 184, 310)

        elif position.startswith("top"):
            x = {"top_left": 350, "top_mid": 530, "top_right": 710}[position]
            arrow_x = x + 70
            if direction == "exhaust":
                line(arrow_x, 92, arrow_x, 50 - extra)
            else:
                line(arrow_x, 50 - extra, arrow_x, 92)

        elif position.startswith("bottom"):
            x = {"bottom_left": 390, "bottom_right": 590}[position]
            arrow_x = x + 76
            if direction == "intake":
                line(arrow_x, 614 + extra, arrow_x, 570)
            else:
                line(arrow_x, 570, arrow_x, 614 + extra)

    def _animate(self):
        self.arrow_phase = (self.arrow_phase + 2) % 24
        self.draw()
        self.after(140, self._animate)


def main():
    config_path = default_config_path()
    if len(sys.argv) > 1:
        config_path = sys.argv[1]

    try:
        app = AirflowApp(config_path)
        app.mainloop()
    except Exception as exc:
        # Fallback console error, useful if Tkinter is missing.
        print(f"Errore: {exc}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
