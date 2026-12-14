# Literature Knowledge Graph Skill (`literature-knowledge-graph`)

一个面向科研文献阅读与多论文知识整合的 **Agent Skill**，为 **玻尔 AI 产品周赛 · 北信科分站赛（阅读15｜文献知识图谱构建）** 打造。  
通过 **纯 Python 3 标准库确定性工具链 + 受控科学本体 + 双轨跨篇对齐与零幻觉逐字核验闭环**，将单篇或双篇/多篇科研论文稳定转化为**可回溯、可计算查询、可增量更新**的结构化知识图谱。

## 核心亮点

- **零额外依赖**：全部 5 个核心脚本仅使用 Python 3.9+ 标准库，在 Harbor / DeepSeek Harness 沙箱中开箱即用。
- **元数据严格隔离 & 反重复格式误判**：优先依据 `corpus-manifest.json` 隔离多篇论文 DOI/标题/作者，绝不将第一篇根元数据串用到第二篇；自动检测同篇 JSON + Markdown 重复格式避免伪跨篇证据。
- **100% 原文逐字锚点核验 + 反假页码护栏**：每条节点、边与对齐记录都经 `verify_grounding.py --strict` 核对 `source_id`、`paragraph_id` 与逐字子串并回填 `char_span`；无 PDF 页码时硬拦截任何自建 `page 1` 假页码；错写段落 ID 自动反查真实段落位置。
- **双轨跨篇实体对齐（可合并 + 禁合并）**：既记录概念级缩写/别名归一依据（`merged_aliases`），又强制保留同名异义（如 `PC`: Porous Carbon ≠ Polycarbonate）、不同物理样品/模型实例/实验条件与冲突结论的禁合并清单（`do_not_merge`），支持 `--base-kg` 增量更新保留既有实体 ID。
- **确定性可执行图谱查询 + 多格式导出**：内置 6 类图谱算子（邻域、最短路径、跨篇对比、关系/认识论筛选、冲突与边界审计、不可确定性探针），导出 `result.json`、`knowledge_graph.json`、`knowledge_graph.graphml`、`knowledge_graph.jsonld` 与带 Mermaid 可视化的 `kg_report.md`。

## 目录结构

```text
.
├── SKILL.md                               # Skill 核心规范、触发条件与 6 步工作流
├── SUBMISSION.md                          # 参赛说明（好任务 / 好作品 / 好效果）
├── GITHUB_URL.txt                         # 公开 GitHub 作品链接
├── README.md                              # 项目总览与使用文档
├── scripts/
│   ├── ingest_corpus.py                   # Step 1: 全格式预解析、元数据隔离、XML 公式核对与分块检索
│   ├── align_and_audit.py                 # Step 3: 同篇去重、双轨跨篇对齐审计与 --base-kg 增量更新
│   ├── verify_grounding.py                # Step 4: 12 项确定性零幻觉逐字核验与红线拦截器
│   ├── query_kg.py                        # Step 5: 6 类确定性图谱查询引擎与多格式导出器
│   ├── pack_result.py                     # Step 6: 动态 output_contract 契约对齐与终版打包器
│   └── self_test.py                       # 一键运行 15 项全链路、对抗护栏与合规自测
├── references/
│   ├── schema.md                          # 受控实体/关系本体、认识论分级与双轨对齐规范
│   └── edge_cases.md                      # 异常处理、缺失模态与预算安全手册
└── examples/
    └── minimal_dual_paper_example/        # 明确标注为示意示例的最小双论文输入与复现脚本
```

## 快速验证（15 项自动化自测）

```bash
python3 scripts/self_test.py
```

如需运行最小双论文示意示例并查看全部输出文件，请参考 [`examples/minimal_dual_paper_example/README.md`](examples/minimal_dual_paper_example/README.md)。

## 许可证

本 Skill 代码与文档采用 MIT License 开放复用（示意样例为合成示范文本，不含任何第三方受限语料或竞赛隐藏数据）。
