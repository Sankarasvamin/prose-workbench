from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from typing import Any

from .corpus import DEFAULT_CORPUS, corpus_status
from .engine import DEFAULT_LEXICON, PROJECT_ROOT, WorkbenchError, load_rules
from .proposal import propose


TEXT_LIMIT = 40_000
BODY_LIMIT = 512_000
ASSETS = Path(__file__).with_name("web")
STATIC = {
    "/": (ASSETS / "index.html", "text/html; charset=utf-8"),
    "/app.css": (ASSETS / "app.css", "text/css; charset=utf-8"),
    "/app.js": (ASSETS / "app.js", "text/javascript; charset=utf-8"),
    "/example.txt": (PROJECT_ROOT / "examples" / "synthetic_input.txt", "text/plain; charset=utf-8"),
}


def _request_options(payload: object) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise WorkbenchError("请求应为 JSON 对象。")
    text = payload.get("text")
    if not isinstance(text, str) or not text.lstrip("\ufeff").strip():
        raise WorkbenchError("请先粘贴英文原稿，或读取一个 UTF-8 文本文件。")
    if len(text) > TEXT_LIMIT:
        raise WorkbenchError(f"一次最多处理 {TEXT_LIMIT:,} 个字符。")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise WorkbenchError("原稿包含无效的 Unicode 字符。") from exc
    maximum = payload.get("max_chars")
    if maximum is not None and (type(maximum) is not int or not 1 <= maximum <= TEXT_LIMIT):
        raise WorkbenchError(f"字符上限须为 1 到 {TEXT_LIMIT:,} 的整数。")
    terms = payload.get("protected_terms", [])
    if not isinstance(terms, list) or len(terms) > 100 or any(
        not isinstance(term, str) or len(term) > 200 for term in terms
    ):
        raise WorkbenchError("最多保护 100 个术语，每项不超过 200 个字符。")
    try:
        for term in terms:
            term.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise WorkbenchError("保护词包含无效的 Unicode 字符。") from exc
    return {
        "text": text,
        "max_chars": maximum,
        "protected_terms": list(dict.fromkeys(term.strip() for term in terms if term.strip())),
    }


class WorkbenchServer(ThreadingHTTPServer):
    def __init__(self, port: int, lexicon_path: Path = DEFAULT_LEXICON, corpus_dir: Path = DEFAULT_CORPUS):
        super().__init__(("127.0.0.1", port), WorkbenchHandler)
        self.lexicon_path = lexicon_path
        self.corpus_dir = corpus_dir

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class WorkbenchHandler(BaseHTTPRequestHandler):
    server: WorkbenchServer

    def log_message(self, *_args: object) -> None:
        pass

    def _local_request(self) -> bool:
        target = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get_all("Host") == [target] and self.headers.get("Origin") in (
            None, self.server.url,
        )

    def _send(self, status: HTTPStatus, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: HTTPStatus, value: dict[str, Any]) -> None:
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._send(status, payload, "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if not self._local_request():
            self._json(HTTPStatus.FORBIDDEN, {"error": "请使用终端显示的本地工作台地址。"})
            return
        if self.path == "/api/corpus-status":
            try:
                rules = load_rules(self.server.lexicon_path)
            except WorkbenchError:
                self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "词库暂不可读取。"})
            else:
                self._json(HTTPStatus.OK, corpus_status(rules, self.server.corpus_dir))
            return
        asset = STATIC.get(self.path)
        if asset is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "页面不存在。"})
            return
        path, content_type = asset
        try:
            payload = path.read_bytes()
        except OSError:
            self._json(HTTPStatus.NOT_FOUND, {"error": "缺少工作台文件，请完整解压便携包。"})
            return
        self._send(HTTPStatus.OK, payload, content_type)

    def do_POST(self) -> None:
        if not self._local_request():
            self._json(HTTPStatus.FORBIDDEN, {"error": "请求必须来自本地工作台。"})
            return
        if self.path not in {"/api/propose", "/api/review"}:
            self._json(HTTPStatus.NOT_FOUND, {"error": "接口不存在。"})
            return
        try:
            payload = self._read_request()
            options = _request_options(payload)
            if self.path == "/api/review":
                selection = payload.get("selected_ids")
                token = payload.get("review_token")
                if (
                    not isinstance(selection, list)
                    or len(selection) > TEXT_LIMIT
                    or any(not isinstance(ident, str) or not re.fullmatch(r"C\d{3,6}", ident) for ident in selection)
                    or not isinstance(token, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", token)
                ):
                    raise WorkbenchError("候选选择无效，请重新生成。")
                options.update(selected_ids=selection, review_token=token)
            report = propose(**options, lexicon_path=self.server.lexicon_path, corpus_dir=self.server.corpus_dir)
        except WorkbenchError as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._json(HTTPStatus.OK, report)

    def _read_request(self) -> object:
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise WorkbenchError("请求须使用 UTF-8 JSON。")
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,6}", lengths[0]):
            raise WorkbenchError("请求长度无效。")
        length = int(lengths[0])
        if not 0 < length <= BODY_LIMIT:
            raise WorkbenchError("原稿或设置太长。")
        self.connection.settimeout(10)
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, TimeoutError) as exc:
            raise WorkbenchError("无法读取请求，请重新生成。") from exc


def serve(port: int, lexicon_path: Path = DEFAULT_LEXICON, corpus_dir: Path = DEFAULT_CORPUS) -> int:
    if not 0 <= port <= 65535:
        raise WorkbenchError("端口须为 0 到 65535。")
    try:
        with WorkbenchServer(port, lexicon_path, corpus_dir) as server:
            print(f"文采工坊  {server.url}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        raise WorkbenchError(f"无法启动本地工作台：{exc}。可尝试 --port 0。") from exc
    return 0
