from __future__ import annotations

from collections import Counter
import hashlib
from html import escape
import json
from pathlib import Path
import re
from typing import Any, Iterable, Sequence

from . import __version__
from .models import Candidate, ModelError
from .engine import WorkbenchError, read_utf8


_PREVIEW_LABELS = {
    "included": "纳入",
    "blocked": "拦截，保留原文",
    "needs_review": "待复核，保留原文",
    "unchanged": "保留原文",
    "overlap": "与已纳入项重叠",
    "length_limit": "超出字符上限",
    "document_guard": "全文事实检查未通过",
    "source_issue": "出处待核验，保留原文",
    "corpus_missing": "缺少语料证据，保留原文",
    "not_selected": "未采纳",
}


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_report(
    text: str,
    *,
    input_name: str,
    lexicon_name: str,
    candidates: Sequence[Candidate],
    max_chars: int | None,
    protected_terms: Iterable[str],
) -> dict[str, Any]:
    counts = Counter(candidate.status for candidate in candidates)
    return {
        "schema_version": "0.1.0",
        "tool_version": __version__,
        "input": {
            "name": input_name,
            "sha256": text_sha256(text),
            "chars": len(text),
        },
        "lexicon": {"name": lexicon_name},
        "constraints": {
            "max_chars": max_chars,
            "protected_terms": list(protected_terms),
        },
        "summary": {
            "total": len(candidates),
            "ready": counts["ready"],
            "high_risk": counts["high_risk"],
            "blocked": counts["blocked"],
        },
        "candidates": [candidate.to_dict() for candidate in candidates],
    }


def report_to_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"


def _cell(value: object) -> str:
    literal = re.sub(r"([\\|\x60*_\[\]])", r"\\\1", escape(str(value), quote=False))
    return re.sub(r"\r\n?|\n", "<br>", literal)


def _technique_label(item: dict[str, Any]) -> str:
    technique = item["technique"]
    label = technique["name"] or "—"
    if item.get("corpus_issue"):
        return _cell(f"{label} · {item['corpus_issue']}")
    evidence = item.get("corpus_evidence")
    if evidence:
        location = _cell(f"{evidence['work']} / {evidence['edition']} / "
                         f"{evidence['section']} / {evidence['paragraph']}")
        evidence_kind = "合成测试段落" if evidence["origin"] == "fixture" else "已核验建库段落"
        return (
            f"{_cell(label)} · [{location}](<{evidence['url']}>)"
            f" · {_cell(evidence_kind)} SHA-256 {evidence['paragraph_sha256'][:12]}"
        )
    reference = technique["reference"]
    if technique.get("issue"):
        return _cell(f"{label} · {technique['issue']}")
    if reference:
        parts = [reference["work"], reference["edition"], reference["section"]]
        if reference.get("translator"):
            parts.append(f"{reference['translator']} 英译")
        source = _cell(" / ".join(parts))
        return f"{_cell(label)} · [{source}](<{reference['url']}>)"
    return _cell(label)


def report_to_markdown(report: dict[str, Any]) -> str:
    input_info = report["input"]
    constraints = report["constraints"]
    summary = report["summary"]
    preview = report.get("preview")
    lines = [
        "# Prose Workbench 候选改写表",
        "",
        f"- 输入：{_cell(input_info['name'])}",
        f"- 字符数：{input_info['chars']}",
        f"- 字符上限：{constraints['max_chars'] if constraints['max_chars'] is not None else '未设置'}",
        f"- 候选：{summary['total']}（可用 {summary['ready']} / 高风险 {summary['high_risk']} / 阻止 {summary['blocked']}）",
    ]
    if preview is not None:
        lines.append(f"- 纳入预览：{len(preview['selected_ids'])} 项，预览共 {preview['chars']} 字符")
        if preview["limit_exceeded"]:
            lines.append("- 字符上限警告：预览仍超限，请核对长度。")
    lines.extend(["", "> 高风险项需作者复核。拦截项保留原文。", ""])
    columns = ["ID", "位置", "原片段", "候选", "理由", "来源类型", "风险/状态", "标记", "预计字符"]
    alignment = ["---"] * 8 + ["---:"]
    if preview is not None:
        columns.extend(["参考技法与出处", "预览处理"])
        alignment.extend(["---", "---"])
    lines.extend(["| " + " | ".join(columns) + " |", "| " + " | ".join(alignment) + " |"])
    for item in report["candidates"]:
        values = [
            item["id"],
            f"L{item['line']}:C{item['column']}",
            item["original"],
            item["candidate"],
            item["rationale"],
            item["source_type"],
            f"{item['risk']} / {item['status']}",
            ", ".join(item["flags"]) or "—",
            item["projected_chars"],
        ]
        cells = [_cell(value) for value in values]
        if preview is not None:
            cells.extend([_technique_label(item), _cell(_PREVIEW_LABELS[item["preview_decision"]])])
        lines.append("| " + " | ".join(cells) + " |")

    blocked = [item for item in report["candidates"] if item.get("fact_changes")]
    if blocked:
        lines.extend(["", "## 事实守卫明细", ""])
        for item in blocked:
            lines.append(f"- **{_cell(item['id'])}**")
            for change in item["fact_changes"]:
                lines.append(
                    "  - "
                    + _cell(
                        f"{change['direction']}: {change['kind']}={change['value']} "
                        f"({change['before_count']} → {change['after_count']})"
                    )
                )
    return "\n".join(lines) + "\n"


def _fenced_text(text: str) -> str:
    width = 3
    while "`" * width in text:
        width += 1
    fence = "`" * width
    newline = "" if text.endswith(("\n", "\r")) else "\n"
    return f"{fence}text\n{text}{newline}{fence}"


def proposal_to_markdown(report: dict[str, Any]) -> str:
    return report["suggestions_markdown"] + "\n## 改写后全文\n\n" + _fenced_text(report["revised_text"]) + "\n"


def preview_to_markdown(
    original: str,
    revised: str,
    selected: Sequence[Candidate],
    *,
    max_chars: int | None,
) -> str:
    high_risk = [candidate.id for candidate in selected if candidate.status == "high_risk"]
    lines = [
        "# Prose Workbench 对照预览",
        "",
        f"- 已选：{', '.join(candidate.id for candidate in selected)}",
        f"- 字符：{len(original)} → {len(revised)}",
        f"- 字符上限：{max_chars if max_chars is not None else '未设置'}",
        f"- 高风险：{', '.join(high_risk) if high_risk else '无'}",
        "",
        "> 预览未写回原文。高风险候选仍需核实原意与事实。",
        "",
        "## 原文",
        "",
        _fenced_text(original),
        "",
        "## 候选预览",
        "",
        _fenced_text(revised),
        "",
        "## 选中项",
        "",
        "| ID | 原片段 | 候选 | 风险 | 状态 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for candidate in selected:
        lines.append(
            f"| {_cell(candidate.id)} | {_cell(candidate.original)} | "
            f"{_cell(candidate.candidate)} | {_cell(candidate.risk)} | {_cell(candidate.status)} |"
        )
    if max_chars is not None and len(revised) > max_chars:
        lines.extend(
            [
                "",
                f"> **字符上限警告：** 预览为 {len(revised)} 字符，超过 {max_chars}。",
            ]
        )
    return "\n".join(lines) + "\n"


def _read_report(path: Path) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise WorkbenchError(f"{path}: suggestions must be UTF-8 JSON") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkbenchError(f"cannot load suggestions {path}: {exc}") from exc
    if (
        not isinstance(report, dict)
        or not isinstance(report.get("input"), dict)
        or not isinstance(report.get("candidates"), list)
        or any(not isinstance(item, dict) for item in report["candidates"])
    ):
        raise WorkbenchError(f"{path}: invalid suggestion report")
    return report


def _checked_candidates(report: dict[str, Any], path: Path, text: str) -> list[Candidate]:
    expected_hash = report["input"].get("sha256")
    if expected_hash != text_sha256(text):
        raise WorkbenchError("input changed after suggestions were generated; run suggest again")
    try:
        return [Candidate.from_dict(item) for item in report["candidates"]]
    except (ModelError, TypeError, ValueError) as exc:
        raise WorkbenchError(f"invalid candidate data in {path}: {exc}") from exc


def load_report(path: Path, text: str) -> tuple[dict[str, Any], list[Candidate]]:
    report = _read_report(path)
    return report, _checked_candidates(report, path, text)


def load_report_for_file(path: Path, input_path: Path) -> tuple[str, dict[str, Any], list[Candidate]]:
    report = _read_report(path)
    # Older reports were calculated after universal-newline decoding.
    preserve_newlines = report["input"].get("preserve_newlines") is True
    text = read_utf8(input_path, preserve_newlines=preserve_newlines)
    return text, report, _checked_candidates(report, path, text)
