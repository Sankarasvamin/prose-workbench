from __future__ import annotations

import unittest
from unittest.mock import patch

from prose_workbench.engine import WorkbenchError, apply_selected, suggest_text
from prose_workbench.models import Rule
from prose_workbench.proposal import propose


def make_rule(
    match: str,
    candidate: str,
    *,
    rule_id: str = "test_rule",
    risk: str = "low",
    protected_terms: tuple[str, ...] = (),
) -> Rule:
    return Rule(
        id=rule_id,
        match_text=match,
        case_sensitive=True,
        candidate=candidate,
        category="test",
        applicability=("synthetic test",),
        counterexamples=(),
        protected_terms=protected_terms,
        rationale="synthetic test rule",
        source_type="original_candidate",
        source_technique_id=None,
        risk=risk,
        review_status="draft",
        requires_author_evidence=risk == "high",
        enabled=True,
    )


class EngineTests(unittest.TestCase):
    def test_proposal_excludes_a_candidate_that_erases_negation(self) -> None:
        text = (
            "In a two-week pilot, our team carried out a review of 12 requests. "
            "We did not establish whether the process would work at a larger scale."
        )
        rules = [
            make_rule("carried out a review of", "reviewed", rule_id="direct_action"),
            make_rule("did not establish whether", "established that", rule_id="certainty_drift"),
        ]
        with patch("prose_workbench.proposal.load_rules", return_value=rules):
            report = propose(text)
        self.assertEqual(report["preview"]["selected_ids"], ["C001"])
        self.assertEqual(report["candidates"][1]["preview_decision"], "blocked")
        self.assertEqual(report["revised_text"], text.replace("carried out a review of", "reviewed"))

    def test_proposal_preserves_user_protected_phrase_across_match_boundary(self) -> None:
        text = "Our team carried out a review of 12 requests."
        report = propose(text, protected_terms=["review of 12 requests"])
        self.assertEqual(report["revised_text"], text)
        self.assertEqual(report["preview"]["selected_ids"], [])
        self.assertEqual(report["candidates"][0]["preview_decision"], "document_guard")

    def test_proposal_checks_the_combined_length_of_multiple_changes(self) -> None:
        text = "Short pause. Quiet reply."
        limit = len(text) + 5
        rules = [
            make_rule("Short", "Very short", rule_id="first"),
            make_rule("Quiet", "Very quiet", rule_id="second"),
        ]
        with patch("prose_workbench.proposal.load_rules", return_value=rules):
            report = propose(text, max_chars=limit)
        self.assertEqual(report["revised_text"], "Very short pause. Quiet reply.")
        self.assertEqual(report["preview"]["chars"], limit)
        self.assertFalse(report["preview"]["limit_exceeded"])
        self.assertEqual(report["candidates"][1]["preview_decision"], "length_limit")

    def test_proposal_keeps_nonmatching_input_even_when_over_limit(self) -> None:
        text = "They carried out a review office task.\r\n"
        report = propose(text, max_chars=5)
        self.assertEqual(report["revised_text"], text)
        self.assertEqual(report["candidates"], [])
        self.assertTrue(report["preview"]["limit_exceeded"])

    def test_proposal_chooses_only_one_candidate_for_overlapping_spans(self) -> None:
        text = "The marked phrase remains."
        rules = [
            make_rule("marked", "noted", rule_id="shorter"),
            make_rule("marked phrase", "highlighted phrase", rule_id="longer"),
        ]
        with patch("prose_workbench.proposal.load_rules", return_value=rules):
            report = propose(text)
        self.assertEqual(report["revised_text"], "The highlighted phrase remains.")
        self.assertEqual(report["candidates"][0]["preview_decision"], "overlap")
        self.assertEqual(report["preview"]["selected_ids"], ["C002"])

    def test_fact_guard_blocks_number_time_and_role_drift(self) -> None:
        text = "I supported recruitment for 12 weeks."
        rule = make_rule(
            "I supported recruitment for 12 weeks",
            "I joined the company for 10 days",
            risk="high",
        )

        candidates = suggest_text(text, [rule])

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].status, "blocked")
        self.assertIn("FACT_GUARD", candidates[0].flags)
        changed_kinds = {item["kind"] for item in candidates[0].fact_changes}
        self.assertIn("number", changed_kinds)
        self.assertIn("unit", changed_kinds)
        self.assertIn("responsibility_or_status", changed_kinds)
        with self.assertRaises(WorkbenchError):
            apply_selected(text, candidates, ["C001"], allow_high_risk=True)


    def test_proposal_allows_known_paraphrases_next_to_responsibilities(self) -> None:
        cases = (
            (
                "Our lead analyst carried out a review of the Q3 metrics and made a distinction between revenue and profit.",
                "Our lead analyst reviewed the Q3 metrics and distinguished between revenue and profit.",
                ["C001", "C002"],
            ),
            (
                "As the manager who led the migration, she carried out a review of the 5% error rate.",
                "As the manager who led the migration, she reviewed the 5% error rate.",
                ["C001"],
            ),
            (
                "The analyst who led the trial carried out a review of a change that may reduce errors.",
                "The analyst who led the trial reviewed a change that may reduce errors.",
                ["C001"],
            ),
        )
        for original, revised, ids in cases:
            with self.subTest(original=original):
                report = propose(original)
                self.assertEqual(report["revised_text"], revised)
                self.assertEqual(report["preview"]["selected_ids"], ids)
                reviewed = propose(original, selected_ids=ids, review_token=report["review_token"])
                self.assertEqual(reviewed["revised_text"], revised)

    def test_comparison_near_a_role_requires_corpus_evidence(self) -> None:
        original = "Our lead analyst performed a comparison of the 8% and 9% rates."
        rule_id = "corpus_comparison_001"
        with patch("prose_workbench.proposal.evidence_for_rules", return_value=({}, {rule_id: "missing"})):
            missing = propose(original)
        self.assertEqual(missing["revised_text"], original)
        self.assertEqual(missing["candidates"][0]["preview_decision"], "corpus_missing")
        self.assertFalse(missing["candidates"][0]["selectable"])

        evidence = {
            "work": "Synthetic source",
            "edition": "test fixture",
            "section": "I",
            "paragraph": "P0001",
            "origin": "fixture",
            "url": "https://example.test/fixture",
            "paragraph_sha256": "0" * 64,
        }
        with patch("prose_workbench.proposal.evidence_for_rules", return_value=({rule_id: evidence}, {})):
            ready = propose(original)
            selected_ids = ready["preview"]["selected_ids"]
            reviewed = propose(original, selected_ids=selected_ids, review_token=ready["review_token"])
        self.assertEqual(selected_ids, ["C001"])
        self.assertEqual(ready["revised_text"], "Our lead analyst compared the 8% and 9% rates.")
        self.assertEqual(ready["candidates"][0]["corpus_evidence"], evidence)
        self.assertEqual(reviewed["revised_text"], ready["revised_text"])

    def test_consideration_next_to_a_role_still_preserves_person_action_and_certainty(self) -> None:
        original = "After Maya led the trial, Leo gave consideration to two options."
        ready = propose(original)
        self.assertEqual(ready["preview"]["selected_ids"], ["C001"])
        self.assertEqual(ready["revised_text"], "After Maya led the trial, Leo considered two options.")

        original = "After Maya led the trial, Leo gave consideration to two options that may reduce errors."
        cases = (
            ("Leo gave consideration to", "Maya considered", "document_guard"),
            ("gave consideration to", "selected", "document_guard"),
            ("gave consideration to two options that may", "considered two options that will", "blocked"),
        )
        for before, after, decision in cases:
            with self.subTest(before=before, after=after):
                with patch("prose_workbench.proposal.load_rules", return_value=[make_rule(before, after)]):
                    result = propose(original)
                self.assertEqual(result["revised_text"], original)
                self.assertEqual(result["candidates"][0]["preview_decision"], decision)

    def test_role_paraphrase_exception_preserves_actor_assignment(self) -> None:
        original = "Maya led the trial while Leo carried out a review of the charts."
        rules = [
            make_rule("Maya", "Leo", rule_id="first_actor"),
            make_rule("Leo", "Maya", rule_id="second_actor"),
            make_rule("carried out a review of", "reviewed", rule_id="paraphrase"),
        ]
        candidates = suggest_text(original, rules)
        with self.assertRaisesRegex(WorkbenchError, "responsibility_assignment"):
            apply_selected(original, candidates, ["C001", "C002", "C003"])
        with patch("prose_workbench.proposal.load_rules", return_value=rules):
            report = propose(original)
        self.assertEqual(report["revised_text"], "Maya led the trial while Leo reviewed the charts.")
        self.assertEqual(report["preview"]["selected_ids"], ["C003"])
        self.assertEqual(
            [row["preview_decision"] for row in report["candidates"]],
            ["document_guard", "document_guard", "included"],
        )

    def test_role_paraphrase_exception_still_blocks_changes_to_actions(self) -> None:
        original = "Maya led the trial and carried out a review of changes that may reduce errors."
        cases = (
            ("led the trial and carried out a review of", "led the trial and reviewed", "blocked"),
            ("trial and carried out a review of", "migration and reviewed", "document_guard"),
            ("carried out a review of changes that may", "reviewed changes that will", "blocked"),
        )
        for before, after, decision in cases:
            with self.subTest(before=before):
                rule = make_rule(before, after)
                with patch("prose_workbench.proposal.load_rules", return_value=[rule]):
                    report = propose(original)
                self.assertEqual(report["revised_text"], original)
                self.assertEqual(report["candidates"][0]["preview_decision"], decision)

    def test_unmatched_content_is_preserved_exactly(self) -> None:
        text = "Before [keep]. A dense noun chain appears here. After [keep]."
        rule = make_rule("A dense noun chain", "A clearer action")
        candidate = suggest_text(text, [rule])[0]

        revised = apply_selected(text, [candidate], [candidate.id])

        self.assertEqual(
            revised,
            "Before [keep]. A clearer action appears here. After [keep].",
        )

    def test_character_limit_is_flagged_and_enforced(self) -> None:
        text = "A short phrase."
        rule = make_rule("short", "much longer than the original")
        candidate = suggest_text(text, [rule], max_chars=len(text) + 1)[0]

        self.assertTrue(candidate.limit_exceeded)
        self.assertIn("CHAR_LIMIT", candidate.flags)
        with self.assertRaises(WorkbenchError):
            apply_selected(
                text,
                [candidate],
                [candidate.id],
                max_chars=len(text) + 1,
            )
        revised = apply_selected(
            text,
            [candidate],
            [candidate.id],
            max_chars=len(text) + 1,
            allow_over_limit=True,
        )
        self.assertGreater(len(revised), len(text) + 1)

    def test_high_risk_requires_explicit_acknowledgement(self) -> None:
        text = "design a process intended for scale"
        rule = make_rule(
            "design a process intended for scale",
            "design a process intended for repeat use",
            risk="high",
        )
        candidate = suggest_text(text, [rule])[0]

        self.assertEqual(candidate.status, "high_risk")
        with self.assertRaises(WorkbenchError):
            apply_selected(text, [candidate], [candidate.id])
        revised = apply_selected(
            text,
            [candidate],
            [candidate.id],
            allow_high_risk=True,
        )
        self.assertEqual(revised, "design a process intended for repeat use")

    def test_custom_term_must_survive(self) -> None:
        text = "The plan protects SKU allocation."
        rule = make_rule("SKU allocation", "inventory")
        candidate = suggest_text(text, [rule], protected_terms=["SKU"])[0]
        self.assertEqual(candidate.status, "blocked")


if __name__ == "__main__":
    unittest.main()
