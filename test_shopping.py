import tempfile
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import AsyncMock, patch

from config import settings
from core.agent_service import handle_chat
from core import agent_service as agent
from core.shopping import comparison_request, eligible_products, ranked
from memory.db import init_db, load_workflow
from schemas import ChatRequest
from tools import autonomy
from test_agent_runtime import decision


REQUEST = ("Busca tres kits de RAM DDR5 de 32 GB en Amazon y Mercado Libre, "
           "compáralos y abre el más barato")


def item(title, price=None, shipping="", suffix="kit"):
    return {
        "title": title, "price": price, "shipping_text": shipping,
        "url": f"https://example.org/{suffix}",
    }


class ShoppingTests(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_focus_change_saves_a_checkpoint_without_clicking(self):
        window = (4, "Calculadora", (0, 0, 800, 520))
        snapshot = (window, 800, 520, monotonic(), True)
        tools = {name: {"parameters": {}} for name in ("open_allowed_app", "look_at_screen", "click")}
        payload = ChatRequest(message="Abre Calculadora y pulsa siete", mode="agent", session_id="focus")
        responses = [
            decision("open_allowed_app", arguments={"app": "calc.exe"}),
            decision("look_at_screen"),
            decision("click", arguments={"point_2d": [500, 500]}),
            decision("open_allowed_app", arguments={"app": "calc.exe"}),
            decision("look_at_screen"),
            decision("click", arguments={"point_2d": [500, 500]}),
            decision("look_at_screen"),
            decision("finish", status="verified", evidence=4, reply="Resultado comprobado."),
        ]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(settings, "database_path", str(Path(directory) / "test.db")),
            patch.object(settings, "control_max_steps", 8),
            patch.object(settings, "control_allowed_windows_raw", "Calculadora"),
            patch.object(autonomy, "audit"),
            patch.object(agent.model_router, "generate_response", AsyncMock(side_effect=responses)),
            patch.object(agent, "execute_tool", return_value={"result": {"app": "calc.exe"}}) as execute,
            patch.object(agent, "_observe_screen", return_value=({"role": "user", "content": "captura"}, snapshot)),
            patch.object(agent, "foreground_window_state", return_value=(5, "Otra", (0, 0, 800, 520))) as foreground,
            patch.object(agent, "window_at_point", return_value=4),
            patch.object(agent, "window_titles", return_value=["Otra"]),
        ):
            init_db()
            autonomy.begin()
            try:
                result = await agent.run_agent_loop([], payload, tools)
                self.assertEqual(result["task_status"], "blocked")
                checkpoint = load_workflow("focus", "desktop")
                self.assertEqual(checkpoint["window"], "Calculadora")
                self.assertEqual([step["tool"] for step in checkpoint["completed"]], ["open_allowed_app"])
                resumed = await agent.run_agent_loop([], payload, tools, checkpoint)
                self.assertIn("No pude volver a «Calculadora»", resumed["assistant_reply"])
                execute.assert_called_once()
                foreground.return_value = window
                resumed = await agent.run_agent_loop([], payload, tools, checkpoint)
                self.assertEqual(resumed["task_status"], "verified")
                self.assertIsNone(load_workflow("focus", "desktop"))
            finally:
                autonomy.end()
            self.assertEqual([call.args[0] for call in execute.call_args_list], ["open_allowed_app", "click"])

    def test_ranking_excludes_loose_modules_and_separates_currencies(self):
        state = comparison_request(REQUEST)
        state["results"]["amazon"] = eligible_products([
            item("DDR5 32 GB", "COP 10"),
            item("DDR5 32 GB (2 x 16 GB)", "COP 90", "Envío COP 25", "first"),
            item("DDR5 32 GB (2 x 16 GB)", "COP 100", "Envío gratis", "second"),
            item("DDR5 32 GB (2 x 16 GB)"),
        ], "amazon", 32)
        state["results"]["mercadolibre"] = eligible_products([
            item("DDR5 32 GB (2×16 GB)", "USD 10", suffix="dollars"),
        ], "mercadolibre", 32)
        shown = ranked(state)
        self.assertEqual([i["url"].split("/")[-1] for i in shown], ["second", "first", "dollars"])
        self.assertTrue(shown[0]["by_total"])
        self.assertFalse(shown[2]["by_total"])
        state["results"]["mercadolibre"].append(
            eligible_products([item("DDR5 32 GB (2×16 GB)", "$110")], "mercadolibre", 32)[0],
        )
        shown = ranked(state)
        self.assertEqual(shown[0]["url"], "https://example.org/first")
        self.assertFalse(shown[0]["by_total"])

    async def test_partial_comparison_resumes_only_the_pending_shop(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(settings, "database_path", str(Path(directory) / "test.db")),
            patch.object(settings, "control_autonomy", True),
            patch.object(autonomy, "audit"),
            patch("core.shopping.read_shop_search", side_effect=[
                {"search_results": [item("Amazon DDR5 (2 x 16 GB)", "COP 120", suffix="a")]},
                {"search_blocked": True},
                {"search_results": [item("Mercado DDR5 (2×16 GB)", "$100", suffix="m")]},
            ]) as read,
            patch("core.agent_service.execute_tool", return_value={"result": {"status": 200}}) as open_tab,
        ):
            init_db()

            async def ask(message, session="shopping-test"):
                return await handle_chat(ChatRequest(message=message, session_id=session, mode="chat"))

            self.assertEqual((await ask(REQUEST)).task_status, "blocked")
            self.assertEqual(load_workflow("shopping-test", "comparison")["pending"], ["mercadolibre"])
            open_tab.assert_not_called()
            init_db()
            self.assertEqual((await ask("continúa")).task_status, "verified")
            self.assertEqual([c.args[1] for c in read.call_args_list], ["amazon", "mercadolibre", "mercadolibre"])
            self.assertTrue(read.call_args.kwargs["resume"])
            self.assertEqual(open_tab.call_args.args[1]["url"], "https://example.org/m")
            self.assertIn("Amazon DDR5", (await ask("¿cuál era el segundo?")).assistant_response)
            self.assertEqual((await ask("abre el segundo")).task_status, "verified")
            self.assertEqual(open_tab.call_args.args[1]["url"], "https://example.org/a")
            self.assertIn("No hay", (await ask("¿cuál era el segundo?", "other")).assistant_response)


if __name__ == "__main__":
    unittest.main()
