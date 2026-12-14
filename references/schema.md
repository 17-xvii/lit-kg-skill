# Literature Knowledge Graph Schema & Controlled Taxonomy

This document defines the canonical data contract used inside `/app/work/kg_draft.json`, `/app/work/kg_aligned.json`, and `/app/output/knowledge_graph.json`.

## 1. Entity Types (`entity_type`)

Use only the controlled entity types below unless the case `task.md` explicitly mandates extra domain-specific types:

| `entity_type` | Description | Examples |
|---|---|---|
| `Researcher` | Named authors, research groups, or organizations explicitly appearing in the text | `Smith et al.`, `DeepMind` |
| `Material` | Physical materials, compounds, biological samples, catalysts, alloys, reagents, specimens | `LiFePO4`, `perovskite film (batch A)` |
| `Method` | Algorithms, experimental protocols, architectures, models, fabrication or synthesis procedures | `Graph Attention Network`, `sol-gel synthesis` |
| `Task` | Scientific problem, benchmark task, prediction target, clinical endpoint, or application | `molecular property prediction`, `CO2 reduction` |
| `Dataset` | Named datasets, corpora, cohorts, databases, or benchmark suites | `QM9`, `MIMIC-IV` |
| `Metric` | Quantitative evaluation metrics, physical observables, or statistical measures | `MAE`, `F1-score`, `Faradaic efficiency` |
| `Condition` | Experimental/computational settings, hyperparameters, temperatures, dosages, hardware budgets | `T = 300 K`, `learning rate 1e-4`, `pH 7.2` |
| `Finding` | Atomic empirical finding, scientific claim, or experimental conclusion bound to scope | `Method X reduces MAE by 12% on Dataset Y` |
| `Concept` | Core domain phenomenon, mechanism, theoretical construct, or biological/physical entity | `band gap narrowing`, `oxidative stress` |

## 2. Relation Types (`relation_type`)

All edges are **directed** (`source_entity_id` -> `target_entity_id`). Never encode mere co-occurrence as an empirical relation.

| `relation_type` | Direction Semantics | Condition Scope Required? |
|---|---|---|
| `uses` | Study/Method uses a Material, Dataset, or sub-Method | Recommended |
| `evaluates_on` | Method is evaluated on a Task or Dataset | Required |
| `measured_by` | Task/Method/Material performance is measured by a Metric | Required |
| `achieves_metric` | Method/Material achieves a reported value on a Metric (store exact value/unit in `quantitative_value`) | **Mandatory** |
| `compares_with` | Method/Material A is directly compared against baseline B in the same study | **Mandatory** |
| `outperforms` | Method/Material A empirically outperforms B under stated conditions | **Mandatory** |
| `supports` | Evidence/Finding A empirically supports Claim/Concept B | Recommended |
| `contradicts` | Finding/Method A directly conflicts with Finding/Claim B | **Mandatory** |
| `modifies_or_controls` | Condition/Method alters, regulates, catalyzes, or inhibits target Material/Concept | Recommended |
| `part_of` | Component/sub-method/sub-sample is part of a parent system | Optional |
| `derived_from` | Material/Model/Dataset is derived from, trained on, or adapted from another | Recommended |
| `reports_limitation` | Study/Method explicitly reports a limitation, failure mode, or boundary condition | Recommended |

## 3. Epistemic Status (`epistemic_status`)

Every entity mention and every edge MUST distinguish author-proven results from cited background or speculation:

- `author_claim`: Direct empirical result, protocol, or primary finding established by the paper's own authors in that paper.
- `cited_work`: Statement attributed to prior literature / background review (`et al.`, `previous work`, `prior studies`, inline citation markers).
- `hypothesis`: Speculative explanation, proposed mechanism, or future direction explicitly hedged by authors (`may`, `might`, `suggests`, `hypothesize`).
- `unverified_or_not_reported`: Mentioned without supporting value/proof or explicitly flagged as absent from the provided materials.

## 4. Evidence Strength (`evidence_strength`)

- `direct_empirical`: Directly backed by reported experimental/computational results or explicit protocol in the paper.
- `explicit_definition`: Explicitly defined term, alias, abbreviation, or structural membership in the paper.
- `secondary_citation`: Quoted from literature review / cited external paper (not directly proved in this paper).
- `speculative_or_hedged`: Qualified or tentative statement by authors.

## 5. Mandatory Evidence Anchor Format

Every substantive node and every edge MUST include an `evidence` array with >= 1 item:

```json
{
  "source_id": "primary",
  "paragraph_id": "sec2-p3",
  "location_type": "jats_paragraph_id",
  "quote": "exact verbatim substring copied directly from the indexed paragraph text",
  "evidence_strength": "direct_empirical"
}
```

### Hard Anchor Rules
1. `source_id` MUST match an exact `source_id` in `/app/work/corpus_index.json` (never invent or conflate doc1 with doc2).
2. `paragraph_id` MUST match an exact `paragraph_id` in that document's index.
3. `quote` MUST be a **verbatim substring** from that exact paragraph (recommended 25–240 characters; no silent paraphrasing or ellipsis inside the substring).
4. `location_type` MUST reflect the real source locator (`jats_paragraph_id`, `section_paragraph`, `xml_paragraph_id`, `markdown_paragraph`, or `pdf_page` **ONLY** when a real PDF input with actual pages was provided). **NEVER invent `page 1` as a PDF page when no PDF exists.**

## 6. Dual-Track Cross-Paper Alignment Contract

When two or more independent papers are present, the graph MUST contain an `alignment` object with BOTH tracks:

### Track A: `merged_aliases` (Permitted Concept-Level Alignment)
Only merge names into one canonical concept node when:
- They share the same `entity_type`, AND
- There is explicit textual evidence of equivalence (e.g., abbreviation definition `Full Term (ABBR)`, standard chemical/method synonym, capitalization/hyphen variant), AND
- Merging operates at the **concept/method family level** without conflating distinct physical specimens, trained model checkpoints, datasets, or experimental conditions (paper-specific instances and results remain scoped on their edges or instance nodes).

Required fields per record:
```json
{
  "canonical_entity_id": "ent_001",
  "canonical_name": "Graph Attention Network",
  "aliases": ["GAT", "graph attention networks"],
  "sources_covered": ["primary", "secondary"],
  "merge_type": "abbreviation_and_case_normalization",
  "merge_rationale": "Primary defines 'Graph Attention Network (GAT)' in sec1-p2; secondary uses 'GAT' referring to the same generic architecture family in sec2-p1. Paper-specific model checkpoints and benchmark numbers remain separated on condition-scoped edges.",
  "evidence": [
    {"source_id": "primary", "paragraph_id": "sec1-p2", "location_type": "jats_paragraph_id", "quote": "..."},
    {"source_id": "secondary", "paragraph_id": "sec2-p1", "location_type": "jats_paragraph_id", "quote": "..."}
  ]
}
```

### Track B: `do_not_merge` (Mandatory Non-Merge & Conflict Audit)
Explicitly record every cross-paper or intra-paper candidate pair that **MUST NOT** be merged:

Allowed `reason_code` values:
- `homonym_different_referent`: Same surface string/abbreviation refers to different concepts across papers.
- `distinct_physical_sample_or_cohort`: Same generic material/sample term refers to different physical specimens, synthesis batches, or patient cohorts.
- `distinct_model_or_dataset_instance`: Same generic method/dataset family refers to different versions, splits, architectures, or trained instances.
- `distinct_experimental_condition`: Same metric or protocol evaluated under incompatible temperatures, dosages, baselines, or settings.
- `cross_paper_finding_conflict`: Two papers report conflicting directions, magnitudes, or conclusions that must remain separate rather than averaged/merged.

Required fields per record:
```json
{
  "conflict_id": "dnm_001",
  "entity_a_id": "ent_010",
  "entity_a_name": "Sample S1 (primary)",
  "entity_b_id": "ent_024",
  "entity_b_name": "Sample S1 (secondary)",
  "reason_code": "distinct_physical_sample_or_cohort",
  "rationale": "Both papers label a specimen 'S1', but primary synthesizes S1 at 600 C in Ar while secondary prepares S1 hydrothermally at 180 C; physical samples and measured properties cannot be merged.",
  "evidence": [
    {"source_id": "primary", "paragraph_id": "sec2-p1", "location_type": "jats_paragraph_id", "quote": "..."},
    {"source_id": "secondary", "paragraph_id": "sec2-p4", "location_type": "jats_paragraph_id", "quote": "..."}
  ]
}
```

## 7. Draft Input Format for `scripts/align_and_audit.py`

Write `/app/work/kg_draft.json` using this top-level shape:

```json
{
  "case_id": "<exact case_id from case_brief.json>",
  "domain_summary": "<1-2 sentence factual summary grounded in actual files>",
  "nodes": [
    {
      "entity_id": "ent_001",
      "canonical_name": "...",
      "entity_type": "Method",
      "aliases": ["..."],
      "sources_present": ["primary"],
      "epistemic_status": "author_claim",
      "attributes": {"scope": "..."},
      "evidence": [
        {
          "source_id": "primary",
          "paragraph_id": "sec1-p2",
          "location_type": "jats_paragraph_id",
          "quote": "...",
          "evidence_strength": "direct_empirical"
        }
      ]
    }
  ],
  "edges": [
    {
      "edge_id": "edge_001",
      "source_entity_id": "ent_001",
      "target_entity_id": "ent_002",
      "relation_type": "evaluates_on",
      "epistemic_status": "author_claim",
      "condition_scope": "explicit conditions from text (or 'not_reported_in_text')",
      "quantitative_value": null,
      "evidence": [
        {
          "source_id": "primary",
          "paragraph_id": "sec3-p1",
          "location_type": "jats_paragraph_id",
          "quote": "...",
          "evidence_strength": "direct_empirical"
        }
      ]
    }
  ],
  "alignment": {
    "merged_aliases": [],
    "do_not_merge": []
  },
  "uncertainty_and_not_reported": [
    {
      "item_id": "unc_001",
      "category": "missing_modality|not_reported_parameter|source_internal_conflict|cross_paper_incomparability|xml_formula_note",
      "description": "...",
      "affected_sources": ["primary", "secondary"],
      "evidence": []
    }
  ]
}
```
