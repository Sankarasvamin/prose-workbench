from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "prose_workbench", *args],
            cwd=PROJECT_ROOT,
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_propose_displays_table_and_full_draft_from_stdin(self) -> None:
        result = self.run_cli(
            "propose",
            "-",
            input_text=(
                "Our team carried out a review of 12 requests.\n\n"
                "We wanted to design a process that can grow."
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        table, heading, article = result.stdout.partition("## 改写后全文\n")
        self.assertTrue(heading)
        self.assertIn("| ID | 位置 | 原片段 | 候选 |", table)
        self.assertIn("Treasure Island", table)
        self.assertIn("拦截，保留原文", table)
        self.assertIn(
            "Our team reviewed 12 requests.\n\nWe wanted to design a process that can grow.",
            article,
        )

    def test_proposal_report_round_trips_through_apply_preserving_crlf(self) -> None:
        raw = b"In a two-week pilot, our team carried out a review of 12 requests.\r\n\r\nKeep me.\r\n"
        expected = raw.replace(b"carried out a review of", b"reviewed")
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            source = temp / "input.txt"
            proposal = temp / "proposal.json"
            revised = temp / "revised.txt"
            source.write_bytes(raw)

            result = self.run_cli(
                "propose", str(source), "--format", "json", "--output", str(proposal)
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(proposal.read_text(encoding="utf-8"))
            self.assertEqual(report["revised_text"].encode("utf-8"), expected)
            self.assertEqual(report["preview"]["selected_ids"], ["C001"])
            self.assertEqual(report["candidates"][0]["preview_decision"], "included")
            self.assertEqual(report["candidates"][0]["technique"]["reference"]["section"], "Chapter I")

            result = self.run_cli(
                "apply", str(source), "--suggestions", str(proposal),
                "--select", "C001", "--output", str(revised),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(revised.read_bytes(), expected)
            self.assertEqual(source.read_bytes(), raw)

    def test_end_to_end_suggest_preview_apply(self) -> None:
        original_text = (
            "A synthetic note covers supplier development, product selection, and pricing. "
            "The final sentence stays untouched."
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            source = temp / "input.txt"
            suggestions = temp / "suggestions.json"
            preview = temp / "preview.md"
            revised = temp / "revised.txt"
            source.write_text(original_text, encoding="utf-8")

            suggest_result = self.run_cli(
                "suggest",
                str(source),
                "--format",
                "json",
                "--output",
                str(suggestions),
            )
            self.assertEqual(suggest_result.returncode, 0, suggest_result.stderr)
            report = json.loads(suggestions.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["total"], 1)
            self.assertEqual(report["candidates"][0]["status"], "ready")

            preview_result = self.run_cli(
                "preview",
                str(source),
                "--suggestions",
                str(suggestions),
                "--select",
                "C001",
                "--output",
                str(preview),
            )
            self.assertEqual(preview_result.returncode, 0, preview_result.stderr)
            self.assertIn("对照预览", preview.read_text(encoding="utf-8"))

            apply_result = self.run_cli(
                "apply",
                str(source),
                "--suggestions",
                str(suggestions),
                "--select",
                "C001",
                "--output",
                str(revised),
            )
            self.assertEqual(apply_result.returncode, 0, apply_result.stderr)
            self.assertIn("developing supplier relationships", revised.read_text(encoding="utf-8"))
            self.assertTrue(revised.read_text(encoding="utf-8").endswith("The final sentence stays untouched."))
            self.assertEqual(source.read_text(encoding="utf-8"), original_text)

    def test_apply_refuses_to_overwrite_input(self) -> None:
        text = "supplier development, product selection, and pricing"
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "input.txt"
            report = Path(temp_dir) / "report.json"
            source.write_text(text, encoding="utf-8")
            suggest_result = self.run_cli(
                "suggest",
                str(source),
                "--format",
                "json",
                "--output",
                str(report),
            )
            self.assertEqual(suggest_result.returncode, 0, suggest_result.stderr)

            apply_result = self.run_cli(
                "apply",
                str(source),
                "--suggestions",
                str(report),
                "--select",
                "C001",
                "--output",
                str(source),
            )
            self.assertEqual(apply_result.returncode, 2)
            self.assertIn("must not overwrite", apply_result.stderr)
            self.assertEqual(source.read_text(encoding="utf-8"), text)

    def test_stale_report_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "input.txt"
            report = Path(temp_dir) / "report.json"
            revised = Path(temp_dir) / "revised.txt"
            source.write_text(
                "supplier development, product selection, and pricing",
                encoding="utf-8",
            )
            suggest_result = self.run_cli(
                "suggest",
                str(source),
                "--format",
                "json",
                "--output",
                str(report),
            )
            self.assertEqual(suggest_result.returncode, 0, suggest_result.stderr)
            source.write_text(source.read_text(encoding="utf-8") + ".", encoding="utf-8")

            apply_result = self.run_cli(
                "apply",
                str(source),
                "--suggestions",
                str(report),
                "--select",
                "C001",
                "--output",
                str(revised),
            )
            self.assertEqual(apply_result.returncode, 2)
            self.assertIn("input changed", apply_result.stderr)
            self.assertFalse(revised.exists())


if __name__ == "__main__":
    unittest.main()
