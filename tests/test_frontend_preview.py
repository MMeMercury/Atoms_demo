import unittest
from pathlib import Path


class FrontendPreviewTests(unittest.TestCase):
    def test_generated_vite_preview_keeps_same_origin_inside_sandbox(self) -> None:
        index = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn(
            'sandbox="allow-scripts allow-forms allow-modals allow-same-origin"',
            index,
        )


if __name__ == "__main__":
    unittest.main()
