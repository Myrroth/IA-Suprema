import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ia_suprema.config import Settings
from ia_suprema.research_audit import ResearchEvidenceStore
from ia_suprema.research import (
    _PageMetadataParser, _SearchParser, _TrustedRedirect, _ensure_no_publish_secrets,
    _format_source_date, _url_is_trusted, _validate_public_url, fetch_trusted_webpage,
    github_create_pr, github_inspect_repository, github_list_commits, github_read_file,
    github_push_branch, search_trusted_web, search_web,
)


class ResearchSafetyTests(unittest.TestCase):

    def test_default_trusted_domains_are_present_and_custom_lists_are_sanitized(self):
        defaults = Settings().trusted_research_domains
        self.assertIn("gov.br", defaults)
        self.assertIn("docs.python.org", defaults)
        self.assertEqual(
            Settings.clean_trusted_research_domains([
                " GOV.BR. ", "docs.python.org", "https://evil.example",
                "*.example.com", "127.0.0.1", "gov.br",
            ]),
            ["gov.br", "docs.python.org"],
        )
        self.assertEqual(Settings.clean_trusted_research_domains([]), [])


    def test_trusted_domain_allowlist_is_sanitized_and_persisted_on_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_dir = root / "config"
            data_dir = root / "data"
            model_dir = data_dir / "models"
            config_dir.mkdir()
            (config_dir / "settings.json").write_text(
                json.dumps({
                    "trusted_research_domains": [
                        " GOV.BR. ", "docs.python.org", "https://evil.example", "*.example.com",
                    ],
                }),
                encoding="utf-8",
            )
            with patch("ia_suprema.config.APP_CONFIG_DIR", config_dir), \
                 patch("ia_suprema.config.APP_DATA_DIR", data_dir), \
                 patch("ia_suprema.config.MODEL_DIR", model_dir):
                settings = Settings.load()
            self.assertEqual(
                settings.trusted_research_domains,
                ["gov.br", "docs.python.org"],
            )
            persisted = json.loads((config_dir / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["trusted_research_domains"], ["gov.br", "docs.python.org"])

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

    def test_search_falls_back_to_bing_rss_when_duckduckgo_has_no_parseable_results(self):
        bing = """<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel><item>
        <title>Illuminati da Baviera - fonte histórica</title>
        <link>https://example.org/illuminati</link>
        <description>Adam Weishaupt fundou a sociedade em 1776.</description>
        </item></channel></rss>"""
        with patch(
            "ia_suprema.research._download_search_page",
            side_effect=["<html><body>HTML alterado</body></html>", bing],
        ) as download:
            result = search_web("Illuminati história")
        self.assertIn("provedor: Bing RSS", result)
        self.assertIn("Illuminati da Baviera", result)
        self.assertIn("https://example.org/illuminati", result)
        self.assertIn("Adam Weishaupt", result)
        self.assertEqual(download.call_count, 2)

    def test_search_uses_wikipedia_api_after_empty_duckduckgo_and_bing(self):
        wikipedia = json.dumps({
            "query": {"search": [{
                "title": "Illuminati",
                "snippet": "Sociedade secreta fundada em <span>1776</span>.",
            }]}
        })
        with patch(
            "ia_suprema.research._download_search_page",
            side_effect=[
                "<html></html>",
                "<rss><channel></channel></rss>",
                wikipedia,
            ],
        ) as download:
            result = search_web("Illuminati")
        self.assertIn("provedor: Wikipédia", result)
        self.assertIn("Illuminati", result)
        self.assertIn("https://pt.wikipedia.org/wiki/Illuminati", result)
        self.assertIn("1776", result)
        self.assertEqual(download.call_count, 3)

    def test_search_reports_provider_failures_without_claiming_topic_does_not_exist(self):
        with patch(
            "ia_suprema.research._download_search_page",
            side_effect=TimeoutError("rede indisponível"),
        ):
            result = search_web("Illuminati")
        self.assertIn("PESQUISA INDISPONÍVEL", result)
        self.assertIn("DuckDuckGo", result)
        self.assertIn("Bing RSS", result)
        self.assertIn("Wikipédia", result)
        self.assertIn("rede indisponível", result)
        self.assertIn("não prova", result)

    def test_search_preserves_the_400_character_query_limit(self):
        with self.assertRaisesRegex(ValueError, "1 e 400"):
            search_web("x" * 401)


    def test_trusted_domain_sanitizer_rejects_urls_wildcards_paths_and_ips(self):
        self.assertEqual(
            Settings.clean_trusted_research_domains([
                " GOV.BR. ", "docs.python.org", "https://evil.example",
                "*.example.com", "192.168.1.1", "docs.python.org",
                "bad/domain", 123,
            ]),
            ["gov.br", "docs.python.org"],
        )

    def test_trusted_domain_match_requires_a_label_boundary(self):
        domains = ["reuters.com"]
        self.assertTrue(_url_is_trusted("https://www.reuters.com/world", domains))
        self.assertTrue(_url_is_trusted("https://reuters.com", domains))
        self.assertFalse(_url_is_trusted("https://evil-reuters.com/news", domains))
        self.assertFalse(_url_is_trusted("https://reuters.com.evil.example/news", domains))

    def test_trusted_search_filters_results_to_allowlisted_domains(self):
        results = [
            {"title": "Official documentation", "url": "https://docs.python.org/3/library/",
             "snippet": "Python reference."},
            {"title": "Lookalike", "url": "https://docs.python.org.evil.example/fake",
             "snippet": "Untrusted."},
            {"title": "Impostor", "url": "https://evil-docs.python.org.example/fake",
             "snippet": "Untrusted."},
        ]
        with tempfile.TemporaryDirectory() as temporary:
            audit = ResearchEvidenceStore(Path(temporary) / "audit.sqlite3")
            with patch("ia_suprema.research._research_audit_store", return_value=audit), \
                 patch("ia_suprema.research._duckduckgo_search", return_value=results) as search:
                answer = search_trusted_web("Python documentation", ["docs.python.org"])
            self.assertIn("ID DA FONTE:", answer)
            self.assertIn("Official documentation", answer)
            self.assertIn("docs.python.org", answer)
            self.assertNotIn("Lookalike", answer)
            self.assertNotIn("Impostor", answer)
            saved = audit.list_sources("Python documentation")
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["state"], "discovered")
            self.assertEqual(saved[0]["url"], "https://docs.python.org/3/library/")
            search.assert_called_once()

    def test_trusted_search_fails_closed_when_allowlist_is_empty(self):
        with patch("ia_suprema.research._duckduckgo_search") as search:
            answer = search_trusted_web("história", [])
        self.assertIn("PESQUISA CONFIÁVEL DESATIVADA", answer)
        search.assert_not_called()

    def test_trusted_search_does_not_label_generic_results_as_reliable(self):
        with patch("ia_suprema.research._duckduckgo_search", return_value=[
            {"title": "Unknown blog", "url": "https://random.example/post", "snippet": "claim"}
        ]), patch("ia_suprema.research._bing_rss_search", return_value=[]), \
             patch("ia_suprema.research._wikipedia_search", return_value=[]):
            answer = search_trusted_web("uma alegação", ["gov.br", "who.int"])
        self.assertIn("NENHUMA FONTE NA ALLOWLIST", answer)
        self.assertNotIn("Unknown blog", answer)

    def test_trusted_redirect_rejects_a_public_but_unapproved_destination(self):
        handler = _TrustedRedirect(["docs.python.org"])
        request = SimpleNamespace()
        with patch("ia_suprema.research._validate_public_url", side_effect=lambda value: value):
            with self.assertRaisesRegex(ValueError, "fora da lista confiável"):
                handler.redirect_request(
                    request, None, 302, "Found", {}, "https://unapproved.example/next"
                )

    def test_page_metadata_parser_extracts_title_author_and_publication_dates(self):
        parser = _PageMetadataParser()
        parser.feed(
            '<html><head><title>Relatório oficial</title>'
            '<meta name="author" content="Equipe Editorial">'
            '<meta property="article:published_time" content="2026-12-01T10:30:00Z">'
            '<meta property="article:modified_time" content="2026-12-02T12:00:00Z">'
            '<meta property="og:site_name" content="Portal Oficial">'
            '</head></html>'
        )
        metadata = parser.finish()
        self.assertEqual(metadata["title"], "Relatório oficial")
        self.assertEqual(metadata["author"], "Equipe Editorial")
        self.assertEqual(metadata["published"], "2026-12-01T10:30:00Z")
        self.assertEqual(metadata["modified"], "2026-12-02T12:00:00Z")
        self.assertEqual(metadata["site_name"], "Portal Oficial")
        self.assertEqual(
            _format_source_date(metadata["published"]),
            "2026-12-01T10:30:00+00:00",
        )
        self.assertEqual(
            _format_source_date(""),
            "não fornecida pela página",
        )

    def test_trusted_fetch_reports_page_metadata_and_final_url(self):
        class Headers:
            def get_content_type(self):
                return "text/html"
            def get_content_charset(self):
                return "utf-8"

        class Response:
            headers = Headers()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, _limit):
                return (
                    b"<html><head><title>Documento</title>"
                    b'<meta name="author" content="Autoria oficial">'
                    b'<meta property="article:published_time" content="2026-11-30">'
                    b"</head><body><p>Texto comprovado.</p></body></html>"
                )
            def geturl(self):
                return "https://docs.python.org/3/reference/"

        opener = SimpleNamespace(open=Mock(return_value=Response()))
        with tempfile.TemporaryDirectory() as temporary:
            audit = ResearchEvidenceStore(Path(temporary) / "audit.sqlite3")
            with patch("ia_suprema.research._research_audit_store", return_value=audit), \
                 patch("ia_suprema.research._validate_public_url", side_effect=lambda value: value), \
                 patch("ia_suprema.research.urllib.request.build_opener", return_value=opener):
                result = fetch_trusted_webpage(
                    "https://docs.python.org/3/reference/", ["docs.python.org"]
                )
            self.assertIn("ID DA FONTE REGISTRADA:", result)
            self.assertIn("URL FINAL VALIDADA: https://docs.python.org/3/reference/", result)
            self.assertIn("TÍTULO: Documento", result)
            self.assertIn("AUTOR: Autoria oficial", result)
            self.assertIn("DATA DE PUBLICAÇÃO", result)
            self.assertIn("2026-11-30T00:00:00", result)
            self.assertIn("DATA DO ACONTECIMENTO", result)
            self.assertIn("Texto comprovado.", result)
            saved = audit.list_sources("", 5)
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["state"], "fetched")
            self.assertEqual(saved[0]["published_at"], "2026-11-30")
            self.assertEqual(len(saved[0]["content_sha256"]), 64)

    def test_trusted_fetch_rejects_unapproved_initial_and_final_domains(self):
        class Headers:
            def get_content_type(self):
                return "text/html"
            def get_content_charset(self):
                return "utf-8"

        class Response:
            headers = Headers()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, _limit):
                return b"<html><body>redirect target</body></html>"
            def geturl(self):
                return "https://evil.example/redirected"

        opener = SimpleNamespace(open=Mock(return_value=Response()))
        with patch("ia_suprema.research._validate_public_url", side_effect=lambda value: value), \
             patch("ia_suprema.research.urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(ValueError, "destino final saiu da allowlist"):
                fetch_trusted_webpage("https://docs.python.org/start", ["docs.python.org"])
        with patch("ia_suprema.research._validate_public_url", side_effect=lambda value: value):
            with self.assertRaisesRegex(ValueError, "fora da allowlist"):
                fetch_trusted_webpage("https://evil.example/page", ["docs.python.org"])

    def test_remote_file_read_decodes_base64(self):
        payload = '{"type":"file","encoding":"base64","content":"cHJpbnQoJ2hpJyk=","html_url":"https://github.com/o/r/blob/main/a.py"}'
        with patch("ia_suprema.research._run_gh", return_value=payload) as run:
            result = github_read_file("owner/repo", "src/a.py", "main")
        self.assertIn("print('hi')", result)
        run.assert_called_once()
        self.assertIn("repos/owner/repo/contents/src/a.py?ref=main", run.call_args.args[0][1])

    def test_remote_commit_listing_uses_requested_branch_and_formats_links(self):
        payload = '[{"sha":"1234567890abcdef","commit":{"message":"Fix GitHub route\\n\\nDetails","author":{"date":"2026-12-29T20:00:00Z"}},"html_url":"https://github.com/owner/repo/commit/1234567890abcdef"}]'
        with patch("ia_suprema.research._run_gh", return_value=payload) as run:
            result = github_list_commits("owner/repo", "feat/example", "3")
        self.assertIn("1234567", result)
        self.assertIn("Fix GitHub route", result)
        self.assertIn("https://github.com/owner/repo/commit/1234567890abcdef", result)
        self.assertIn("sha=feat%2Fexample", run.call_args.args[0][1])

    def test_combined_github_inspection_reports_default_branch_branches_pr_and_commits(self):
        repo = '{"nameWithOwner":"owner/repo","url":"https://github.com/owner/repo","isPrivate":false,"defaultBranchRef":{"name":"main"}}'
        branches = '[{"name":"main","commit":{"sha":"aaaaaaaaaaaa"}},{"name":"feat/example","commit":{"sha":"bbbbbbbbbbbb"}}]'
        pr = '{"number":3,"title":"A change","state":"OPEN","url":"https://github.com/owner/repo/pull/3","headRefName":"feat/example","baseRefName":"main","mergedAt":null,"isDraft":false,"updatedAt":"2026-12-29T20:00:00Z"}'
        commits = '[{"sha":"1234567890abcdef","commit":{"message":"Recent change","author":{"date":"2026-12-29T20:00:00Z"}},"html_url":"https://github.com/owner/repo/commit/1234567890abcdef"}]'
        local = {"root": "/tmp/IA-Suprema", "branch": "feat/example",
                 "commit": "bbbbbbbbbbbb", "dirty_paths": ["README.md"]}
        with patch("ia_suprema.research._run_gh", side_effect=[repo, branches, commits, pr]) as run, \
             patch("ia_suprema.research._local_git_snapshot", return_value=local):
            result = github_inspect_repository("owner/repo", "feat/example", "3", "5")
        self.assertIn("Branch padrão: main", result)
        self.assertIn("feat/example", result)
        self.assertIn("PR #3", result)
        self.assertIn("· OPEN", result)
        self.assertIn("Recent change", result)
        self.assertEqual(run.call_count, 4)

    def test_push_commits_only_the_reviewed_task_worktree_before_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            worktree = root / ".suprema-worktrees" / "0123456789ab"
            worktree.mkdir(parents=True)
            (root / ".git").mkdir()
            branch = "ia-suprema/task-0123456789ab"
            calls = []

            def fake_git(path, args, timeout=25):
                calls.append((Path(path), args, timeout))
                if args == ["rev-parse", "--show-toplevel"]:
                    return str(worktree)
                if args == ["branch", "--show-current"]:
                    return branch
                if args == ["remote", "get-url", "origin"]:
                    return "https://github.com/owner/repo.git"
                return ""

            with patch("ia_suprema.research._run_git", side_effect=fake_git), \
                 patch("ia_suprema.research.subprocess.run", return_value=SimpleNamespace(
                     returncode=1, stdout="", stderr="",
                 )) as run:
                result = github_push_branch(str(worktree), branch, "owner/repo")

            self.assertIn("Branch publicada", result)
            self.assertTrue(any(args[:2] == ["-c", "user.name=IA-Suprema"] for _, args, _ in calls))
            self.assertTrue(any(args == ["push", "-u", "origin", branch] for _, args, _ in calls))
            run.assert_called_once()
            self.assertIn("diff", run.call_args.args[0])

    def test_publish_secret_scanner_blocks_env_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env.local").write_text("PRIVATE_VALUE=not-for-git\\n", encoding="utf-8")
            with patch("ia_suprema.research._run_git", side_effect=["", ".env.local"]):
                with self.assertRaisesRegex(ValueError, "potencialmente sensível"):
                    _ensure_no_publish_secrets(root)

    def test_publish_secret_scanner_blocks_embedded_github_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.py").write_text(
                'GITHUB_TOKEN = "ghp_' + "A" * 30 + '"\\n', encoding="utf-8"
            )
            with patch("ia_suprema.research._run_git", side_effect=["settings.py", ""]):
                with self.assertRaisesRegex(ValueError, "credencial detectada"):
                    _ensure_no_publish_secrets(root)

    def test_publish_secret_scanner_allows_env_example_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env.example").write_text("API_URL=https://example.invalid\\n", encoding="utf-8")
            with patch("ia_suprema.research._run_git", side_effect=["", ".env.example"]):
                _ensure_no_publish_secrets(root)

    def test_push_rejects_a_worktree_on_the_wrong_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            worktree = root / ".suprema-worktrees" / "0123456789ab"
            worktree.mkdir(parents=True)
            (root / ".git").mkdir()

            def fake_git(path, args, timeout=25):
                if args == ["rev-parse", "--show-toplevel"]:
                    return str(worktree)
                if args == ["branch", "--show-current"]:
                    return "ia-suprema/another-task"
                return ""

            with patch("ia_suprema.research._run_git", side_effect=fake_git):
                with self.assertRaisesRegex(ValueError, "não corresponde"):
                    github_push_branch(
                        str(worktree), "ia-suprema/task-0123456789ab", "owner/repo"
                    )

    def test_pull_request_creation_only_accepts_task_branches(self):
        with self.assertRaises(ValueError):
            github_create_pr("owner/repo", "main", "main", "title", "body")


if __name__ == "__main__":
    unittest.main()
