# 文采工坊｜辅助降低 AI 率的小工具

文采是什么？逻辑是什么？你是怎么写文章的？AI又是如何写文章的？

作为一般的文字使用者，我们能在母语上灵活运用，动词精准，名词不违和，就已经是擅长母语了。从小到大，我们读过太多优秀的作品，灵光一闪的段落，同学写出来的A类文，翻译得当的国际著作，生动疼痛的中国文学，具有特色的古诗古文。我们想要掌握驾驭文字能力，但是我们失败。

仔细想想，除了少数人之外，写的文字优秀之人，他们的文字来源是什么？灵感和直觉。这其中或有一部分来源于天赋，一种调动文字组合的能力；而另一部分是大量的积累，人非生而知之，不可能有人独自建成罗马。我们在无情地让AI撰文之时，也许也会想：如果我能妙笔生花又不知疲倦，把自己的心中所想用大文豪的方式呈现出来就好了啊！

因此我们需要的不是天赋，而是模拟。真正的大文豪是不会拘泥于借用和引用的，但是我们不是大文豪，也不是文豪。既然一般的文字好手能做到博闻强记、化为己用，我们只要能够把这个过程替换我们贫瘠的文本，一样能达到请人代写的目的。

## 项目简介

文采工坊 0.5.3 是一个本地英文改稿工具，帮助减少模板化句式、重复和笼统措辞，让英文更自然。它逐条给出改写建议、理由、风险和可核验出处，由作者决定是否采纳。每次编辑可以导出一份完整成稿和一份替换清单。

*Prose Workbench is a local English prose editor for reducing formulaic phrasing with auditable, author-reviewed suggestions.*

本项目不搬运文学名著原句，不逐词搜索同义词，也不把第三方“AI 检测分数”当成作者身份或文本真实性的证据。

## 定位与边界

「辅助降低 AI 率」在这里指编辑读者能感受到的模板化、重复和笼统表达。项目以措辞自然、保持原意和逐条可复核为验收标准。目前没有第三方检测分数的实测数据。

- **本工具验收的内容**：英文是否自然、语义是否保真、修改是否可解释、事实是否受保护。
- **本工具不承诺的内容**：降低任何检测平台的分数、证明作者身份、规避学校或机构的真实性与 AI 使用规则。
- **本工具不连接的服务**：AI 检测平台、学校系统、自动采集网站。
- **作者责任**：作者必须核对事实、来源和所在机构的规则；工具不能替代这一步。

仓库仅含合成样本。历史申请全文、学校名称、个人经历和私聊链接均不进入项目或分发包。

## 当前功能

浏览器工作台支持粘贴和拖放 UTF-8 文本。生成后可按状态筛选、逐条采纳、取消选择或撤销，并在纯文本与修订高亮之间切换。可以分别下载方案表与全文。窄屏显示候选卡片，宽屏可以并排审阅候选与成稿。CLI 和 Python API 运用同一套规则。

1. 从 UTF-8 文件或标准输入读取英文原文，支持自定义 JSON 词库。
2. 用 `propose` 一次返回候选改写表和全文预览。候选记录位置、原片段、理由、参考技法、风险和预览处理结果。
3. 对数字、单位、否定、因果、时间、不确定措辞、职责/身份词、缩写和用户指定术语做保守保护。
4. 生成原文/候选全文对照预览，不改输入文件。
5. 只有明确选中候选后才写入一个**新文件**；高风险候选还需额外确认参数。
6. 用输入内容的 SHA-256 校验候选报告，避免在原文变化后继续套用旧偏移量。

## 快速开始

需要 Python 3.10+ 和现代浏览器。将便携包解压到新目录，在终端进入解压得到的 `prose-workbench` 文件夹。Windows 可把命令里的 `python3` 换成 `py -3`。

### 改稿流程

```mermaid
flowchart LR
    A["启动本地工作台"] --> B["粘贴或导入 UTF-8 英文原稿"]
    B --> C["设置保护项与字符上限（可选）"]
    C --> D["生成替换方案与全文"]
    D --> E["筛选、逐项采纳或撤销"]
    E --> F["核对纯文本或修订高亮"]
    F --> G["下载替换清单与完整成稿"]
```

1. 运行以下命令，再打开终端显示的本机地址，默认是 `http://127.0.0.1:8765/`。

   ```bash
   python3 -m prose_workbench --version
   python3 -m prose_workbench serve
   ```

2. 粘贴英文原稿、拖入 UTF-8 文本，或点「载入示例」。需要保护名称或术语时，在「编辑设置」里逐行填写，也可设定成稿字符上限。
3. 点击「生成方案和全文」，或在原稿区按 `⌘/Ctrl + Enter`。未建库时可以先使用静态规则，缺少段落证据的候选会保留原文。
4. 在替换表中核对位置、前后片段、理由、出处和风险，再筛选、采纳、取消或撤销。核对全文后复制成稿，或分别下载 Markdown 方案表与 TXT 成稿。原稿文件只读。

### 首次配置和建库

首次建库在终端完成。已经打开工作台时，可以另开一个终端，进入同一个项目目录。

```mermaid
flowchart TD
    A["进入解压后的项目目录"] --> B{"已有 corpus.local.json？"}
    B -->|没有| C["corpus init 生成配置"]
    B -->|已有| D["核对来源、固定版次、使用范围和校验值"]
    C --> D
    D --> E{"有有效缓存并打算离线？"}
    E -->|否| F["corpus build 按需下载"]
    E -->|是| G["corpus build --offline"]
    F --> H{"内容校验通过？"}
    G --> H
    H -->|通过| I["保存索引，刷新网页中的文库状态"]
    I --> J["用当前原稿重新生成"]
    H -->|失败| K["按终端报错检查，保留可用的旧索引"]
```

1. 如项目目录还没有 `corpus.local.json`，先生成配置。有配置时直接进入下一步。

   ```bash
   python3 -m prose_workbench corpus init
   ```

2. 打开 `corpus.local.json`。默认配置已填写两个固定来源。分别核对书名、作者、章节、固定修订或提交、下载与引用地址、正文 `sha256`，以及 `reuse` 中的使用范围和地域。使用默认来源时可保留模板值。更换版本时，来源地址、版本信息和期望校验值也要一并核对。
3. 在同一个项目目录运行建库命令。普通建库优先读有效缓存，缺缓存时联网下载。已有全部有效缓存时，可用 `--offline` 离线重建。

   ```bash
   python3 -m prose_workbench corpus build
   ```

4. 回到工作台点击「刷新文库状态」。默认词库和完整配置应显示 `2 / 2` 条规则的证据已核验。点击「回到原稿重新生成」，再提交当前原稿。只要使用同一个语料目录，工作台可以继续运行。已采纳项的证据失效时，需重新生成再导出。

### 配置项与自定义目录

| 配置 | 默认值 | 何时调整 |
| --- | --- | --- |
| 语料来源配置 | 项目目录的 `corpus.local.json` | 维护独立来源配置时，用 `corpus init --output 路径` 创建，并在建库时通过 `--config` 读取 |
| 语料目录 | 项目的 `.workbench/corpus/`，包含索引和缓存 | 想隔离测试或并行维护多个库时，建库和启动都传入同一个 `--corpus-dir`。CLI 编辑或检索时沿用该目录，Python API 使用 `corpus_dir` |
| 改写词库 | `data/lexicon.json` | 使用另行审阅的本地规则时，启动工作台或执行 `propose`、`edit` 时传入 `--lexicon 路径` |
| 改稿约束 | 字符上限与保护术语均可留空 | 网页在「编辑设置」中填写。CLI 可用 `--max-chars`，并按需重复传入 `--protect` |

以下命令用新配置与独立语料目录演示首次建库。配置已存在时保留它，从建库命令开始。

```bash
python3 -m prose_workbench corpus init --output .workbench/corpus-review.json
# 查阅生成的配置后再运行下面两条命令。
python3 -m prose_workbench corpus build --config .workbench/corpus-review.json --corpus-dir .workbench/corpus-review
python3 -m prose_workbench serve --corpus-dir .workbench/corpus-review
```

### 验证默认配置与导出

使用默认目录建好库后，检索一个已核验段落，再用合成原稿生成两份文件。再次执行时使用一个尚不存在的输出目录。

```bash
python3 -m prose_workbench corpus search "narrower deeper width" --source twain-ms-ch1
python3 -m prose_workbench edit examples/corpus_demo.txt --output-dir .workbench/demo
```

在 `.workbench/demo/` 中打开 `revised.txt` 和 `suggestions.md`。表中应能查到维基文库《密西西比河上的生活》第一章 P0007 和 Standard Ebooks《劝导》第一章 P0004，以及相应校验值和出处。

启动命令见 [0.5.3 快速入门](Prose-Workbench-0.5.3-Quickstart.md)。功能、限制与复验路径见 [产品设计审阅文档](Product-Design-Review.md)。

### 离线建库与缺证据演示

首次建库完成后，`python3 -m prose_workbench corpus build --offline` 可以从已验收的本地缓存重建。`--offline` 不尝试联网。没有真实缓存时，可以用合成夹具验证同一建库流程，输出会标为 `fixture`。

```bash
python3 -m prose_workbench corpus build --config data/corpus.fixtures.json --offline --fixtures tests --corpus-dir .workbench/fixture-corpus
```

若要验证缺失来源的行为，复制配置为 `corpus.local.without-twain.json`，从 `sources` 删除 `twain-ms-ch1`。用修改后的配置离线重建，再把输出写到另一个新目录。

```bash
python3 -m prose_workbench corpus build --config corpus.local.without-twain.json --offline
python3 -m prose_workbench edit examples/corpus_demo.txt --output-dir .workbench/demo-without-twain
```

此时比较动作保留原文，表格给出缺证据原因。仍存在的《劝导》候选可采用。可用完整的原配置离线重建恢复两个来源。直接清理缓存而保留现有索引时，已有的已核验段落仍可检索。

### 语料如何形成词库

建库会把正文解析成有序段落，并记录正文及实际响应的校验值。检索按关键词查找段落。`corpus discover` 根据当前正文列出对照、推测和因果的阅读线索，每条都标为待审观察。可用 `corpus search ... --show-text` 在本机阅读对应段落。

审阅者核对具体章节，写下技法、适用条件和反例，再独立写一条候选表达。需要语料证据的规则在 `data/lexicon.json` 里登记 `corpus_dependency`，其中包含来源编号、检索词、正文 SHA-256 和段落 SHA-256。生成和复核都会重新查找并核验该段落。书中段落用于核验技法来源，改写正文来自规则中独立写好的候选表达。

### 独立命令行

```bash
cd prose-workbench

# 默认在终端显示方案表和改写全文。
python3 -m prose_workbench propose examples/synthetic_input.txt --max-chars 700

# 通过标准输入传入原文。
python3 -m prose_workbench propose - < examples/synthetic_input.txt
```

### Python 调用

在项目目录导入 `propose`。调用方可分别展示 Markdown 表和纯文本，`preview.selected_ids` 给出纳入全文的候选编号。

```python
from prose_workbench.proposal import propose

result = propose("Our team carried out a review of 12 requests.")
suggestions_markdown = result["suggestions_markdown"]
revised_text = result["revised_text"]
```

### 按编号复核与写入

用 `--format json` 保存可供 `preview` 和 `apply` 读取的报告。两条命令都需要明确指定候选编号。

```bash
python3 -m prose_workbench propose examples/synthetic_input.txt \
  --format json --output build/proposal.json --max-chars 700

python3 -m prose_workbench preview examples/synthetic_input.txt \
  --suggestions build/proposal.json --select C003,C006

python3 -m prose_workbench apply examples/synthetic_input.txt \
  --suggestions build/proposal.json --select C003,C006 --output build/revised-copy.txt
```

`apply` 不提供“自动全选”。输出路径不能等于输入路径，也不能指向已有文件。高风险候选即使被选中，默认仍会被拒绝；必须额外使用 `--allow-high-risk`。超过报告字符上限的结果默认也不会写入，只有明确使用 `--allow-over-limit` 才可继续。

项目术语可重复传入保护：

```bash
python3 -m prose_workbench propose draft.txt \
  --protect "Fulfillment by Merchant" \
  --protect "SKU"
```

运行测试用 `python3 -m unittest discover -s tests -v`。

## 之前方法的可复用总结

这里记录的是从编辑实践中提炼出的原创方法卡，不是任何名著的原句或仿写指令。

1. **把突发式动机改成逐步形成。** 当证据确实显示兴趣来自一段过程时，可用“逐渐被吸引”“注意力慢慢转向”等结构。不能凭空延长时间线。
2. **把名词串还原成动作。** 连续的业务名词常像提纲；改成“谁做了什么”的动词结构，通常更清楚。术语、职责和范围必须保留。
3. **把抽象结论落到可观察过程。** 可以提示作者补充订单、交付、使用等过程，但只有作者提供真实凭据后才能写入。工具不能虚构场景。
4. **用条件变化检查句子。** 把“验证某方法在本地条件下是否有效”压缩成“条件变化时什么仍成立”，可改善节奏，但不能删除条件或因果。
5. **允许保持原样。** 没有更准确的候选时，不修改比“为了变化而变化”更好。
6. **把语义漂移当成高风险。** 例如把“可扩展”改成“获得复购”会改变目标，不应默认采用。
7. **阻止身份与事实升级。** 参与招聘不能改成已经入职；观察、协助、负责、领导是不同事实层级。数字、时间、否定和不确定性同样不能被顺手抹掉。

## 候选状态

| 状态 | 含义 | `apply` 行为 |
| --- | --- | --- |
| `ready` | 未触发事实守卫，风险为低或中 | 明确选择后可写入新文件 |
| `high_risk` | 可能改变目标、范围或需要作者补证 | 需明确选择并加 `--allow-high-risk` |
| `blocked` | 事实标记被删、增或改变 | 不可应用；应重写规则或回到作者核实 |

字符上限以 Unicode 字符数计算，不是 token 数。`CHAR_LIMIT` 是可见标记；它不会偷偷截断文本。

## 文库与版权规则

`data/library-entry.schema.json` 定义文库元数据。每个条目必须记录作者、作品、译者/版本、章节定位、来源 URL、授权状态、授权范围、地域和核验时间。

- 只接收版权状态已经核验，或用户明确授权的文本。
- 原作与英文译本分别核验；原作进入公版不代表某个译本也可用。
- 短摘也不默认允许分发。
- 文库层保存“示例原句”；词库层保存“提炼技法”和“原创候选”，三者必须区分。
- 随包的 `library.catalog.json` 为空。下载建库产生的真实段落保存在本地索引。

## 文库上传研判

**便携版包含代码、配置、书目链接、原创技法卡、原创替换规则和合成样例。** 20 张卡记录七部作品的具体章节或故事位置，18 张依据英文原作，2 张依据 Constance Garnett 英译本。另有 3 张项目原创技法卡。启用规则共 28 条，其中 2 条要求已建库的正文证据。两个默认下载章节均为英文原版，按配置所列地域和依据使用。 [维基文库版权政策](https://en.wikisource.org/wiki/Wikisource:Copyright_policy) · [Standard Ebooks《劝导》版本说明](https://standardebooks.org/ebooks/jane-austen/persuasion)

**12 部书的全文暂缓集中上传。** 古登堡书目所标的是美国公版。若以后要把全文放到共享盘、公开仓库或云服务，需逐个确认所用版次、译者、前言和插图等附加内容、使用与分发地域，以及目标平台的共享和处理条款。使用古登堡电子版时同时检查其电子书许可和商标条款。若选择维基文库版，按该版标注核验原作和转录附加内容。 [古登堡使用条款](https://www.gutenberg.org/policy/terms_of_use.html) · [古登堡转载说明](https://www.gutenberg.org/policy/permission.html) · [维基文库版权政策](https://en.wikisource.org/wiki/Wikisource%3ACopyright_policy)

## 基础文学书目

以下 12 部作品构成首批取材范围。古登堡电子书号标识候选版本。每个版本经核验后登记到 `data/library.catalog.json`，英译本单独记录译者和权利。当前已确定书目，正式入库的全文为 0 部。

| 作品 | 作者／译者 | 候选版本 |
| --- | --- | --- |
| *Persuasion*（《劝导》） | Jane Austen | [古登堡 #105](https://www.gutenberg.org/ebooks/105) |
| *Pride and Prejudice*（《傲慢与偏见》） | Jane Austen | [古登堡 #1342](https://www.gutenberg.org/ebooks/1342) |
| *North and South*（《南方与北方》） | Elizabeth Gaskell | [古登堡 #4276](https://www.gutenberg.org/ebooks/4276) |
| *Middlemarch*（《米德尔马契》） | George Eliot | [古登堡 #145](https://www.gutenberg.org/ebooks/145) |
| *Great Expectations*（《远大前程》） | Charles Dickens | [古登堡 #1400](https://www.gutenberg.org/ebooks/1400) |
| *Treasure Island*（《金银岛》） | Robert Louis Stevenson | [古登堡 #120](https://www.gutenberg.org/ebooks/120) |
| *The Adventures of Sherlock Holmes*（《福尔摩斯探案集·冒险史》） | Arthur Conan Doyle | [古登堡 #1661](https://www.gutenberg.org/ebooks/1661) |
| *The House of Mirth*（《欢乐之家》） | Edith Wharton | [古登堡 #284](https://www.gutenberg.org/ebooks/284) |
| *My Ántonia*（《我的安东妮亚》） | Willa Cather | [古登堡 #242](https://www.gutenberg.org/ebooks/242) |
| *Life on the Mississippi*（《密西西比河上的生活》） | Mark Twain | [古登堡 #245](https://www.gutenberg.org/ebooks/245) |
| *The Lady with the Dog and Other Stories*（《带小狗的女人及其他故事》） | Anton Chekhov，Constance Garnett 英译 | [古登堡 #13415](https://www.gutenberg.org/ebooks/13415) |
| *Anna Karenina*（《安娜·卡列尼娜》） | Leo Tolstoy，Constance Garnett 英译 | [古登堡 #1399](https://www.gutenberg.org/ebooks/1399) |

技法卡指向人工打开并查读过的正文位置，记录作者、版次、译者、定位链接、核验日期、原创观察、适用条件及反例。核验说明只覆盖该位置与观察，全文再利用权限仍按具体底本和地域判断。运行时检查出处元数据，异常候选留在表中。方案表附出处链接，规则中的示例句是项目原创写法。

## 替换方案表与改写全文

用户提交完整英文原文，可附必须保留的术语和字符上限。默认做轻度编辑，沿用原文段落结构。

1. 在原文里查找完整词边界上的短语，记录行列和位置。保护数字、单位、时间、职责、否定、因果、不确定表述、缩写及用户指定的专名和术语。
2. 从词库取出候选和理由，再按规则的技法编号查找技法卡及已有章节出处。
3. 逐条检查原片段和整篇的事实标记。把低风险、互不重叠且符合长度筛选的候选标为“纳入预览”。需要补证或复核的候选留在表中。设有字符上限时先考虑缩短的候选，全文仍超限时给出提示。
4. 一次返回两份结果。**替换方案**是 Markdown 表，包含编号、位置、原片段、候选、参考技法与出处、理由、风险和是否纳入。**改写后全文**是纯文本，逐项组合标为“纳入预览”的候选，保留其余内容。没有合适候选时，全文仍原样返回。
5. 用户可按编号调整选择并重新预览。确认后再用 `apply` 写到新文件。每处预览改动都应能在表中找到对应项。

浏览器打开后即可完成同样的复核。取消勾选会恢复原片段，撤销会恢复上一次选择，重新生成会使用当前原稿和设置。导出写入新文件，编辑过程中原稿只读。界面一次处理最多 40,000 个字符。

以下合成示例包含一条用于验收的拦截反例。

> In a two-week pilot, our team carried out a review of 12 requests. We did not establish whether the process would work at a larger scale.

| 编号／位置 | 原片段 | 候选 | 参考技法 | 理由 | 风险／纳入预览 |
| --- | --- | --- | --- | --- | --- |
| C001 · 第 1 段第 1 句 | carried out a review of | reviewed | 名词化短语改为动词，《金银岛》第一章 | 直接交代团队做了什么，保留数量与时间。 | 低／纳入 |
| C002 · 第 1 段第 2 句 | We did not establish whether the process would work at a larger scale. | We established that the process would work at a larger scale. | 否定与证据强度检查 | 候选将尚未证实的判断写成既定结论。 | 拦截／保留原文 |

**改写后全文**

In a two-week pilot, our team reviewed 12 requests. We did not establish whether the process would work at a larger scale.


## 数据文件

- `data/library-entry.schema.json`：文库元数据 JSON Schema。
- `data/library.catalog.json`：空文库目录，避免未经核验的文本混入。
- `data/techniques.json` 收录原创技法观察和可定位出处。
- `data/lexicon.json` 收录运行时规则及其风险、适用条件和反例。
- `data/corpus.sources.example.json` 是真实两来源配置模板，`data/corpus.fixtures.json` 是离线合成测试配置。

## Git 与本地文件

当前源码公开供查看和评审，源码许可证尚待选择。语料来源的具体版次、使用范围及地域说明记录在配置中。

提交问题时，请写明版本、系统、浏览器和复现步骤，并使用合成样例。

可提交内容包括源码、配置模板、说明、测试和合成样本。默认下载缓存与索引在 `.workbench/corpus/`，用户配置用 `corpus.local.json`，私人原稿和两份生成文件可保存在 `.workbench/`、`drafts/` 或 `outputs/`。这些路径已加入 `.gitignore`。使用自定义路径时，提交前确认 `git status --short` 未列出正文、私人输入或生成稿。

下载仅接受固定版本的 HTTPS 入口，各来源和合计大小均有上限。建库先校验所有正文，再发布新索引。下载失败、缺缓存、哈希不符或配置异常时会报告错误，上一版索引仍可用。发现缓存损坏时，可使用新的语料目录重新下载并切换。

## 目录

```text
prose-workbench/
├── AGENTS.md
├── README.md
├── data/
├── examples/
├── prose_workbench/
└── tests/
```

## 验收原则

1. **事实保真。** 原文的确定性、否定、行为归属、数量和单位是拦截条件。验收用例包含 `may → will`、人物职责互换、`8% → 9%`、删除百分号、单位替换和调换已有数字。
2. **语言效果。** 在完整的合成句中看动词是否直接、短语是否顺畅、原意是否完整。`tests/test_release.py` 留有 19 个默认采纳的对照和一个需要手动复核的对照，逐条能在词库和技法卡回查。
3. **可追溯。** 每个写入全文的片段都对应方案表中一个已采纳编号。来源缺失、定位不一致或候选冲突时须明确提示，作者可改选。浏览器验收从启动命令开始，覆盖粘贴、勾选、撤销、再生成和实际导出。
4. **可复验。** 规则、合成样例和测试随包提供。标准库测试运行 `python3 -m unittest discover -s tests -v`。可选浏览器验收脚本是 `python3 -m tests.browser_smoke`，只在开发环境需要 Playwright 和 Chromium。

## Roadmap

1. 根据作者逐项复核的反馈扩充规则，并补充成功与失败的上下文。
2. 加强句级职责、时间和因果检查。
3. 小批核验更多版本，并在规则覆盖确有需要时增加本地检索。

暂不做网站、大规模采集、自动发布、检测平台对接或自动替换整篇文本。

## 已知限制

- 当前按字面短语触发规则。超出词库覆盖的文稿可能没有候选，可用 `--lexicon` 接入新的本地规则。
- 事实守卫使用可检查的启发式规则，可能误报。含职责动词的句子采取保守保护，最终措辞仍由作者核实。
- 大小写首字母会做简单适配；其他语法变化仍需人工检查。
- 文本质量需要作者判断，工具只提供可审计的候选。
