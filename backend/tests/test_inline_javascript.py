import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.context import clean_context
from core.ingestion import scan_source_files
from core.models import PredictedLocation, ProposedFix
from core.parser import MultiFileParser
from verification.regression import generate_regression_test
from verification.sandbox import _apply_patch


class InlineJavaScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def parse(self, content, name="index.html"):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        files = scan_source_files(str(self.root), "mixed", ground_truth_exclusions=["ground_truth"])
        return MultiFileParser("mixed").parse_repository(files, self.root)

    def test_inline_functions_keep_html_lines_exact_source_and_comment_masking(self):
        source = '<html>\n<script>\n// function fake() {}\nfunction total(price) {\n  // BUG: hidden answer\n  return price / 5;\n}\n</script>\n<script type="module">\nconst checkout = (price) => {\n return total(price);\n};\n</script>\n</html>\n'
        units = self.parse(source)
        self.assertEqual({u.function_name for u in units}, {"total", "checkout"})
        total = next(u for u in units if u.function_name == "total")
        self.assertEqual(total.file_path, "index.html")
        self.assertEqual((total.start_line, total.end_line), (4, 7))
        self.assertIn(total.source_code, source)
        self.assertNotIn("BUG:", clean_context(total).source_code)
        checkout = next(u for u in units if u.function_name == "checkout")
        self.assertEqual(checkout.start_line, 10)
        self.assertIn("total", checkout.calls)
        self.assertIn("checkout", total.called_by)

    def test_json_external_scripts_comments_and_static_markup_are_not_functions(self):
        units = self.parse('<script type="application/ld+json">\nfunction fake() {}\n</script>\n'
                           '<script src="https://example.invalid/app.js">\nfunction remote() {}\n</script>\n'
                           '<!-- <script>\nfunction comment() {}\n</script> -->\n'
                           '<style>function cssFake() {}</style>\n<h1>Static page</h1>')
        self.assertEqual(units, [])

    def test_same_line_and_multiline_tags_can_be_patched_without_losing_html(self):
        source = '<html>\n<script\n type="text/javascript">function total(price) { return price / 5; }</script>\n</html>'
        unit = self.parse(source)[0]
        self.assertEqual(unit.start_line, 3)
        self.assertEqual(unit.source_code, "function total(price) { return price / 5; }")
        proposed = "function total(price) { return price * .8; }"
        fix = ProposedFix(file="index.html", function="total", current_code=unit.source_code,
                          proposed_code=proposed, diff="", minimal_change_description="",
                          why_this_fixes="", why_safe="", potential_side_effects="")
        success, error = _apply_patch(str(self.root), fix)
        self.assertTrue(success, error)
        self.assertEqual((self.root / "index.html").read_text(), source.replace(unit.source_code, proposed))

    def test_browser_regression_generation_does_not_pretend_node_can_import_html(self):
        prediction = PredictedLocation(rank=1, file="index.html", function="total",
                                       line_start=3, line_end=3, reason="fixture")
        with patch("verification.regression.get_llm_client") as client:
            result = generate_regression_test("wrong total", prediction, [], str(self.root), "fixture")
        client.assert_not_called()
        self.assertEqual(result["status"], "UNSUPPORTED")
        self.assertIn("browser", result["error"])

    def test_htm_files_are_scanned_and_pure_markup_has_no_function(self):
        self.assertEqual(self.parse("<h1>Hello</h1>", "page.htm"), [])
        units = self.parse("<script>function start() { return 1; }</script>", "page.htm")
        self.assertEqual(units[0].function_name, "start")
        self.assertEqual(units[0].file_path, "page.htm")


if __name__ == "__main__":
    unittest.main()
