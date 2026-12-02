"""Acceso al estado interno del juego por el protocolo DevTools de WebView2.

Leer el estado real (soles, celdas, zombies) es mucho mas fiable y barato que
reconocerlo por vision. WebView2 solo abre el puerto si el proceso arranca con
`--remote-debugging-port`, asi que aqui estan las dos piezas: lanzar con el flag y
hablar el protocolo.

No se usan dependencias externas: el cliente WebSocket y las peticiones HTTP estan
implementados con la libreria estandar.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from tools.registry import tools_registry

LOGS = Path("logs")
REPORT = LOGS / "pvz_devtools.json"
DEFAULT_PORT = 9222
EXE = Path(r"C:\Users\emers\Desktop\pvzge-0.16.1.exe")


def _http_json(path: str, port: int = DEFAULT_PORT, timeout: float = 2.0) -> Optional[Any]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        return None


def available(port: int = DEFAULT_PORT) -> bool:
    return _http_json("/json/version", port) is not None


def targets(port: int = DEFAULT_PORT) -> List[Dict[str, Any]]:
    found = _http_json("/json", port)
    if not isinstance(found, list):
        return []
    return [
        {
            "title": item.get("title", ""),
            "url": item.get("url", ""),
            "type": item.get("type", ""),
            "ws": item.get("webSocketDebuggerUrl", ""),
        }
        for item in found
    ]


def _frame(payload: str) -> bytes:
    data = payload.encode("utf-8")
    header = bytearray([0x81])
    length = len(data)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header += struct.pack(">H", length)
    else:
        header.append(0x80 | 127)
        header += struct.pack(">Q", length)
    mask = os.urandom(4)
    header += mask
    masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
    return bytes(header) + masked


def _read_exact(connection: socket.socket, size: int) -> bytes:
    buffer = b""
    while len(buffer) < size:
        chunk = connection.recv(size - len(buffer))
        if not chunk:
            raise ConnectionError("conexion cerrada")
        buffer += chunk
    return buffer


def _recv(sock: socket.socket) -> str:
    first, second = _read_exact(sock, 2)
    opcode = first & 0x0F
    length = second & 0x7F
    if length == 126:
        length = struct.unpack(">H", _read_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", _read_exact(sock, 8))[0]
    masked = second & 0x80
    mask = _read_exact(sock, 4) if masked else b""
    payload = _read_exact(sock, length)
    if masked:
        payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
    if opcode == 0x8:
        raise ConnectionError("el servidor cerro el websocket")
    return payload.decode("utf-8", "replace")


class Session:
    """Sesion DevTools minima: handshake, evaluar JS y cerrar."""

    def __init__(self, ws_url: str, timeout: float = 5.0) -> None:
        parsed = urlparse(ws_url)
        self.sock = socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = parsed.path or "/"
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {parsed.hostname}:{parsed.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("handshake rechazado")
            response += chunk
        if b"101" not in response.split(b"\r\n")[0]:
            raise ConnectionError(response.split(b"\r\n")[0].decode("utf-8", "replace"))
        self.next_id = 0

    def evaluate(self, expression: str, timeout: float = 6.0) -> Optional[Any]:
        self.next_id += 1
        message = json.dumps(
            {
                "id": self.next_id,
                "method": "Runtime.evaluate",
                "params": {"expression": expression, "returnByValue": True, "awaitPromise": True},
            }
        )
        self.sock.sendall(_frame(message))
        self.sock.settimeout(timeout)
        deadline = time.time() + timeout
        while time.time() < deadline:
            raw = _recv(self.sock)
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if payload.get("id") != self.next_id:
                continue
            result = payload.get("result", {}).get("result", {})
            if "value" in result:
                return result["value"]
            return result
        return None

    def close(self) -> None:
        try:
            self.sock.sendall(bytes([0x88, 0x80]) + os.urandom(4))
        except OSError:
            pass
        self.sock.close()


GAME_HINTS = ("gardendless", "cocos", "pvz")


def _looks_like_game(item: Dict[str, Any]) -> bool:
    blob = f"{item.get('title', '')} {item.get('url', '')}".lower()
    return any(hint in blob for hint in GAME_HINTS)


def connect(port: int = DEFAULT_PORT) -> Optional[Session]:
    """Se conecta a la pestana del juego, no a la de la tienda que abre Tauri.

    Conectar a la pestana equivocada devolvia un tablero vacio, y el bot creia que
    las 45 celdas estaban libres: hay que elegir bien antes de leer nada.
    """
    pages = [item for item in targets(port) if item["type"] == "page" and item["ws"]]
    pages.sort(key=lambda item: 0 if _looks_like_game(item) else 1)
    for item in pages:
        try:
            return Session(item["ws"])
        except (ConnectionError, OSError):
            continue
    return None


CANDIDATES = (
    "typeof window.game",
    "typeof window.Game",
    "typeof window.app",
    "typeof window.__game",
    "typeof window.gameController",
    "Object.keys(window).filter(k => /game|level|plant|zombie|sun|seed/i.test(k)).slice(0,40)",
    "typeof document.querySelector('canvas')",
    "document.title",
)


def discover(port: int = DEFAULT_PORT) -> Dict[str, Any]:
    """Sondea el objeto global del juego y guarda lo que exista."""
    if not available(port):
        return {
            "devtools": False,
            "pista": f"lanza el juego con --remote-debugging-port={port}",
        }
    session = connect(port)
    if session is None:
        return {"devtools": True, "sesion": False, "pista": "no pude abrir el websocket"}
    found: Dict[str, Any] = {}
    try:
        for expression in CANDIDATES:
            try:
                found[expression] = session.evaluate(expression)
            except (ConnectionError, OSError) as error:
                found[expression] = f"error: {error}"
    finally:
        session.close()
    report = {"devtools": True, "puerto": port, "objetivos": targets(port), "sondas": found}
    LOGS.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def launch(port: int = DEFAULT_PORT, exe: Path = EXE) -> Dict[str, Any]:
    """Arranca el juego con DevTools abierto (no mata nada por su cuenta).

    Pasar `--remote-debugging-port` al .exe no sirve: comprobado que el flag llega al
    proceso pero WebView2 no lo hereda. La via que funciona es la variable de entorno
    de WebView2, que si se aplica a los procesos hijos del navegador.
    """
    if available(port):
        return {"lanzado": False, "motivo": "el puerto ya responde", "puerto": port}
    if not exe.exists():
        return {"lanzado": False, "motivo": f"no encuentro {exe}"}
    environment = os.environ.copy()
    environment["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={port}"
    process = subprocess.Popen([str(exe)], close_fds=True, env=environment)
    for _ in range(40):
        time.sleep(0.5)
        if available(port):
            return {"lanzado": True, "pid": process.pid, "puerto": port, "devtools": True}
    return {"lanzado": True, "pid": process.pid, "puerto": port, "devtools": False}


STATE_JS = """(() => {
  const scene = cc.director.getScene();
  const labels = [];
  const walk = (n) => {
    const l = n.getComponent && n.getComponent(cc.Label);
    if (l && /^[0-9][0-9.,\\s]*$/.test(String(l.string || '').trim())) {
      let x = 0, y = 0;
      try { const p = n.getWorldPosition(); x = p.x; y = p.y; } catch (e) {}
      labels.push({ nodo: n.name || '', texto: String(l.string).trim(), x: Math.round(x), y: Math.round(y) });
    }
    Array.from(n.children || []).forEach(walk);
  };
  walk(scene);
  const plants = [];
  let board = 0;
  const layer = cc.find('Canvas/LawnCommon/squaresLower', scene);
  if (layer) {
    Array.from(layer.children || []).forEach((rowNode) => {
      Array.from(rowNode.children || []).forEach((cell) => {
        // Las celdas se llaman Square<fila><columna>: Square18 = fila 1, columna 8.
        const match = String(cell.name).match(/^Square(\\d)(\\d)$/);
        if (!match) return;
        const rowNum = parseInt(match[1], 10);
        const colNum = parseInt(match[2], 10);
        if (rowNum > 4 || colNum > 8) return;
        board++;
        const point = cell.getChildByName('PlantPoint');
        const kids = point ? Array.from(point.children || []).map(k => k.name) : [];
        if (kids.length) plants.push({ row: rowNum, col: colNum, plant: kids[0] });
      });
    });
  }
  const zombies = [];
  const controller = cc.find('LevelController', scene);
  const comp = controller && controller.getComponent('levelController');
  if (comp && comp.zombiesOnDisplayed) {
    Array.from(comp.zombiesOnDisplayed).forEach(z => {
      try { zombies.push({ fila: z.row !== undefined ? z.row : null, nombre: z.name || '' }); } catch (e) {}
    });
  }
  return { escena: scene.name, labels: labels, board: board, plants: plants, zombies: zombies };
})()"""

SUN_NODE_HINTS = ("sun", "sol", "contador")


def _pick_sun(labels: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """El contador de soles es el rotulo numerico mas alto y a la izquierda."""
    if not labels:
        return None
    named = [item for item in labels if any(h in item["nodo"].lower() for h in SUN_NODE_HINTS)]
    pool = named or labels
    top = max(item["y"] for item in pool)
    candidates = [item for item in pool if item["y"] >= top - 40]
    return min(candidates, key=lambda item: item["x"])


def game_state(port: int = DEFAULT_PORT) -> Dict[str, Any]:
    """Estado exacto del tablero leido del propio juego (soles, plantas, zombies)."""
    if not available(port):
        return {"devtools": False, "pista": f"lanza con WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port={port}"}
    session = connect(port)
    if session is None:
        return {"devtools": True, "sesion": False}
    try:
        state = session.evaluate(STATE_JS)
    except (ConnectionError, OSError) as error:
        return {"devtools": True, "error": str(error)}
    finally:
        session.close()
    if not isinstance(state, dict):
        return {"devtools": True, "error": "respuesta inesperada", "crudo": state}
    cells = {(item["col"], item["row"]): item["plant"] for item in state.get("plants", [])}
    sun = _pick_sun(state.get("labels") or [])
    sun_value = None
    if sun:
        digits = "".join(ch for ch in sun["texto"] if ch.isdigit())
        sun_value = int(digits) if digits else None
    return {
        "devtools": True,
        "escena": state.get("escena"),
        "tablero": state.get("board", 0),
        "soles": sun_value,
        "soles_texto": sun["texto"] if sun else None,
        "plantas": cells,
        "zombies": state.get("zombies", []),
    }


@tools_registry.register(
    name="pvz_devtools",
    description=(
        "Lee el estado exacto de PvZ2 por el protocolo DevTools, sin vision: soles, "
        "plantas por celda y zombies. accion=state|discover|launch|targets."
    ),
    parameters={
        "type": "object",
        "properties": {
            "accion": {"type": "string", "enum": ["state", "discover", "launch", "targets"]},
            "puerto": {"type": "integer"},
            "expresion": {"type": "string", "description": "JS a evaluar (opcional)"},
        },
        "required": [],
    },
)
def pvz_devtools(accion: str = "discover", puerto: int = DEFAULT_PORT, expresion: str = "") -> Dict[str, Any]:
    if accion == "launch":
        return launch(puerto)
    if accion == "state":
        state = game_state(puerto)
        if isinstance(state.get("plantas"), dict):
            state["plantas"] = {f"{col},{row}": name for (col, row), name in state["plantas"].items()}
        return state
    if accion == "targets":
        return {"disponible": available(puerto), "objetivos": targets(puerto)}
    if expresion:
        if not available(puerto):
            return {"error": "DevTools no responde", "pista": f"--remote-debugging-port={puerto}"}
        session = connect(puerto)
        if session is None:
            return {"error": "sin sesion"}
        try:
            return {"resultado": session.evaluate(expresion)}
        finally:
            session.close()
    return discover(puerto)


if __name__ == "__main__":
    print(json.dumps(discover(), ensure_ascii=False, indent=1))
