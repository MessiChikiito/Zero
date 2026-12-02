"""Verificación de la superficie /control.

Ejecuta:  python test_control_tools.py
Con CONTROL_TEST_BROWSER=1 incluye la prueba de Playwright (abre una ventana).
"""

import os

from fastapi.testclient import TestClient

from main import app
from tools.pc_control import get_control_token


def _call(client: TestClient, tool: str, arguments: dict, headers: dict):
    response = client.post(
        "/control/execute",
        json={"tool_name": tool, "arguments": arguments},
        headers=headers,
    )
    return response.status_code, response.json()


def main() -> None:
    headers = {"Authorization": f"Bearer {get_control_token()}"}

    with TestClient(app) as client:
        assert client.get("/control/status").status_code == 401, "El endpoint debe exigir token"

        status = client.get("/control/status", headers=headers)
        assert status.status_code == 200, status.text
        tools = status.json()["tools"]
        for required in ("capture_screen", "list_windows", "browser_navigate", "browser_read"):
            assert required in tools, f"Falta '{required}' en la superficie de control"

        code, _ = _call(client, "read_file", {"path": "C:/Windows/win.ini"}, headers)
        assert code == 403, "Las herramientas fuera de CONTROL_TOOLS deben bloquearse"

        code, _ = _call(client, "click", {"x": 10, "y": 10}, headers)
        assert code == 400, "click debe exigir confirmed"

        code, _ = _call(
            client,
            "press_hotkey",
            {"keys": ["win", "r"], "confirmed": True},
            headers,
        )
        assert code == 400, "Las combinaciones con tecla Windows deben bloquearse"

        code, body = _call(client, "list_windows", {}, headers)
        assert code == 200, body
        assert "windows" in body["result"]

        code, _ = _call(client, "browser_navigate", {"url": "file:///C:/Windows"}, headers)
        assert code == 400, "Solo se permiten URLs HTTP(S)"

        if os.getenv("CONTROL_TEST_BROWSER") == "1":
            code, body = _call(client, "browser_navigate", {"url": "https://example.com"}, headers)
            assert code == 200, body
            code, body = _call(client, "browser_read", {"max_chars": 200}, headers)
            assert code == 200 and body["result"]["text"], "browser_read debe devolver texto"
            code, body = _call(client, "browser_screenshot", {}, headers)
            assert code == 200 and body["result"]["data"], "browser_screenshot debe devolver PNG"
            _call(client, "browser_close", {}, headers)

    print("test_control_tools: OK")


if __name__ == "__main__":
    main()
