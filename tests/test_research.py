import unittest
from unittest.mock import patch

from ia_suprema.research import (
    _SearchParser, _validate_public_url, github_create_pr, github_read_file,
)


class ResearchSafetyTests(unittest.TestCase):
    def test_private_and_local_addresses_are_rejected(self):
        for url in (
            "http://127.0.0.1/",
            "http://10.0.0.5/",
            "http://192.168.1.20/",
            "http://localhost/",
            "https://printer.local/",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _validate_public_url(url)

    def test_public_hostname_is_allowed_after_public_dns_resolution(self):
        with patch("ia_suprema.research.socket.getaddrinfo", return_value=[
            (2, 1, 6, "", ("93.184.216.34", 443))
        ]):
            self.assertEqual(
                _validate_public_url("https://example.com/docs?q=1#section"),
                "https://example.com/docs?q=1",
            )

    def test_hostname_resolving_to_private_address_is_rejected(self):
        with patch("ia_suprema.research.socket.getaddrinfo", return_value=[
            (2, 1, 6, "", ("192.168.1.2", 443))
        ]):
            with self.assertRaises(ValueError):
                _validate_public_url("https://example.com/")

    def test_search_parser_extracts_title_url_and_snippet(self):
        parser = _SearchParser()
        parser.feed(
            '<a class="result__a" href="https://example.org/page">Example title</a>'
            '<a class="result__snippet">Useful summary</a>'
        )
        self.assertEqual(parser.items[0]["title"], "Example title")
        self.assertEqual(parser.items[0]["url"], "https://example.org/page")
        self.assertEqual(parser.snippets[0], "Useful summary")

    def test_remote_file_read_decodes_base64(self):
        payload = '{"type":"file","encoding":"base64","content":"cHJpbnQoJ2hpJyk=","html_url":"https://github.com/o/r/blob/main/a.py"}'
        with patch("ia_suprema.research._run_gh", return_value=payload) as run:
            result = github_read_file("owner/repo", "src/a.py", "main")
        self.assertIn("print('hi')", result)
        run.assert_called_once()
        self.assertIn("repos/owner/repo/contents/src/a.py?ref=main", run.call_args.args[0][1])

    def test_pull_request_creation_only_accepts_task_branches(self):
        with self.assertRaises(ValueError):
            github_create_pr("owner/repo", "main", "main", "title", "body")


if __name__ == "__main__":
    unittest.main()
