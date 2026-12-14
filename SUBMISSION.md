# 作品提交说明：文献知识图谱构建 Skill（`literature-knowledge-graph`）

- **参赛赛题**：阅读15｜文献知识图谱构建（`product-arena-10-760d1a0b`）
- **核心交付入口**：`SKILL.md`
- **依赖要求**：仅需 Python 3.9+ 标准库（零第三方必选依赖；可选 PDF 解析工具仅在真实 PDF 输入时按需调用）
- **GitHub 公开仓库**：见根目录 `GITHUB_URL.txt`

---

## 一、好任务：解决什么真实科研痛点，为什么值得做？

科研人员在跨论文梳理某一领域（如催化材料、生物医学、算法基准）时，常面临**“单篇能读懂，跨篇一建图就出错”**的四大顽疾：

1. **实体与关系幻觉**：直接让基础 Agent 从多篇论文构建知识图谱时，模型经常凭先验常识补造论文中从未出现的实体，或把“同一句话中共现”“引言转述他人结论”“作者推测”误标成作者已证明的直接实验结论。
2. **跨篇误合并与条件混用**：不同论文常共用相同的通用术语或代号（例如两篇文献都出现 `Cu-1` 或缩写 `PC`），基础 Agent 往往按字符串盲目合并，将不同物理样品、不同合成批次、不同数据集或不同实验条件下的数值结果强行揉成一条结论，导致严重的科学失真。
3. **来源定位失效与伪造页码**：面向 JATS/XML/JSON 段落结构的双论文语料（本身无 PDF 页码），基础 Agent 常出现“第一篇的根 DOI/作者套给第二篇”“自建 `page 1` 谎称原 PDF 页码”“原文摘引被悄悄改写、无法逐字回溯”等问题。
4. **“嘴上图谱查询”而非真实可计算图谱**：基础 Agent 常把图谱查询当成普通问答直接生成一段文字，既无法返回真正的图谱子图与最短路径，也难以在关系无法确定时老实给出 `indeterminate` 边界证明。

因此，做一个**以原文为唯一事实、确定性脚本强制兜底、双轨对齐（可合并 + 禁合并）、真实代码执行图谱查询**的可复用 Agent Skill，能直接把“易幻觉的文本摘录”升级为“可核验、可计算、可增量演进的科研知识基础设施”。

---

## 二、好作品：怎么用、核心架构、输入输出与适用条件

### 1. 核心架构：双引擎 6 步确定性闭环

本 Skill 采用 **“纯 Python 标准库确定性工具链（负责隔离解析、对齐审计、逐字核验、图谱计算与契约打包）+ Agent（负责科学语义抽取与边界判断）”** 的分工模式：

| 步骤 | 执行工具 / 动作 | 核心能力与防错保障 |
|---|---|---|
| **Step 1** | `scripts/ingest_corpus.py` | 自动读取 `/input/case.json`、`task.md`、`corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml` 等；强制隔离各篇元数据；提取 JATS `paragraph_id` 索引与 XML 上下标/公式核对表（`xml_formula_check.json`）；识别同篇多格式重复文件；自动扫描缩写定义与潜在跨篇同名异义线索；超长论文自动输出高信息密度核心段落预览并支持 `--read-source` / `--search` 分块阅读。 |
| **Step 2** | Agent 按 `references/schema.md` 抽取 | 按 9 类受控实体 + 12 类有向受控关系抽取，严格标注 `epistemic_status`（`author_claim` / `cited_work` / `hypothesis` / `unverified_or_not_reported`）与 `condition_scope`，所有节点/边绑定逐字 `quote`。 |
| **Step 3** | `scripts/align_and_audit.py` | **双轨跨篇对齐审计**：安全合并同篇精确重复节点；同时审查 `merged_aliases`（概念级合并依据）与 `do_not_merge`（同名异义、不同物理样品/队列、不同模型/数据集实例、不同实验条件、跨篇结果冲突）；标出任何未经裁决的跨篇相似实体对；支持 `--base-kg` 增量更新并保留既有 `entity_id` 与输出 `incremental_changelog`。 |
| **Step 4** | `scripts/verify_grounding.py --strict` | **12 项确定性零幻觉核验**：检查 `source_id`/`paragraph_id` 合法性、原文逐字子串校验并自动回填精确 `char_span`；一旦发现编造/改写或错写段落 ID，立刻阻断并输出 `closest_sentence_in_paragraph` 与 `quote_actually_found_in` 助 Agent 1 轮秒修；硬拦截无 PDF 时的假页码、跨篇 DOI 污染、跨篇混合数值边与无证据节点/边。 |
| **Step 5** | `scripts/query_kg.py` | **真实可执行图谱查询引擎 + 多格式导出**：内置 6 种确定性图谱算子（`entity_neighborhood`、`path_search`、`cross_paper_compare`、`relation_filter`、`conflict_and_uncertainty`、`unanswerable_probe`），强制实际运行 ≥ 3 个查询并返回具体子图、支撑原文短引与 `indeterminate_or_missing` 边界；同步导出 `knowledge_graph.json`、`knowledge_graph.graphml`、`knowledge_graph.jsonld`、`kg_report.md`（含 Mermaid 可视化）。 |
| **Step 6** | `scripts/pack_result.py` | 动态读取 `/input/case.json` 的 `output_contract` 与 `case_id`，组装最终 `/app/output/result.json`（含诚实 `status`、`sources`、`knowledge_graph`、`alignment_and_conflicts`、`queries`、`grounding_verification`、`uncertainty_and_not_reported`、`change_records`、`artifacts`），检查任何未映射的自定义契约字段防止漏交。 |

### 2. 输入、输出与适用条件

- **适用输入**：单篇或双篇/多篇科研论文（原生优先支持 JATS/JSON 段落包 + `corpus-manifest.json` + publisher XML，同时兼容 Markdown/TXT 及可选 PDF 文本层降级）。
- **核心输出**（位于 `/app/output/`）：`result.json`、`knowledge_graph.json`、`knowledge_graph.graphml`、`knowledge_graph.jsonld`、`kg_report.md`。
- **明确限制与降级策略**（详见 `references/edge_cases.md`）：
  - 不推断缺失的图像像素、补充附件或外部原始临床/实验数据表，统一显式登记在 `uncertainty_and_not_reported`；
  - 对加密 PDF、扫描无文字层 PDF 或损坏文件诚实降级为 `status: "partial"` 或 `"refused"` 并指明人工接管位置；
  - 仅针对文献知识图谱构建/对齐/查询/增量更新触发，不干扰纯翻译、润色或参考文献排版任务。

### 3. 本地快速复现与自查命令

```bash
# 一键运行全链路 + 对抗性拦截 + 增量更新 + 提交包合规自测（15 项检查）
python3 scripts/self_test.py
```

最小双论文示意样例的完整分步调用方式详见 `examples/minimal_dual_paper_example/README.md`（所有样例数据均明确标注为示意示例，不冒充正式案例结果）。

---

## 三、好效果：与基础 Agent 失败模式的对照与可复现自测证据

> **诚实声明**：以下对比仅基于本仓库可独立复现的本地自测脚本（`scripts/self_test.py`）与机制级对照分析；正式 3 个隐藏固定案例的平台基准分与白板对比由评测平台在 Harbor 沙箱中独立运行产生，本文绝不编造任何基准测试分数。

### 1. 基础 Agent 常见失效模式 vs. 本 Skill 确定性增益对照

| 考察维度 | 无 Skill 基础 Agent 常见失败模式 | 加载本 Skill 后的确定性机制与实测保障 |
|---|---|---|
| **元数据与双篇边界** | 把根级 DOI/作者错误套用到第二篇论文，或把同篇 JSON + MD 当作两篇跨篇证据 | `ingest_corpus.py` 强制按 `corpus-manifest.json` 隔离元数据 + 5-gram Jaccard 重复格式折叠；`verify_grounding.py` 硬拦截 `CROSS_PAPER_DOI_POLLUTION` |
| **锚点真实性与页码合规** | 原文短引被悄悄改写、段落 ID 笔误、或在无 PDF 包中虚构 `page 1` | `verify_grounding.py --strict` 逐条做原文逐字子串匹配 + 自动回填 `char_span`；硬拦截 `QUOTE_NOT_VERBATIM` 与 `FABRICATED_PDF_PAGE`，并自动定位错写段落 ID |
| **跨篇对齐与防误合并** | 仅做字符串合并或完全漏合并，把同名异物（如 `PC`: Porous Carbon vs. Polycarbonate）或不同条件样品（`Cu-1`）混成一条结论 | `align_and_audit.py` 强制输出 `merged_aliases` + `do_not_merge` 双轨审计，自动检出跨篇同名异义缩写与未审计相似节点，阻断跨篇合并数值边（`CROSS_PAPER_MERGED_EMPIRICAL_EDGE`） |
| **作者实证 vs. 背景转述** | 将引言综述转述（`et al.` / `previous studies`）混标为作者实验发现 | 受控 `epistemic_status` 分类 + 引用线索自动审计警告（`POSSIBLE_CITED_WORK_AS_AUTHOR_CLAIM`） |
| **图谱查询真实性** | 用 LLM 自由文本回答冒充图谱查询，遇到无支撑关系时强行脑补结论 | `query_kg.py` 在内存有向多重图上确定性运行 6 类图谱算子，输出真实命中 `subgraph` 与证据，断链/不可比关系诚实返回 `status: "indeterminate"` |
| **执行稳定性与契约对齐** | 超长论文反复读原文耗尽请求预算，或漏掉 `case.json` 中要求的 `output_contract` 字段 | 一次性预索引 + 超长语料高信号核心段精选 + 早期落盘策略 + `pack_result.py` 动态契约字段映射与未映射告警 |

### 2. 可独立复现的本地自测实证（`python3 scripts/self_test.py`）

在本地 Python 3.13 环境实测运行 `python3 scripts/self_test.py`，全部 **15 / 15 项**自动化检查一次性通过：
- **正向全链路（Step 1–6）**：双篇示意论文 9 个实体、7 条有向边、2 项概念级合并、2 项显式禁合并冲突边界、4 条可执行查询（含 `q4_indeterminate_head_to_head` 返回 `indeterminate`），`evidence_grounding_pass_rate = 1.0`，GraphML/JSON-LD/JSON/Markdown 导出及 `output_contract` 字段校验全通过。
- **XML 公式核对**：从 `secondary-publisher.xml` 准确还原线性化上下标 `200 mA cm^{-2}` 与 `CO_{2}RR`。
- **5 项对抗性安全护栏全拦截（Guard A–E）**：非逐字改写引文、伪造 PDF 页码、跨篇 DOI 污染、跨篇合并数值边、以及错写 `paragraph_id` 精准反查真实段落，全部按预期退出码 `1` 拦截并输出可操作修复定位。
- **边缘与扩展能力全通过**：同篇 JSON+Markdown 重复格式折叠、`--base-kg` 增量更新保留既有规范 `entity_id`、`entity_neighborhood`/`path_search` 可达与断链查询、超长语料（>45,000 字符）核心段预览与检索、不可读加密 PDF 诚实降级为 `refused`、以及提交包纯 UTF-8 文本与大小限制校验（≤50 文件、≤2MB、无二进制与软链接）。
