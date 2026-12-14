# 作品提交说明：文献知识图谱构建 Skill（`literature-knowledge-graph` v2）

- **参赛赛题**：阅读15｜文献知识图谱构建（`product-arena-10-760d1a0b`）
- **核心交付入口**：`SKILL.md`（精简 101 行）+ 一键总控 `scripts/kg_studio.py`
- **依赖要求**：仅需 Python 3.9+ 标准库（离线运行、零外部 API Key；可选 PDF 解析工具仅在真实 PDF 输入时按需调用）
- **GitHub 公开仓库**：见根目录 `GITHUB_URL.txt`（`https://github.com/17-xvii/lit-kg-skill`）

---

## 一、好任务：解决什么真实科研痛点，为什么值得做？

跨论文科研文献整合（从两篇或多篇论文构建可核验的知识图谱）是科研人员和 AI 科研 Agent 的高频刚需，但直接让基础 Agent 裸跑时普遍存在五大顽疾：

1. **实体与关系幻觉**：凭先验常识补造原文中未出现的概念，或把句子中共现、引言转述（`et al.` / `previous studies`）与作者推测误标成作者直接证明的实验结论。
2. **跨篇误合并与实验条件混用**：不同论文常复用相同缩写或代号（如两篇分别将 `PC` 定义为 Porous Carbon 与 Polycarbonate，或各自命名实验样品 `Cu-1`），基础 Agent 极易盲目按字符串合并，将不同物理样品、不同模型实例或不同实验条件下的定量结果混成一条错误结论。
3. **来源串篇与伪造页码**：在 JATS/XML/JSON 段落包（本身无 PDF 页码）下，基础 Agent 常把第一篇的根 DOI/作者套到第二篇、把同篇 JSON+MD 误当作双篇跨篇证据、在无 PDF 场景下捏造 `page 1`，或悄悄改写原文摘引导致无法逐字回溯。
4. **“嘴上问答”冒充图谱查询**：遇到图谱查询要求时仅靠 LLM 自由文本回答，既不返回真实可计算的命中子图，也不愿在跨篇无法比较时诚实给出 `indeterminate` 边界证明。
5. **沙盒预算压力与超长脏数据失控**：真实开放获取双论文动辄 8 万–20 万字符、夹杂大量 Unicode 数学连字符/上下标 XML 与行政尾注噪声，若要求评测端 Agent 手工串跑多条命令，极易在 900s / 64 请求预算内迷路或停留在 `partial`。

---

## 二、好作品：v2 轻量两步闭环架构、输入输出与适用条件

### 1. 核心架构：一键总控 `kg_studio.py`（900s / 64 请求深度适配）

遵循 **“确定性脚本干苦力、硬红线代码兜底、决策权还给强模型”** 的设计理念，我们将全套 6 阶段能力浓缩为 **101 行精简 `SKILL.md` + `scripts/kg_studio.py` 两步闭环**：

```text
[T+0–60s]   命令 1: python3 scripts/kg_studio.py prep --input-dir /input --work-dir /app/work
            ├─ 元数据严格隔离（优先 corpus-manifest.json，防止根 DOI/作者串用到第二篇）
            ├─ 同篇多格式重复检测（5-gram Jaccard 折叠 JSON+MD 同源副本）
            ├─ 出版商 XML 上下标/公式还原并精确映射回真实 JATS paragraph_id（xml_formula_check.json）
            ├─ Schwartz–Hearst 精确缩写抽取（兼容单复合词化学/生物缩写）+ 停用词过滤 + 行政尾注降噪
            └─ 输出紧凑 ingest_brief.md（超长语料自动精选高信号核心段 + read 分页检索）与 kg_draft.template.json

[T+60–750s] Agent 专注科学语义抽取：编写 kg_draft.json（9类受控实体 / 12类有向关系 / 双轨对齐）与 queries_spec.json

[T+300s/780s] 命令 2: python3 scripts/kg_studio.py build --work-dir /app/work --out-dir /app/output --mode draft|final
            ├─ Step A (align_and_audit.py): 同篇精确去重 + 双轨跨篇审计（merged_aliases + do_not_merge）+ --base-kg 增量更新
            ├─ Step B (verify_grounding.py): 12 项零幻觉逐字核验（科学 Unicode 归一化 + char_span 自动回填 +
            │          假 PDF 页码拦截 + DOI 串篇拦截 + 跨篇数值边拦截 + 错写段落 ID 自动反查定位）
            ├─ Step C (query_kg.py): 真实内存图谱执行 >=3–4 条查询（6 类确定性算子：邻域/路径/跨篇对比/关系过滤/
            │          冲突边界/不可确定性探针），导出 JSON / GraphML / JSON-LD / Mermaid Markdown 报告
            └─ Step D (pack_result.py): 动态适配多形态 output_contract（含 JSON Schema 与状态枚举）并原子写入 result.json
```

- **早落盘防超时**：支持先以 `--mode draft`（T+300s 内）落盘诚实基础版（自动补齐 4 条拓扑查询），再根据紧凑 `actionable_fixes` 清单单轮定向修复并以 `--mode final` 原子替换发布 `READY_COMPLETE`。
- **明确适用边界与异常降级**（详见 `references/edge_cases.md`）：兼容双篇/多篇/单篇论文，原生适配 JATS/JSON/XML/Markdown 及可选 PDF 降级；对加密/无文字层扫描 PDF 或缺失文件诚实降级为 `partial` 或 `refused`；绝不推断缺失图像像素或补充附件数值。

### 2. 一键本地自查与最小示例

```bash
# 运行 18 项全链路、对抗性护栏、Unicode 容错、增量更新与提交包合规自测
python3 scripts/self_test.py
```

最小双论文示意示例（明确标明为合成示意，绝不冒充正式案例结果）与两步调用命令见 `examples/minimal_dual_paper_example/README.md` 及 `sample_output_preview.md`。

---

## 三、好效果：真实多学科论文排雷实证与对照分析

> **诚实声明**：以下数据全部来自本地可独立复现的自动化自测脚本（`scripts/self_test.py`）与本地 Europe PMC CC-BY 开放获取论文压测实录；正式 3 个隐藏固定案例的平台基准分与对照由 Harbor 评测沙箱独立运行生成，本文绝不编造任何基准测试分数。

### 1. 基础 Agent 常见失效模式 vs. 本 Skill 确定性护栏对照

| 评测关注点 | 无 Skill 基础 Agent 常见失误 | 本 Skill v2 确定性机制与拦截保障 |
|---|---|---|
| **元数据与双篇边界** | 把第一篇根 DOI/作者套给第二篇，或把同篇 JSON+MD 当跨篇双论文 | `ingest_corpus.py` 强制源级隔离 + 重复格式折叠；`verify_grounding.py` 硬拦截 `CROSS_PAPER_DOI_POLLUTION` |
| **逐字锚点与页码红线** | 改写原文摘引、错写段落 ID、在无 PDF 包里捏造 `page 1` | `verify_grounding.py` 科学 Unicode 规范化逐字匹配 + 回填 `char_span`；硬拦截 `QUOTE_NOT_VERBATIM` 与 `FABRICATED_PDF_PAGE`，错段自动反查真实 `paragraph_id` |
| **跨篇对齐与禁合并** | 字符串盲合并（把 `PC` 混为一谈、把不同条件 `Cu-1` 结果揉成一条） | `align_and_audit.py` 强制双轨 `merged_aliases` + `do_not_merge`，自动检出未审计相似节点并阻断跨篇合并数值边（`CROSS_PAPER_MERGED_EMPIRICAL_EDGE`） |
| **作者实证 vs. 文献转述** | 将综述转述（`et al.` / `previous studies`）误标为作者实验结论 | 受控 `epistemic_status` 分级 + 引用线索自动警告（`POSSIBLE_CITED_WORK_AS_AUTHOR_CLAIM`） |
| **真实图谱查询** | 用自由文本回答冒充图谱查询，对无证据关系强行下结论 | `query_kg.py` 在有向多重图上确定性运行 6 类算子返回真实子图与原文证据，断链/条件不可比关系诚实返回 `indeterminate` |
| **沙盒预算稳定性** | 手工串多条脚本易漏步、超长论文撑爆上下文或漏掉契约字段 | `kg_studio.py` 两步闭环（`prep` + `build`）+ 行政尾注降噪 + `draft` 早落盘 + 多形态 JSON Schema 契约自动适配与原子写入 |

### 2. 真实开放获取多学科论文压测与 v1 → v2 迭代实录

为了避免“只在合成样例上自嗨”，我们从 Europe PMC 抽取了 **4 篇真实 CC-BY 开放获取全文 JATS XML 论文**（材料催化组 `PMC13764414` + `PMC10745798` 共 78,052 字符 / 89 段；生物医学与 AI 组 `PMC13842557` + `PMC13804791` 共 192,531 字符 / 282 段）构造两套高仿真双论文压测集，直接暴露并修复了 5 个真实脏数据问题：

1. **假同名异物噪声清零**：v1 简单正则在真论文中产生了 11 条（材料组）和 14 条（生物组）假同名异物噪声；v2 升级为 **Schwartz–Hearst 精确缩写抽取（兼容单复合词如 `Polycarbonate -> PC`）+ 展开语义聚簇**后，两组真论文假噪声全部降至 **0**，同时在示例集上依然 100% 检出真实 `PC` 跨篇同名异义。
2. **停用词与行政尾注清零**：v1 共享词混入 `Figure`/`However`/`Consequently` 等停用词且高信号预览吸入 `Correspondence:`；v2 过滤停用词与行政尾注章节后，生物组 Top 共享词 100% 精准聚焦 `CRISPR`, `Cas9`, `RNA`, `DNA`, `Cas13`, `CRISPRi`, `RNP`, `LNPs`, `HCC`, `PD-1`, `AAV`，`ingest_brief.md` 稳控在 ~25 KB。
3. **38 / 38 条 XML 公式段精确回链**：将出版商 XML 中的 `<sub/sup/inline-formula>` 段落 100% 映射回 `corpus_index.json` 中的真实 JATS `paragraph_id`，杜绝误引用 `xml-pN`。
4. **科学 Unicode 符号逐字容错**：针对真论文中高频出现的 U+2010 连字符（`CRISPR‐Cas9`）、U+2212 负号、U+2032 撇号（`5′`）、`µ` vs `μ` 与细空格做保索引归一化，消除伪报错。
5. **真实双论文端到端全绿实跑**：在 78,052 字符材料催化双论文 `case_real_mat` 上，仅用 `kg_studio.py prep` + `build --mode final` 两步完成构建，实测输出 `stage: "READY_COMPLETE"`、`result_status: "completed"`、`evidence_grounding_pass_rate: 1.0`、`error_count: 0`、`warning_count: 0`，4 条真实查询与 5 份交付物一次生成。

### 3. 本地自动化回归（`python3 scripts/self_test.py`）

实测全部 **18 / 18 项**检查一次性通过（`ALL_PASSED`）：覆盖两步闭环（`draft` 早落盘 + `final` 原子发布）、XML 上下标还原、5 项对抗性安全拦截（非逐字引文、伪造 PDF 页码、跨篇 DOI 污染、跨篇合并数值边、错段自动反查）、科学 Unicode 匹配、JSON Schema 状态枚举适配、邻域/路径/断链查询、超长语料核心段预览、同篇重复格式折叠、`--base-kg` 增量更新 ID 保留、加密 PDF 诚实拒答，以及提交包纯 UTF-8 文本与大小限制核验。
