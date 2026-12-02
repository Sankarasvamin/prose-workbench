from __future__ import annotations

from bisect import bisect_right
import json
from pathlib import Path
import re
from typing import Iterable, Mapping, Sequence

from .models import Candidate, ModelError, Rule
from .protect import compare_protected


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEXICON = PROJECT_ROOT / "data" / "lexicon.json"


class WorkbenchError(ValueError):
    """Raised for a safe, user-correctable workbench error."""


class DocumentFactError(WorkbenchError):
    """Raised when the combined edits change a protected marker."""


def read_utf8(path: Path, *, preserve_newlines: bool = False) -> str:
    try:
        with path.open(encoding="utf-8", newline="" if preserve_newlines else None) as stream:
            return stream.read()
    except UnicodeDecodeError as exc:
        raise WorkbenchError(f"{path}: input must be valid UTF-8") from exc
    except OSError as exc:
        raise WorkbenchError(f"cannot read {path}: {exc}") from exc


def load_rules(path: Path = DEFAULT_LEXICON) -> list[Rule]:
    try:
        payload = json.loads(read_utf8(path))
    except json.JSONDecodeError as exc:
        raise WorkbenchError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise WorkbenchError(f"{path}: expected an object with an entries array")
    if any(not isinstance(item, dict) for item in payload["entries"]):
        raise WorkbenchError(f"{path}: every lexicon entry must be an object")
    try:
        rules = [Rule.from_dict(item) for item in payload["entries"]]
    except (ModelError, TypeError) as exc:
        raise WorkbenchError(f"invalid lexicon {path}: {exc}") from exc
    ids = [rule.id for rule in rules]
    duplicates = sorted({rule_id for rule_id in ids if ids.count(rule_id) > 1})
    if duplicates:
        raise WorkbenchError(f"duplicate rule ids: {', '.join(duplicates)}")
    return rules


def _adapt_initial_case(original: str, candidate: str) -> str:
    if not original or not candidate:
        return candidate
    if original[0].isupper() and candidate[0].islower():
        return candidate[0].upper() + candidate[1:]
    if original[0].islower() and candidate[0].isupper():
        return candidate[0].lower() + candidate[1:]
    return candidate


def suggest_text(
    text: str,
    rules: Sequence[Rule],
    *,
    max_chars: int | None = None,
    protected_terms: Iterable[str] = (),
    whole_words: bool = False,
    verified_evidence: Mapping[str, dict] | None = None,
) -> list[Candidate]:
    """Find rule matches and return explainable candidates without editing *text*."""

    if max_chars is not None and max_chars <= 0:
        raise WorkbenchError("max_chars must be greater than zero")

    raw: list[tuple[int, int, int, Rule, str, str, list[dict[str, object]]]] = []
    base_terms = tuple(protected_terms)
    for rule_index, rule in enumerate(rules):
        if not rule.enabled:
            continue
        flags = 0 if rule.case_sensitive else re.IGNORECASE
        literal = re.escape(rule.match_text)
        if whole_words and (rule.match_text[0].isalnum() or rule.match_text[0] == "_"):
            literal = r"(?<!\w)" + literal
        if whole_words and (rule.match_text[-1].isalnum() or rule.match_text[-1] == "_"):
            literal += r"(?!\w)"
        pattern = re.compile(literal, flags)
        for match in pattern.finditer(text):
            original = match.group(0)
            replacement = _adapt_initial_case(original, rule.candidate)
            fact_changes = compare_protected(
                original,
                replacement,
                (*base_terms, *rule.protected_terms),
            )
            if not rule.case_sensitive and any(char.isupper() for char in original[1:]) and replacement != original:
                fact_changes.append({
                    "direction": "changed", "kind": "named_text", "value": "capitalized phrase",
                    "before_count": 1, "after_count": 0,
                })
            raw.append(
                (match.start(), match.end(), rule_index, rule, original, replacement, fact_changes)
            )

    # Identical edits only need one review row. Keep the more restrictive rule
    # so a permissive duplicate cannot remove a fact or evidence gate.
    def restriction(item):
        rule = item[3]
        return (bool(item[6]), rule.review_status == "rejected", rule.corpus_dependency is not None,
                rule.requires_author_evidence, ("low", "medium", "high").index(rule.risk))

    unique = {}
    for item in raw:
        key = (item[0], item[1], item[5])
        if key not in unique or restriction(item) > restriction(unique[key]):
            unique[key] = item
    raw = sorted(unique.values(), key=lambda item: (item[0], item[1], item[2]))
    line_starts = [0, *(match.end() for match in re.finditer(r"\r\n?|\n", text))]
    candidates: list[Candidate] = []
    for number, (start, end, _, rule, original, replacement, fact_changes) in enumerate(raw, 1):
        projected_chars = len(text) - len(original) + len(replacement)
        limit_exceeded = max_chars is not None and projected_chars > max_chars
        flags: list[str] = []
        evidence = verified_evidence.get(rule.id) if verified_evidence is not None else None
        if fact_changes or rule.review_status == "rejected":
            flags.append("FACT_GUARD")
            status = "blocked"
        elif rule.corpus_dependency is not None and evidence is None:
            flags.append("CORPUS_REQUIRED")
            status = "blocked"
        elif rule.risk == "high" or rule.requires_author_evidence:
            flags.append("AUTHOR_REVIEW")
            status = "high_risk"
        else:
            status = "ready"
        if rule.requires_author_evidence:
            flags.append("EVIDENCE_REQUIRED")
        if limit_exceeded:
            flags.append("CHAR_LIMIT")
        line = bisect_right(line_starts, start)
        column = start - line_starts[line - 1] + 1
        candidates.append(
            Candidate(
                id=f"C{number:03d}",
                rule_id=rule.id,
                start=start,
                end=end,
                line=line,
                column=column,
                original=original,
                candidate=replacement,
                category=rule.category,
                rationale=rule.rationale,
                source_type=rule.source_type,
                risk=rule.risk,
                review_status=rule.review_status,
                requires_author_evidence=rule.requires_author_evidence,
                status=status,
                flags=tuple(flags),
                fact_changes=tuple(fact_changes),
                projected_chars=projected_chars,
                limit_exceeded=limit_exceeded,
                corpus_dependency=rule.corpus_dependency,
                corpus_evidence=evidence,
            )
        )
    return candidates


def apply_selected(
    text: str,
    candidates: Sequence[Candidate],
    selected_ids: Sequence[str],
    *,
    allow_high_risk: bool = False,
    max_chars: int | None = None,
    allow_over_limit: bool = False,
    protected_terms: Iterable[str] = (),
) -> str:
    """Apply explicitly selected candidates to an in-memory copy of *text*."""

    if not selected_ids:
        raise WorkbenchError("at least one candidate id must be selected")
    by_id = {candidate.id: candidate for candidate in candidates}
    unknown = [candidate_id for candidate_id in selected_ids if candidate_id not in by_id]
    if unknown:
        raise WorkbenchError(f"unknown candidate ids: {', '.join(unknown)}")
    selected = [by_id[candidate_id] for candidate_id in selected_ids]

    blocked = [candidate.id for candidate in selected if candidate.status == "blocked"]
    if blocked:
        raise WorkbenchError(f"fact-guarded candidates cannot be applied: {', '.join(blocked)}")
    high_risk = [candidate.id for candidate in selected if candidate.status == "high_risk"]
    if high_risk and not allow_high_risk:
        raise WorkbenchError(
            "high-risk candidates require --allow-high-risk after author review: "
            + ", ".join(high_risk)
        )

    ordered = sorted(selected, key=lambda item: (item.start, item.end))
    for previous, current in zip(ordered, ordered[1:]):
        if current.start < previous.end:
            raise WorkbenchError(f"selected candidates overlap: {previous.id}, {current.id}")
    for candidate in ordered:
        if not (
            0 <= candidate.start < candidate.end <= len(text)
            and text[candidate.start : candidate.end] == candidate.original
        ):
            raise WorkbenchError(
                f"{candidate.id}: input no longer matches the recorded original fragment"
            )

    revised = text
    for candidate in reversed(ordered):
        revised = revised[: candidate.start] + candidate.candidate + revised[candidate.end :]

    fact_changes = compare_protected(text, revised, protected_terms, allow_role_neutral_phrases=True)
    if fact_changes:
        summary = ", ".join(
            f"{item['direction']} {item['kind']}={item['value']}" for item in fact_changes[:5]
        )
        raise DocumentFactError(f"document-level fact guard rejected the selection: {summary}")

    if max_chars is not None and len(revised) > max_chars and not allow_over_limit:
        raise WorkbenchError(
            f"revised text has {len(revised)} characters, above the limit of {max_chars}; "
            "review it or pass --allow-over-limit explicitly"
        )
    return revised
