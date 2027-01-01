"""NetSight 图鉴最小冒烟测试。"""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from netsight import __version__
from netsight.cli import main


class TestSmoke(unittest.TestCase):
    def test_version_string(self) -> None:
        self.assertEqual(__version__, "0.1.0")

    def test_cli_info_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["info"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["version"], __version__)
        self.assertIn("parser", data["modules"])


if __name__ == "__main__":
    unittest.main()
