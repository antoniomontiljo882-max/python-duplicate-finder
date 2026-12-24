import unittest

from platzmacher.app import eta_text, level_difference, share_bar, shorten_path


class TextTests(unittest.TestCase):
    def test_remaining_time(self):
        self.assertEqual([eta_text(s) for s in (None, 1, 7, 48, 65, 600, 5400)], [
            "Restzeit wird berechnet …", "gleich fertig", "noch etwa 7 Sekunden", "noch etwa 50 Sekunden",
            "noch etwa 1 Minute", "noch etwa 10 Minuten", "noch etwa 1 Std. 30 Min."])

    def test_levels_and_shares(self):
        self.assertEqual(level_difference(4, 0), "4 Ebenen tiefer als die Datei, die bleibt")
        self.assertEqual(level_difference(0, 1), "1 Ebene höher als die Datei, die bleibt")
        self.assertTrue(share_bar(.5).startswith("█" * 6 + "░" * 6))
        self.assertIn("<1 %", share_bar(.001))

    def test_long_path_keeps_the_end(self):
        path = r"2026-05-20\Galaxy A6\WhatsApp\WhatsApp Images"
        self.assertEqual(shorten_path(path, 30), r"…\WhatsApp\WhatsApp Images")
        self.assertEqual(shorten_path(path, 99), path)
        self.assertLessEqual(len(shorten_path("x" * 99, 30)), 30)


if __name__ == "__main__":
    unittest.main()
