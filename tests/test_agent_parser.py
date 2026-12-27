import unittest
from ia_suprema.agent import bound_history, parse_assistant_payload

class AssistantPayloadTests(unittest.TestCase):
    def test_bound_history_keeps_newest_messages_within_budget(self):
        history = [
            {"role": "user", "content": "old" * 100},
            {"role": "assistant", "content": "middle" * 100},
            {"role": "user", "content": "latest"},
        ]
        result = bound_history(history, max_characters=20)
        self.assertEqual(result[-1]["content"], "latest")
        self.assertLessEqual(sum(len(item["content"]) for item in result), 20)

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
