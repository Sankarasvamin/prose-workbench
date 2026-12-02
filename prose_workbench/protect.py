from __future__ import annotations

from collections import Counter
import re
import unicodedata
from typing import Iterable


_ROLE = re.compile(
    r"(?<!\w)(?:led|leads?|leading|managed|manages?|managing|owned|owns?|owners?|"
    r"responsible|assisted|assists?|helped|helps?|supported|supports?|"
    r"participated|participates?|observed|observes?|shadowed|shadows?|"
    r"hired|hires?|hiring|recruited|recruiting|recruitment|joined|employed|"
    r"employment|interned|internship|volunteered|volunteers?|approved|approves?|"
    r"signed\s+off|assigned|authored|supervised|contributed)(?!\w)",
    re.IGNORECASE,
)

# Allow these equivalent phrasings in the document check after the strict
# candidate check has established that the edit itself leaves role markers alone.
_ROLE_NEUTRAL_PHRASES = {
    "carried out a review of": "reviewed",
    "made a distinction between": "distinguished between",
    "performed a comparison of": "compared",
    "gave consideration to": "considered",
}
_ROLE_NEUTRAL_PATTERN = re.compile(
    r"\b(?:" + "|".join(map(re.escape, _ROLE_NEUTRAL_PHRASES)) + r")\b",
)

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "number",
        re.compile(r"(?<!\w)(?:[-+−]\s*)?(?:[$£€¥]\s*)?(?:\d+(?:[.,]\d+)*|\.\d+)", re.IGNORECASE),
    ),
    (
        "unit",
        re.compile(
            r"[%％‰°$£€¥]|(?<![^\W\d])(?:percentage\s+points?|percent|percentage|kg|g|mg|lb|lbs|km|miles?|meters?|metres?|cm|mm|hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|weeks?|months?|years?|usd|eur|gbp|rmb|cny)(?!\w)",
            re.IGNORECASE,
        ),
    ),
    (
        "negation",
        re.compile(
            r"(?<!\w)(?:not|no|never|without|neither|nor|cannot|[a-z]+n['’]t|does\s+not|did\s+not|is\s+not|are\s+not|was\s+not|were\s+not)(?!\w)",
            re.IGNORECASE,
        ),
    ),
    (
        "causality",
        re.compile(
            r"(?<!\w)(?:because|therefore|thus|hence|due\s+to|as\s+a\s+result|so\s+that|caused|led\s+to|resulted\s+in)(?!\w)",
            re.IGNORECASE,
        ),
    ),
    (
        "uncertainty",
        re.compile(
            r"(?<!\w)(?:may|might|can|could|would|should|must|will|likely|unlikely|approximately|roughly|around|about|perhaps|possibly|appears?|seems?|suggests?|at\s+least|at\s+most|up\s+to|more\s+than|less\s+than)(?!\w)",
            re.IGNORECASE,
        ),
    ),
    (
        "time",
        re.compile(
            r"(?<!\w)(?:(?:19|20)\d{2}|january|february|march|april|may|june|july|august|september|october|november|december|monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|yesterday|tomorrow|currently|previously|later|before|after)(?!\w)",
            re.IGNORECASE,
        ),
    ),
    ("responsibility_or_status", _ROLE),
    ("acronym", re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}(?:-[A-Z0-9]+)*(?![A-Za-z0-9])")),
)


def _normalise(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _ordered_markers(text: str, custom_terms: Iterable[str]) -> list[tuple[str, str]]:
    markers: list[tuple[int, str, str]] = []
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            markers.append((match.start(), kind, _normalise(match.group(0))))

    for raw_term in custom_terms:
        term = raw_term.strip()
        if not term:
            continue
        prefix = r"(?<!\w)" if term[0].isalnum() or term[0] == "_" else ""
        suffix = r"(?!\w)" if term[-1].isalnum() or term[-1] == "_" else ""
        pattern = re.compile(prefix + re.escape(term) + suffix, re.IGNORECASE)
        for match in pattern.finditer(text):
            markers.append((match.start(), "protected_term", _normalise(match.group(0))))
    return [(kind, value) for _, kind, value in sorted(markers)]


def protected_fingerprint(text: str, custom_terms: Iterable[str] = ()) -> Counter[tuple[str, str]]:
    """Return conservative fact markers and occurrence counts for *text*."""

    return Counter(_ordered_markers(text, custom_terms))


def _responsibility_statements(text: str, allow_role_neutral_phrases: bool) -> list[str]:
    # Counts cannot identify which person performed an action, so compare statements.
    statements = [
        _normalise(statement)
        for statement in re.split(r"(?<=[.!?;])\s+|[\r\n]+", text)
        if _ROLE.search(statement)
    ]
    if allow_role_neutral_phrases:
        return [
            _ROLE_NEUTRAL_PATTERN.sub(lambda match: _ROLE_NEUTRAL_PHRASES[match[0]], statement)
            for statement in statements
        ]
    return statements


def compare_protected(
    original: str,
    candidate: str,
    custom_terms: Iterable[str] = (),
    *,
    allow_role_neutral_phrases: bool = False,
) -> list[dict[str, object]]:
    """Describe protected markers removed, added, or changed by a candidate."""

    terms = tuple(custom_terms)
    old_markers = _ordered_markers(original, terms)
    new_markers = _ordered_markers(candidate, terms)
    before = Counter(old_markers)
    after = Counter(new_markers)
    changes: list[dict[str, object]] = []
    for kind, value in sorted(set(before) | set(after)):
        before_count = before[(kind, value)]
        after_count = after[(kind, value)]
        if before_count == after_count:
            continue
        direction = "removed" if before_count > after_count else "added"
        changes.append(
            {
                "direction": direction,
                "kind": kind,
                "value": value,
                "before_count": before_count,
                "after_count": after_count,
            }
        )
    if not changes and old_markers != new_markers:
        changes.append({
            "direction": "changed", "kind": "fact_order", "value": "protected marker order",
            "before_count": len(old_markers), "after_count": len(new_markers),
        })
    old_roles = _responsibility_statements(original, allow_role_neutral_phrases)
    new_roles = _responsibility_statements(candidate, allow_role_neutral_phrases)
    if old_roles != new_roles:
        changes.append({
            "direction": "changed", "kind": "responsibility_assignment",
            "value": "responsibility statement",
            "before_count": len(old_roles), "after_count": len(new_roles),
        })
    return changes
