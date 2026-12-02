"use strict";

const byId = (id) => document.getElementById(id);
const source = byId("source");
const maxChars = byId("max-chars");
const protectedTerms = byId("protected-terms");
const file = byId("source-file");
const body = byId("suggestions");
const filter = byId("suggestion-filter");
const draftToggle = byId("draft-toggle");
const attentionDecisions = new Set([
  "blocked", "needs_review", "overlap", "length_limit", "document_guard", "source_issue", "corpus_missing",
]);
let upload = null;
let revision = 0;
let session = null;
let history = [];
let busy = false;
let corpusState = null;

const decisionLabels = {
  included: "已纳入",
  blocked: "事实保护拦截",
  needs_review: "待核实",
  unchanged: "保留原文",
  overlap: "与已采纳项重叠",
  length_limit: "超出字符上限",
  document_guard: "涉及受保护内容",
  source_issue: "出处异常",
  corpus_missing: "缺少语料证据",
  not_selected: "未采纳",
};
const riskLabels = {low: "低风险", medium: "中风险", high: "高风险"};

function message(text, error = false) {
  const status = byId("status");
  status.textContent = text;
  status.classList.toggle("error", error);
}

function sourceText() {
  return upload && upload.visible === source.value ? upload.text : source.value;
}

function current() {
  return session && session.revision === revision;
}

function controls() {
  const ready = current() && !busy;
  byId("generate").disabled = busy;
  byId("generate").textContent = session ? "重新生成方案和全文" : "生成方案和全文";
  byId("example").disabled = busy;
  byId("open-file").disabled = busy;
  byId("undo").disabled = !ready || history.length === 0;
  byId("clear-selection").disabled = !ready || session.report.preview.selected_ids.length === 0;
  draftToggle.disabled = !ready || session.report.preview.selected_ids.length === 0;
  for (const id of ["download-table", "copy-draft", "download-draft"]) {
    byId(id).disabled = !ready;
  }
  for (const check of body.querySelectorAll("input[type=checkbox]")) {
    check.disabled = !ready || check.dataset.selectable !== "true";
  }
  const name = upload && upload.visible === source.value ? ` · ${upload.name}` : "";
  const text = sourceText();
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  byId("source-info").textContent = `${Array.from(text).length} 字符 · ${words} 词${name}`;
}

function changed() {
  revision += 1;
  if (session) message("原稿或设置已变动，请重新生成后继续审阅或导出。");
  controls();
}

function putSource(text, name) {
  source.value = text;
  upload = {text, visible: source.value, name};
  changed();
  source.focus();
}

source.addEventListener("input", () => {
  upload = null;
  changed();
});
maxChars.addEventListener("input", changed);
protectedTerms.addEventListener("input", changed);
byId("open-file").addEventListener("click", () => file.click());
file.addEventListener("change", () => {
  const chosen = file.files[0];
  file.value = "";
  void loadFile(chosen);
});

async function loadFile(chosen) {
  if (!chosen || busy) return;
  if (chosen.size > 512000) {
    message("文件太大。请用 40,000 字符以内的 UTF-8 文本。", true);
    return;
  }
  const submitted = revision;
  busy = true;
  controls();
  try {
    const decoder = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true});
    const text = decoder.decode(await chosen.arrayBuffer());
    if (submitted !== revision) return;
    if (Array.from(text).length > 40_000) {
      message("文件太长。一次最多处理 40,000 个字符。", true);
      return;
    }
    putSource(text, chosen.name);
    message("已读取文本。生成后可核对方案和全文。");
  } catch {
    if (submitted === revision) message("无法读取该文件，请确认它是 UTF-8 文本。", true);
  } finally {
    busy = false;
    controls();
  }
}

document.addEventListener("dragover", (event) => {
  if (!event.dataTransfer?.types.includes("Files")) return;
  event.preventDefault();
  const overSource = event.target === source && !busy;
  source.classList.toggle("is-dragover", overSource);
  event.dataTransfer.dropEffect = overSource ? "copy" : "none";
});
source.addEventListener("dragleave", () => source.classList.remove("is-dragover"));
document.addEventListener("drop", (event) => {
  if (!event.dataTransfer?.types.includes("Files")) return;
  event.preventDefault();
  source.classList.remove("is-dragover");
  if (event.target !== source || busy) return;
  const files = event.dataTransfer.files;
  if (files.length > 1) {
    message("每次请拖入一个 UTF-8 文本文件。", true);
    return;
  }
  void loadFile(files[0]);
});

source.addEventListener("keydown", (event) => {
  if (event.isComposing || event.key !== "Enter" || (!event.metaKey && !event.ctrlKey)) return;
  event.preventDefault();
  if (!busy) byId("source-form").requestSubmit();
});

byId("example").addEventListener("click", async () => {
  if (busy) return;
  const submitted = revision;
  busy = true;
  controls();
  try {
    const response = await fetch("/example.txt");
    if (!response.ok) throw new Error("示例文件不可用。");
    const text = await response.text();
    if (submitted !== revision) return;
    putSource(text, "合成示例.txt");
    message("合成示例已载入。");
  } catch {
    if (submitted === revision) message("无法读取合成示例。", true);
  } finally {
    busy = false;
    controls();
  }
});

async function refreshCorpusStatus() {
  const button = byId("corpus-refresh");
  if (button.disabled) return;
  const refocus = document.activeElement === button;
  button.disabled = true;
  let message = "暂时无法检查本地文库。仍可使用不依赖文库的建议。";
  let state = "check_failed";
  try {
    const response = await fetch("/api/corpus-status");
    if (!response.ok) throw new Error();
    const status = await response.json();
    const {available, expected, origin} = status;
    state = status.state;
    const counts = `已核验 ${available} / ${expected} 条规则所需的语料证据。`;
    const fixture = origin === "fixture" ? "当前索引由合成测试材料建立。" : "";
    if (state === "ready") message = expected ? counts : "当前词库无需建库即可使用。";
    else if (state === "unbuilt") message = "本地文库尚未建库。缺少语料证据的候选会保留原文。";
    else if (state === "partial") message = counts + "缺少证据的候选会保留原文。";
    else if (state === "unavailable") message = "本地文库不可用。请检查建库配置，或重新建库。";
    message += fixture;
  } catch {
    // Static rules remain available when the status check fails.
  } finally {
    const ready = state === "ready";
    const leads = {
      ready: "文库已就绪，可用当前原稿重新生成。",
      unbuilt: "当前语料目录还没有索引。首次使用时先准备配置，再建库。",
      partial: "索引可读。请核对建库配置，补齐候选所需的来源后重建。",
      unavailable: "索引无法读取或核验。请先检查索引和语料目录，再恢复。",
    };
    const recovery = byId("corpus-recovery");
    if (ready && corpusState !== null && corpusState !== "ready") recovery.open = true;
    corpusState = state;
    const dot = byId("corpus-dot");
    if (dot) {
      dot.className = "corpus-dot " + (
        ready ? "is-ready" : (state === "unbuilt" || state === "partial") ? "is-warn" : "is-error"
      );
    }
    byId("corpus-state").textContent = message;
    byId("corpus-recovery-title").textContent = ready ? "文库已就绪" : "查看本地建库步骤";
    byId("corpus-recovery-lead").textContent = leads[state] || "请确认本地工作台仍在运行，再刷新状态。";
    byId("corpus-step-backup").hidden = state !== "unavailable";
    byId("corpus-step-offline").hidden = state !== "partial" && state !== "unavailable";
    byId("corpus-recovery-steps").hidden = ready;
    recovery.hidden = ready && !recovery.open && !recovery.contains(document.activeElement);
    button.disabled = false;
    if (refocus && document.activeElement === document.body) button.focus({preventScroll: true});
  }
}

byId("corpus-refresh").addEventListener("click", () => { void refreshCorpusStatus(); });
byId("corpus-regenerate").addEventListener("click", (event) => {
  const generate = byId("generate");
  if (generate.disabled) return;
  event.preventDefault();
  generate.focus();
});

async function post(path, options) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(options),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "本地工作台暂不可用。");
  return result;
}

function detail(parent, text) {
  const element = document.createElement("p");
  element.className = "row-detail";
  element.textContent = text;
  parent.append(element);
}

function showReference(cell, row) {
  const technique = row.technique;
  const techName = document.createElement("span");
  techName.className = "tech-name";
  techName.textContent = technique.name || "本地词库";
  cell.append(techName);
  if (row.corpus_issue) {
    detail(cell, row.corpus_issue);
    const guide = document.createElement("a");
    guide.href = "#corpus-recovery-title";
    guide.textContent = "查看建库步骤";
    guide.addEventListener("click", (event) => {
      event.preventDefault();
      const recovery = byId("corpus-recovery");
      recovery.hidden = false;
      recovery.open = true;
      byId("corpus-recovery-title").focus();
    });
    cell.append(guide);
    return;
  }
  if (technique.issue) {
    detail(cell, technique.issue);
    return;
  }
  const evidence = row.corpus_evidence;
  const reference = evidence || technique.reference;
  if (!reference) {
    detail(cell, "项目原创技法");
    return;
  }
  const link = document.createElement("a");
  link.href = reference.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = `${reference.work} · ${reference.section}`;
  cell.append(document.createElement("br"), link);
  const translator = reference.translator ? ` · ${reference.translator} 英译` : "";
  detail(cell, `${reference.author} · ${reference.edition}${translator}`);
  if (evidence) {
    const kind = evidence.origin === "fixture" ? "合成测试段落" : "已核验建库段落";
    detail(cell, `${kind} ${evidence.paragraph} · ${evidence.paragraph_sha256.slice(0, 12)}`);
  }
}

function signedLength(delta) {
  return `${delta > 0 ? "+" : "−"}${Math.abs(delta)} 字符`;
}

function showRow(row, included) {
  const tr = document.createElement("tr");
  tr.classList.toggle("included", included);
  const attention = attentionDecisions.has(row.preview_decision) || row.risk !== "low";
  tr.dataset.category = included ? "included" : attention ? "attention" : "other";
  tr.classList.toggle("attention", !included && attention);
  const cells = Array.from({length: 6}, () => tr.insertCell());
  const id = document.createElement("span");
  id.className = "row-id";
  id.textContent = row.id;
  cells[0].append(id);
  detail(cells[0], `第 ${row.line} 行 · 第 ${row.column} 列`);
  const original = document.createElement("span");
  original.className = "phrase-original";
  original.textContent = row.original;
  cells[1].append(original);
  const candidate = document.createElement("span");
  candidate.className = "phrase-candidate";
  candidate.textContent = row.candidate;
  cells[2].append(candidate);
  const delta = Array.from(row.candidate).length - Array.from(row.original).length;
  if (delta !== 0) {
    const change = document.createElement("span");
    change.className = "length-delta";
    change.textContent = signedLength(delta);
    cells[2].append(change);
  }
  cells[3].textContent = row.rationale;
  showReference(cells[4], row);

  const label = document.createElement("label");
  label.className = "check";
  const check = document.createElement("input");
  check.type = "checkbox";
  check.checked = included;
  check.id = `pick-${row.id}`;
  check.dataset.selectable = String(row.selectable);
  check.setAttribute("aria-label", `采纳 ${row.id}`);
  check.setAttribute("aria-describedby", `decision-${row.id} risk-${row.id}`);
  check.addEventListener("change", () => {
    const ids = new Set(session.report.preview.selected_ids);
    if (check.checked) ids.add(row.id);
    else ids.delete(row.id);
    void review([...ids]);
  });
  const decision = document.createElement("span");
  decision.id = `decision-${row.id}`;
  decision.textContent = decisionLabels[row.preview_decision] || "未采纳";
  label.append(check, decision);
  const risk = document.createElement("span");
  risk.id = `risk-${row.id}`;
  risk.className = "risk-badge";
  risk.dataset.risk = row.risk;
  risk.textContent = riskLabels[row.risk] || row.risk;
  cells[5].append(label, risk);
  return tr;
}

function applyFilter() {
  const selection = filter.value;
  let anyVisible = false;
  for (const row of body.rows) {
    row.hidden = selection !== "all" && row.dataset.category !== selection;
    if (!row.hidden) anyVisible = true;
  }
  byId("table-scroll").hidden = !anyVisible;
  byId("empty-filter").hidden = anyVisible || body.rows.length === 0;
}

filter.addEventListener("change", applyFilter);

function renderDiff(report) {
  // Backend offsets count Unicode code points; JS string indices count UTF-16 units.
  const points = Array.from(session.options.text);
  const selected = new Set(report.preview.selected_ids);
  const rows = report.candidates.filter((row) => selected.has(row.id)).sort((a, b) => a.start - b.start);
  if (rows.length !== selected.size) return false;

  const fragment = document.createDocumentFragment();
  const reconstructed = [];
  let cursor = 0;
  for (const {start, end, original, candidate} of rows) {
    if (!Number.isInteger(start) || !Number.isInteger(end)
        || start < cursor || end <= start || end > points.length
        || points.slice(start, end).join("") !== original) return false;
    const context = points.slice(cursor, start).join("");
    const removed = document.createElement("del");
    const added = document.createElement("ins");
    removed.textContent = original;
    added.textContent = candidate;
    fragment.append(context, removed, added);
    reconstructed.push(context, candidate);
    cursor = end;
  }
  const tail = points.slice(cursor).join("");
  fragment.append(tail);
  reconstructed.push(tail);
  if (reconstructed.join("") !== report.revised_text) return false;
  byId("draft-diff").replaceChildren(fragment);
  return true;
}

function showDraftView(showDiff) {
  const report = session.report;
  const highlighted = showDiff && report.preview.selected_ids.length > 0 && renderDiff(report);
  byId("draft").hidden = highlighted;
  byId("draft-diff").hidden = !highlighted;
  byId("diff-note").hidden = !highlighted;
  draftToggle.setAttribute("aria-pressed", String(highlighted));
  if (showDiff && !highlighted && report.preview.selected_ids.length) {
    message("无法核对修订位置，已显示准确的纯文本全文。", true);
  }
}

draftToggle.addEventListener("click", () => {
  showDraftView(draftToggle.getAttribute("aria-pressed") !== "true");
});

function showReport(activeId = "") {
  const {report} = session;
  const selected = new Set(report.preview.selected_ids);
  body.replaceChildren(...report.candidates.map((row) => showRow(row, selected.has(row.id))));
  document.body.classList.add("has-results");
  byId("jump-bar").hidden = false;
  byId("results").hidden = false;
  byId("draft-section").hidden = false;
  const kpiStrip = byId("kpi-strip");
  if (kpiStrip) {
    const attentionCount = report.candidates.filter(
      (row) => !selected.has(row.id) && (attentionDecisions.has(row.preview_decision) || row.risk !== "low")
    ).length;
    const chips = [
      {label: "全部", value: report.candidates.length, cls: ""},
      {label: "已采纳", value: selected.size, cls: selected.size ? "is-ok" : ""},
    ];
    if (attentionCount) chips.push({label: "待核实 / 受限", value: attentionCount, cls: "is-warn"});
    kpiStrip.replaceChildren(...chips.map(({label, value, cls}) => {
      const el = document.createElement("span");
      el.className = `kpi-chip ${cls}`.trim();
      const strong = document.createElement("strong");
      strong.textContent = String(value);
      el.append(label, " ", strong);
      return el;
    }));
  }
  byId("filter-controls").hidden = report.candidates.length === 0;
  byId("empty-table").hidden = report.candidates.length > 0;
  applyFilter();
  byId("review-info").textContent = `${report.candidates.length} 项建议 · ${selected.size} 项已纳入`;
  const delta = report.preview.chars - report.input.chars;
  const net = delta === 0 ? "净变化 0 字符" : signedLength(delta);
  const length = `原稿 ${report.input.chars} 字符 → 全文 ${report.preview.chars} 字符（${net}）`;
  const cap = report.constraints.max_chars;
  byId("draft-info").textContent = cap
    ? `${length} · 上限 ${cap}${report.preview.limit_exceeded ? "（超过）" : ""}`
    : length;
  byId("draft-info").classList.toggle("warning", report.preview.limit_exceeded);
  byId("draft").textContent = report.revised_text;
  showDraftView(draftToggle.getAttribute("aria-pressed") === "true");
  controls();
  if (activeId.startsWith("pick-")) {
    const check = byId(activeId);
    const target = check && !check.disabled && !check.closest("tr").hidden ? check : filter;
    target.focus({preventScroll: true});
  } else if (activeId === "clear-selection" && byId(activeId).disabled && !byId("undo").disabled) {
    byId("undo").focus({preventScroll: true});
  }
}

byId("source-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  const text = sourceText();
  if (!text.trim()) {
    message("请先粘贴英文原稿，或读取 UTF-8 文本文件。", true);
    source.focus();
    return;
  }
  if (!maxChars.validity.valid) {
    message("字符上限须为 1 到 40,000 的整数。", true);
    return;
  }
  const options = {
    text,
    max_chars: maxChars.value ? Number(maxChars.value) : null,
    protected_terms: protectedTerms.value.split(/\r?\n/).map((term) => term.trim()).filter(Boolean),
  };
  const submitted = revision;
  const name = upload?.name || "article.txt";
  busy = true;
  controls();
  message("正在生成替换方案。");
  const corpusCheck = refreshCorpusStatus();
  try {
    const report = await post("/api/propose", options);
    if (revision !== submitted) return;
    session = {options, report, revision: submitted, name};
    history = report.preview.selected_ids.length ? [[]] : [];
    filter.value = "all";
    const generated = session;
    void corpusCheck.then(() => {
      if (session !== generated || !current() || corpusState !== "ready" ||
          report.candidates.some((row) => row.corpus_issue)) return;
      const recovery = byId("corpus-recovery");
      if (!recovery.contains(document.activeElement)) {
        recovery.open = false;
        recovery.hidden = true;
      }
    });
    message("方案和全文已生成。");
  } catch (error) {
    if (revision === submitted) message(error.message, true);
  } finally {
    busy = false;
    if (session) showReport();
    else controls();
  }
});

async function review(ids, undo = false) {
  if (busy || !current()) return;
  const baseline = session;
  const focused = document.activeElement?.id || "";
  busy = true;
  controls();
  message("正在核对选择。");
  try {
    const report = await post("/api/review", {
      ...baseline.options,
      review_token: baseline.report.review_token,
      selected_ids: ids,
    });
    if (baseline.revision !== revision) return;
    if (undo) history.pop();
    else history.push(baseline.report.preview.selected_ids);
    session = {...baseline, report};
    message(undo ? "已撤销上一步。" : "已更新全文。");
  } catch (error) {
    if (baseline.revision === revision) {
      message(error.message, true);
      void refreshCorpusStatus();
    }
  } finally {
    busy = false;
    showReport(focused);
  }
}

byId("clear-selection").addEventListener("click", () => { void review([]); });

byId("undo").addEventListener("click", () => {
  if (history.length) void review(history.at(-1), true);
});

function download(kind, content, mime) {
  if (!current() || busy) return;
  const base = session.name.replace(/\.txt$/i, "").replace(/[\\/:*?"<>|\x00-\x1f]/g, "-").slice(0, 80);
  const link = document.createElement("a");
  const url = URL.createObjectURL(new Blob([content], {type: mime}));
  link.href = url;
  link.download = `${base || "article"}-${kind}`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function withVerifiedExport(action) {
  if (!current() || busy) return;
  const baseline = session;
  const selected = new Set(baseline.report.preview.selected_ids);
  const needsEvidence = baseline.report.candidates.some(
    (row) => selected.has(row.id) && row.corpus_evidence
  );
  if (needsEvidence) {
    busy = true;
    controls();
    try {
      const report = await post("/api/review", {
        ...baseline.options,
        review_token: baseline.report.review_token,
        selected_ids: [...selected],
      });
      if (baseline.revision !== revision) return;
      session = {...baseline, report};
    } catch (error) {
      if (baseline.revision !== revision) return;
      session = {...baseline, revision: -1};
      message(error.message, true);
      void refreshCorpusStatus();
      return;
    } finally {
      busy = false;
      controls();
    }
  }
  if (current()) await action();
}

byId("download-draft").addEventListener("click", () => {
  void withVerifiedExport(() =>
    download("edited.txt", session.report.revised_text, "text/plain;charset=utf-8")
  );
});
byId("download-table").addEventListener("click", () => {
  void withVerifiedExport(() =>
    download("suggestions.md", session.report.suggestions_markdown, "text/markdown;charset=utf-8")
  );
});
async function copyDraft() {
  const text = session.report.revised_text;
  try {
    if (!navigator.clipboard) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(text);
    message("已复制编辑后全文。");
  } catch {
    const scratch = document.createElement("textarea");
    const active = document.activeElement;
    scratch.className = "visually-hidden";
    scratch.value = text;
    document.body.append(scratch);
    try {
      scratch.select();
      if (!document.execCommand("copy")) throw new Error("Copy unavailable");
      message("已复制编辑后全文。");
    } catch {
      message("浏览器未允许复制，请下载 .txt。", true);
    } finally {
      scratch.remove();
      active?.focus();
    }
  }
}
byId("copy-draft").addEventListener("click", () => { void withVerifiedExport(copyDraft); });

controls();
void refreshCorpusStatus();
