from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import MagicMock, patch
import unittest

from prose_workbench import __version__
from prose_workbench.corpus import Corpus, CorpusError, TEMPLATE, _download, build, corpus_status, verify_saved_evidence
from prose_workbench.engine import WorkbenchError, load_rules, suggest_text
from prose_workbench.models import Candidate
from prose_workbench.proposal import propose
from tests.test_engine import make_rule


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests"
CONFIG = ROOT / "data" / "corpus.fixtures.json"


class CorpusTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.store = self.work / "store"

    def _build(self) -> dict:
        return build(CONFIG, self.store, offline=True, fixtures=FIXTURES)

    def _config(self, payload: dict) -> Path:
        path = self.work / "config.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def _fixture_config(self) -> dict:
        return json.loads(CONFIG.read_text(encoding="utf-8"))

    def test_status_counts_verified_dependencies_and_distinguishes_missing_index(self) -> None:
        rules = load_rules()
        self.assertEqual(corpus_status([], self.store), {
            "state": "ready", "available": 0, "expected": 0,
        })
        self.assertEqual(corpus_status(rules, self.store), {
            "state": "unbuilt", "available": 0, "expected": 2,
        })
        self._build()
        self.assertEqual(corpus_status(rules, self.store), {
            "state": "partial", "origin": "fixture", "available": 0, "expected": 2,
        })
        hit = Corpus.load(self.store).search({"narrower", "width"})[0]
        spec = {key: hit[key] for key in ("source_id", "source_sha256", "paragraph_sha256")}
        spec["terms"] = ["narrower", "width"]
        dependent = replace(make_rule("Reviewed", "Checked"), corpus_dependency=spec)
        self.assertEqual(corpus_status([dependent], self.store), {
            "state": "ready", "origin": "fixture", "available": 1, "expected": 1,
        })
        index = self.store / "index.json"
        payload = json.loads(index.read_text(encoding="utf-8"))
        for broken in ("truncated", json.dumps({
            **payload, "sources": [{**payload["sources"][0], "paragraphs": ["\ud800"]}],
        })):
            with self.subTest(broken=broken[:30]):
                index.write_text(broken, encoding="utf-8")
                self.assertEqual(corpus_status(rules, self.store), {
                    "state": "unavailable", "available": 0, "expected": 2,
                })
                original = "We performed a comparison of 8% and 9%."
                report = propose(original, corpus_dir=self.store)
                self.assertEqual(report["revised_text"], original)
                self.assertEqual(report["candidates"][0]["preview_decision"], "corpus_missing")

    def test_shipped_config_pins_two_distinct_public_providers(self) -> None:
        shipped = json.loads(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual({item["provider"] for item in shipped["sources"]}, {"wikisource", "standard-ebooks"})
        self.assertTrue(all(item["edition_kind"] == "original" for item in shipped["sources"]))
        self.assertTrue(all(item["reuse"]["notice_url"].startswith("https://") for item in shipped["sources"]))

    def test_two_source_fixtures_can_rebuild_from_cache_offline(self) -> None:
        with patch("prose_workbench.corpus._download", side_effect=AssertionError("network called offline")):
            first = self._build()
            self.assertEqual((first["fixture"], first["sources"], first["paragraphs"]), (2, 2, 4))
            (self.store / "index.json").unlink()
            second = build(CONFIG, self.store, offline=True)
        self.assertEqual((second["cached"], second["downloaded"]), (2, 0))
        self.assertEqual(first["index_sha256"], second["index_sha256"])
        corpus = Corpus.load(self.store)
        self.assertEqual(corpus.search({"narrower", "width"})[0]["source_id"], "fixture-river")
        self.assertEqual(corpus.search({"family", "paragraph"})[0]["origin"], "fixture")

    def test_download_failure_and_checksum_failures_keep_previous_index(self) -> None:
        self._build()
        prior = (self.store / "index.json").read_bytes()
        config = self._fixture_config()
        config["origin"] = "public"
        path = self._config(config)
        first = (FIXTURES / "fixture-twain.txt").read_bytes()
        for second, message in [(CorpusError("upstream unavailable"), "upstream unavailable"),
                                (b"<p>Unexpected body</p>", "SHA-256 不符")]:
            with self.subTest(message=message):
                with patch("prose_workbench.corpus._download", side_effect=[first, second]):
                    with self.assertRaisesRegex(CorpusError, message):
                        build(path, self.store)
                self.assertEqual((self.store / "index.json").read_bytes(), prior)
                self.assertFalse((self.store / "cache" / "public").exists())

    def test_missing_or_corrupt_cache_cannot_publish_an_index(self) -> None:
        with self.assertRaisesRegex(CorpusError, "缓存缺失"):
            build(CONFIG, self.store, offline=True)
        self.assertFalse((self.store / "index.json").exists())
        self._build()
        prior = (self.store / "index.json").read_bytes()
        cached = next((self.store / "cache" / "fixture").glob("fixture-river-*.source"))
        cached.write_bytes(b"Corrupt synthetic cache.")
        with self.assertRaisesRegex(CorpusError, "SHA-256 不符"):
            build(CONFIG, self.store, offline=True)
        self.assertEqual((self.store / "index.json").read_bytes(), prior)

    def test_configuration_rejects_crawling_urls_and_local_path_escape(self) -> None:
        payload = self._fixture_config()
        payload["sources"][0]["url"] = "https://127.0.0.1/example"
        with self.assertRaisesRegex(CorpusError, "下载地址未固定"):
            build(self._config(payload), self.store, offline=True, fixtures=FIXTURES)
        payload = self._fixture_config()
        payload["sources"][0]["fixture"] = "../private.txt"
        with self.assertRaisesRegex(CorpusError, "安全名称"):
            build(self._config(payload), self.store, offline=True, fixtures=FIXTURES)
        self.assertFalse(self.store.exists())

    def test_download_rejects_oversize_stream(self) -> None:
        response = MagicMock(status=200, headers={})
        response.read1.side_effect = [b"abcd", b"e"]
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        url = self._fixture_config()["sources"][0]["url"]
        with patch("prose_workbench.corpus.build_opener", return_value=opener):
            with self.assertRaisesRegex(CorpusError, "超过大小上限"):
                _download(url, 4)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header("User-agent"), f"ProseWorkbench/{__version__} (local literary corpus)")

    def test_refuses_to_replace_an_unrelated_index(self) -> None:
        self.store.mkdir()
        index = self.store / "index.json"
        index.write_text('{"owner": "other tool"}', encoding="utf-8")
        with self.assertRaisesRegex(CorpusError, "其他 index.json"):
            self._build()
        self.assertEqual(index.read_text(encoding="utf-8"), '{"owner": "other tool"}')

    def test_candidate_requires_exact_source_paragraph_and_cannot_replay_after_removal(self) -> None:
        self._build()
        hit = Corpus.load(self.store).search({"narrower", "width"})[0]
        dependency = {key: hit[key] for key in ("source_id", "source_sha256", "paragraph_sha256")}
        dependency["terms"] = ["narrower", "width"]
        phrase = "performed a comparison of"
        static = make_rule(phrase, "compared", rule_id="static")
        dependent = replace(static, id="indexed", corpus_dependency=dependency)
        original = "We performed a comparison of 8% and 9%. The trial may continue."
        with patch("prose_workbench.proposal.load_rules", return_value=[static, dependent]):
            ready = propose(original, corpus_dir=self.store)
            self.assertEqual(ready["revised_text"], original.replace(phrase, "compared"))
            self.assertEqual(len(ready["candidates"]), 1)
            row = ready["candidates"][0]
            self.assertEqual((row["rule_id"], row["corpus_evidence"]["paragraph"]), ("indexed", "P0001"))
            self.assertIn("合成测试段落", ready["suggestions_markdown"])
            verify_saved_evidence([Candidate.from_dict(row)], self.store)

            config = self._fixture_config()
            config["sources"] = config["sources"][1:]
            build(self._config(config), self.store, offline=True)
            missing = propose(original, corpus_dir=self.store)
            self.assertEqual(missing["revised_text"], original)
            self.assertEqual(missing["candidates"][0]["preview_decision"], "corpus_missing")
            self.assertIn("缺少语料证据", missing["suggestions_markdown"])
            with self.assertRaisesRegex(CorpusError, "缺少唯一"):
                verify_saved_evidence([Candidate.from_dict(row)], self.store)
            with self.assertRaisesRegex(WorkbenchError, "已变化"):
                propose(original, corpus_dir=self.store, review_token=ready["review_token"], selected_ids=["C001"])

    def test_identical_edits_keep_the_stricter_candidate_and_protect_titles(self) -> None:
        first = make_rule("made a note of", "noted", rule_id="first")
        high = replace(first, id="high", risk="high")
        self.assertEqual([row.rule_id for row in suggest_text("made a note of", [first, high])], ["high"])
        title = replace(first, case_sensitive=False)
        row = suggest_text("Made a Note Of", [title])[0]
        self.assertEqual(row.status, "blocked")
        self.assertIn("named_text", {change["kind"] for change in row.fact_changes})

    def test_edit_writes_two_files_and_refuses_existing_output(self) -> None:
        input_file = self.work / "source.txt"
        original = b"We carried out a review of forms.\r\n\r\nResults may reach 8%.\r\n"
        input_file.write_bytes(original)
        out = self.work / "new"
        command = [sys.executable, "-m", "prose_workbench", "edit", str(input_file),
                   "--output-dir", str(out), "--corpus-dir", str(self.store)]
        first = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual((out / "revised.txt").read_bytes(), original.replace(b"carried out a review of", b"reviewed"))
        self.assertIn("纳入", (out / "suggestions.md").read_text(encoding="utf-8"))
        second = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(second.returncode, 2)
        self.assertEqual(input_file.read_bytes(), original)
