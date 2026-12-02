import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from config import settings
from core import agent_service as agent
from core.model_router import model_router
from memory.db import get_task_feedback, init_db, remembered_corrections, save_message, save_task_feedback
from schemas import ChatRequest
from tools import autonomy
from tools.registry import ToolRegistry


def decision(action, **fields):
    return {
        "success": True,
        "model": "test",
        "content": json.dumps({"action": action, **fields}),
    }


class AgentRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_verification_requires_a_relevant_observation_after_the_action(self):
        responses = [
            decision("browser_navigate", arguments={"url": "https://example.org"}),
            decision("finish", status="verified", evidence=1, reply="Solo se ejecutó"),
            decision("list_windows"),
            decision("finish", status="verified", evidence=3, reply="Observación irrelevante"),
            decision("browser_read"),
            decision("finish", status="verified", evidence=5, reply="Página comprobada"),
        ]
        tools = {
            name: {"parameters": {"properties": {}}}
            for name in ("browser_navigate", "list_windows", "browser_read")
        }
        payload = ChatRequest(mode="agent", message="Abre la página y comprueba el título.")
        with (
            patch.object(settings, "control_max_steps", 8),
            patch.object(autonomy, "audit"),
            patch.object(model_router, "generate_response", AsyncMock(side_effect=responses)),
            patch.object(agent, "execute_tool", return_value={"result": {"title": "Example Domain"}}),
        ):
            autonomy.begin()
            try:
                result = await agent.run_agent_loop([], payload, tools)
            finally:
                autonomy.end()
        self.assertEqual(result["assistant_reply"], "Página comprobada")

    async def test_verification_keeps_the_dedicated_opera_tab(self):
        responses = [decision("browser_navigate", arguments={"url": "https://www.google.com/search?q=x"})]
        tools = {
            name: {"parameters": {"properties": {}}}
            for name in ("browser_navigate", "open_in_opera")
        }
        calls = []

        def fake_execute(tool_name, arguments, **_kwargs):
            calls.append((tool_name, arguments))
            if tool_name == "browser_navigate":
                return {"result": {"url": "https://www.google.com/sorry/index", "search_blocked": True}}
            return {
                "result": {
                    "status": "opened",
                    "url": arguments["url"],
                    "browser": "Opera",
                    "title": "Busqueda real",
                }
            }

        payload = ChatRequest(mode="agent", message="Busca algo en google.")
        with (
            patch.object(agent, "save_workflow") as checkpoint,
            patch.object(settings, "control_max_steps", 4),
            patch.object(autonomy, "audit"),
            patch.object(model_router, "generate_response", AsyncMock(side_effect=responses)),
            patch.object(agent, "execute_tool", side_effect=fake_execute),
        ):
            autonomy.begin()
            try:
                result = await agent.run_agent_loop([], payload, tools)
            finally:
                autonomy.end()

        self.assertEqual(result["task_status"], "blocked")
        self.assertIn("Dejé la pestaña abierta", result["assistant_reply"])
        self.assertEqual([name for name, _ in calls], ["browser_navigate"])
        self.assertEqual(checkpoint.call_args.args[2]["browser_url"], "https://www.google.com/search?q=x")

    async def test_only_flash_can_back_up_local_text_and_screens_stay_local(self):
        local_error = {"success": False, "error": "Ollama no responde"}
        cloud_result = {"success": True, "model": "deepseek-flash"}
        image = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA=="}}
        with (
            patch.object(settings, "chat_provider", "ollama"),
            patch.object(settings, "vision_provider", "ollama"),
            patch.object(settings, "fallback_provider", "deepseek"),
            patch.object(settings, "fallback_model", "obsolete"),
            patch.object(settings, "cloud_screen_fallback", False),
            patch.object(model_router.deepseek, "api_key", "test"),
            patch.object(model_router, "log_interaction"),
            patch.object(model_router.ollama, "generate_response", AsyncMock(return_value=local_error)),
            patch.object(model_router.deepseek, "generate_response", AsyncMock(return_value=cloud_result)) as cloud,
        ):
            text = await model_router.generate_response([{"role": "user", "content": "hola"}], mode="chat")
            self.assertTrue(text["fallback_activated"])
            self.assertEqual(cloud.await_args.args[0], "deepseek-flash")
            cloud.reset_mock()
            vision = await model_router.generate_response([{"role": "user", "content": [image]}], mode="agent")
            self.assertFalse(vision["success"])
            cloud.assert_not_awaited()

    async def test_cloud_failure_falls_back_to_the_local_model(self):
        local_reply = {"success": True, "content": "hola", "model": "qwen3:1.7b", "usage": {}}
        with (
            patch.object(settings, "fallback_provider", "deepseek"),
            patch.object(settings, "chat_provider", "deepseek"),
            patch.object(settings, "chat_model", "deepseek-flash"),
            patch.object(settings, "ollama_model", "qwen3:1.7b"),
            patch.object(model_router, "log_interaction"),
            patch.object(
                model_router.deepseek, "generate_response",
                AsyncMock(return_value={"success": False, "error": "sin red"}),
            ),
            patch.object(
                model_router.ollama, "generate_response", AsyncMock(return_value=local_reply),
            ) as local,
        ):
            result = await model_router.generate_response([{"role": "user", "content": "hola"}], mode="chat")

        self.assertTrue(result["success"])
        self.assertTrue(result["fallback_activated"])
        self.assertEqual(result["original_error"], "sin red")
        self.assertEqual(local.await_args.args[0], "qwen3:1.7b")

    def test_negative_tool_result_is_a_failure(self):
        registry = ToolRegistry()
        registry.register("send", "", {})(lambda: {"sent": False, "reason": "Campo equivocado"})
        result = registry.execute("send", {})
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "Campo equivocado")

    def test_unknown_arguments_from_the_model_are_dropped(self):
        registry = ToolRegistry()
        registry.register(
            "search", "", {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        )(lambda query: {"query": query})
        result = registry.execute("search", {"query": "gatos", "profile": "Messi"})
        self.assertTrue(result["success"], result)
        self.assertEqual(result["result"]["query"], "gatos")

    def test_feedback_persists_and_only_explicit_relevant_notes_are_reused(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            settings, "database_path", str(Path(directory) / "memory.db"),
        ):
            init_db()
            message = save_message(
                "test", "assistant", "Una lista de series.",
                json.dumps({"task_status": "verified", "model_used": "test", "request": "Busca una serie"}),
            )
            note = "Para una serie, empieza por su ficha."
            save_task_feedback("test", message["id"], "partial", note, False)
            self.assertEqual(remembered_corrections("Busca una serie"), [])
            save_task_feedback("test", message["id"], "fulfilled", note, True)
            init_db()
            self.assertEqual(get_task_feedback("test")["rating"], "fulfilled")
            self.assertEqual(remembered_corrections("Busca una serie"), [note])
            self.assertEqual(remembered_corrections("Busca un ratón"), [])
            self.assertIsNone(get_task_feedback("another", message["id"]))

    def test_stale_focus_blocks_click_and_normalized_point_maps_to_pixels(self):
        window = (4, "Calculadora", (0, 0, 800, 520))
        snapshot = (window, 800, 520, time.monotonic(), True)
        args = {"point_2d": [500, 500], "confirmed": True}
        with (
            patch.object(settings, "control_allowed_windows_raw", "Calculadora"),
            patch.object(autonomy, "stopped", return_value=False),
            patch.object(autonomy, "budget_exceeded", return_value=False),
            patch.object(agent, "window_at_point", return_value=4),
            patch.object(agent, "execute_tool") as execute,
            patch.object(agent, "foreground_window_state", return_value=(5, "Otra", (0, 0, 800, 520))) as foreground,
        ):
            with self.assertRaisesRegex(ValueError, "Cambió la ventana"):
                agent._execute_agent_action("click", args, "test", snapshot)
            execute.assert_not_called()
            foreground.return_value = window
            agent._execute_agent_action("click", args, "test", snapshot)
            execute.assert_called_once_with("click", {"x": 400, "y": 260, "confirmed": True}, session_id="test")


if __name__ == "__main__":
    unittest.main()
