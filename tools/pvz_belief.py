"""Mapa de creencias de celdas: el bot recuerda el tablero en vez de mirarlo.

Escanear las 45 celdas en cada frame era caro y ademas poco fiable, porque el
reconocimiento de plantas por embeddings resulto ser casi azar (60% con linea base
50%). Pero el bot toma todas las decisiones el mismo: sabe donde planto y cuando.
Con eso basta para mantener un grid interno y medir por vision solo la celda que
va a tocar.

La creencia de "hay planta" envejece: los zombies se comen las plantas y el log no
registra esa muerte, asi que pasado un tiempo se vuelve a mirar antes de plantar
encima. La creencia de "vacia" no envejece: el cesped no se llena solo.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

LOGS = Path("logs")

EMPTY = "vacia"
PLANTED = "planta"

Probe = Callable[[int, int], Optional[bool]]


@dataclass
class Belief:
    state: str
    slot: Optional[int] = None
    seen_at: float = field(default_factory=time.time)
    reason: str = ""


class BeliefMap:
    """Grid de creencias con envejecimiento de las plantas."""

    def __init__(self, stale_after: float = 90.0, rows: int = 5, cols: int = 9) -> None:
        self.stale_after = stale_after
        self.rows = rows
        self.cols = cols
        self.cells: Dict[Tuple[int, int], Belief] = {}
        self.probes = 0
        self.expired = 0

    # ------------------------------------------------------------ observacion ---
    def observe_empty(self, col: int, row: int, reason: str = "") -> None:
        self.cells[(col, row)] = Belief(EMPTY, None, time.time(), reason)

    def observe_plant(self, col: int, row: int, slot: int, reason: str = "") -> None:
        self.cells[(col, row)] = Belief(PLANTED, slot, time.time(), reason)

    def invalidate(self, col: int, row: int, reason: str = "") -> None:
        self.cells.pop((col, row), None)

    # ---------------------------------------------------------------- consulta ---
    def belief(self, col: int, row: int, now: Optional[float] = None) -> Optional[Belief]:
        """Creencia vigente, o None si no hay o la planta ya es demasiado antigua."""
        item = self.cells.get((col, row))
        if item is None:
            return None
        if item.state == PLANTED:
            now = now or time.time()
            if now - item.seen_at > self.stale_after:
                self.expired += 1
                return None
        return item

    def is_free(self, col: int, row: int, now: Optional[float] = None) -> bool:
        item = self.belief(col, row, now)
        return item is not None and item.state == EMPTY

    def choose_target(
        self, plan: Iterable[Tuple[int, int, int]], probe: Optional[Probe] = None
    ) -> Optional[Tuple[int, int, int]]:
        """Primera celda del plan que se crea libre, midiendo solo si hace falta."""
        now = time.time()
        for col, row, slot in plan:
            item = self.belief(col, row, now)
            if item is not None:
                if item.state == EMPTY:
                    return (col, row, slot)
                continue
            if probe is None:
                continue
            self.probes += 1
            occupied = probe(col, row)
            if occupied is None:
                continue
            if occupied:
                # No sabemos que planta es: basta con no plantar encima.
                self.observe_plant(col, row, slot=-1, reason="vision")
                continue
            self.observe_empty(col, row, reason="vision")
            return (col, row, slot)
        return None

    # ------------------------------------------------------------ persistencia ---
    def summary(self) -> Dict[str, object]:
        counts: Dict[str, int] = {}
        for item in self.cells.values():
            counts[item.state] = counts.get(item.state, 0) + 1
        return {
            "celdas_creidas": len(self.cells),
            "por_estado": counts,
            "mediciones_de_vision": self.probes,
            "plantas_caducadas": self.expired,
        }

    def to_dict(self) -> Dict[str, object]:
        return {
            "stale_after": self.stale_after,
            "celdas": {
                f"{col},{row}": {
                    "state": item.state,
                    "slot": item.slot,
                    "seen_at": round(item.seen_at, 3),
                    "reason": item.reason,
                }
                for (col, row), item in self.cells.items()
            },
            **self.summary(),
        }

    def save(self, tag: str) -> Path:
        LOGS.mkdir(exist_ok=True)
        path = LOGS / f"pvz-belief-{tag}.json"
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        return path
