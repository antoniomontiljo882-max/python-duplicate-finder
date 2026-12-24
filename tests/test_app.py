import unittest

from platzmacher.app import eta_text, shorten_path


class TextTests(unittest.TestCase):
    def test_remaining_time(self):
        self.assertEqual([eta_text(s) for s in (None, 1, 7, 48, 65, 600, 5400)], [
            "Restzeit wird berechnet …", "gleich fertig", "noch etwa 7 Sekunden", "noch etwa 50 Sekunden",
            "noch etwa 1 Minute", "noch etwa 10 Minuten", "noch etwa 1 Std. 30 Min."])

    def test_long_path_keeps_the_end(self):
        path = r"2026-05-20\Galaxy A6\WhatsApp\WhatsApp Images"
        self.assertEqual(shorten_path(path, 30), r"…\WhatsApp\WhatsApp Images")
        self.assertEqual(shorten_path(path, 99), path)
        self.assertLessEqual(len(shorten_path("x" * 99, 30)), 30)


if __name__ == "__main__":
    unittest.main()
