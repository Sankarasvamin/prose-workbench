"""Build and query a local, content-locked library. Editing never downloads."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
import hashlib
from html.parser import HTMLParser
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .engine import PROJECT_ROOT, WorkbenchError
from .models import Rule


DEFAULT_CORPUS = PROJECT_ROOT / ".workbench" / "corpus"
TEMPLATE = PROJECT_ROOT / "data" / "corpus.sources.example.json"
MAX_SOURCE = 2 * 1024 * 1024
MAX_TOTAL = 8 * 1024 * 1024
MAX_INDEX = 24 * 1024 * 1024
INDEX_KIND = "prose-workbench.corpus"
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SHA = re.compile(r"[0-9a-f]{64}")
WORDS = re.compile(r"[a-z0-9]+")


class CorpusError(WorkbenchError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_digest(text: str) -> str:
    return digest(text.encode("utf-8"))


def tokens(text: str) -> set[str]:
    return set(WORDS.findall(text.casefold()))


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _bounded(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise CorpusError(f"需要普通文件，拒绝链接或缺失路径：{path}")
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise CorpusError(f"读取失败：{path}: {exc}") from exc
    if len(data) > limit:
        raise CorpusError(f"文件超过大小上限：{path}")
    return data


def _load_json(path: Path, limit: int) -> Any:
    try:
        return json.loads(_bounded(path, limit).decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CorpusError(f"不是有效的 UTF-8 JSON：{path}") from exc


def _https(url: str):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.port is not None or any(c.isspace() or c in r'\<>|"' for c in url)
        ):
            raise ValueError
        return parsed
    except ValueError as exc:
        raise CorpusError("来源网址必须是无凭据的标准 HTTPS 地址。") from exc


def _validate_endpoint(provider: str, url: str) -> None:
    p = _https(url)
    path = unquote(p.path)
    if "\\" in path or any(part in {".", ".."} for part in path.split("/")) or p.fragment:
        raise CorpusError("下载网址含有不安全路径或片段。")
    if provider == "standard-ebooks":
        if (
            p.hostname == "raw.githubusercontent.com" and not p.query
            and re.fullmatch(r"/standardebooks/[a-z0-9_.-]+/[0-9a-f]{40}/src/epub/text/[\w.-]+\.xhtml", path)
        ):
            return
    elif provider == "wikisource":
        query = parse_qs(p.query, keep_blank_values=True)
        if (
            p.hostname == "en.wikisource.org" and path == "/w/index.php"
            and set(query) == {"title", "oldid", "action"}
            and len(query["title"]) == len(query["oldid"]) == 1 and query["title"][0].strip()
            and re.fullmatch(r"[1-9][0-9]{0,14}", query["oldid"][0])
            and query["action"] == ["render"]
        ):
            return
    raise CorpusError(f"{provider} 下载地址未固定到支持的公开来源及具体版本。")


_FIELDS = ("id", "provider", "work", "author", "edition", "edition_kind", "section",
           "url", "citation_url", "format", "sha256")
_REUSE = ("basis", "territory", "allowed_use", "notice_url", "checked_on")


def _nonempty_strings(value: object, keys: tuple[str, ...]) -> bool:
    return isinstance(value, dict) and all(
        isinstance(value.get(key), str) and value[key].strip() for key in keys
    )


def _validate_source(source: object) -> None:
    if not _nonempty_strings(source, _FIELDS):
        raise CorpusError("来源须登记版本、章节、网址、格式和校验值。")
    if not _matches(ID, source["id"]) or not _matches(SHA, source["sha256"]):
        raise CorpusError(f"无效的来源编号或 SHA-256：{source['id']}")
    translator = source.get("translator")
    if source["edition_kind"] == "translation":
        if not isinstance(translator, str) or not translator.strip():
            raise CorpusError(f"{source['id']} 缺少译者。")
    elif source["edition_kind"] != "original" or translator is not None:
        raise CorpusError(f"{source['id']} 的原作与译本标记有误。")
    if source.get("language") != "en" or source["format"] not in {"html", "text"}:
        raise CorpusError(f"{source['id']} 须为英文 HTML 或文本。")
    bound = source.get("max_bytes")
    if type(bound) is not int or not 1 <= bound <= MAX_SOURCE:
        raise CorpusError(f"{source['id']} 的单文件上限须在 1 到 {MAX_SOURCE} 字节之间。")
    reuse = source.get("reuse")
    if not _nonempty_strings(reuse, _REUSE):
        raise CorpusError(f"{source['id']} 缺少再利用依据、地域或核验日期。")
    try:
        date.fromisoformat(reuse["checked_on"])
    except ValueError as exc:
        raise CorpusError(f"{source['id']} 的再利用核验日期无效。") from exc
    _https(reuse["notice_url"])
    _https(source["citation_url"])
    _validate_endpoint(source["provider"], source["url"])


class _Paragraphs(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[str] = []
        self.parts: list[str] | None = None
        self.ignored: str | None = None

    def handle_starttag(self, tag: str, _attrs: list) -> None:
        if self.ignored:
            return
        if tag in {"script", "style", "sup"}:
            self.ignored = tag
        elif tag == "p":
            self._finish()
            self.parts = []
        elif tag == "br" and self.parts is not None:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.ignored:
            if tag == self.ignored:
                self.ignored = None
        elif tag == "p":
            self._finish()

    def handle_data(self, data: str) -> None:
        if self.parts is not None and not self.ignored:
            self.parts.append(data)

    def _finish(self) -> None:
        if self.parts is not None:
            self.paragraphs.append("".join(self.parts))
            self.parts = None

    def close(self) -> None:
        super().close()
        self._finish()


def extract_paragraphs(blob: bytes, format: str) -> list[str]:
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeError as exc:
        raise CorpusError("来源不是 UTF-8 文本。") from exc
    if format == "html":
        parser = _Paragraphs()
        parser.feed(text)
        parser.close()
        raw = parser.paragraphs
    else:
        raw = re.split(r"\r?\n[ \t]*\r?\n", text.strip())
    paragraphs = [clean for item in raw if (clean := " ".join(item.split()))]
    if not paragraphs:
        raise CorpusError("来源没有可索引的正文段落。")
    return paragraphs


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CorpusError("公开来源发生重定向，请人工核验并配置固定的直达地址。")


def _download(url: str, limit: int) -> bytes:
    request = Request(url, headers={"User-Agent": f"ProseWorkbench/{__version__} (local literary corpus)",
                                    "Accept-Encoding": "identity"})
    deadline = time.monotonic() + 25
    try:
        with build_opener(_NoRedirect()).open(request, timeout=8) as response:
            if response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                raise CorpusError("来源响应不是普通 HTTP 200 文本。")
            size = response.headers.get("Content-Length")
            if size is not None and (not size.isdecimal() or int(size) > limit):
                raise CorpusError("来源响应超过大小上限。")
            blob = bytearray()
            while len(blob) <= limit:
                if time.monotonic() > deadline:
                    raise CorpusError("下载超时。")
                chunk = response.read1(min(64 * 1024, limit + 1 - len(blob)))
                if not chunk:
                    return bytes(blob)
                blob.extend(chunk)
            raise CorpusError("下载超过大小上限。")
    except (URLError, OSError, HTTPException) as exc:
        raise CorpusError(f"下载失败：{exc}") from exc


def _atomic_write(path: Path, data: bytes) -> None:
    if path.is_symlink():
        raise CorpusError(f"拒绝写入符号链接：{path}")
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as handle:
            pending = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(pending, path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def build(config_path: Path, root: Path, *, offline: bool = False, fixtures: Path | None = None) -> dict:
    config = _load_json(config_path, 256_000)
    if not isinstance(config, dict) or config.get("version") != 1:
        raise CorpusError("配置须使用版本 1。")
    sources = config.get("sources")
    origin = config.get("origin", "public")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 12:
        raise CorpusError("每次建库须配置 1 到 12 个来源。")
    if origin not in ("public", "fixture") or (fixtures is not None and (origin != "fixture" or not offline)):
        raise CorpusError("仅合成样本配置可在 --offline 时指定 --fixtures。")
    if origin == "fixture" and not offline:
        raise CorpusError("合成样本配置仅可离线运行。")
    for source in sources:
        _validate_source(source)
    if len({source["id"] for source in sources}) != len(sources):
        raise CorpusError("配置包含重复来源编号。")
    if sum(source["max_bytes"] for source in sources) > MAX_TOTAL:
        raise CorpusError("来源总大小上限超过 8 MiB。")
    cache = root / "cache" / origin
    index = root / "index.json"
    if any(path.is_symlink() for path in (root, root / "cache", cache, index)):
        raise CorpusError("库目录、缓存与索引不得为符号链接。")
    if index.exists():
        previous = _load_json(index, MAX_INDEX)
        if not isinstance(previous, dict) or previous.get("kind") != INDEX_KIND:
            raise CorpusError("目标已有其他 index.json，请选择新的语料目录。")
    fixture_root = fixtures.resolve() if fixtures is not None else None
    staged: list[tuple[Path, bytes]] = []
    indexed: list[dict] = []
    stats = {"downloaded": 0, "cached": 0, "fixture": 0}
    for source in sources:
        ident, bound = source["id"], source["max_bytes"]
        cached = cache / f"{ident}-{source['sha256']}.source"
        try:
            if cached.exists() or cached.is_symlink():
                blob = _bounded(cached, bound)
                mode = "cached"
            elif fixture_root is not None:
                name = source.get("fixture")
                if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
                    raise CorpusError("样本文件名须为单个安全名称。")
                blob = _bounded(fixture_root / name, bound)
                mode = "fixture"
            elif offline:
                raise CorpusError("离线缓存缺失，请先在线建库或提供合成样本。")
            else:
                blob = _download(source["url"], bound)
                mode = "downloaded"
            paragraphs = extract_paragraphs(blob, source["format"])
            actual = text_digest("\n\n".join(paragraphs))
            if actual != source["sha256"]:
                raise CorpusError(f"正文 SHA-256 不符，实际为 {actual}。")
        except CorpusError as exc:
            raise CorpusError(f"来源 {ident} 未验收：{exc} 上一版索引未更新。") from exc
        if mode != "cached":
            staged.append((cached, blob))
        stats[mode] += 1
        metadata = {key: source[key] for key in (*_FIELDS, "language", "max_bytes", "reuse")}
        metadata.update(translator=source.get("translator"), payload_sha256=digest(blob))
        indexed.append({**metadata, "paragraphs": paragraphs})
    try:
        data = json.dumps({"kind": INDEX_KIND, "version": 1, "origin": origin, "sources": indexed},
                          ensure_ascii=False, sort_keys=True).encode("utf-8")
        if len(data) > MAX_INDEX:
            raise CorpusError("索引超过大小上限，上一版索引未更新。")
        cache.mkdir(parents=True, exist_ok=True)
        for path, blob in staged:
            _atomic_write(path, blob)
        _atomic_write(index, data)
    except (OSError, UnicodeError) as exc:
        raise CorpusError(f"建库写入失败，上一版索引未更新：{exc}") from exc
    return {**stats, "origin": origin, "sources": len(indexed),
            "paragraphs": sum(len(item["paragraphs"]) for item in indexed), "index_sha256": digest(data)}


@dataclass(frozen=True)
class Evidence:
    source_id: str
    source_sha256: str
    paragraph_sha256: str
    terms: tuple[str, ...]

    @classmethod
    def parse(cls, data: object) -> "Evidence":
        if not isinstance(data, dict) or not _matches(ID, data.get("source_id")):
            raise CorpusError("语料证据需要有效来源编号。")
        terms = data.get("terms")
        if (
            not isinstance(terms, list) or not 1 <= len(terms) <= 8
            or not all(_matches(WORDS, term) for term in terms)
            or not _matches(SHA, data.get("source_sha256"))
            or not _matches(SHA, data.get("paragraph_sha256"))
        ):
            raise CorpusError("语料证据需使用关键词与固定的正文、段落校验值。")
        return cls(data["source_id"], data["source_sha256"], data["paragraph_sha256"], tuple(terms))


@dataclass(frozen=True)
class Corpus:
    origin: str
    sources: list[dict]

    @classmethod
    def load(cls, root: Path) -> "Corpus":
        if root.is_symlink():
            raise CorpusError("语料目录不得为符号链接。")
        path = root / "index.json"
        if not path.exists():
            raise CorpusError("语料索引缺失，请先运行 corpus build。")
        data = _load_json(path, MAX_INDEX)
        if (
            not isinstance(data, dict) or data.get("kind") != INDEX_KIND or data.get("version") != 1
            or data.get("origin") not in ("public", "fixture")
            or not isinstance(data.get("sources"), list) or not data["sources"]
        ):
            raise CorpusError("语料索引格式有误，请重新建库。")
        ids: set[str] = set()
        for source in data["sources"]:
            _validate_source(source)
            paragraphs = source.get("paragraphs")
            if (
                source["id"] in ids or not isinstance(paragraphs, list) or not paragraphs
                or not all(isinstance(p, str) and p for p in paragraphs)
            ):
                raise CorpusError(f"语料索引校验失败：{source['id']}。请重新建库。")
            try:
                actual = text_digest("\n\n".join(paragraphs))
            except UnicodeError as exc:
                raise CorpusError("语料索引含无效字符，请重新建库。") from exc
            if actual != source["sha256"]:
                raise CorpusError(f"语料索引校验失败：{source['id']}。请重新建库。")
            ids.add(source["id"])
        return cls(data["origin"], data["sources"])

    def search(self, terms: set[str], *, source_id: str | None = None, limit: int = 20,
               show_text: bool = False) -> list[dict]:
        if not terms or not 1 <= limit <= 10_000:
            raise CorpusError("检索需要关键词以及有效的结果上限。")
        matches = []
        for source in self.sources:
            if source_id is not None and source["id"] != source_id:
                continue
            for number, paragraph in enumerate(source["paragraphs"], 1):
                if terms <= tokens(paragraph):
                    hit = {key: source[key] for key in ("work", "author", "edition", "section",
                                                       "edition_kind", "translator", "provider")}
                    hit.update(source_id=source["id"], source_sha256=source["sha256"],
                               paragraph=f"P{number:04d}", paragraph_sha256=text_digest(paragraph),
                               origin=self.origin, url=source["citation_url"])
                    if show_text:
                        hit["text"] = paragraph
                    matches.append(hit)
                    if len(matches) == limit:
                        return matches
        return matches

    def verify(self, spec: Evidence) -> dict:
        matches = self.search(set(spec.terms), source_id=spec.source_id, limit=10_000)
        verified = [item for item in matches if item["source_sha256"] == spec.source_sha256
                    and item["paragraph_sha256"] == spec.paragraph_sha256]
        if len(verified) != 1:
            raise CorpusError(f"来源 {spec.source_id} 缺少唯一可验收的段落证据。")
        return verified[0]


def _dependent_rules(rules: Sequence[Rule]) -> list[Rule]:
    return [rule for rule in rules if rule.enabled and rule.corpus_dependency is not None]


def evidence_for_rules(rules: Sequence[Rule], root: Path) -> tuple[dict[str, dict], dict[str, str]]:
    dependencies = _dependent_rules(rules)
    if not dependencies:
        return {}, {}
    try:
        corpus = Corpus.load(root)
    except CorpusError as exc:
        return {}, {rule.id: str(exc) for rule in dependencies}
    return _verify_rules(dependencies, corpus)


def _verify_rules(dependencies: Sequence[Rule], corpus: Corpus) -> tuple[dict[str, dict], dict[str, str]]:
    verified, missing = {}, {}
    for rule in dependencies:
        try:
            verified[rule.id] = corpus.verify(Evidence.parse(rule.corpus_dependency))
        except CorpusError as exc:
            missing[rule.id] = str(exc)
    return verified, missing


def corpus_status(rules: Sequence[Rule], root: Path) -> dict[str, Any]:
    dependencies = _dependent_rules(rules)
    counts = {"available": 0, "expected": len(dependencies)}
    if not dependencies:
        return {"state": "ready", **counts}
    index = root / "index.json"
    try:
        if not root.is_symlink() and not index.is_symlink() and not index.exists():
            return {"state": "unbuilt", **counts}
        corpus = Corpus.load(root)
    except (CorpusError, OSError):
        return {"state": "unavailable", **counts}
    verified, missing = _verify_rules(dependencies, corpus)
    return {"state": "partial" if missing else "ready", "origin": corpus.origin,
            **counts, "available": len(verified)}


def verify_saved_evidence(candidates, root: Path) -> None:
    dependent = [item for item in candidates if item.corpus_dependency is not None]
    if not dependent:
        return
    corpus = Corpus.load(root)
    for item in dependent:
        now = corpus.verify(Evidence.parse(item.corpus_dependency))
        if now != item.corpus_evidence:
            raise CorpusError(f"{item.id} 的段落证据已变化，请重新生成。")


def discovery_notes(corpus: Corpus, limit: int = 5) -> list[dict]:
    motifs = [
        ("对照表达", {"than"}, "查看对照的两端是否都有明确对象和可保留的限定。"),
        ("不确定性", {"might"}, "查看作者如何标出推测的强度和归属。"),
        ("原因与事实", {"because"}, "查看因果连接前后的证据是否各自成立。"),
    ]
    return [
        {"status": "draft_review_only", "motif": label, "question": question, "evidence": hit}
        for label, terms, question in motifs
        for hit in corpus.search(terms, limit=limit)
    ]
