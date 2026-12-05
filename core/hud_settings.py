"""Preferencias y geometría del panel de voz."""

from __future__ import annotations

import re
from dataclasses import dataclass


PANEL_WIDTH, PANEL_HEIGHT = 476, 186
DISPLAY_PREFIX = r"\\.\DISPLAY"
SLIDE_DIRECTIONS = ("right", "left", "up", "down", "fade")
NUMERIC_LIMITS = {
    "x_pct": (0, 100), "y_pct": (0, 100),
    "padding_x": (0, 180), "padding_y": (0, 180),
    "scale_pct": (60, 155), "opacity_pct": (25, 100),
    "tilt_pct": (-250, 250), "curve_pct": (0, 300),
    "edge_inset": (4, 42), "edge_width": (1, 6), "edge_glow": (0, 10), "edge_opacity": (15, 100),
    "slide_px": (0, 140), "enter_ms": (100, 1500), "exit_ms": (100, 1500), "result_ms": (1500, 15000),
}


@dataclass(frozen=True, slots=True)
class HudSettings:
    monitor: str = "active"
    x_pct: int = 100
    y_pct: int = 0
    padding_x: int = 52
    padding_y: int = 36
    scale_pct: int = 100
    opacity_pct: int = 100
    tilt_pct: int = 100
    curve_pct: int = 100
    show_figure: bool = True
    show_edges: bool = True
    edge_color: str = ""
    edge_inset: int = 11
    edge_width: int = 2
    edge_glow: int = 5
    edge_opacity: int = 78
    motion: bool = True
    slide_direction: str = "right"
    slide_px: int = 48
    enter_ms: int = 430
    exit_ms: int = 330
    result_ms: int = 4500

    @classmethod
    def from_mapping(cls, data):
        if not isinstance(data, dict):
            return cls()
        fields = {key: value for key, (minimum, maximum) in NUMERIC_LIMITS.items()
                  if type(value := data.get(key)) is int and minimum <= value <= maximum}
        for key in ("show_figure", "show_edges", "motion"):
            if type(data.get(key)) is bool:
                fields[key] = data[key]
        monitor = data.get("monitor")
        if isinstance(monitor, str) and (
            monitor in {"active", "primary"} or re.fullmatch(re.escape(DISPLAY_PREFIX) + r"[0-9]{1,5}", monitor)
        ):
            fields["monitor"] = monitor
        color = data.get("edge_color")
        if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            fields["edge_color"] = color
        if data.get("slide_direction") in SLIDE_DIRECTIONS:
            fields["slide_direction"] = data["slide_direction"]
        return cls(**fields)


def panel_height(settings):
    extra_tilt = max(0, abs(settings.tilt_pct) - 125) * 0.36
    extra_curve = max(0, settings.curve_pct - 140) * 0.12
    return PANEL_HEIGHT + round(extra_tilt + extra_curve)


def panel_travel(bounds, settings):
    left, top, right, bottom = bounds
    base_height = panel_height(settings)
    scale = min(settings.scale_pct / 100, (right - left) / PANEL_WIDTH, (bottom - top) / base_height)
    width, height = max(1, round(PANEL_WIDTH * scale)), max(1, round(base_height * scale))
    pad_x = max(0, min(settings.padding_x, (right - left - width) // 2))
    pad_y = max(0, min(settings.padding_y, (bottom - top - height) // 2))
    return (left + pad_x, top + pad_y, max(0, right - left - width - 2 * pad_x),
            max(0, bottom - top - height - 2 * pad_y), width, height, scale)


def panel_position(bounds, settings):
    left, top, travel_x, travel_y, width, height, scale = panel_travel(bounds, settings)
    return (left + round(travel_x * settings.x_pct / 100), top + round(travel_y * settings.y_pct / 100),
            width, height, scale)


def position_percent(bounds, settings, x, y):
    left, top, travel_x, travel_y, *_ = panel_travel(bounds, settings)
    return (
        max(0, min(100, round((x - left) * 100 / travel_x))) if travel_x else settings.x_pct,
        max(0, min(100, round((y - top) * 100 / travel_y))) if travel_y else settings.y_pct,
    )
