from __future__ import annotations

from dataclasses import replace
import unittest
from unittest.mock import patch

from prose_workbench.engine import WorkbenchError, apply_selected, load_rules, suggest_text
from prose_workbench.proposal import propose
from prose_workbench.sources import load_techniques, source_issue
from prose_workbench.webapp import _request_options
from tests.test_engine import make_rule


class ReleaseTests(unittest.TestCase):
    def test_fact_guard_blocks_certainty_roles_numbers_and_units(self) -> None:
        cases = [
            ("The pilot may continue.", "The pilot will continue.", "uncertainty"),
            ("Maya led the trial. Leo assisted.", "Leo led the trial. Maya assisted.", "responsibility_assignment"),
            ("Returns were 8%.", "Returns were 9%.", "number"),
            ("Returns were 8%.", "Returns were 8.", "unit"),
            ("The kit weighed 8kg.", "The kit weighed 8g.", "unit"),
            ("Returns were 8% in May and 9% in June.", "Returns were 9% in May and 8% in June.", "fact_order"),
        ]
        for before, after, kind in cases:
            with self.subTest(kind=kind, original=before):
                candidates = suggest_text(before, [make_rule(before, after)])
                self.assertEqual(candidates[0].status, "blocked")
                self.assertIn(kind, {change["kind"] for change in candidates[0].fact_changes})
                with self.assertRaises(WorkbenchError):
                    apply_selected(before, candidates, ["C001"], allow_high_risk=True)

    def test_empty_request_and_whitespace_only_input(self) -> None:
        for text in ("", " \r\n", "\ufeff"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(WorkbenchError, "请先粘贴"):
                    _request_options({"text": text})
                self.assertEqual(propose(text)["revised_text"], text)

    def test_source_location_errors_hold_the_edit(self) -> None:
        card = load_techniques()["noun_chain_to_actions"]
        bad_ref = {**card["reference"], "locator": "Chapter_99"}
        bad_card = {**card, "reference": bad_ref}
        with patch("prose_workbench.proposal.load_techniques", return_value={card["id"]: bad_card}):
            text = "We carried out a review of 12 forms."
            report = propose(text)
            row = report["candidates"][0]
            self.assertEqual(row["preview_decision"], "source_issue")
            self.assertFalse(row["selectable"])
            self.assertIsNone(row["technique"]["reference"])
            self.assertEqual(report["revised_text"], text)
            with self.assertRaisesRegex(WorkbenchError, "需核实"):
                propose(text, selected_ids=[row["id"]], review_token=report["review_token"])
        with self.subTest(anomaly="translation without translator"):
            self.assertIsNotNone(source_issue({**card["reference"], "edition_kind": "translation"}))
        with self.subTest(anomaly="missing chapter"):
            self.assertIsNotNone(source_issue({**card["reference"], "section": ""}))

    def test_review_rechecks_conflicts_and_original_snapshot(self) -> None:
        text = "Short opening."
        short = make_rule("Short", "Brief", rule_id="short")
        long = replace(short, id="long", match_text="Short opening", candidate="Brief opening")
        with patch("prose_workbench.proposal.load_rules", return_value=[short, long]):
            report = propose(text)
            self.assertEqual(report["preview"]["selected_ids"], ["C002"])
            token = report["review_token"]
            with self.assertRaisesRegex(WorkbenchError, "overlap"):
                propose(text, selected_ids=["C001", "C002"], review_token=token)
            with self.assertRaisesRegex(WorkbenchError, "已变化"):
                propose(text + " Extra.", selected_ids=[], review_token=token)
            self.assertEqual(propose(text, selected_ids=[], review_token=token)["revised_text"], text)
            self.assertEqual(
                propose(text, selected_ids=["C001"], review_token=token)["revised_text"],
                "Brief opening.",
            )

    def test_review_reports_current_length_limit_for_unselected_candidate(self) -> None:
        text = "Detail. Note."
        expansion = make_rule("Detail", "Further detail", rule_id="expansion")
        shortening = make_rule("Note", "Cue", rule_id="shortening")
        with patch("prose_workbench.proposal.load_rules", return_value=[expansion, shortening]):
            preview = propose(text, max_chars=len(text))
            report = propose(
                text, max_chars=len(text), selected_ids=["C002"],
                review_token=preview["review_token"],
            )
            self.assertEqual(report["candidates"][0]["preview_decision"], "length_limit")
            self.assertEqual(report["revised_text"], "Detail. Cue.")

    def test_each_chapter_sourced_card_has_enabled_rules(self) -> None:
        cards = load_techniques()
        sourced = {ident: card["reference"] for ident, card in cards.items() if card.get("reference")}
        self.assertEqual(len(sourced), 20)
        self.assertEqual(len({ref["url"] for ref in sourced.values()}), 20)
        self.assertEqual(sum(ref["edition_kind"] == "translation" for ref in sourced.values()), 2)
        linked = {rule.source_technique_id for rule in load_rules() if rule.enabled}
        self.assertLessEqual(sourced.keys(), linked)
        for ident, reference in sourced.items():
            with self.subTest(technique=ident):
                self.assertIsNone(source_issue(reference))
                self.assertEqual(reference["reuse_scope"], "reference_only")

    def test_chapter_linked_rules_in_complete_synthetic_sentences(self) -> None:
        cases = [
            ("We carried out a review of 12 forms.", "We reviewed 12 forms."),
            ("The route opened at the time of sunrise.", "The route opened at sunrise."),
            ("We gave a reply to the enquiry.", "We replied to the enquiry."),
            ("We came to the decision to rerun the trial.", "We decided to rerun the trial."),
            ("We made an attempt to reset the device.", "We tried to reset the device."),
            ("The log gives an account of the outage.", "The log describes the outage."),
            ("The pilot came to an end on Friday.", "The pilot ended on Friday."),
            ("The visitor made a movement toward the gate.", "The visitor moved toward the gate."),
            ("We had plans to open the room.", "We planned to open the room."),
            ("We made a written note of the time.", "We wrote down the time."),
            ("They gave consideration to two options.", "They considered two options."),
            ("Mina was of the opinion that the chart might be incomplete.", "Mina thought that the chart might be incomplete."),
            ("We drew the conclusion that a label was missing.", "We concluded that a label was missing."),
            ("The hall was immediately next to the station.", "The hall was directly beside the station."),
            ("We made a distinction between costs and refunds.", "We distinguished between costs and refunds."),
            ("There is a possibility that the service will resume on Friday.", "It is possible that the service will resume on Friday."),
            ("The issue was encountered on several occasions.", "The issue was encountered several times."),
            ("The closure had a continuing effect on deliveries.", "The closure continued to affect deliveries."),
            ("We made a comparison between an 8% rate and a 9% rate.", "We compared an 8% rate and a 9% rate."),
        ]
        for before, after in cases:
            with self.subTest(original=before):
                report = propose(before)
                self.assertEqual(report["revised_text"], after)
                self.assertEqual(report["preview"]["selected_ids"], ["C001"])
                self.assertIsNotNone(report["candidates"][0]["technique"]["reference"])
        original = "The group put forward the idea of piloting the form."
        report = propose(original)
        self.assertEqual(report["revised_text"], original)
        self.assertTrue(report["candidates"][0]["selectable"])
        self.assertEqual(
            propose(original, selected_ids=["C001"], review_token=report["review_token"])["revised_text"],
            "The group proposed piloting the form.",
        )


if __name__ == "__main__":
    unittest.main()
