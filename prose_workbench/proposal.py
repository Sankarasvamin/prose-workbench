from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Sequence

from .corpus import DEFAULT_CORPUS, evidence_for_rules
from .engine import (
    DEFAULT_LEXICON,
    DocumentFactError,
    WorkbenchError,
    apply_selected,
    load_rules,
    suggest_text,
)
from .models import Candidate
from .reporting import make_report, report_to_markdown, text_sha256
from .sources import load_techniques, source_issue


def _availability(item: Candidate, source_issues: dict[str, str]) -> str | None:
    if item.id in source_issues:
        return source_issues[item.id]
    if item.status == "blocked" or item.review_status == "rejected":
        return "blocked"
    if item.status != "ready" or item.review_status == "needs_author_review":
        return "needs_review"
    if item.original == item.candidate:
        return "unchanged"
    return None


def _overlaps(item: Candidate, selected: Sequence[Candidate]) -> bool:
    return any(item.start < other.end and other.start < item.end for other in selected)


def _selected_text(
    text: str, selected: Sequence[Candidate], protected_terms: tuple[str, ...]
) -> str:
    if not selected:
        return text
    return apply_selected(text, selected, [item.id for item in selected], protected_terms=protected_terms)


def _select_for_preview(
    text: str,
    candidates: Sequence[Candidate],
    source_issues: dict[str, str],
    protected_terms: tuple[str, ...],
    max_chars: int | None,
    *,
    check_each: bool = False,
) -> tuple[str, list[str], dict[str, str]]:
    revised = text
    selected: list[Candidate] = []
    decisions: dict[str, str] = {}
    length = len(text)

    # At a character limit, try shortening edits before expansions.
    ordered = sorted(
        candidates,
        key=lambda item: (
            max_chars is not None and len(item.candidate) > len(item.original),
            item.start,
            -item.end,
        ),
    )
    for item in ordered:
        increase = len(item.candidate) - len(item.original)
        decision = _availability(item, source_issues)
        if decision is not None:
            decisions[item.id] = decision
            continue
        if item.risk != "low":
            decision = "needs_review"
        elif _overlaps(item, selected):
            decision = "overlap"
        elif max_chars is not None and increase > 0 and length + increase > max_chars:
            decision = "length_limit"
        else:
            if check_each:
                try:
                    revised = _selected_text(text, [*selected, item], protected_terms)
                except DocumentFactError:
                    decisions[item.id] = "document_guard"
                    continue
            selected.append(item)
            length += increase
            decision = "included"
        decisions[item.id] = decision

    if not check_each:
        try:
            revised = _selected_text(text, selected, protected_terms)
        except DocumentFactError:
            return _select_for_preview(
                text, candidates, source_issues, protected_terms, max_chars, check_each=True
            )
    selected_ids = [item.id for item in sorted(selected, key=lambda item: item.start)]
    return revised, selected_ids, decisions


def propose(
    text: str,
    *,
    lexicon_path: str | Path = DEFAULT_LEXICON,
    protected_terms: Iterable[str] = (),
    max_chars: int | None = None,
    input_name: str = "text",
    selected_ids: Sequence[str] | None = None,
    review_token: str | None = None,
    corpus_dir: str | Path = DEFAULT_CORPUS,
    whole_words: bool = True,
) -> dict[str, Any]:
    """Return a Markdown table, exact revised text, and a reusable suggestion report."""

    lexicon_path = Path(lexicon_path)
    rules = load_rules(lexicon_path)
    techniques = load_techniques()
    terms = tuple(protected_terms)
    verified, missing = evidence_for_rules(rules, Path(corpus_dir))
    candidates = suggest_text(
        text, rules, max_chars=max_chars, protected_terms=terms, whole_words=whole_words,
        verified_evidence=verified,
    )
    report = make_report(
        text,
        input_name=input_name,
        lexicon_name=lexicon_path.name,
        candidates=candidates,
        max_chars=max_chars,
        protected_terms=terms,
    )
    report["input"]["preserve_newlines"] = True
    by_id = {rule.id: rule for rule in rules}
    source_issues = {}
    for row in report["candidates"]:
        technique_id = by_id[row["rule_id"]].source_technique_id
        card = techniques.get(technique_id) if technique_id else None
        reference = card.get("reference") if card else None
        issue = "规则引用了未登记的技法卡" if technique_id and not card else source_issue(reference)
        if issue:
            source_issues[row["id"]] = "source_issue"
            if row["status"] != "blocked":
                report["summary"][row["status"]] -= 1
                report["summary"]["blocked"] += 1
                row["status"] = "blocked"
            row["flags"].append("SOURCE_LOCATION")
        if "CORPUS_REQUIRED" in row["flags"]:
            row["corpus_issue"] = missing.get(row["rule_id"], "缺少已核验的本地段落")
            source_issues[row["id"]] = "corpus_missing"
        row["technique"] = {
            "id": technique_id,
            "name": card.get("name_zh", technique_id) if card else technique_id,
            "reference": reference if not issue else None,
            "issue": issue,
        }
    token = text_sha256(json.dumps(report, sort_keys=True))
    if review_token is not None and review_token != token:
        raise WorkbenchError("原文、设置或候选库已变化，请重新生成")
    report["review_token"] = token
    if selected_ids is None:
        revised, selected, decisions = _select_for_preview(
            text, candidates, source_issues, terms, max_chars
        )
    else:
        revised, selected, decisions = _review_selection(
            text, candidates, source_issues, terms, max_chars, selected_ids
        )
    report["preview"] = {
        "selected_ids": selected,
        "chars": len(revised),
        "limit_exceeded": max_chars is not None and len(revised) > max_chars,
    }
    for row, item in zip(report["candidates"], candidates):
        row["preview_decision"] = decisions[row["id"]]
        row["selectable"] = _availability(item, source_issues) is None

    report["suggestions_markdown"] = report_to_markdown(report)
    report["revised_text"] = revised
    return report


def _review_selection(
    text: str,
    candidates: Sequence[Candidate],
    source_issues: dict[str, str],
    protected_terms: tuple[str, ...],
    max_chars: int | None,
    selected_ids: Sequence[str],
) -> tuple[str, list[str], dict[str, str]]:
    by_id = {item.id: item for item in candidates}
    ids = set(selected_ids)
    if len(ids) != len(selected_ids) or not ids <= by_id.keys():
        raise WorkbenchError("候选编号无效，请重新生成")
    unavailable = sorted(ident for ident in ids if _availability(by_id[ident], source_issues))
    if unavailable:
        raise WorkbenchError("这些候选需核实或已拦截：" + ", ".join(unavailable))
    selected = [item for item in candidates if item.id in ids]
    revised = _selected_text(text, selected, protected_terms)
    length = len(revised)
    limit = max(max_chars, len(text)) if max_chars is not None else None
    if limit is not None and length > limit:
        raise WorkbenchError(f"所选修改使全文超过字符上限 {max_chars}，请先缩短或取消其他修改")
    decisions = {}
    for item in candidates:
        issue = _availability(item, source_issues)
        if item.id in ids:
            decisions[item.id] = "included"
        elif issue:
            decisions[item.id] = issue
        elif _overlaps(item, selected):
            decisions[item.id] = "overlap"
        elif limit is not None and length + len(item.candidate) - len(item.original) > limit:
            decisions[item.id] = "length_limit"
        else:
            decisions[item.id] = "not_selected"
    return revised, [item.id for item in selected], decisions
