from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

from . import __version__
from .corpus import DEFAULT_CORPUS, TEMPLATE, Corpus, build, discovery_notes, tokens, verify_saved_evidence
from .engine import (
    DEFAULT_LEXICON,
    WorkbenchError,
    apply_selected,
    read_utf8,
)
from .models import Candidate
from .proposal import propose
from .reporting import (
    load_report_for_file,
    preview_to_markdown,
    proposal_to_markdown,
    report_to_json,
    report_to_markdown,
)


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _selection(values: Sequence[str]) -> list[str]:
    selected: list[str] = []
    for value in values:
        for candidate_id in value.split(","):
            candidate_id = candidate_id.strip()
            if candidate_id and candidate_id not in selected:
                selected.append(candidate_id)
    if not selected:
        raise WorkbenchError("--select must contain at least one candidate id")
    return selected


def _safe_write(path: Path, content: str, *, input_path: Path | None) -> None:
    try:
        if input_path is not None and path.resolve() == input_path.resolve():
            raise WorkbenchError("output path must not overwrite the input file")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="") as stream:
            stream.write(content)
    except FileExistsError as exc:
        raise WorkbenchError(f"output already exists: {path}; choose a new path") from exc
    except OSError as exc:
        raise WorkbenchError(f"cannot write {path}: {exc}") from exc


def _report_constraints(report: dict, extra_terms: Sequence[str], max_chars: int | None):
    constraints = report.get("constraints") or {}
    stored_terms = [str(item) for item in constraints.get("protected_terms", [])]
    terms = list(dict.fromkeys([*stored_terms, *extra_terms]))
    effective_max = max_chars if max_chars is not None else constraints.get("max_chars")
    if effective_max is not None:
        effective_max = int(effective_max)
    return terms, effective_max


def _selected_candidates(candidates: Sequence[Candidate], selected_ids: Sequence[str]) -> list[Candidate]:
    by_id = {candidate.id: candidate for candidate in candidates}
    unknown = [candidate_id for candidate_id in selected_ids if candidate_id not in by_id]
    if unknown:
        raise WorkbenchError(f"unknown candidate ids: {', '.join(unknown)}")
    return [by_id[candidate_id] for candidate_id in selected_ids]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prose-workbench",
        description="Local, explainable English prose suggestions with conservative fact guards.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    server = subparsers.add_parser("serve", help="open the local browser workbench")
    server.add_argument("--port", type=int, default=8765, help="0 selects a free port")
    server.add_argument("--lexicon", type=Path, default=DEFAULT_LEXICON)

    propose_parser = subparsers.add_parser("propose", help="return a suggestion table and full draft")
    propose_parser.add_argument("input", type=Path, help="UTF-8 text file or - for standard input")
    propose_parser.add_argument("--lexicon", type=Path, default=DEFAULT_LEXICON)
    propose_parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    propose_parser.add_argument("--output", type=Path)
    propose_parser.add_argument("--max-chars", type=_positive_int)
    propose_parser.add_argument("--protect", action="append", default=[], metavar="TERM")

    suggest = subparsers.add_parser("suggest", help="generate candidates without editing the input")
    suggest.add_argument("input", type=Path)
    suggest.add_argument("--lexicon", type=Path, default=DEFAULT_LEXICON)
    suggest.add_argument("--format", choices=("json", "markdown"), default="markdown")
    suggest.add_argument("--output", type=Path)
    suggest.add_argument("--max-chars", type=_positive_int)
    suggest.add_argument("--protect", action="append", default=[], metavar="TERM")

    preview = subparsers.add_parser("preview", help="preview explicitly selected candidates")
    preview.add_argument("input", type=Path)
    preview.add_argument("--suggestions", type=Path, required=True)
    preview.add_argument("--select", action="append", required=True, metavar="IDS")
    preview.add_argument("--output", type=Path)
    preview.add_argument("--max-chars", type=_positive_int)
    preview.add_argument("--protect", action="append", default=[], metavar="TERM")

    apply_parser = subparsers.add_parser(
        "apply", help="write explicitly selected candidates to a new file"
    )
    apply_parser.add_argument("input", type=Path)
    apply_parser.add_argument("--suggestions", type=Path, required=True)
    apply_parser.add_argument("--select", action="append", required=True, metavar="IDS")
    apply_parser.add_argument("--output", type=Path, required=True)
    apply_parser.add_argument("--max-chars", type=_positive_int)
    apply_parser.add_argument("--protect", action="append", default=[], metavar="TERM")
    apply_parser.add_argument(
        "--allow-high-risk",
        action="store_true",
        help="confirm that the author reviewed selected high-risk candidates",
    )
    apply_parser.add_argument(
        "--allow-over-limit",
        action="store_true",
        help="confirm writing a result above the character limit",
    )
    edit = subparsers.add_parser("edit", help="write a full draft and an audit table to a new directory")
    edit.add_argument("input", type=Path, help="UTF-8 text file or - for standard input")
    edit.add_argument("--output-dir", type=Path, required=True, help="a new directory")
    edit.add_argument("--lexicon", type=Path, default=DEFAULT_LEXICON)
    edit.add_argument("--max-chars", type=_positive_int)
    edit.add_argument("--protect", action="append", default=[], metavar="TERM")

    corpus = subparsers.add_parser("corpus", help="configure, build, or search the local literary corpus")
    actions = corpus.add_subparsers(dest="corpus_action", required=True)
    init = actions.add_parser("init", help="copy an auditable two-source configuration")
    init.add_argument("--output", type=Path, default=Path("corpus.local.json"))
    build_command = actions.add_parser("build", help="download verified sources and publish a local index")
    build_command.add_argument("--config", type=Path, default=Path("corpus.local.json"))
    build_command.add_argument("--offline", action="store_true")
    build_command.add_argument("--fixtures", type=Path, help="local synthetic fixture directory")
    search = actions.add_parser("search", help="find paragraphs containing all query words")
    search.add_argument("query")
    search.add_argument("--source", help="optional source ID")
    search.add_argument("--limit", type=_positive_int, default=20)
    search.add_argument("--show-text", action="store_true", help="show the local paragraph text")
    discover = actions.add_parser("discover", help="list review-only observations from corpus matches")
    for command in (server, propose_parser, suggest, preview, apply_parser, edit, build_command, search, discover):
        command.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS)
    return parser


def _read_input(args: argparse.Namespace) -> tuple[Path | None, str]:
    input_path = None if args.input == Path("-") else args.input
    if input_path is None:
        try:
            text = sys.stdin.buffer.read().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WorkbenchError("standard input must be valid UTF-8") from exc
        except OSError as exc:
            raise WorkbenchError(f"cannot read standard input: {exc}") from exc
    else:
        text = read_utf8(input_path, preserve_newlines=True)
    return input_path, text


def _input_proposal(args: argparse.Namespace) -> tuple[Path | None, dict]:
    input_path, text = _read_input(args)
    return input_path, propose(
        text,
        lexicon_path=args.lexicon,
        max_chars=args.max_chars,
        protected_terms=args.protect,
        input_name=input_path.name if input_path is not None else "stdin",
        corpus_dir=args.corpus_dir,
    )


def _run_propose(args: argparse.Namespace) -> int:
    input_path, report = _input_proposal(args)
    rendered = report_to_json(report) if args.format == "json" else proposal_to_markdown(report)
    if args.output:
        _safe_write(args.output, rendered, input_path=input_path)
        print(f"wrote {args.output} (proposal only)")
    else:
        sys.stdout.write(rendered)
    return 0


def _run_suggest(args: argparse.Namespace) -> int:
    text = read_utf8(args.input)
    report = propose(
        text,
        lexicon_path=args.lexicon,
        max_chars=args.max_chars,
        protected_terms=args.protect,
        input_name=args.input.name,
        corpus_dir=args.corpus_dir,
        whole_words=False,
    )
    for key in ("revised_text", "suggestions_markdown", "preview"):
        report.pop(key)
    report["input"].pop("preserve_newlines")
    rendered = report_to_json(report) if args.format == "json" else report_to_markdown(report)
    if args.output:
        _safe_write(args.output, rendered, input_path=args.input)
        print(f"wrote {args.output} ({len(report['candidates'])} candidates)")
    else:
        sys.stdout.write(rendered)
    return 0


def _run_preview(args: argparse.Namespace) -> int:
    text, report, candidates = load_report_for_file(args.suggestions, args.input)
    selected_ids = _selection(args.select)
    selected = _selected_candidates(candidates, selected_ids)
    verify_saved_evidence(selected, args.corpus_dir)
    terms, max_chars = _report_constraints(report, args.protect, args.max_chars)
    revised = apply_selected(
        text,
        candidates,
        selected_ids,
        allow_high_risk=True,
        max_chars=max_chars,
        allow_over_limit=True,
        protected_terms=terms,
    )
    rendered = preview_to_markdown(text, revised, selected, max_chars=max_chars)
    if args.output:
        _safe_write(args.output, rendered, input_path=args.input)
        print(f"wrote {args.output} (preview only; input unchanged)")
    else:
        sys.stdout.write(rendered)
    return 0


def _run_apply(args: argparse.Namespace) -> int:
    text, report, candidates = load_report_for_file(args.suggestions, args.input)
    selected_ids = _selection(args.select)
    verify_saved_evidence(_selected_candidates(candidates, selected_ids), args.corpus_dir)
    terms, max_chars = _report_constraints(report, args.protect, args.max_chars)
    revised = apply_selected(
        text,
        candidates,
        selected_ids,
        allow_high_risk=args.allow_high_risk,
        max_chars=max_chars,
        allow_over_limit=args.allow_over_limit,
        protected_terms=terms,
    )
    _safe_write(args.output, revised, input_path=args.input)
    print(f"wrote {args.output}; input unchanged")
    return 0


def _run_edit(args: argparse.Namespace) -> int:
    input_path, report = _input_proposal(args)
    folder = args.output_dir
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise WorkbenchError(f"输出目录需为新路径：{folder}: {exc}") from exc
    _safe_write(folder / "revised.txt", report["revised_text"], input_path=input_path)
    _safe_write(folder / "suggestions.md", report["suggestions_markdown"], input_path=input_path)
    print(f"{folder / 'revised.txt'}\n{folder / 'suggestions.md'}")
    print(f"{len(report['preview']['selected_ids'])} 项已采用；{len(report['candidates'])} 项候选。")
    return 0


def _run_corpus(args: argparse.Namespace) -> int:
    if args.corpus_action == "init":
        _safe_write(args.output, read_utf8(TEMPLATE), input_path=TEMPLATE)
        print(f"已写入 {args.output}，可核对来源和当地使用范围后建库。")
        return 0
    if args.corpus_action == "build":
        result = build(args.config, args.corpus_dir, offline=args.offline, fixtures=args.fixtures)
    else:
        index = Corpus.load(args.corpus_dir)
        if args.corpus_action == "search":
            result = {"origin": index.origin, "results": index.search(
                tokens(args.query), source_id=args.source, limit=args.limit, show_text=args.show_text
            )}
        else:
            result = {"origin": index.origin, "observations": discovery_notes(index)}
    sys.stdout.write(report_to_json(result))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            from .webapp import serve

            return serve(args.port, args.lexicon, args.corpus_dir)
        if args.command == "corpus":
            return _run_corpus(args)
        if args.command == "edit":
            return _run_edit(args)
        if args.command == "propose":
            return _run_propose(args)
        if args.command == "suggest":
            return _run_suggest(args)
        if args.command == "preview":
            return _run_preview(args)
        if args.command == "apply":
            return _run_apply(args)
        parser.error(f"unknown command: {args.command}")
    except WorkbenchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2
