> **[ILLUSTRATIVE EXAMPLE OUTPUT ONLY — Generated from synthetic example inputs under `examples/minimal_dual_paper_example/input/`; NOT a formal competition case or prepared answer.]**

# Literature Knowledge Graph Report — `example_co2rr_dual_paper_demo`

> Two independent illustrative CO2RR papers evaluate distinct Cu-1 catalysts under incompatible electrolytes and cell architectures (0.1 M KHCO3 H-cell vs. 1.0 M KOH flow cell), while sharing the abbreviation 'PC' for completely different materials (Porous Carbon vs. Polycarbonate).

## 1. Grounded Sources (Metadata Isolated)
| source_id | role | DOI | Title | License | Location Scheme |
|---|---|---|---|---|---|
| `demo_primary` | primary | 10.0000/demo.primary.2025.001 | Pulsed Electrodeposited Copper on Porous Carbon for CO2 Electroreduction in Bicarbonate Electrolyte | CC-BY-4.0 | `jats_paragraph_id` |
| `demo_secondary` | secondary | 10.0000/demo.secondary.2025.002 | Oxide-Derived Copper Flow-Cell Catalysts and Polycarbonate Membrane Durability in Alkaline CO2RR | CC-BY-4.0 | `jats_paragraph_id` |

## 2. Entities (9)
| ID | Canonical Name | Type | Sources | Aliases | Primary Anchor |
|---|---|---|---|---|---|
| `ent_001` | Electrochemical CO2 Reduction Reaction | `Task` | demo_primary, demo_secondary | CO2RR | `demo_primary:p1-intro-1` |
| `ent_002` | Pulsed Electrodeposited Cu-1 (demo_primary) | `Material` | demo_primary | Cu-1 | `demo_primary:p1-meth-1` |
| `ent_003` | Porous Carbon | `Material` | demo_primary | PC | `demo_primary:p1-meth-1` |
| `ent_004` | Bare Copper Foil Baseline | `Material` | demo_primary | flat copper foils | `demo_primary:p1-res-1` |
| `ent_005` | Ethylene Faradaic Efficiency | `Metric` | demo_primary, demo_secondary | FE, ethylene FE | `demo_primary:p1-res-1` |
| `ent_006` | Oxide-Derived Cu-1 (demo_secondary) | `Material` | demo_secondary | Cu-1, oxide-derived Cu-1 | `demo_secondary:p2-meth-1` |
| `ent_007` | Polycarbonate | `Material` | demo_secondary | PC | `demo_secondary:p2-intro-1` |
| `ent_008` | Carbonate Salt Precipitation | `Concept` | demo_secondary |  | `demo_secondary:p2-res-1` |
| `ent_009` | Chen et al. Prior Finding on Flat Copper Foils | `Finding` | demo_primary |  | `demo_primary:p1-intro-1` |

## 3. Directed Evidence-Backed Relations (7)
| Edge | Source → Target | Relation | Epistemic | Condition Scope | Anchor |
|---|---|---|---|---|---|
| `edge_001` | Pulsed Electrodeposited Cu-1 (demo_primary) → Porous Carbon | `uses` | `author_claim` | demo_primary catalyst preparation | `demo_primary:p1-meth-1` |
| `edge_002` | Pulsed Electrodeposited Cu-1 (demo_primary) → Ethylene Faradaic Efficiency | `achieves_metric` | `author_claim` | H-cell, 0.1 M KHCO3 aqueous electrolyte, -1.0 V vs. RHE (demo_primary) | `demo_primary:p1-res-1` |
| `edge_003` | Pulsed Electrodeposited Cu-1 (demo_primary) → Bare Copper Foil Baseline | `outperforms` | `author_claim` | H-cell, 0.1 M KHCO3 aqueous electrolyte, -1.0 V vs. RHE (demo_primary) | `demo_primary:p1-res-1` |
| `edge_004` | Oxide-Derived Cu-1 (demo_secondary) → Ethylene Faradaic Efficiency | `achieves_metric` | `author_claim` | gas-diffusion flow cell, 1.0 M KOH electrolyte, 200 mA cm-2 (demo_secondary) | `demo_secondary:p2-res-1` |
| `edge_005` | Oxide-Derived Cu-1 (demo_secondary) → Electrochemical CO2 Reduction Reaction | `evaluates_on` | `author_claim` | gas-diffusion flow cell, 1.0 M KOH electrolyte, 200 mA cm-2 (demo_secondary) | `demo_secondary:p2-meth-1` |
| `edge_006` | Oxide-Derived Cu-1 (demo_secondary) → Carbonate Salt Precipitation | `reports_limitation` | `author_claim` | 1.0 M KOH flow-cell operation at 200 mA cm-2 (demo_secondary) | `demo_secondary:p2-res-1` |
| `edge_007` | Chen et al. Prior Finding on Flat Copper Foils → Bare Copper Foil Baseline | `supports` | `cited_work` | neutral media (background literature citation) | `demo_primary:p1-intro-1` |

## 4. Visual Graph Overview (Mermaid)

```mermaid
graph LR
  ent_001["Electrochemical CO2 Reduction Reaction (Task)"]
  ent_002["Pulsed Electrodeposited Cu-1 (demo_primary) (Material)"]
  ent_003["Porous Carbon (Material)"]
  ent_004["Bare Copper Foil Baseline (Material)"]
  ent_005["Ethylene Faradaic Efficiency (Metric)"]
  ent_006["Oxide-Derived Cu-1 (demo_secondary) (Material)"]
  ent_007["Polycarbonate (Material)"]
  ent_008["Carbonate Salt Precipitation (Concept)"]
  ent_009["Chen et al. Prior Finding on Flat Copper Foils (Finding)"]
  ent_002 -->|"uses"| ent_003
  ent_002 -->|"achieves_metric"| ent_005
  ent_002 -->|"outperforms"| ent_004
  ent_006 -->|"achieves_metric"| ent_005
  ent_006 -->|"evaluates_on"| ent_001
  ent_006 -->|"reports_limitation"| ent_008
  ent_009 -->|"supports"| ent_004
```

## 5. Dual-Track Cross-Paper Alignment & Non-Merge Audit
### 5.1 Permitted Concept-Level Merges (2)
- **`ent_001` Electrochemical CO2 Reduction Reaction** (aliases: ['CO2RR'], sources: ['demo_primary', 'demo_secondary']): demo_primary explicitly defines 'Electrochemical CO2 Reduction Reaction (CO2RR)' and demo_secondary refers to the same electrochemical task family 'CO2RR'.
- **`ent_005` Ethylene Faradaic Efficiency** (aliases: ['FE', 'ethylene FE'], sources: ['demo_primary', 'demo_secondary']): Both papers report ethylene Faradaic efficiency (FE) as a metric concept; individual quantitative measurements remain strictly separated on paper-scoped edges because electrolytes and reactor designs differ.

### 5.2 Explicit Do-Not-Merge / Conflict Boundaries (2)
- **`dnm_001` [homonym_different_referent]**: `ent_003` (Porous Carbon (PC)) ≠ `ent_007` (Polycarbonate (PC)) — The abbreviation 'PC' denotes Porous Carbon catalyst support in demo_primary, whereas 'PC' denotes Polycarbonate housing gaskets in demo_secondary; completely distinct materials.
- **`dnm_002` [distinct_physical_sample_or_cohort]**: `ent_002` (Pulsed Electrodeposited Cu-1 (demo_primary)) ≠ `ent_006` (Oxide-Derived Cu-1 (demo_secondary)) — Both papers label a copper catalyst specimen 'Cu-1', but demo_primary uses pulsed electrodeposition on Porous Carbon tested in an H-cell (0.1 M KHCO3), whereas demo_secondary uses thermally annealed oxide-derived copper tested in a 1.0 M KOH flow cell; neither physical specimens nor FE numbers can be merged.

## 6. Executed Graph Queries (4)
### q1_metric_cross_paper: What empirical Ethylene Faradaic Efficiency (FE) values and experimental conditions are reported across the two papers?
- Operator: `cross_paper_compare` | Status: **`answered`** | Matched: 3 nodes, 2 edges
- Answer: Compared 1 focus node(s) across 2 paper(s) (['demo_primary', 'demo_secondary']), retrieving 2 condition-scoped edge(s), 1 concept-level alias merge(s), and 1 non-mergeable boundary/conflict record(s).
- Key Supporting Evidence:
  - `demo_primary:p1-res-1`: "In 0.1 M KHCO3 at -1.0 V vs. RHE, Cu-1 achieved an ethylene Faradaic efficiency (FE) of 52.4%"
  - `demo_secondary:p2-res-1`: "Under 1.0 M KOH flow-cell operation at 200 mA cm-2, oxide-derived Cu-1 reached 68.1% ethylene FE"
  - `demo_primary:p1-meth-1`: "We prepared pulsed electrodeposited copper catalyst Cu-1 supported on Porous Carbon (PC)"
  - `demo_primary:p1-res-1`: "Cu-1 achieved an ethylene Faradaic efficiency (FE) of 52.4%"
  - `demo_secondary:p2-res-1`: "oxide-derived Cu-1 reached 68.1% ethylene FE"
  - `demo_secondary:p2-meth-1`: "An oxide-derived copper specimen labeled Cu-1 was synthesized by thermal annealing at 500 C in air"
- Indeterminate / Unestablished Boundaries:
  - Cross-paper numerical results and experimental findings are kept strictly separated by source_id and condition_scope; no direct head-to-head superiority is inferred across papers unless explicitly tested under identical conditions.
  - Non-mergeable boundary (distinct_physical_sample_or_cohort): Pulsed Electrodeposited Cu-1 (demo_primary) vs. Oxide-Derived Cu-1 (demo_secondary) — Both papers label a copper catalyst specimen 'Cu-1', but demo_primary uses pulsed electrodeposition on Porous Carbon tested in an H-cell (0.1 M KHCO3), whereas demo_secondary uses thermally annealed oxide-derived copper tested in a 1.0 M KOH flow cell; neither physical specimens nor FE numbers can be merged.

### q2_primary_outperforms: Which direct author-claimed empirical comparisons and metric achievements exist in the graph (excluding cited background)?
- Operator: `relation_filter` | Status: **`answered`** | Matched: 4 nodes, 3 edges
- Answer: Matched 3 grounded edge(s) across 4 node(s) for relation_types=['achieves_metric', 'outperforms'], epistemic_statuses=['author_claim'], source_ids=ALL.
- Key Supporting Evidence:
  - `demo_primary:p1-res-1`: "In 0.1 M KHCO3 at -1.0 V vs. RHE, Cu-1 achieved an ethylene Faradaic efficiency (FE) of 52.4%"
  - `demo_primary:p1-res-1`: "Cu-1 achieved an ethylene Faradaic efficiency (FE) of 52.4%, outperforming the bare copper foil baseline (21.0% FE)."
  - `demo_secondary:p2-res-1`: "Under 1.0 M KOH flow-cell operation at 200 mA cm-2, oxide-derived Cu-1 reached 68.1% ethylene FE"
  - `demo_primary:p1-meth-1`: "We prepared pulsed electrodeposited copper catalyst Cu-1 supported on Porous Carbon (PC)"
  - `demo_primary:p1-res-1`: "outperforming the bare copper foil baseline (21.0% FE)"
  - `demo_primary:p1-res-1`: "Cu-1 achieved an ethylene Faradaic efficiency (FE) of 52.4%"

### q3_conflicts_homonyms: What cross-paper homonyms, non-mergeable physical samples, limitations, and missing modalities were detected?
- Operator: `conflict_and_uncertainty` | Status: **`answered`** | Matched: 5 nodes, 1 edges
- Answer: Identified 1 contradiction/limitation edge(s), 2 do-not-merge boundary/conflict record(s), and 3 explicitly documented uncertainty/not-reported item(s).
- Key Supporting Evidence:
  - `demo_secondary:p2-res-1`: "whereas carbonate salt precipitation limited continuous operation to 12 hours."
  - `demo_primary:p1-meth-1`: "We prepared pulsed electrodeposited copper catalyst Cu-1 supported on Porous Carbon (PC)"
  - `demo_primary:p1-meth-1`: "supported on Porous Carbon (PC) and evaluated it in an H-cell"
  - `demo_secondary:p2-meth-1`: "An oxide-derived copper specimen labeled Cu-1 was synthesized by thermal annealing at 500 C in air"
  - `demo_secondary:p2-intro-1`: "chemically resistant Polycarbonate (PC) housing gaskets"
  - `demo_primary:p1-meth-1`: "supported on Porous Carbon (PC)"
- Indeterminate / Unestablished Boundaries:
  - Direct head-to-head superiority between demo_primary Cu-1 (52.4% FE in 0.1 M KHCO3 H-cell) and demo_secondary Cu-1 (68.1% FE in 1.0 M KOH flow cell) cannot be established because electrolyte, cell type, and operating mode differ.
  - demo_primary references Figure 2 (high-resolution morphology) and Supplementary Table S1 (stability logs), neither of which is included in the text bundle; no morphology dimensions or stability durations are inferred for demo_primary.
  - Linearized '200 mA cm-2' and 'CO2RR' in secondary-material.json were cross-checked against secondary-publisher.xml confirming '200 mA cm^{-2}' and 'CO_{2}RR'.

### q4_indeterminate_head_to_head: Does the corpus establish that Oxide-Derived Cu-1 (demo_secondary) outperforms Pulsed Electrodeposited Cu-1 (demo_primary) under identical conditions?
- Operator: `unanswerable_probe` | Status: **`indeterminate`** | Matched: 2 nodes, 0 edges
- Answer: Indeterminate: No direct grounded 'outperforms' edge links 'Oxide-Derived Cu-1 (demo_secondary)' and 'Pulsed Electrodeposited Cu-1 (demo_primary)' in the corpus. The two Cu-1 samples were evaluated in incompatible cells and electrolytes (0.1 M KHCO3 H-cell vs. 1.0 M KOH flow cell); head-to-head superiority is indeterminate.
- Key Supporting Evidence:
  - `demo_primary:p1-meth-1`: "We prepared pulsed electrodeposited copper catalyst Cu-1 supported on Porous Carbon (PC)"
  - `demo_secondary:p2-meth-1`: "An oxide-derived copper specimen labeled Cu-1 was synthesized by thermal annealing at 500 C in air"
- Indeterminate / Unestablished Boundaries:
  - Indeterminate: No direct grounded 'outperforms' edge links 'Oxide-Derived Cu-1 (demo_secondary)' and 'Pulsed Electrodeposited Cu-1 (demo_primary)' in the corpus. The two Cu-1 samples were evaluated in incompatible cells and electrolytes (0.1 M KHCO3 H-cell vs. 1.0 M KOH flow cell); head-to-head superiority is indeterminate.

## 7. Uncertainty, Missing Modalities & Not-Reported Items
- **[cross_paper_incomparability]** Direct head-to-head superiority between demo_primary Cu-1 (52.4% FE in 0.1 M KHCO3 H-cell) and demo_secondary Cu-1 (68.1% FE in 1.0 M KOH flow cell) cannot be established because electrolyte, cell type, and operating mode differ.
- **[missing_modality]** demo_primary references Figure 2 (high-resolution morphology) and Supplementary Table S1 (stability logs), neither of which is included in the text bundle; no morphology dimensions or stability durations are inferred for demo_primary.
- **[xml_formula_note]** Linearized '200 mA cm-2' and 'CO2RR' in secondary-material.json were cross-checked against secondary-publisher.xml confirming '200 mA cm^{-2}' and 'CO_{2}RR'.
