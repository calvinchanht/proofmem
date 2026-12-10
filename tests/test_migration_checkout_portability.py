from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from memory_api import db

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "memory_api" / "migrations"


class MigrationCheckoutPortabilityTests(unittest.TestCase):
    def _git(self, repo: Path, *args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return result.stdout.strip()

    def _prepare_checkout(self, temp_root: Path, attributes: str) -> Path:
        repo = temp_root / "repo"
        target = repo / "memory_api" / "migrations"
        target.mkdir(parents=True)
        (repo / ".gitattributes").write_text(attributes, encoding="utf-8")
        for source in sorted(MIGRATIONS.glob("*.sql")):
            (target / source.name).write_bytes(source.read_bytes())
        self._git(repo, "init")
        self._git(repo, "config", "user.email", "ota-memory-test@example.invalid")
        self._git(repo, "config", "user.name", "OTA Memory Test")
        self._git(repo, "config", "core.autocrlf", "false")
        self._git(repo, "add", ".gitattributes", "memory_api/migrations")
        self._git(repo, "commit", "-m", "fixture")
        self._git(repo, "config", "core.autocrlf", "true")
        shutil.rmtree(target)
        self._git(repo, "checkout", "HEAD", "--", "memory_api/migrations")
        return target

    def _prepare_files_checkout(
        self,
        temp_root: Path,
        attributes: str,
        relative_paths: list[str],
    ) -> Path:
        repo = temp_root / "repo"
        repo.mkdir()
        (repo / ".gitattributes").write_text(attributes, encoding="utf-8")
        for relative in relative_paths:
            source = ROOT / relative
            target = repo / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        self._git(repo, "init")
        self._git(repo, "config", "user.email", "ota-memory-test@example.invalid")
        self._git(repo, "config", "user.name", "OTA Memory Test")
        self._git(repo, "config", "core.autocrlf", "false")
        self._git(repo, "add", ".gitattributes", *relative_paths)
        self._git(repo, "commit", "-m", "fixture")
        self._git(repo, "config", "core.autocrlf", "true")
        for relative in relative_paths:
            (repo / relative).unlink()
        self._git(repo, "checkout", "HEAD", "--", *relative_paths)
        return repo

    @staticmethod
    def _sha(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _ledger_health(self, migrations_dir: Path) -> dict[str, object]:
        with tempfile.TemporaryDirectory() as temp_dir:
            conn = db.connect(Path(temp_dir) / "ledger.sqlite3")
            try:
                db.create_migration_table(conn)
                for source in db.migration_files(MIGRATIONS):
                    conn.execute(
                        "INSERT INTO schema_migrations(id, sql_sha256) VALUES (?, ?)",
                        (source.stem, db.migration_sha256(source)),
                    )
                conn.commit()
                return db.migration_ledger_health(conn, migrations_dir)
            finally:
                conn.close()

    def test_autocrlf_without_guard_reproduces_historical_mismatch_pattern(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            checkout = self._prepare_checkout(Path(temp_dir), "")
            changed = [
                source.stem
                for source in db.migration_files(MIGRATIONS)
                if source.read_bytes() != (checkout / source.name).read_bytes()
            ]
            self.assertEqual(
                changed,
                [
                    "0003_procedures",
                    "0004_lifecycle_replay",
                    "0005_lifecycle_project_replay",
                    "0006_scoped_projection_provenance",
                    "0007_store_owner_binding",
                ],
            )
            health = self._ledger_health(checkout)
            self.assertEqual(health["mismatched_migration_ids"], changed)
            self.assertFalse(health["ok"])

    def test_non_text_attribute_preserves_exact_migration_bytes_and_ledger(self) -> None:
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("memory_api/migrations/*.sql -text\n", attributes)
        with tempfile.TemporaryDirectory() as temp_dir:
            checkout = self._prepare_checkout(Path(temp_dir), attributes)
            for source in db.migration_files(MIGRATIONS):
                restored = checkout / source.name
                self.assertEqual(restored.read_bytes(), source.read_bytes(), source.name)
                self.assertEqual(self._sha(restored), self._sha(source), source.name)
            health = self._ledger_health(checkout)
            self.assertTrue(health["ok"], health)
            self.assertEqual(health["mismatched_migration_ids"], [])

    def test_hashed_longmemeval_evidence_is_non_text(self) -> None:
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        protected = [
            "evals/m17_longmemeval_retrieval_rows_v1.jsonl",
            "evals/m17_longmemeval_retrieval_summary_v1.json",
            "evals/m17_longmemeval_official_bm25_summary_v1.json",
            "evals/m17_mem0_oracle_state_pilot_rows_v1.jsonl",
            "evals/m17_mem0_oracle_state_pilot_summary_v1.json",
            "scripts/benchmark_mem0_memora_oracle_state.py",
            "evals/m17_memora_oracle_state_rows_v1.jsonl",
            "evals/m17_memora_oracle_state_summary_v1.json",
            "scripts/benchmark_memora_oracle_state.py",
            "evals/m17_memora_trigger_corpus_v1.json",
            "evals/m17_memora_trigger_pilot_rows_v1.jsonl",
            "scripts/characterize_m17_memora_trigger_corpus.py",
            "scripts/validate_m17_memora_trigger_corpus.py",
            "scripts/materialize_m17_memora_trigger_packet.py",
            "evals/m17_memora_trigger_prompt_packet_v1.json",
            "evals/m17_memora_trigger_prompt_packet_rows_v1.jsonl",
            "scripts/validate_m17_memora_trigger_packet.py",
            "scripts/validate_m17_memora_trigger_results.py",
            "scripts/materialize_m17_memora_fama_context_packet.py",
            "scripts/validate_m17_memora_fama_context_packet.py",
            "evals/m17_memora_fama_context_packet_v1.json",
            "tests/test_m17_memora_fama_context_packet.py",
            "docs/m17_memora_fama_context_packet.md",
            "scripts/run_m17_memora_fama_browser_qa.py",
            "evals/m17_memora_fama_prompt_result_protocol_v1.json",
            "scripts/run_m17_longmemeval_browser_qa.py",
            "scripts/run_m14_browser_provider_execution.py",
            "scripts/chatgpt_browser_dom.py",
            "scripts/provider_request_guard.py",
            "scripts/validate_m17_memora_fama_browser_execution_binding.py",
            "evals/m17_memora_fama_browser_execution_binding_v1.json",
            "tests/test_m17_memora_fama_browser_qa.py",
            "docs/m17_memora_fama_browser_execution_binding.md",
            "scripts/probe_mem0_owner_boundary.py",
            "scripts/representative_agent_quality.py",
            "reference/provider_tools.py",
            "memory_api/ownership.py",
            "evals/m17_mem0_owner_boundary_probe_v1.json",
        ]
        for path in protected:
            self.assertIn(f"{path} -text\n", attributes)

    def test_public_export_hashed_dependencies_survive_autocrlf_exactly(self) -> None:
        # Private browser-execution artifacts are intentionally absent from
        # this distribution. Check all exported exact-byte protected paths,
        # and fail if the excluded private FAMA files are ever included.
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        excluded = [
            "evals/m17_memora_fama_prompt_result_protocol_v1.json",
            "scripts/run_m17_memora_fama_browser_qa.py",
            "scripts/run_m17_longmemeval_browser_qa.py",
            "scripts/run_m14_browser_provider_execution.py",
            "scripts/chatgpt_browser_dom.py",
            "scripts/provider_request_guard.py",
        ]
        for relative in excluded:
            self.assertFalse((ROOT / relative).exists(), relative)
        protected = sorted({
            line.split()[0] for line in attributes.splitlines()
            if line.endswith(" -text") and (ROOT / line.split()[0]).is_file()
        })
        self.assertIn("memory_api/ownership.py", protected)
        self.assertIn("reference/provider_tools.py", protected)
        self.assertIn("evals/m17_longmemeval_retrieval_summary_v1.json", protected)
        with tempfile.TemporaryDirectory() as temp_dir:
            checkout = self._prepare_files_checkout(Path(temp_dir), attributes, protected)
            for relative in protected:
                source = ROOT / relative
                restored = checkout / relative
                self.assertEqual(restored.read_bytes(), source.read_bytes(), relative)
                self.assertEqual(self._sha(restored), self._sha(source), relative)


if __name__ == "__main__":
    unittest.main()
