import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.opera_music as opera_music


class _OfflineBridge(opera_music.OperaMusicBridge):
    """Puente arrancado sin ninguna extensión conectada."""

    def start(self):
        pass


class OperaMusicTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name) / "opera-music"
        connection = self.folder / "connection.js"
        for name, value in (("EXTENSION_DIR", self.folder), ("_CONNECTION", connection)):
            patcher = mock.patch.object(opera_music, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_stage_extension_copies_files_and_keeps_the_token(self):
        folder = opera_music.stage_extension()

        self.assertEqual(folder, self.folder)
        for name in ("manifest.json", "background.js", "player.js"):
            self.assertEqual(
                (folder / name).read_bytes(), (opera_music._SOURCE / name).read_bytes(),
            )
        token = self._token()
        self.assertTrue(token)

        opera_music.stage_extension()
        self.assertEqual(self._token(), token)

    def test_commands_without_extension_explain_how_to_install_it(self):
        bridge = _OfflineBridge()

        self.assertFalse(bridge.connected)
        for message, status in (
            bridge.play("Instant Crush"),
            bridge.pause(),
            bridge.show(),
            bridge.skip("next"),
        ):
            self.assertEqual(status, "error")
            self.assertIn("Instalar en Opera", message)

    def test_play_sends_every_title_candidate(self):
        bridge = _OfflineBridge()
        requests = []

        def fake_request(request):
            requests.append(request)
            return {"playing": True, "title": "Moonlight Sunrise"}

        bridge._request = fake_request

        message, status = bridge.play(["Moonlight Sunrise", "Moonlight Sundays"])
        self.assertEqual((message, status), ("Reproduciendo Moonlight Sunrise.", "verified"))
        self.assertEqual(requests[0]["queries"], ["Moonlight Sunrise", "Moonlight Sundays"])
        self.assertEqual(requests[0]["query"], "Moonlight Sunrise")

        bridge.play("Instant Crush")
        self.assertEqual(requests[1]["queries"], ["Instant Crush"])

    def test_controls_use_windows_when_extension_reports_no_active_tab(self):
        bridge = _OfflineBridge()
        with mock.patch.object(opera_music, "_send_media_key", return_value=("Enviada", "sent")) as send:
            self.assertEqual(bridge.control("next"), ("Enviada", "sent"))
            bridge._request = mock.Mock(return_value={"systemFallback": True})
            self.assertEqual(bridge.control("resume"), ("Enviada", "sent"))
        bridge._request.assert_called_once_with({"type": "resume", "preferActiveSession": True})
        self.assertEqual(send.call_args_list, [mock.call("next"), mock.call("resume")])

    def test_tab_confirmation_or_error_does_not_repeat_the_control_in_windows(self):
        bridge = _OfflineBridge()
        bridge._request = mock.Mock(side_effect=[{"paused": True}, {"error": "Sin confirmación"}])
        with mock.patch.object(opera_music, "_send_media_key") as send:
            self.assertEqual(bridge.control("pause")[1], "verified")
            self.assertEqual(bridge.control("previous"), ("Sin confirmación", "error"))
        send.assert_not_called()

    def _token(self):
        source = (self.folder / "connection.js").read_text(encoding="utf-8")
        return json.loads(source.split("=", 1)[1].strip().removesuffix(";"))["token"]


if __name__ == "__main__":
    unittest.main()
