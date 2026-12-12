"""Tamaño y posición recordados de las ventanas de Zero."""

from __future__ import annotations

from core import app_settings, ui_layout


def restore(window, key, width, height, *, anchor="center", margin=24, offset=(0, 0),
            min_width=None, min_height=None, margin_y=None) -> tuple[int, int]:
    """Coloca la ventana con el tamaño guardado o con el predeterminado, siempre visible."""
    factor = ui_layout.ui_factor(window)
    area = ui_layout.work_area(window)
    saved = app_settings.window_geometry(key)
    if saved:
        final_w, final_h, x, y = ui_layout.clamp_rect(saved[0], saved[1], saved[2], saved[3], area, margin)
    else:
        wanted_w, wanted_h = round(width * factor), round(height * factor)
        x, y = ui_layout.anchor_position(
            anchor, wanted_w, wanted_h, area, margin_y if margin_y is not None else margin, offset,
        )
        final_w, final_h, x, y = ui_layout.clamp_rect(wanted_w, wanted_h, x, y, area, margin)
    window.geometry(f"{final_w}x{final_h}+{x}+{y}")
    if min_width is not None or min_height is not None:
        window.minsize(
            min(round((min_width or width) * factor), final_w),
            min(round((min_height or height) * factor), final_h),
        )
    return final_w, final_h


def remember(window, key, *, delay_ms=600) -> ui_layout.Debouncer:
    """Guarda el tamaño y la posición cuando el usuario termina de mover o redimensionar."""
    debouncer = ui_layout.Debouncer(window, delay_ms, lambda: save(window, key))
    window.bind(
        "<Configure>",
        lambda event: debouncer.schedule() if event.widget is window else None,
        add="+",
    )
    return debouncer


def save(window, key) -> None:
    try:
        if window.state() in {"iconic", "withdrawn"}:
            return
        app_settings.save_window_geometry(key, window.winfo_width(), window.winfo_height(),
                                          window.winfo_x(), window.winfo_y())
    except Exception:
        pass

def follow_dpi(window, on_rescale=None, *, should_slow=None, slow_interval_ms=4000):
    """Rescala ventana, fuentes y estilos cuando cambia el DPI del monitor."""
    from core.editor_style import rescale_style_fonts

    def handler(ratio):
        ui_layout.resize_window_by(window, ratio)
        scaling = ui_layout.ui_factor(window) * 96 / 72
        ui_layout.rescale_widget_fonts(window, scaling)
        rescale_style_fonts(window, scaling)
        if on_rescale is not None:
            on_rescale(ratio)

    return ui_layout.watch_dpi(window, handler, slow_interval_ms=slow_interval_ms, should_slow=should_slow)
