#!/usr/bin/env python3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GLYPH_RENDERING_OPTION = "--client-option customGlyphs=false"


class TtydConfigTests(unittest.TestCase):
    def test_disables_xterm_custom_glyphs_in_every_service_path(self) -> None:
        runtime = (ROOT / "run-ttyd.sh").read_text()
        installer = (ROOT / "install.sh").read_text()

        self.assertIn(GLYPH_RENDERING_OPTION, runtime)
        self.assertIn(GLYPH_RENDERING_OPTION, installer)


if __name__ == "__main__":
    unittest.main()
