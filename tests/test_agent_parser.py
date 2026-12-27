import unittest
from ia_suprema.agent import parse_assistant_payload

class AssistantPayloadTests(unittest.TestCase):
    def test_message_payload(self):
        self.assertEqual(parse_assistant_payload('{"kind":"message","text":"Olá!"}'), {"kind": "message", "text": "Olá!"})

    def test_action_payload(self):
        result = parse_assistant_payload('{"kind":"action","tool":"open_terminal","arguments":{},"reason":"Abrir console"}')
        self.assertEqual(result["kind"], "action")
        self.assertEqual(result["tool"], "open_terminal")

    def test_plain_text_is_not_a_command(self):
        result = parse_assistant_payload("rm -rf ~/Documents")
        self.assertEqual(result["kind"], "message")
        self.assertNotIn("tool", result)

    def test_invalid_action_shape_is_not_executable(self):
        result = parse_assistant_payload('{"kind":"action","tool":"run_shell","arguments":{"cmd":"whoami"}}')
        self.assertEqual(result["kind"], "message")

if __name__ == "__main__":
    unittest.main()
