import unittest
from unittest import mock

from core.voice_intent import PLAY_EXPLOSION, display_name, resolve_command
from core.wake_word import confirms_wake, editable_commands, spoken_command


class VoiceIntentTests(unittest.TestCase):
    def setUp(self):
        # Los favoritos del equipo no deben cambiar el resultado esperado.
        patcher = mock.patch("core.voice_intent._bookmark_url", return_value=None)
        self.addCleanup(patcher.stop)
        patcher.start()
        names = mock.patch("tools.bookmarks.bar_names", return_value=[])
        self.addCleanup(names.stop)
        names.start()

    def test_bookmarks_are_preferred_when_they_exist(self):
        with mock.patch(
            "core.voice_intent._bookmark_url",
            side_effect=lambda text, exact_only: (
                "https://mail.google.com/" if text == "gmail" else None
            ),
        ):
            self.assertEqual(resolve_command("abre gmail"), "abre https://mail.google.com/")
    def test_misheard_app_names_resolve_to_the_right_target(self):
        cases = {
            "abre imagen kraft": "abre minecraft",
            "abre main kraft": "abre minecraft",
            "abre main craft": "abre minecraft",
            "lanza fort night": "abre fortnite",
            "abre you tube": "abre youtube.com",
        }
        for heard, expected in cases.items():
            self.assertEqual(resolve_command(heard), expected, heard)

    def test_polite_prefix_and_filler_are_ignored(self):
        self.assertEqual(resolve_command("oye zero, abre minecraft"), "abre minecraft")
        self.assertEqual(resolve_command("por favor abre netflix"), "abre netflix.com")

    def test_sites_open_urls_and_keep_opera_when_requested(self):
        self.assertEqual(resolve_command("abre la página web de youtube"), "abre youtube.com")
        self.assertEqual(resolve_command("abre youtube en opera"), "abre youtube.com en mi opera")

    def test_plain_app_names_still_work(self):
        self.assertEqual(resolve_command("abre discord"), "abre discord")
        self.assertEqual(resolve_command("abre el bloc de notas"), "abre bloc de notas")

    def test_non_commands_are_rejected(self):
        self.assertIsNone(resolve_command("cuéntame una historia"))
        self.assertIsNone(resolve_command(""))

    def test_explosion_accepts_a_full_phrase_and_can_be_trained(self):
        self.assertEqual(spoken_command("¡Explota!"), PLAY_EXPLOSION)
        self.assertIsNone(spoken_command("ayer dije explota"))
        self.assertIn(PLAY_EXPLOSION, editable_commands())

    def test_opera_music_and_netflix_profile_phrases(self):
        from core.voice_intent import OPEN_NETFLIX_MESSI, PLAY_OPERA_MUSIC

        self.assertEqual(spoken_command("Pon música."), PLAY_OPERA_MUSIC)
        self.assertEqual(spoken_command("Reproduce música en Opera"), PLAY_OPERA_MUSIC)
        self.assertEqual(spoken_command("Abre Netflix"), OPEN_NETFLIX_MESSI)
        self.assertEqual(spoken_command("Abre Netflix con el perfil Messi"), OPEN_NETFLIX_MESSI)
        self.assertIsNone(spoken_command("ayer dije pon música"))

    def test_local_questions_and_scoped_choice_answers(self):
        from datetime import datetime
        from core.voice_intent import followup_answer, local_answer

        now = datetime(2026, 11, 30, 17, 5)
        self.assertEqual(spoken_command("qué hora es"), "que hora es")
        self.assertEqual(local_answer("¿Qué hora es?", now), "Son las 17:05.")
        self.assertEqual(local_answer("¿Cuál es la fecha?", now), "Hoy es lunes 30 de noviembre de 2026.")
        self.assertEqual(followup_answer("abre una herramienta", "la calculadora"), "abre calculadora")
        self.assertEqual(followup_answer("abre un sitio", "Wikipedia"), "abre wikipedia.org")
        self.assertEqual(followup_answer("abre un navegador", "Opera"), "abre opera")
        self.assertIsNone(followup_answer("abre un navegador", "abre calculadora"))
        self.assertIsNone(resolve_command("Netflix", exact_only=True))

    def test_trace_separates_transcripts_and_handles_missing_grammar(self):
        from core.wake_word import voice_trace_line

        line = voice_trace_line("orden", "ayer\nllamada", "descartada")
        self.assertIn('Moonshine="ayer llamada"', line)
        self.assertNotIn("\n", line)

    def test_installed_names_with_en_and_virtual_folders(self):
        with mock.patch("tools.apps.exact_voice_app", side_effect=lambda text, **opts: text if text == "teclado en pantalla" else None):
            self.assertEqual(spoken_command("abre teclado en pantalla"), "abre teclado en pantalla")
            self.assertIsNone(spoken_command("abre una ventana en mi casa"))
        self.assertEqual(spoken_command("abre papelera de reciclaje"), "abre papelera de reciclaje")

    def test_catalog_variants_use_exact_phrases_and_require_a_current_destination(self):
        with mock.patch(
            "tools.apps._steam_game_entries", return_value=[("ULTRAKILL", "123")]
        ), mock.patch("tools.apps._start_menu_index", return_value={"armoury crate": "armoury.lnk"}), mock.patch(
            "tools.apps._start_apps_index", return_value={}
        ), mock.patch("tools.apps._app_paths_index", return_value={}):
            self.assertEqual(spoken_command("Juega a Ultra Kill en Steam."), "juega a ultrakill en steam")
            self.assertEqual(spoken_command("Abre Armory Create."), "abre armoury crate")
            self.assertEqual(spoken_command("Abre Crom."), "abre chrome")
            self.assertIsNone(spoken_command("ayer dije abre armory create"))
            self.assertIsNone(spoken_command("sin texto"))
            with mock.patch("tools.apps._steam_game_entries", return_value=[]):
                self.assertIsNone(spoken_command("Juega a Ultra Kill en Steam."))

    def test_fortnite_transcriptions_from_voice_log(self):
        with mock.patch("core.wake_word.read_settings", return_value={"aliases": {}}):
            for phrase in (
                "Aure for Night.",
                "aure fort knight",
                "Aura Informate.",
                "Aure for Mate.",
                "Aura y Fortnite.",
                "ahora es fortnite",
            ):
                with self.subTest(phrase=phrase):
                    self.assertEqual(spoken_command(phrase), "abre fortnite")
            self.assertIsNone(spoken_command("ayer dije aura y fortnite"))

    def test_display_name_prefers_human_labels(self):
        self.assertEqual(display_name("minecraft"), "Minecraft")
        self.assertEqual(display_name("youtube.com"), "YouTube")
        self.assertEqual(display_name("nier automata"), "NieR:Automata")

    def test_play_verb_is_understood(self):
        self.assertEqual(resolve_command("juega a minecraft"), "abre minecraft")

    def test_wake_transcription_requires_a_complete_variant(self):
        for phrase in ("Hola, Zero.", "Oye cero", "Ola Cero.", "hoy cero", "Hoy es cero.", "Hoy es Zero.",
                       "hoy es oro", "Oye, cerro.", "Hoy es enero.", "¡Oíslo!", "Oye, eso no.",
                       "Oye, solo.", "oísdro.", "oyeselo", "oye, se lo"):
            self.assertTrue(confirms_wake(phrase))
        for phrase in ("", "Hola", "cero", "hoy es cero grados", "me dijo oye cero ayer", "oye quiero un café",
                       "por eso", "hoy es enero y hace frío", "me dijo que hoy es oro", "oye eso no era para ti",
                       "oye solo un momento", "oye se lo doy"):
            self.assertFalse(confirms_wake(phrase))

    def test_wake_requires_both_checks_on_the_same_clip(self):
        import threading
        from unittest.mock import Mock, patch

        from core import wake_word

        class Finished(BaseException):
            pass

        stream = Mock()
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        stream.read.side_effect = [(bytes(1600), False)] * 4 + [Finished()]
        chunks = Mock()
        chunks.feed.side_effect = [b"no profile", b"unrelated", b"asr failure", b"confirmed"]
        on_wake = Mock(side_effect=lambda: self.assertEqual(stream.read.call_count, 4))
        session = threading.Event()
        with (patch("sounddevice.RawInputStream", return_value=stream),
              patch("core.voice_profile.input_device", return_value=(0, {"default_samplerate": 16000, "name": "prueba"})),
              patch("core.moonshine_asr.load_transcriber"),
              patch("core.moonshine_asr.SpeechChunks", return_value=chunks),
              patch("core.voice_profile.matches_profile", side_effect=[False, True, True, True]),
              patch("core.moonshine_asr.transcribe", side_effect=["Hola", RuntimeError("ASR"), "oísdro."]) as asr,
              patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": False})):
            with self.assertRaises(Finished):
                wake_word.listen_for_wake_word(on_wake, Mock(), Mock(), session)
        self.assertTrue(session.is_set())
        on_wake.assert_called_once()
        self.assertEqual([call.args[1] for call in asr.call_args_list], [b"unrelated", b"asr failure", b"confirmed"])

    def test_spoken_commands_reject_conversation_and_accept_known_variants(self):
        from core.voice_intent import local_answer

        self.assertEqual(spoken_command("Hola."), "hola")
        self.assertEqual(local_answer("hola"), "¡Hola! ¿En qué te ayudo?")
        self.assertEqual(spoken_command("Abre blog de notas."), "abre bloc de notas")
        self.assertEqual(spoken_command("Sierra."), "cerrar")
        self.assertEqual(spoken_command("Cerrar, cerrar."), "cerrar")
        self.assertEqual(spoken_command("Llamada disco."), "abre discord y conectate a la llamada")
        self.assertEqual(spoken_command("Llamada de Discovery."), "abre discord y conectate a la llamada")
        self.assertIsNone(spoken_command("Abre Discovery."))
        self.assertIsNone(spoken_command("La sierra está apagada."))
        self.assertIsNone(spoken_command("Abre la ventana de mi casa"))

if __name__ == "__main__":
    unittest.main()
