import colorsys
import unittest

from platzmacher import theme


def contrast(a, b):
    high, low = sorted((theme.brightness(a), theme.brightness(b)), reverse=True)
    return (high + .05) / (low + .05)


def hue(color):
    return colorsys.rgb_to_hsv(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0]


class DesignTests(unittest.TestCase):
    def test_ten_designs_with_matrix_first(self):
        self.assertEqual(len(theme.DESIGNS), 10)
        self.assertEqual(next(iter(theme.DESIGNS)), theme.DEFAULT)

    def test_everything_is_readable_and_copy_differs_from_keep(self):
        for name, d in theme.DESIGNS.items():
            pairs = [("KEEP", "KEEP_BG"), ("COPY", "COPY_BG"), ("KEEP", "PANEL"), ("COPY", "PANEL"),
                     ("COPY", "BG"), ("KEEP", "BG"), ("TEXT", "BG"), ("TEXT", "RAISED"), ("DIM", "BG"),
                     ("DIM", "PANEL"), ("ACCENT", "BG"), ("ACCENT", "RAISED"), ("STRONG", "RAISED"),
                     ("STRONG", "COPY_BG"), ("STRONG", "KEEP_BG")]
            for front, back in pairs:
                with self.subTest(design=name, front=front, back=back):
                    self.assertGreaterEqual(contrast(d[front], d[back]), 4.5)
            for back in ("SELECTED", "MOVE_BG", "TRASH_BG"):
                with self.subTest(design=name, back=back):
                    self.assertGreaterEqual(contrast("#ffffff", d[back]), 4.5)
            with self.subTest(design=name, check="Farbton"):
                distance = abs(hue(d["KEEP"]) - hue(d["COPY"]))
                self.assertGreater(min(distance, 1 - distance), .2)

    def test_unknown_design_falls_back(self):
        self.addCleanup(theme.use, theme.DEFAULT)
        self.assertEqual(theme.use("gibt es nicht"), theme.DEFAULT)


if __name__ == "__main__":
    unittest.main()
