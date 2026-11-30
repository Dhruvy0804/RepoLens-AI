import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.parser import PythonASTParser
from localization.json_response import extract_json_object
from localization.llm_client import LLMClient
from localization.llm_only import _parse_and_validate_predictions


class JSONResponseTests(unittest.TestCase):
    def test_localization_prompt_lists_only_offered_canonical_locations(self):
        from core.models import FunctionUnit
        from localization.llm_only import LLMOnlyLocalizer
        units = [FunctionUnit(file_path='src/bike.js',function_name='Bike',start_line=1,end_line=1,source_code='function Bike(c) { return c; }')]
        with patch('localization.llm_only.get_llm_client') as factory:
            factory.return_value.complete.return_value = ('{"predictions": [{"file":"src/bike.js","function":"Bike","reason":"identifier"}]}', {'total_tokens':10})
            result = LLMOnlyLocalizer().localize('test','colour error',units,'fixture','a'*40)
        self.assertEqual(result.status,'SUCCESS')
        self.assertEqual(result.context_coverage['included_functions'],1)
        self.assertIn('src/bike.js :: Bike',factory.return_value.complete.call_args.kwargs['user_prompt'])

    def test_ollama_schema_is_sent_to_decoder(self):
        client = LLMClient.__new__(LLMClient)
        client.provider, client.model = 'ollama', 'fixture'
        create = Mock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))],usage=None))
        client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        schema = {'type':'object','properties':{'summary':{'type':'string'}}}
        client.complete('Return JSON','Review',response_schema=schema)
        self.assertEqual(create.call_args.kwargs['response_format']['json_schema']['schema'],schema)

    def test_fenced_json_is_extracted_after_prose_and_other_code_blocks(self):
        payload = {"predictions": [{"file": "utils/image.py", "function": "preprocess", "reason": "Check dimensions"}]}
        fence = chr(96)*3
        text = "Explanation with braces {not JSON}.\n" + fence + "python\nimg.resize((width, height))\n" + fence
        text += "\nAnswer:\n" + fence + "json\n" + json.dumps(payload) + "\n" + fence
        self.assertEqual(extract_json_object(text), payload)

    def test_invalid_windows_escapes_truncation_and_prose_are_not_predictions(self):
        for text in [r'{"predictions": [{"file": "utils\image.py", "function": "preprocess"}]}',
                     '{"predictions": [{"file":"a.py","function":"a"}], "summary": "unfinished',
                     "The bug is probably in preprocess.", '{"predictions":[]',
                     '[{"file":"a.py","function":"a"}]']:
            with self.subTest(text=text):
                self.assertIsNone(extract_json_object(text))
        self.assertIsNone(extract_json_object('{"predictions":[]} and {"predictions":[{"file":"a.py"}]}'))

    def test_valid_escaping_and_code_strings_are_preserved(self):
        payload = {"code": 'print("hello")\npath = "C:\\\\folder"\n', "explanation": "Quoted code"}
        self.assertEqual(extract_json_object(json.dumps(payload)), payload)

    def test_providers_request_json_output_and_preserve_usage(self):
        for provider in ("ollama", "openai"):
            client = LLMClient.__new__(LLMClient)
            client.provider, client.model = provider, "fixture-model"
            create = Mock(return_value=SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"predictions":[]}'))],
                usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3, total_tokens=8)))
            client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            text, usage = client.complete("Return a JSON object", "Find the bug")
            self.assertEqual(create.call_args.kwargs["response_format"], {"type": "json_object"})
            self.assertEqual(json.loads(text), {"predictions": []})
            self.assertEqual(usage["total_tokens"], 8)

    def test_canonical_python_paths_and_repository_validation_still_apply(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "utils" / "image.py"
            path.parent.mkdir()
            path.write_text("def preprocess(image):\n    return image\n")
            units = PythonASTParser().parse_file(path, root)
            self.assertEqual(units[0].file_path, "utils/image.py")
            self.assertNotIn("\\", units[0].chunk_id)
            predictions, rejected = _parse_and_validate_predictions({"predictions": [
                {"file": "utils/image.py", "function": "preprocess"},
                {"file": "invented.py", "function": "invented"},
            ]}, units)
            self.assertEqual(len(predictions), 1)
            self.assertEqual(len(rejected), 1)


if __name__ == "__main__":
    unittest.main()
