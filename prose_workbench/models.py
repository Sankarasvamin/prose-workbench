from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ModelError(ValueError):
    """Raised when a rule or report contains invalid data."""


@dataclass(frozen=True)
class Rule:
    id: str
    match_text: str
    case_sensitive: bool
    candidate: str
    category: str
    applicability: tuple[str, ...]
    counterexamples: tuple[str, ...]
    protected_terms: tuple[str, ...]
    rationale: str
    source_type: str
    source_technique_id: str | None
    risk: str
    review_status: str
    requires_author_evidence: bool
    enabled: bool = True
    corpus_dependency: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Rule":
        match = data.get("match")
        if not isinstance(match, dict) or match.get("type") != "literal":
            raise ModelError(f"rule {data.get('id', '<unknown>')}: v0 supports literal matches only")
        match_text = match.get("text")
        candidate = data.get("candidate")
        if not isinstance(match_text, str) or not match_text:
            raise ModelError(f"rule {data.get('id', '<unknown>')}: match text is required")
        if not isinstance(candidate, str) or not candidate:
            raise ModelError(f"rule {data.get('id', '<unknown>')}: candidate is required")
        risk = data.get("risk")
        if risk not in {"low", "medium", "high"}:
            raise ModelError(f"rule {data.get('id', '<unknown>')}: invalid risk {risk!r}")
        rule_id = data.get("id")
        if not isinstance(rule_id, str) or not rule_id:
            raise ModelError("every rule needs a non-empty id")
        source = data.get("source") or {}
        dependency = data.get("corpus_dependency")
        if not isinstance(source, dict) or (dependency is not None and not isinstance(dependency, dict)):
            raise ModelError(f"rule {rule_id}: invalid source or corpus dependency")
        return cls(
            id=rule_id,
            match_text=match_text,
            case_sensitive=bool(match.get("case_sensitive", False)),
            candidate=candidate,
            category=str(data.get("category", "uncategorized")),
            applicability=tuple(str(item) for item in data.get("applicability", [])),
            counterexamples=tuple(str(item) for item in data.get("counterexamples", [])),
            protected_terms=tuple(str(item) for item in data.get("protected_terms", [])),
            rationale=str(data.get("rationale", "")),
            source_type=str(source.get("type", "unknown")),
            source_technique_id=(
                str(source["technique_id"]) if source.get("technique_id") is not None else None
            ),
            risk=risk,
            review_status=str(data.get("review_status", "draft")),
            requires_author_evidence=bool(data.get("requires_author_evidence", False)),
            enabled=bool(data.get("enabled", True)),
            corpus_dependency=dependency,
        )


@dataclass(frozen=True)
class Candidate:
    id: str
    rule_id: str
    start: int
    end: int
    line: int
    column: int
    original: str
    candidate: str
    category: str
    rationale: str
    source_type: str
    risk: str
    review_status: str
    requires_author_evidence: bool
    status: str
    flags: tuple[str, ...] = field(default_factory=tuple)
    fact_changes: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    projected_chars: int = 0
    limit_exceeded: bool = False
    corpus_dependency: dict[str, Any] | None = None
    corpus_evidence: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rule_id": self.rule_id,
            "start": self.start,
            "end": self.end,
            "line": self.line,
            "column": self.column,
            "original": self.original,
            "candidate": self.candidate,
            "category": self.category,
            "rationale": self.rationale,
            "source_type": self.source_type,
            "risk": self.risk,
            "review_status": self.review_status,
            "requires_author_evidence": self.requires_author_evidence,
            "status": self.status,
            "flags": list(self.flags),
            "fact_changes": list(self.fact_changes),
            "projected_chars": self.projected_chars,
            "limit_exceeded": self.limit_exceeded,
            "corpus_dependency": self.corpus_dependency,
            "corpus_evidence": self.corpus_evidence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Candidate":
        required = {
            "id",
            "rule_id",
            "start",
            "end",
            "line",
            "column",
            "original",
            "candidate",
            "category",
            "rationale",
            "source_type",
            "risk",
            "review_status",
            "requires_author_evidence",
            "status",
            "projected_chars",
            "limit_exceeded",
        }
        missing = sorted(required - data.keys())
        if missing:
            raise ModelError(f"candidate is missing fields: {', '.join(missing)}")
        return cls(
            id=str(data["id"]),
            rule_id=str(data["rule_id"]),
            start=int(data["start"]),
            end=int(data["end"]),
            line=int(data["line"]),
            column=int(data["column"]),
            original=str(data["original"]),
            candidate=str(data["candidate"]),
            category=str(data["category"]),
            rationale=str(data["rationale"]),
            source_type=str(data["source_type"]),
            risk=str(data["risk"]),
            review_status=str(data["review_status"]),
            requires_author_evidence=bool(data["requires_author_evidence"]),
            status=str(data["status"]),
            flags=tuple(str(item) for item in data.get("flags", [])),
            fact_changes=tuple(dict(item) for item in data.get("fact_changes", [])),
            projected_chars=int(data["projected_chars"]),
            limit_exceeded=bool(data["limit_exceeded"]),
            corpus_dependency=data.get("corpus_dependency"),
            corpus_evidence=data.get("corpus_evidence"),
        )
