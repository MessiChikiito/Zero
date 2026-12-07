import asyncio
import json
import os
import unittest
from contextlib import asynccontextmanager
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image

from core.on_demand_ai import (
    AICancelled, AIUnavailable, LOCAL_CONTEXT, TEXT_MODEL, OnDemandAI, _describe_window,
    _stream_ollama_text, ensure_local_ollama, game_gpu_load,
)
from core.voice_intent import AI_EXPLAIN_WINDOW, AI_MODE_OFF, AI_MODE_ON, resolve_command


class OnDemandAITests(unittest.TestCase):
    def test_legacy_ollama_thinking_tags_are_not_displayed(self):
        self.assertEqual(OnDemandAI._answer("qwen3:4b", "borrador</think>\n4"), ("qwen3:4b", "4"))
        with self.assertRaises(AIUnavailable):
            OnDemandAI._answer("qwen3:4b", "<think>Respuesta incompleta")

    def test_voice_commands_resolve_without_calibration(self):
        for phrase, command in (
            ("Modo IA", AI_MODE_ON), ("Explícame esta ventana", AI_EXPLAIN_WINDOW),
            ("Sal del modo IA", AI_MODE_OFF),
        ):
            self.assertEqual(resolve_command(phrase, exact_only=True), command)

    def test_game_gpu_excludes_browser_wallpaper_and_other_engines(self):
        rows = [
            {"name": "wallpaper64.exe", "path": r"D:\steamapps\common\wallpaper_engine\wallpaper64.exe",
             "engine": "a", "load": 90},
            {"name": "opera.exe", "path": None, "engine": "a", "load": 97},
            {"name": "cs2.exe", "path": None, "engine": "a", "load": 41},
            {"name": "juego.exe", "path": r"D:\steamapps\common\Juego\juego.exe", "engine": "a", "load": 21},
            {"name": "FortniteClient-Win64-Shipping.exe", "path": None, "engine": "b", "load": 35},
        ]
        self.assertEqual(game_gpu_load(rows), 62)
        self.assertEqual(game_gpu_load(rows[:2], ("opera.exe", "wallpaper64.exe")), 0)

    def test_high_gpu_missing_dedicated_key_never_loads_a_local_model(self):
        with (
            patch.dict(os.environ, {"ZERO_AI_DEEPSEEK_FLASH_KEY": "", "DEEPSEEK_API_KEY": "old"}),
            patch("core.on_demand_ai.windows_game_gpu", return_value=60),
            patch("core.on_demand_ai._post") as post,
        ):
            with self.assertRaisesRegex(AIUnavailable, "Configura la clave"):
                OnDemandAI().ask("Hola")
        post.assert_not_called()

    def test_flash_uses_only_dedicated_key_and_never_captures_window(self):
        capture = Mock()
        with (
            patch.dict(os.environ, {"ZERO_AI_DEEPSEEK_FLASH_KEY": "sample", "DEEPSEEK_MODEL": "deepseek-v4-pro"}),
            patch("core.on_demand_ai.windows_game_gpu", return_value=72),
            patch("core.on_demand_ai._post", return_value={"choices": [{"message": {"content": "Hola"}}]}) as post,
        ):
            service = OnDemandAI()
            self.assertEqual(service.ask("Hola", exchanges=[("Dato privado", "Recibido")]),
                             ("deepseek-flash", "Hola"))
            with self.assertRaisesRegex(AIUnavailable, "necesita Ollama local"):
                service.ask("Describe", window=True, capture=capture)
        capture.assert_not_called()
        post.assert_called_once()
        url, payload = post.call_args.args
        self.assertEqual(url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertEqual(post.call_args.kwargs, {"key": "sample"})
        self.assertEqual(len(payload["messages"]), 2)
        self.assertEqual(payload["messages"][-1], {"role": "user", "content": "Hola"})

    def test_text_history_sends_recent_complete_pairs_and_current_prompt_once(self):
        exchanges = [("Antiguo", "á" * 600), ("Primer mensaje", "Primera respuesta"), ("Segundo", "Recibido")]
        with (
            patch("core.on_demand_ai.windows_game_gpu", return_value=0),
            patch("core.on_demand_ai.ensure_local_ollama", return_value=True),
            patch("core.on_demand_ai._stream_ollama_text", return_value="Respuesta") as stream,
        ):
            OnDemandAI().ask("¿Qué recuerdas?", exchanges=exchanges)
            payload = stream.call_args.args[0]
            self.assertEqual(payload["options"]["num_ctx"], LOCAL_CONTEXT)
            self.assertEqual(payload["messages"][1:], [
                {"role": "user", "content": "Primer mensaje"},
                {"role": "assistant", "content": "Primera respuesta"},
                {"role": "user", "content": "Segundo"},
                {"role": "assistant", "content": "Recibido"},
                {"role": "user", "content": "¿Qué recuerdas?"},
            ])
            OnDemandAI().ask("x" * 1800, exchanges=exchanges)
            self.assertEqual(len(stream.call_args.args[0]["messages"]), 2)

    def test_local_models_use_keep_alive_and_release_previous_and_on_exit(self):
        with (
            patch("core.on_demand_ai.windows_game_gpu", return_value=0),
            patch("core.on_demand_ai.ensure_local_ollama", return_value=True) as ready,
            patch("core.on_demand_ai._post") as post,
            patch("core.on_demand_ai._stream_ollama_text", return_value="Respuesta") as stream,
        ):
            service = OnDemandAI()
            self.assertEqual(service.ask("Hola"), (TEXT_MODEL, "Respuesta"))
            service.ask("Describe", window=True, capture=lambda: Image.new("RGB", (10, 10)))
            service.unload()
        text_payload = stream.call_args_list[0].args[0]
        self.assertTrue(text_payload["stream"])
        self.assertEqual((text_payload["model"], text_payload["keep_alive"]), (TEXT_MODEL, "2m"))
        self.assertEqual(text_payload["messages"][-1]["content"], "Hola")
        args = [call.args for call in post.call_args_list]
        self.assertTrue(all(url.startswith("http://127.0.0.1:11434/") for url, _ in args))
        self.assertEqual([(payload["model"], payload["keep_alive"]) for _, payload in args],
                         [(TEXT_MODEL, 0), ("qwen2.5vl:3b", 0)])
        vision_payload, preview, _ = stream.call_args_list[1].args
        self.assertIn("images", vision_payload["messages"][-1])
        self.assertIsNone(preview)
        self.assertEqual(ready.call_count, 2)

    def test_vision_timeout_closes_the_connection(self):
        closed = Event()

        async def waiting(*_):
            try:
                await asyncio.sleep(30)
            finally:
                closed.set()

        with (
            patch("core.on_demand_ai.VISION_TIMEOUT", 0.02),
            patch("core.on_demand_ai._read_ollama_text", waiting),
            self.assertRaisesRegex(AIUnavailable, "tardó demasiado"),
        ):
            asyncio.run(_describe_window({}, Event()))
        self.assertTrue(closed.is_set())

    def test_start_ollama_waits_for_the_local_endpoint(self):
        with (
            patch("core.on_demand_ai.httpx.Client") as client,
            patch("core.on_demand_ai.shutil.which", return_value="ollama"),
            patch("core.on_demand_ai.subprocess.Popen") as spawn,
            patch("core.on_demand_ai.time.sleep"),
        ):
            client.return_value.__enter__.return_value.get.side_effect = [
                Mock(is_success=False), Mock(is_success=True),
            ]
            self.assertTrue(ensure_local_ollama())
        spawn.assert_called_once()
        self.assertEqual(spawn.call_args.args[0], ["ollama", "serve"])

    def test_stream_shows_only_final_content_when_reasoning_tags_are_split(self):
        class Response:
            def raise_for_status(self):
                pass

            async def aiter_lines(self):
                for chunk in ("<thi", "nk>Borrador</th", "ink>Se completó ", "el 75 %."):
                    yield json.dumps({"message": {"content": chunk, "thinking": "oculto"}})
                yield '{"done":true}'

        @asynccontextmanager
        async def stream(*args, **kwargs):
            yield Response()

        @asynccontextmanager
        async def client(*args, **kwargs):
            yield Mock(stream=stream)

        chunks = []
        with patch("core.on_demand_ai.httpx.AsyncClient", client):
            self.assertEqual(asyncio.run(_stream_ollama_text({}, chunks.append, None)),
                             "Se completó el 75 %.")
        self.assertEqual(chunks, ["Se completó ", "el 75 %."])

    def test_cancel_closes_a_waiting_stream(self):
        cancel = Event()
        closed = Event()

        async def waiting(*_):
            try:
                cancel.set()
                await asyncio.sleep(30)
            finally:
                closed.set()

        with patch("core.on_demand_ai._read_ollama_text", waiting):
            with self.assertRaises(AICancelled):
                asyncio.run(_stream_ollama_text({}, None, cancel))
        self.assertTrue(closed.is_set())
