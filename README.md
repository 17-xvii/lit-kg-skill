# Literature Knowledge Graph Skill (`literature-knowledge-graph` v2)

面向科研文献阅读与多论文知识整合的 **Agent Skill**，为 **玻尔 AI 产品周赛 · 北信科分站赛（阅读15｜文献知识图谱构建）** 打造。  
采用 **101 行精炼 `SKILL.md` + 一键总控 `scripts/kg_studio.py`（纯 Python 3 标准库、离线零外部 Key）**，将单篇或双篇/多篇科研论文稳定转化为**零幻觉逐字可回溯、双轨对齐（可合并 + 禁合并）、可计算查询、可增量更新**的结构化知识图谱。

## 核心特性（v2 实战升级版）

- **两步极速闭环（适配 900s / 64 请求预算）**：`kg_studio.py prep` 一键完成双论文元数据隔离、JATS 段落索引、出版商 XML 上下标/公式核对与骨架生成；`kg_studio.py build` 一键串联双轨对齐审计、12 项逐字核验、真实图谱查询、多格式导出与动态 `output_contract` 原子发布。
- **真实多学科 CC-BY 论文排雷验证**：经 Europe PMC 4 篇 80–570 KB 真实 JATS XML 论文压测打磨，内置 **Schwartz–Hearst 精确缩写抽取**、停用词与行政尾注降噪、38/38 XML 段落精确回链、以及科学 Unicode 符号（`‐`/`−`/`′`/`µ`/细空格）保索引容错。
- **12 项确定性零幻觉红线护栏**：原文逐字子串校验 + 自动回填 `char_span`；错写 `paragraph_id` 自动反查真实段落；硬拦截无 PDF 场景下捏造 `page 1`、跨篇 DOI 污染与跨篇混合数值边；同篇 JSON+MD 重复格式自动折叠。
- **双轨跨篇实体对齐 & 增量更新**：同时显式输出概念级合并依据（`merged_aliases`）与同名异物/不同物理样品/不同条件/结论冲突清单（`do_not_merge`）；支持 `--base-kg` 增量合入并保留既有实体 ID。
- **6 类确定性图谱查询 + 多格式导出**：内置邻域、最短路径、跨篇对比、关系/认识论筛选、冲突边界与不可确定性探针（断链或不可比时诚实输出 `indeterminate`），同步输出 `result.json`、`knowledge_graph.json`、`knowledge_graph.graphml`、`knowledge_graph.jsonld` 与带 Mermaid 可视化的 `kg_report.md`。

## 目录结构

```text
.
├── SKILL.md                               # 101 行精简 Skill 核心规范与两步闭环指南
├── SUBMISSION.md                          # 参赛说明（好任务 / 好作品 / 好效果 + 真论文回归实录）
├── GITHUB_URL.txt                         # 公开 GitHub 作品链接
├── README.md                              # 项目总览与使用文档
├── scripts/
│   ├── kg_studio.py                       # 一键总控 CLI（prep / read / build）
│   ├── ingest_corpus.py                   # 全格式解析、元数据隔离、Schwartz-Hearst 线索与 XML 映射
│   ├── align_and_audit.py                 # 同篇去重、双轨跨篇对齐审计与 --base-kg 增量更新
│   ├── verify_grounding.py                # 12 项零幻觉逐字核验（含科学 Unicode 容错与错段反查）
│   ├── query_kg.py                        # 6 类确定性图谱查询引擎与多格式导出器
│   ├── pack_result.py                     # 多形态 output_contract 动态适配与原子发布器
│   └── self_test.py                       # 一键运行 18 项全链路、对抗护栏与合规自测
├── references/
│   ├── schema.md                          # 受控实体/关系本体、认识论分级与双轨对齐规范
│   └── edge_cases.md                      # 异常处理、缺失模态与预算安全手册
└── examples/
    └── minimal_dual_paper_example/        # 明确标注为示意示例的最小双论文输入、命令与输出预览
```

## 快速验证（18 项自动化自测）

```bash
python3 scripts/self_test.py
```

最小双论文示意示例的两步调用与输出效果见 [`examples/minimal_dual_paper_example/README.md`](examples/minimal_dual_paper_example/README.md) 与 [`sample_output_preview.md`](examples/minimal_dual_paper_example/sample_output_preview.md)。

## 许可证

本 Skill 代码与文档采用 MIT License 开放复用（示意样例为合成示范文本，不含任何第三方受限语料或竞赛隐藏数据）。
