# 文采工坊 0.5.3 快速入门

解压后在终端进入 `prose-workbench`。需要 Python 3.10+。Windows 使用 `py -3`。

```bash
python3 -m prose_workbench --version
python3 -m prose_workbench serve
```

浏览器打开终端显示的本机地址，默认 `http://127.0.0.1:8765/`。粘贴英文或拖入 UTF-8 文本，生成后核对替换表，逐项采纳或取消。可撤销选择、打开修订高亮、复制全文，或分别下载方案表和编辑稿。

## 建库和恢复

首次建库在项目目录的终端完成。未建库时仍可使用静态规则。

```bash
python3 -m prose_workbench corpus init
python3 -m prose_workbench corpus build
```

已有 `corpus.local.json` 时保留并核对配置，从第二步开始。首次下载需要联网。建库后回页面刷新文库状态，按「文库已就绪」中的入口回到生成按钮，用当前原稿重新生成。随包的配置预计核验两条语料型规则。已下载的语料可用 `corpus build --offline` 重建。自定义库目录需传给 `serve` 和 `corpus build`。若索引或缓存损坏，按文库状态面板的说明处理。

无需网页也可一次写出两份文件。输出目录使用未存在的路径。

```bash
python3 -m prose_workbench edit examples/corpus_demo.txt --output-dir .workbench/demo
```

退出前先导出要保留的内容。终端按 Ctrl+C 结束服务。下次启动后重新载入原稿，已核验的本地文库仍可使用。更多功能、接口、限制与复验步骤见 [产品设计审阅文档](Product-Design-Review.md)。
