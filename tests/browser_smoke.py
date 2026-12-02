"""Optional Chromium end-to-end acceptance check for the portable package."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = "Our team carried out a review of 12 requests.\n\nThe return rate may stay at 8%."
DRAFT = "Our team reviewed 12 requests.\n\nThe return rate may stay at 8%."


def check_page(url: str, corpus_dir: Path, ready_index: bytes | None) -> None:
    with sync_playwright() as playwright:
        browser_path = os.environ.get("PROSE_TEST_CHROMIUM")
        launch = {"executable_path": browser_path} if browser_path else {}
        browser = playwright.chromium.launch(**launch)
        context = browser.new_context(
            accept_downloads=True, permissions=["clipboard-read", "clipboard-write"]
        )
        page = context.new_page()
        errors: list[str] = []
        requests: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: requests.append(request.url))
        page.goto(url)
        expect(page.get_by_role("heading", name="文采工坊")).to_be_visible()
        corpus_state = page.locator("#corpus-state")
        expect(corpus_state).to_contain_text("尚未建库")
        recovery = page.locator("#corpus-recovery")
        recovery_title = page.locator("#corpus-recovery-title")
        recovery_title.click()
        expect(recovery).to_contain_text("corpus build")
        expect(page.locator("#corpus-step-init")).to_be_visible()
        recovery_title.click()

        page.locator("#generate").click()
        expect(page.locator("#status")).to_contain_text("请先粘贴")
        expect(page.locator("#results")).to_be_hidden()

        page.evaluate("(draft) => navigator.clipboard.writeText(draft)", ORIGINAL)
        source = page.locator("#source")
        source.focus()
        page.keyboard.press("Meta+V" if sys.platform == "darwin" else "Control+V")
        expect(source).to_have_value(ORIGINAL)
        page.locator("#generate").click()
        expect(page.locator("#draft")).to_have_text(DRAFT)
        assert page.locator("#draft").text_content() == DRAFT
        expect(page.get_by_role("link", name=re.compile("Treasure Island"))).to_be_visible()
        checkbox = page.locator("#pick-C001")
        expect(checkbox).to_be_checked()
        expect(checkbox).to_have_attribute("aria-describedby", "decision-C001 risk-C001")
        expect(page.locator("#risk-C001")).to_have_text("低风险")
        expect(page.locator("#decision-C001")).to_have_text("已纳入")
        expect(page.locator(".length-delta")).to_have_text("−15 字符")
        draft_info = page.locator("#draft-info")
        expect(draft_info).to_contain_text("（−15 字符）")

        checkbox.click()
        expect(page.locator("#draft")).to_have_text(ORIGINAL)
        expect(draft_info).to_contain_text("（净变化 0 字符）")
        expect(checkbox).not_to_be_checked()
        checkbox.click()
        expect(page.locator("#draft")).to_have_text(DRAFT)
        expect(checkbox).to_be_checked()
        page.locator("#undo").click()
        expect(page.locator("#status")).to_have_text("已撤销上一步。")
        expect(page.locator("#draft")).to_have_text(ORIGINAL)
        expect(checkbox).not_to_be_checked()
        checkbox.click()
        expect(page.locator("#draft")).to_have_text(DRAFT)
        expect(checkbox).to_be_checked()

        page.locator("#copy-draft").click()
        expect(page.locator("#status")).to_have_text("已复制编辑后全文。")
        assert page.evaluate("navigator.clipboard.readText()") == DRAFT
        with page.expect_download() as captured:
            page.locator("#download-draft").click()
        download = captured.value
        assert download.suggested_filename == "article-edited.txt"
        assert download.path().read_bytes() == DRAFT.encode("utf-8")

        with page.expect_download() as captured:
            page.locator("#download-table").click()
        table = captured.value.path().read_text(encoding="utf-8")
        assert "| ID | 位置 | 原片段 | 候选 |" in table
        assert "Treasure_Island_%281883%29/Chapter_1" in table
        assert "纳入" in table
        expect(source).to_have_value(ORIGINAL)

        source.fill("A separate draft with no matches.")
        expect(page.locator("#download-draft")).to_be_disabled()
        page.locator("#generate").click()
        expect(page.locator("#empty-table")).to_be_visible()
        expect(page.locator("#draft")).to_have_text("A separate draft with no matches.")

        raw = ORIGINAL.replace("\n", "\r\n").encode("utf-8")
        page.locator("#source-file").set_input_files(
            {"name": "draft.txt", "mimeType": "text/plain", "buffer": raw}
        )
        expect(page.locator("#status")).to_contain_text("已读取文本")
        page.locator("#generate").click()
        expect(page.locator("#draft")).to_have_text(DRAFT)
        with page.expect_download() as captured:
            page.locator("#download-draft").click()
        loaded_export = captured.value
        assert loaded_export.suggested_filename == "draft-edited.txt"
        assert loaded_export.path().read_bytes() == DRAFT.replace("\n", "\r\n").encode()

        emoji_source = "😀 " + ORIGINAL.replace("\n", "\r\n")
        emoji_draft = "😀 " + DRAFT.replace("\n", "\r\n")
        dropped = page.evaluate_handle(
            """text => {
                const transfer = new DataTransfer();
                transfer.items.add(new File([text], "dropped.txt", {type: "text/plain"}));
                return transfer;
            }""",
            emoji_source,
        )
        source.dispatch_event("drop", {"dataTransfer": dropped})
        expect(page.locator("#status")).to_contain_text("已读取文本")
        source.focus()
        page.keyboard.press("Meta+Enter" if sys.platform == "darwin" else "Control+Enter")
        expect(page.locator("#draft")).to_contain_text("😀 Our team reviewed 12 requests.")
        page.locator("#draft-toggle").click()
        diff = page.locator("#draft-diff")
        expect(diff).to_be_visible()
        expect(diff.locator("del")).to_have_text("carried out a review of")
        expect(diff.locator("ins")).to_have_text("reviewed")
        assert diff.locator("ins").evaluate(
            "(el) => parseFloat(getComputedStyle(el).marginInlineStart) > 0"
        )
        for tag, expected in [("ins", emoji_source), ("del", emoji_draft)]:
            assert diff.evaluate(
                """(node, tag) => {
                    const copy = node.cloneNode(true);
                    copy.querySelectorAll(tag).forEach(edit => edit.remove());
                    return copy.textContent;
                }""",
                tag,
            ) == expected
        with page.expect_download() as captured:
            page.locator("#download-draft").click()
        assert captured.value.suggested_filename == "dropped-edited.txt"
        assert captured.value.path().read_bytes() == emoji_draft.encode("utf-8")
        page.locator("#draft-toggle").click()

        source.fill("We carried out a review of 12 forms. The group put forward the idea of piloting the form.")
        page.locator("#generate").click()
        expect(page.locator("#pick-C001")).to_be_checked()
        expect(page.locator("#pick-C002")).not_to_be_checked()
        page.locator("#suggestion-filter").select_option("attention")
        expect(page.locator("#pick-C001")).to_be_hidden()
        expect(page.locator("#pick-C002")).to_be_visible()
        expect(page.locator(".attention .check")).to_have_css("color", "rgb(138, 59, 32)")
        page.locator("#pick-C002").click()
        expect(page.locator("#draft")).to_contain_text("proposed piloting the form")
        page.locator("#suggestion-filter").select_option("included")
        expect(page.locator("#pick-C002")).to_be_checked()
        page.locator("#clear-selection").click()
        expect(page.locator("#draft")).to_contain_text("put forward the idea")
        page.locator("#undo").click()
        expect(page.locator("#pick-C002")).to_be_checked()
        expect(page.locator("#draft")).to_contain_text("proposed piloting the form")

        longer_input = "My focus was supplier development, product selection, and pricing."
        longer_output = (
            "My focus was developing supplier relationships, choosing what to offer, and deciding how to price it."
        )
        source.fill(longer_input)
        page.locator("#generate").click()
        expect(page.locator("#draft")).to_have_text(longer_input)
        page.locator("#pick-C001").click()
        expect(page.locator("#draft")).to_have_text(longer_output)
        expect(draft_info).to_contain_text(f"（+{len(longer_output) - len(longer_input)} 字符）")

        synthetic = (ROOT / "examples" / "corpus_demo.txt").read_text(encoding="utf-8")
        page.locator("#suggestion-filter").select_option("all")
        source.fill(synthetic)
        page.locator("#generate").click()
        expect(page.locator("#draft")).to_have_text(synthetic)
        page.locator("#suggestion-filter").select_option("attention")
        expect(page.get_by_text("缺少语料证据", exact=True)).to_have_count(2)
        expect(page.locator("#pick-C001")).to_be_disabled()

        index = corpus_dir / "index.json"

        def replace_index(payload: bytes) -> None:
            staging = corpus_dir / "test-index.json"
            staging.write_bytes(payload)
            staging.replace(index)

        replace_index(b"corrupt index")
        page.locator("#corpus-refresh").click()
        expect(corpus_state).to_contain_text("不可用")
        recovery_title.click()
        expect(page.locator("#corpus-step-backup")).to_be_visible()
        expect(page.locator("#corpus-step-offline")).to_be_visible()
        page.locator("#corpus-regenerate").click()
        expect(page.locator("#generate")).to_be_focused()
        expect(source).to_have_value(synthetic)
        page.locator("#generate").click()
        expect(page.locator("#status")).to_have_text("方案和全文已生成。")
        expect(page.locator("#draft")).to_have_text(synthetic)

        if ready_index is not None:
            replace_index(ready_index)
            page.locator("#corpus-refresh").click()
            expect(corpus_state).to_contain_text("2 / 2")
            expect(recovery_title).to_have_text("文库已就绪")
            expect(page.locator("#corpus-recovery-lead")).to_be_visible()
            expect(page.locator("#corpus-recovery-steps")).to_be_hidden()
            expect(page.locator("#corpus-regenerate")).to_be_visible()
            expect(source).to_have_value(synthetic)
            page.locator("#suggestion-filter").select_option("all")
            page.locator("#generate").click()
            expect(page.locator("#draft")).to_contain_text("compared the 8% and 9%")
            expect(page.locator("#draft")).to_contain_text("corrected the written record")
            expect(page.locator("#suggestions")).to_contain_text("P0007")
            expect(page.locator("#suggestions")).to_contain_text("P0004")
            with page.expect_download() as captured:
                page.locator("#download-draft").click()
            assert b"corrected the written record" in captured.value.path().read_bytes()

            partial = json.loads(ready_index)
            partial["sources"] = [item for item in partial["sources"] if item["id"] != "twain-ms-ch1"]
            replace_index(json.dumps(partial).encode("utf-8"))
            page.locator("#download-draft").click()
            expect(page.locator("#status")).to_contain_text("请重新生成")
            expect(page.locator("#download-draft")).to_be_disabled()
            page.locator("#corpus-refresh").click()
            expect(corpus_state).to_contain_text("1 / 2")
            if recovery.get_attribute("open") is None:
                recovery_title.click()
            expect(page.locator("#corpus-step-backup")).to_be_hidden()
            expect(page.locator("#corpus-step-offline")).to_be_visible()
            page.locator("#generate").click()
            expect(page.locator("#draft")).to_contain_text("performed a comparison of the 8% and 9%")
            expect(page.locator("#pick-C001")).to_be_disabled()
            expect(page.locator("#draft")).to_contain_text("corrected the written record")
            with page.expect_download() as captured:
                page.locator("#download-draft").click()
            assert b"performed a comparison" in captured.value.path().read_bytes()

            if recovery.get_attribute("open") is not None:
                recovery_title.click()
            expect(page.locator("#corpus-recovery-lead")).to_be_hidden()
            replace_index(ready_index)
            page.locator("#corpus-refresh").click()
            expect(corpus_state).to_contain_text("2 / 2")
            expect(page.locator("#corpus-refresh")).to_be_focused()
            expect(page.locator("#corpus-recovery-lead")).to_contain_text("可用当前原稿重新生成")
            expect(page.locator("#corpus-regenerate")).to_be_visible()
            expect(page.locator("#corpus-recovery-steps")).to_be_hidden()
            expect(source).to_have_value(synthetic)
            source.fill("x" * 40_001)
            page.locator("#generate").click()
            expect(page.locator("#status")).to_contain_text("40,000")
            expect(page.locator("#corpus-regenerate")).to_be_visible()
            source.fill(synthetic)
            page.locator("#corpus-regenerate").click()
            expect(page.locator("#generate")).to_be_focused()
            expect(page.locator("#pick-C001")).to_be_disabled()
            page.locator("#generate").click()
            expect(page.locator("#pick-C001")).to_be_checked()
            expect(page.locator("#draft")).to_contain_text("compared the 8% and 9%")
            expect(recovery).to_be_hidden()

        page.locator("#example").click()
        expect(page.locator("#status")).to_have_text("合成示例已载入。")
        page.locator("#generate").click()
        expect(page.locator("#review-info")).to_contain_text("6 项建议")
        for width in (320, 390, 820, 821, 1120, 1280, 1320, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            layout = page.evaluate(
                """() => {
                    const get = id => document.getElementById(id);
                    const table = get("table-scroll");
                    table.scrollLeft = 0;
                    const box = table.getBoundingClientRect();
                    const checkbox = get("pick-C001").getBoundingClientRect();
                    return {
                        pageFits: document.documentElement.scrollWidth <= innerWidth,
                        tableFits: table.scrollWidth <= table.clientWidth + 1,
                        actionFits: checkbox.left >= box.left && checkbox.right <= box.right,
                        card: getComputedStyle(get("suggestions").rows[0]).display === "grid",
                        split: get("results").getBoundingClientRect().right
                            <= get("draft-section").getBoundingClientRect().left,
                    };
                }"""
            )
            assert layout == {
                "pageFits": True, "tableFits": True, "actionFits": True,
                "card": width <= 820, "split": width >= 1320,
            }, (width, layout)

        page.set_viewport_size({"width": 390, "height": 844})
        candidate = page.locator("#pick-C001")
        expect(candidate).not_to_be_checked()
        candidate.click()
        expect(page.locator("#decision-C001")).to_have_text("已纳入")
        expect(candidate).to_be_checked()
        expect(candidate).to_be_enabled()
        candidate_filter = page.locator("#suggestion-filter")
        candidate_filter.select_option("included")
        candidate.focus()
        expect(candidate).to_be_focused()
        page.keyboard.press("Space")
        expect(candidate).to_be_hidden()
        expect(candidate_filter).to_be_focused()
        page.locator("#undo").click()
        expect(candidate).to_be_checked()

        with page.expect_download() as captured:
            page.locator("#download-table").click()
        assert b"developing supplier relationships" in captured.value.path().read_bytes()
        page.locator('#jump-bar a[href="#draft-section"]').click()
        expect(page.locator("#draft-title")).to_be_in_viewport()
        edited = page.locator("#draft").text_content()
        assert edited is not None and "developing supplier relationships" in edited
        page.locator("#draft-toggle").click()
        expect(page.locator("#draft-diff")).to_be_visible()
        with page.expect_download() as captured:
            page.locator("#download-draft").click()
        assert captured.value.path().read_bytes() == edited.encode("utf-8")
        page.locator("#draft-toggle").click()

        prefix = "The form is complete.\n" * 1800
        assert 39_000 < len(prefix + ORIGINAL) < 40_000
        source.fill(prefix + ORIGINAL)
        page.locator("#generate").click()
        expect(page.locator("#draft")).to_contain_text("Our team reviewed 12 requests.")
        assert page.locator("#draft").text_content() == prefix + DRAFT

        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        source.fill("x" * 40_001)
        page.locator("#generate").click()
        expect(page.locator("#status")).to_contain_text("40,000")
        expect(page.locator("#download-draft")).to_be_disabled()

        page.reload()
        expect(source).to_have_value("")
        expect(page.locator("#results")).to_be_hidden()
        if ready_index is not None:
            expect(corpus_state).to_contain_text("2 / 2")
            expect(recovery).to_be_hidden()
        page.emulate_media(forced_colors="active")
        source.focus()
        assert source.evaluate(
            """node => {
                const style = getComputedStyle(node);
                return style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2;
            }"""
        )
        assert not errors, errors
        assert all(urlsplit(request).hostname == "127.0.0.1" for request in requests), requests
        browser.close()


def main() -> None:
    corpus = os.environ.get("PROSE_TEST_CORPUS")
    ready_index = (Path(corpus) / "index.json").read_bytes() if corpus else None
    with tempfile.TemporaryDirectory(prefix="prose-browser-") as directory:
        corpus_dir = Path(directory)
        launch = [
            sys.executable, "-B", "-m", "prose_workbench", "serve", "--port", "0",
            "--corpus-dir", str(corpus_dir),
        ]
        with subprocess.Popen(
            launch, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8",
        ) as server:
            try:
                assert server.stdout is not None
                line = server.stdout.readline()
                match = re.search(r"http://127\.0\.0\.1:\d+/", line)
                if not match:
                    raise RuntimeError(f"工作台未启动：{line!r}")
                check_page(match.group(0), corpus_dir, ready_index)
            finally:
                server.terminate()
                server.wait(timeout=10)
    print("Browser PASS: paste, review, undo, copy, both downloads, drag/drop, UTF-8 CRLF and emoji diff, filter, size boundary, risk and signed net character change, unbuilt/corrupt corpus, reload, forced-color focus, responsive cards and split, mobile review and downloads, loopback-only requests.")
    if ready_index is not None:
        print("Browser PASS: initial build, real paragraph evidence, stale export refusal, partial corpus, ready prompt and regeneration.")


if __name__ == "__main__":
    main()
