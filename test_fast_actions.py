import unittest
from unittest import mock

from core.fast_actions import looks_like_action, looks_like_live_question, match_fast_action
from tools.apps import resolve_folder, search_url


class FastActionTests(unittest.TestCase):
    def setUp(self):
        # Aísla las pruebas de los favoritos reales del equipo.
        empty = mock.patch("tools.bookmarks.load_bookmarks", return_value={})
        self.addCleanup(empty.stop)
        empty.start()

    def test_installed_app_commands_use_the_broad_launcher(self):
        for message in ("abre discord", "abre steam", "abre el administrador de tareas"):
            action = match_fast_action(message)
            self.assertIsNotNone(action, message)
            self.assertEqual(action["tool"], "open_application", message)

    def test_search_commands_open_the_real_opera(self):
        cases = {
            "busca recetas de pasta": ("google", "recetas de pasta"),
            "busca gatos en opera": ("opera", "gatos"),
            "abre youtube y busca kesto": ("youtube", "kesto"),
        }
        for message, (site, query) in cases.items():
            action = match_fast_action(message)
            self.assertIsNotNone(action, message)
            key, url = search_url(site, query)
            self.assertEqual(action["tool"], "open_in_opera", message)
            self.assertEqual(action["arguments"]["url"], url, message)
            self.assertTrue(action["arguments"]["read_title"], message)

    def test_catalog_orders_search_inside_the_service(self):
        cases = {
            "abre en netflix, la nobleza de las flores": ("netflix", "la nobleza de las flores"),
            "Abre en netflix los diarios de la boticaria": ("netflix", "los diarios de la boticaria"),
            "abre en disney+ moana": ("disney", "moana"),
            "abre en prime video the boys": ("primevideo", "the boys"),
        }
        for message, (site, query) in cases.items():
            action = match_fast_action(message)
            self.assertIsNotNone(action, message)
            key, url = search_url(site, query)
            self.assertEqual(action["tool"], "open_in_opera", message)
            self.assertEqual(action["arguments"]["url"], url, message)

    def test_catalog_order_keeps_the_profile_as_an_argument(self):
        action = match_fast_action('Abre en netflix la nobleza de las flores con el perfil "Messi"')
        self.assertEqual(action["arguments"]["site"], "netflix")
        self.assertEqual(action["arguments"]["query"], "la nobleza de las flores")
        self.assertEqual(action["arguments"]["profile"], "Messi")

    def test_action_orders_are_detected_outside_agent_mode(self):
        self.assertTrue(looks_like_action("cierra las ventanas de busqueda del clima"))
        self.assertTrue(looks_like_action("puedes abrirme la calculadora?"))
        self.assertFalse(looks_like_action("que clima hara manana?"))
        self.assertFalse(looks_like_action("explicame que es un closure"))

    def test_live_questions_are_routed_to_the_agent(self):
        self.assertTrue(looks_like_live_question("que clima hara manana?"))
        self.assertTrue(looks_like_live_question("a como esta el dolar hoy"))
        self.assertFalse(looks_like_live_question("que es el clima organizacional?"))
        self.assertFalse(looks_like_live_question("hola como estas"))

    def test_url_with_explicit_browser_goes_to_the_real_opera(self):
        action = match_fast_action("abre wikipedia.org en mi opera")
        self.assertEqual(action["tool"], "open_in_opera")
        self.assertEqual(action["arguments"]["url"], "https://wikipedia.org")

    def test_plain_url_opens_in_the_real_opera(self):
        for message in ("abre wikipedia.org", "abre https://example.com"):
            action = match_fast_action(message)
            self.assertEqual(action["tool"], "open_in_opera", message)
            self.assertIn("url", action["arguments"], message)

    def test_url_and_title_request_uses_the_real_opera(self):
        action = match_fast_action("abre https://example.net y dime el t\u00edtulo")
        self.assertEqual(action["tool"], "open_in_opera")
        self.assertEqual(action["arguments"]["url"], "https://example.net")
        self.assertTrue(action["arguments"]["read_title"])

    def test_known_folders_use_the_explorer(self):
        action = match_fast_action("abre descargas")
        if action is None:
            self.skipTest("este equipo no tiene una carpeta de descargas accesible")
        self.assertEqual(action["tool"], "open_folder")
        self.assertTrue(action["arguments"]["path"].lower().endswith("downloads"))

    def test_non_app_orders_fall_through_to_the_agent(self):
        self.assertIsNone(match_fast_action("abre el archivo notas.txt"))
        self.assertIsNone(match_fast_action("abre el clima en medellin"))
        self.assertIsNone(match_fast_action("explica la fotosintesis y luego resume"))

    def test_search_urls_resolve_aliases(self):
        self.assertEqual(search_url("opera", "a b")[0], "google")
        self.assertEqual(search_url("mi navegador", "a b")[0], "google")
        self.assertEqual(search_url("mercado libre", "zapatillas")[0], "mercadolibre")


if __name__ == "__main__":
    unittest.main()
