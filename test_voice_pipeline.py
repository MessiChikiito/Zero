"""Frases dichas por el usuario → orden que Zero ejecuta.

Es el set dorado del pipeline de voz: si un cambio en el reconocimiento o en los
alias rompe una frase habitual, aparece aquí sin tener que probar con micrófono.
"""

import unittest

from core import voice_intent, wake_word

WS = voice_intent.WINDOWS_SHUTDOWN


class WakePhraseTests(unittest.TestCase):
    def test_wake_prefix_is_removed(self):
        self.assertEqual(wake_word.spoken_command("oye zero abre opera"), "abre opera")
        self.assertEqual(wake_word.spoken_command("oye cero abre opera"), "abre opera")

    def test_accents_and_case_are_ignored(self):
        self.assertEqual(wake_word.spoken_command("PON MÚSICA"), "pon musica")
        self.assertEqual(wake_word.spoken_command("Abre Opera"), "abre opera")

    def test_wake_confirmations(self):
        for phrase in ("Oye Zero", "hola cero", "Ola Zero", "oye zero"):
            with self.subTest(phrase=phrase):
                self.assertTrue(wake_word.confirms_wake(phrase))

    def test_a_command_is_not_a_wake_confirmation(self):
        for phrase in ("abre opera", "pon musica", "llamada disco"):
            with self.subTest(phrase=phrase):
                self.assertFalse(wake_word.confirms_wake(phrase))


class SpokenCommandTests(unittest.TestCase):
    CASES = {
        "abre opera": "abre opera",
        "abre el navegador": "abre navegador opera gx",
        "cierra la ventana": "cerrar",
        "pon musica": "pon musica",
        "pausa la musica": "pausa la musica",
        "siguiente cancion": "siguiente cancion",
        "que hora es": "que hora es",
        "que dia es hoy": "que dia es hoy",
        "apaga la pc": "apagar la pc",
        "abre configuracion": "abre configuracion",
        "llamada disco": "abre discord y conectate a la llamada",
        "entra a la llamada": "abre discord y conectate a la llamada",
    }

    def test_known_phrases_resolve_to_a_command(self):
        for phrase, expected in self.CASES.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(wake_word.spoken_command(phrase), expected)

    def test_unrelated_phrases_do_not_invent_commands(self):
        for phrase in ("cancela", "sube el volumen", "captura la pantalla", "quien eres",
                       "pon la cancion de moda"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(wake_word.spoken_command(phrase))

    def test_resolved_action_matches_the_spoken_command(self):
        for phrase in self.CASES:
            with self.subTest(phrase=phrase):
                self.assertEqual(wake_word.resolve_voice_action(phrase),
                                 wake_word.spoken_command(phrase))


class MusicChoiceTests(unittest.TestCase):
    CASES = {"opcion dos": 2, "pon la uno": 1, "cancion 3": 3, "elige la seis": 6,
             "opcion una": 1}

    def test_number_words_map_to_the_option(self):
        for phrase, expected in self.CASES.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(voice_intent.music_choice(phrase), expected)

    def test_out_of_range_is_ignored(self):
        for phrase in ("opcion siete", "opcion 0", "la uno", "ninguna"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(voice_intent.music_choice(phrase))


class FollowupTests(unittest.TestCase):
    def test_shutdown_answers(self):
        self.assertEqual(wake_word.followup_answer(WS, "sí"), "confirmar apagado")
        self.assertEqual(wake_word.followup_answer(WS, "no"), "cancelar apagado")

    def test_unknown_answer_returns_none(self):
        self.assertIsNone(wake_word.followup_answer(WS, "tal vez"))
        self.assertIsNone(wake_word.followup_answer("abre una herramienta", "photoshop"))

    def test_tool_answer(self):
        self.assertEqual(wake_word.followup_answer("abre una herramienta", "bloc de notas"),
                         "abre bloc de notas")
        self.assertEqual(wake_word.followup_answer("abre una herramienta", "pintura"), "abre paint")


class DiscordCallTests(unittest.TestCase):
    def test_call_phrases_are_recognized(self):
        for phrase in ("llamada disco", "entra a la llamada"):
            with self.subTest(phrase=phrase):
                self.assertEqual(voice_intent.discord_call_command(phrase),
                                 voice_intent.DISCORD_CALL)

    def test_leaving_the_call_is_not_a_call(self):
        for phrase in ("sal de la llamada", "termina la llamada"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(voice_intent.discord_call_command(phrase))


class LocalAnswerTests(unittest.TestCase):
    def test_time_and_date_are_answered_locally(self):
        self.assertIn("Son las", voice_intent.local_answer("qué hora es"))
        self.assertIn("Hoy es", voice_intent.local_answer("que día es hoy"))

    def test_questions_are_not_answered_locally(self):
        self.assertIsNone(voice_intent.local_answer("quien eres"))
        self.assertIsNone(voice_intent.local_answer("abre opera"))


if __name__ == "__main__":
    unittest.main()
