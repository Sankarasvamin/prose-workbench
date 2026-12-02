from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .engine import DEFAULT_LEXICON, WorkbenchError, read_utf8


DEFAULT_TECHNIQUES = DEFAULT_LEXICON.with_name("techniques.json")


def load_techniques(path: Path = DEFAULT_TECHNIQUES) -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(read_utf8(path))
    except json.JSONDecodeError as exc:
        raise WorkbenchError(f"invalid technique data: {exc}") from exc
    cards = payload.get("techniques") if isinstance(payload, dict) else None
    if not isinstance(cards, list) or any(
        not isinstance(card, dict) or not isinstance(card.get("id"), str) for card in cards
    ):
        raise WorkbenchError("techniques.json must contain an array of technique cards with ids")
    indexed = {card["id"]: card for card in cards}
    if len(indexed) != len(cards):
        raise WorkbenchError("techniques.json contains duplicate technique ids")
    return indexed


def source_issue(reference: object) -> str | None:
    """Validate the recorded location. The tool never fetches source text at runtime."""

    if reference is None:
        return None
    required = ("work", "author", "edition", "section", "locator", "url", "verified_on", "edition_kind")
    if not isinstance(reference, dict) or any(
        not isinstance(reference.get(key), str) or not reference[key].strip() for key in required
    ):
        return "出处缺少作者、版次、章节、网址或核验日期"
    kind = reference["edition_kind"]
    translator = reference.get("translator")
    if kind == "translation" and (not isinstance(translator, str) or not translator.strip()):
        return "英译本缺少译者信息"
    if kind not in {"original", "translation"} or (kind == "original" and translator):
        return "原作与译本的版本标记不一致"
    url = reference["url"]
    try:
        parsed = urlsplit(url)
        date.fromisoformat(reference["verified_on"])
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or any(char.isspace() or char in '<>|"' for char in url)
        ):
            return "出处必须是可定位的 HTTPS 网址"
        locator = unquote(parsed.fragment or parsed.path.rstrip("/").rsplit("/", 1)[-1])
    except ValueError:
        return "出处网址或核验日期格式异常"
    if locator != reference["locator"]:
        return "出处网址与登记的章节定位不一致"
    return None
