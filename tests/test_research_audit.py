import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.research_audit import ResearchEvidenceStore
from ia_suprema.research import list_trusted_sources, open_trusted_source


class ResearchEvidenceStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / "private" / "research.sqlite3"
        self.store = ResearchEvidenceStore(self.database)

    def test_discovery_is_persisted_and_duplicate_query_url_reuses_id(self):
        source_id = self.store.record_discovery(
            "Python SQLite", url="https://docs.python.org/sqlite",
            domain="docs.python.org", title="SQLite documentation",
            snippet="Official Python documentation.",
        )
        duplicate = self.store.record_discovery(
            "Python SQLite", url="https://docs.python.org/sqlite",
            domain="docs.python.org", title="SQLite documentation updated",
            snippet="Updated search snippet.",
        )
        self.assertEqual(source_id, duplicate)
        rows = self.store.list_sources("Python SQLite")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], source_id)
        self.assertEqual(rows[0]["state"], "discovered")
        self.assertEqual(rows[0]["title"], "SQLite documentation updated")

    def test_fetch_updates_discovery_with_metadata_excerpt_and_sha256(self):
        source_id = self.store.record_discovery(
            "python docs", url="https://docs.python.org/sqlite",
            domain="docs.python.org", title="Search result",
            snippet="Unverified search snippet.",
        )
        body = "Documentação consultada e extraída localmente."
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        fetched_id = self.store.record_fetch(
            url="https://docs.python.org/sqlite",
            domain="docs.python.org",
            title="Página oficial",
            author="Python Documentation Team",
            published_at="2026-12-01",
            modified_at="2026-12-02",
            excerpt=body,
            content_sha256=digest,
        )
        self.assertEqual(source_id, fetched_id)
        row = self.store.get_source(source_id)
        self.assertEqual(row["state"], "fetched")
        self.assertEqual(row["title"], "Página oficial")
        self.assertEqual(row["author"], "Python Documentation Team")
        self.assertEqual(row["published_at"], "2026-12-01")
        self.assertEqual(row["modified_at"], "2026-12-02")
        self.assertEqual(row["excerpt"], body)
        self.assertEqual(row["content_sha256"], digest)
        self.assertTrue(row["fetched_at"])

    def test_fetch_without_prior_discovery_creates_a_standalone_record(self):
        source_id = self.store.record_fetch(
            url="https://docs.python.org/sqlite",
            domain="docs.python.org",
            excerpt="Texto consultado.",
            content_sha256=hashlib.sha256("Texto consultado.".encode()).hexdigest(),
        )
        row = self.store.get_source(source_id)
        self.assertEqual(row["query"], "")
        self.assertEqual(row["state"], "fetched")

    def test_query_filter_and_limit_are_bounded(self):
        for index in range(4):
            self.store.record_discovery(
                f"query-{index}", url=f"https://docs.python.org/{index}",
                domain="docs.python.org", title=f"Title {index}",
            )
        self.assertEqual(len(self.store.list_sources("", 2)), 2)
        self.assertEqual(len(self.store.list_sources("query-2", 30)), 1)
        self.assertEqual(len(self.store.list_sources("", 500)), 4)

    def test_invalid_ids_urls_domains_and_hashes_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.get_source("../etc/passwd")
        with self.assertRaises(ValueError):
            self.store.record_discovery(
                "bad", url="file:///etc/passwd", domain="localhost", title="bad"
            )
        with self.assertRaisesRegex(ValueError, "não corresponde"):
            self.store.record_discovery(
                "mismatch", url="https://docs.python.org/sqlite",
                domain="localhost", title="bad",
            )
        with self.assertRaises(ValueError):
            self.store.record_fetch(
                url="https://docs.python.org/x", domain="docs.python.org",
                content_sha256="not-a-hash",
            )

    def test_database_and_parent_directory_are_private(self):
        if os.name != "posix":
            self.skipTest("Permissões POSIX não disponíveis.")
        self.assertEqual(self.database.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.database.stat().st_mode & 0o777, 0o600)

    def test_requested_source_list_exposes_provenance_excerpt_and_hash(self):
        source_id = self.store.record_discovery(
            "Python security", url="https://docs.python.org/security",
            domain="docs.python.org", title="Security guide",
            snippet="Search engine excerpt.",
        )
        self.store.record_fetch(
            url="https://docs.python.org/security",
            domain="docs.python.org",
            title="Security guide",
            author="Python Docs",
            published_at="2026-12-01",
            excerpt="Stored evidence excerpt.",
            content_sha256=hashlib.sha256(b"Stored evidence excerpt.").hexdigest(),
        )
        with patch("ia_suprema.research._research_audit_store", return_value=self.store):
            listing = list_trusted_sources("Python security", "5")
        self.assertIn(source_id, listing)
        self.assertIn("docs.python.org", listing)
        self.assertIn("Python Docs", listing)
        self.assertIn("2026-12-01", listing)
        self.assertIn("Stored evidence excerpt.", listing)
        self.assertIn(hashlib.sha256(b"Stored evidence excerpt.").hexdigest(), listing)

    def test_open_source_rechecks_current_allowlist_and_launches_brave_without_shell(self):
        source_id = self.store.record_discovery(
            "python", url="https://docs.python.org/3/library/sqlite3.html",
            domain="docs.python.org", title="sqlite3",
        )
        with patch("ia_suprema.research._research_audit_store", return_value=self.store), \
             patch("ia_suprema.research._validate_public_url", side_effect=lambda value: value), \
             patch("ia_suprema.research.shutil.which", side_effect=lambda name: "/usr/bin/brave" if name == "brave" else None) as which, \
             patch("ia_suprema.research.subprocess.Popen") as popen:
            result = open_trusted_source(source_id, ["docs.python.org"])
        self.assertIn(source_id, result)
        which.assert_called_once_with("brave")
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/usr/bin/brave", "https://docs.python.org/3/library/sqlite3.html"])
        self.assertNotIn("shell", kwargs)
        self.assertTrue(kwargs["start_new_session"])

    def test_open_source_blocks_removed_domain_and_missing_brave(self):
        source_id = self.store.record_discovery(
            "python", url="https://docs.python.org/sqlite",
            domain="docs.python.org", title="SQLite",
        )
        with patch("ia_suprema.research._research_audit_store", return_value=self.store), \
             patch("ia_suprema.research._validate_public_url", side_effect=lambda value: value):
            with self.assertRaisesRegex(ValueError, "allowlist atual"):
                open_trusted_source(source_id, ["example.org"])
            with patch("ia_suprema.research.shutil.which", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "Brave não foi encontrado"):
                    open_trusted_source(source_id, ["docs.python.org"])


if __name__ == "__main__":
    unittest.main()
