---
name: literature-knowledge-graph
description: "Build verifiable, evidence-grounded, queryable knowledge graphs from one or multiple scientific papers (JATS/JSON/XML/Markdown/PDF). Use when: extracting entities and directed relations, performing dual-track cross-paper alignment (concept alias merging + explicit do-not-merge conflict boundaries), verifying verbatim paragraph provenance, executing multi-hop/cross-paper graph queries, or incrementally updating a literature KG. NOT for: full-paper translation, prose polishing, LaTeX debugging, or bibliography formatting without graph construction."
---

# Literature Knowledge Graph Skill (`kg_studio`)

Build a **zero-hallucination, evidence-anchored, executable knowledge graph** from `/input` and atomically publish all contract-aligned deliverables to `/app/output`. All scripts use **Python 3 standard library only** (offline, zero external API keys).

Locate the Skill directory once:
```bash
SKILL_DIR="/skills/weekly-skill"; [ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(pwd)"
```

## Non-Negotiable Grounding & Scientific Red Lines

1. **Actual files are the sole truth**: Never fabricate facts or numbers from misleading domain labels or memory.
2. **Strict per-paper metadata isolation**: Primary root DOI/title/authors belong **only** to the primary paper; never copy onto secondary papers. Duplicate file formats of one paper (e.g., JSON + MD) are NOT cross-paper evidence.
3. **Exact verbatim anchors; NO fake PDF pages**: Every node, edge, and alignment record MUST bind `source_id`, `paragraph_id`, and a **verbatim substring** `quote` from that paragraph. When `has_pdf_page_numbers` is `false`, **NEVER** invent synthetic `page 1` / `p. 1` PDF page numbers.
4. **Epistemic separation**: Distinguish direct empirical results (`author_claim`) from prior-literature citations (`cited_work`) and speculation (`hypothesis`). Mere co-occurrence is NOT a relation.
5. **Dual-track cross-paper alignment**: Populate **both** `alignment.merged_aliases` (concept-level equivalence with rationale + evidence) and `alignment.do_not_merge` (homonyms, distinct physical samples/cohorts, distinct model/dataset instances, incompatible conditions, conflicting findings). Never merge quantitative results from different papers/conditions into one edge.
6. **Honest modality boundaries**: Never infer numbers solely in missing figure pixels, supplementary attachments, or external tables; record them explicitly in `uncertainty_and_not_reported`. Check `xml_formula_check.json` for linearized subscripts/superscripts (`matched_paragraph_id` maps XML back to real `paragraph_id`).

---

## Two-Command Closed Loop (900s / 64-Request Budget Pacing)

| Phase | Target Budget | Action |
|---|---|---|
| **1. Prep** | T+0–60s (1–2 calls) | Run `kg_studio.py prep`; read `/input/task.md` & `/app/work/ingest_brief.md` |
| **2. First Verified Draft** | T+60–300s (2–4 calls) | Write `/app/work/kg_draft.json`; run `kg_studio.py build --mode draft` (early safe deliverable!) |
| **3. Scientific Refinement** | T+300–750s (3–8 calls) | Resolve every item in `actionable_fixes`, add rich cross-paper queries in `/app/work/queries_spec.json` |
| **4. Atomic Final Publish** | T+750–900s (1–2 calls) | Run `kg_studio.py build --mode final` until `stage == "READY_COMPLETE"` (exit code 0) |

### Command 1 — Prep Corpus, Isolate Metadata & Build Starter Template

```bash
python3 "$SKILL_DIR/scripts/kg_studio.py" prep --input-dir /input --work-dir /app/work
```

Read `/input/task.md`, `/app/work/ingest_brief.md`, and `/app/work/kg_draft.template.json` (plus `/app/work/xml_formula_check.json` if non-empty). For long corpora (>45k chars), inspect sections cleanly without overflowing context:

```bash
python3 "$SKILL_DIR/scripts/kg_studio.py" read --work-dir /app/work --source <source_id> --start 0 --limit 25
python3 "$SKILL_DIR/scripts/kg_studio.py" read --work-dir /app/work --search "<keyword>"
```

### Author `/app/work/kg_draft.json` & `/app/work/queries_spec.json`

Follow `$SKILL_DIR/references/schema.md` for controlled entity types (`Researcher`, `Material`, `Method`, `Task`, `Dataset`, `Metric`, `Condition`, `Finding`, `Concept`), directed relations (`uses`, `evaluates_on`, `measured_by`, `achieves_metric`, `compares_with`, `outperforms`, `supports`, `contradicts`, `modifies_or_controls`, `part_of`, `derived_from`, `reports_limitation`), and dual-track `alignment` (`merged_aliases` + `do_not_merge`).

For `/app/work/queries_spec.json`, author **4–5 real queries** covering:
- `entity_neighborhood` or `path_search` (core evidence chains);
- `cross_paper_compare` (shared concepts with separated per-paper conditions);
- `relation_filter` (`author_claim` empirical results excluding `cited_work`);
- `conflict_and_uncertainty` and/or `unanswerable_probe` (explicitly proving at least one `indeterminate` boundary).
*(If `queries_spec.json` is omitted during early draft, `build` auto-runs 4 topology-grounded queries.)*

### Command 2 — Align, Verify Grounding, Execute Queries & Atomically Pack

Save early baseline first (`--mode draft`), fix any reported `actionable_fixes` (grounding errors print `quote_actually_found_in` or `closest_sentence_in_paragraph`), then publish final:

```bash
python3 "$SKILL_DIR/scripts/kg_studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --mode final
```

Optional flags: `--base-kg <existing_kg.json>` (incremental update preserving canonical IDs), `--extra-fields /app/work/extra_fields.json` (only if `unmapped_contract_fields` is non-empty).

## Output Deliverables (`/app/output/`)

- `result.json` — Contract-aligned primary result (`case_id`, honest `status`, `sources`, `knowledge_graph`, `alignment_and_conflicts`, `queries`, `grounding_verification`, `uncertainty_and_not_reported`, `change_records`, `artifacts`).
- `knowledge_graph.json`, `knowledge_graph.graphml`, `knowledge_graph.jsonld`, `kg_report.md` (with Mermaid subgraph & query evidence).

## References & Exception Playbook

- `$SKILL_DIR/references/schema.md` — Controlled taxonomy, JSON shapes, and dual-track alignment rules.
- `$SKILL_DIR/references/edge_cases.md` — Missing/encrypted/scanned PDF degradation, single-paper fallback, conflicts, and empty queries.
- `$SKILL_DIR/examples/minimal_dual_paper_example/` — Clearly labeled illustrative example (not a formal case).
