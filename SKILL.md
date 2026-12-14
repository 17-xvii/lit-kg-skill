---
name: literature-knowledge-graph
description: Build verifiable, evidence-grounded, queryable knowledge graphs from one or multiple scientific papers (JSON/JATS/XML/Markdown/PDF). Use when extracting scientific entities and directed relations, performing dual-track cross-paper entity alignment (concept-level alias merging plus explicit do-not-merge conflict boundaries), verifying verbatim paragraph-level provenance, running executable multi-hop/cross-paper graph queries, or incrementally updating a literature KG. Do not trigger for pure prose translation, stylistic polishing, or bibliography citation formatting without graph construction.
---

# Literature Knowledge Graph Builder (Grounded & Dual-Track Audited)

Build a **zero-hallucination, evidence-anchored, executable knowledge graph** from fixed scientific papers under `/input`, outputting verified structured deliverables under `/app/output`.

## Core Invariants (Never Violate)

1. **Actual files are the sole ground truth**: Never invent entities, numbers, or domain facts from misleading metadata labels or prior memory.
2. **Strict metadata isolation**: In multi-paper inputs (`corpus-manifest.json`, `primary-material.json`, `secondary-material.json`), root DOI/title/authors belong **only** to the primary paper—never copy them onto secondary papers. Two formats of the same paper (e.g., JSON + Markdown) do **not** count as cross-paper evidence.
3. **Exact verbatim anchors & no fabricated PDF pages**: Every substantive node, edge, and alignment record MUST bind `source_id`, `paragraph_id`, and a **verbatim substring** `quote` from that exact paragraph. When `has_pdf_page_numbers` is `false` (JATS/JSON/XML/Markdown inputs), **NEVER** invent synthetic `page 1` / `p. 1` PDF page numbers.
4. **Epistemic separation**: Distinguish direct empirical findings (`author_claim`) from background literature citations (`cited_work`) and hedged speculation (`hypothesis`). Mere co-occurrence in a sentence is NOT a relation.
5. **Dual-track cross-paper alignment**: Record **both** (a) `merged_aliases` (concept-level equivalence with rationale and evidence) and (b) `do_not_merge` (homonyms, distinct physical samples/cohorts, distinct model/dataset instances, incompatible experimental conditions, and cross-paper finding conflicts). Never fuse empirical numerical results from different papers/conditions into one edge.
6. **Executable queries & honest boundaries**: Run **>= 3 real graph queries** via `scripts/query_kg.py` returning concrete subgraphs, supporting evidence, and explicit `indeterminate_or_missing` items. Explicitly state missing modalities (no figure pixels, no supplementary attachments, no raw external tables, linearized formulas checked via XML) rather than guessing unprovided values.
7. **Save early, verify deterministically**: Persist an honest verified baseline under `/app/output` early (within ~12 turns / well inside the 64-request, 900s budget), then refine iteratively.

---

## Script Path Resolution

Locate the installed Skill directory once at the start of execution:

```bash
if [ -d "/skills/weekly-skill/scripts" ]; then
  SKILL_DIR="/skills/weekly-skill"
else
  SKILL_DIR="$(pwd)"
fi
```

All scripts use **Python 3 standard library only** (no `pip install` needed). Optional PDF tools are invoked automatically only when real PDF inputs exist.

---

## 6-Step Execution Workflow

### Step 1 — Ingest Corpus, Isolate Metadata & Inspect Contract

Run the deterministic ingest script first (do NOT read huge raw files manually line-by-line):

```bash
python3 "$SKILL_DIR/scripts/ingest_corpus.py" --input-dir /input --work-dir /app/work
```

Immediately read:
1. `/input/task.md` (exact case instructions and query prompts, if any)
2. `/app/work/case_brief.json` (`case_id`, `output_contract` required fields, isolated per-paper metadata, `has_pdf_page_numbers`, `modality_limits`, `parse_errors`)
3. `/app/work/ingest_brief.md` (indexed paragraphs with `[source_id | paragraph_id | section]`, abbreviations, homonym alerts, shared terms)
4. `/app/work/xml_formula_check.json` (if non-empty, inspect before copying chemical/math symbols so subscripts/superscripts are accurate)

If the corpus exceeds 45,000 characters, read sections cleanly in chunks without overflowing context:

```bash
python3 "$SKILL_DIR/scripts/ingest_corpus.py" --work-dir /app/work --read-source <source_id> --start 0 --limit 25
python3 "$SKILL_DIR/scripts/ingest_corpus.py" --work-dir /app/work --search "<keyword>"
```

### Step 2 — Extract Grounded Entities, Relations & Dual-Track Alignment

Read `$SKILL_DIR/references/schema.md` for the exact JSON schema and controlled taxonomy (`Researcher`, `Material`, `Method`, `Task`, `Dataset`, `Metric`, `Condition`, `Finding`, `Concept`; directed relations `uses`, `evaluates_on`, `measured_by`, `achieves_metric`, `compares_with`, `outperforms`, `supports`, `contradicts`, `modifies_or_controls`, `part_of`, `derived_from`, `reports_limitation`).

Write `/app/work/kg_draft.json` covering **all independent papers** in `/app/work/corpus_index.json`:
- Copy every `quote` **character-for-character verbatim** from the indexed paragraph text (25–240 chars, no ellipses inside the quote).
- Keep `condition_scope` explicit and non-empty on every `achieves_metric`, `outperforms`, `compares_with`, and `contradicts` edge.
- Separate empirical edges by paper (`source_id`) so quantitative results from different studies are never merged into one edge.
- Populate **both** `alignment.merged_aliases` (concept-level alias/abbreviation merges with rationale + evidence) and `alignment.do_not_merge` (homonyms, distinct physical samples/cohorts, distinct model/dataset instances, distinct conditions, conflicting findings).
- Populate `uncertainty_and_not_reported` with source-internal conflicts, unreported parameters, missing figure pixels/supplementary files, and XML formula verification notes.

### Step 3 — Run Dual-Track Alignment & Conflict Audit

```bash
python3 "$SKILL_DIR/scripts/align_and_audit.py" \
  --draft /app/work/kg_draft.json \
  --index /app/work/corpus_index.json \
  --clues /app/work/clues.json \
  --out /app/work/kg_aligned.json \
  --audit-out /app/work/alignment_audit.json
```

*(For incremental updates adding a new paper to an existing graph, pass `--base-kg /path/to/existing_kg.json` to preserve existing `entity_id`s and emit `incremental_changelog`.)*

Inspect `/app/work/alignment_audit.json`:
- Resolve every item in `multi_source_nodes_missing_merge_record` (add rationale to `merged_aliases`) and `unaudited_cross_paper_candidates` (either justify concept-level merge or explicitly add to `do_not_merge`).
- Check `homonym_clues_to_verify` and `condition_isolation_warnings`.

### Step 4 — Deterministic Verbatim Grounding & Policy Verification Loop

```bash
python3 "$SKILL_DIR/scripts/verify_grounding.py" \
  --kg /app/work/kg_aligned.json \
  --index /app/work/corpus_index.json \
  --verified-out /app/work/kg_verified.json \
  --report-out /app/work/grounding_report.json \
  --strict
```

This script verifies all 12 hard rules (exact `source_id`/`paragraph_id`, verbatim `quote` with automatic `char_span` backfill, anti-fake-PDF-page guard, DOI isolation, controlled taxonomy, dangling edges, epistemic citation-cue check, multi-paper coverage).
- **If `error_count > 0`**: Read `/app/work/grounding_report.json` (each `QUOTE_NOT_VERBATIM` error prints `closest_sentence_in_paragraph`), fix `/app/work/kg_draft.json`, and re-run Steps 3–4 until `passed == true` (`error_count == 0`, `evidence_grounding_pass_rate == 1.0`).
- **Save an early baseline** right after the first clean pass so `/app/output/result.json` always exists even if later refinements run close to budget.

### Step 5 — Execute >= 3 Real Graph Queries & Export Multi-Format Graph

Author `/app/work/queries_spec.json` with **4–5 concrete scientific queries** grounded in the case (always prioritize any query explicitly requested in `/input/task.md` or `case.json`):
1. **`entity_neighborhood` or `path_search`**: Trace key method/material/task/metric evidence chains.
2. **`cross_paper_compare`**: Compare both papers on shared concepts while separating per-paper conditions and non-mergeable instances.
3. **`relation_filter`**: Extract direct `author_claim` empirical findings/comparisons (excluding `cited_work` background).
4. **`conflict_and_uncertainty` and/or `unanswerable_probe`**: Surface contradictions, `do_not_merge` objects, and at least one relationship that is genuinely **`indeterminate`** from the provided corpus.

Execute the real graph engine and export artifacts:

```bash
python3 "$SKILL_DIR/scripts/query_kg.py" \
  --kg /app/work/kg_verified.json \
  --queries-spec /app/work/queries_spec.json \
  --out-dir /app/output \
  --queries-out /app/work/query_results.json
```

*(For rapid draft fallback, omit `--queries-spec` to auto-run 4 deterministic topology-driven queries.)*

Artifacts generated under `/app/output/`:
- `knowledge_graph.json` (verified property graph with `char_span` provenance)
- `knowledge_graph.graphml` (Gephi/Cytoscape/NetworkX compatible)
- `knowledge_graph.jsonld` (semantic JSON-LD)
- `kg_report.md` (human-readable report with Mermaid subgraph visualization, alignment audit tables, and query proofs)

### Step 6 — Pack Contract-Aligned `/app/output/result.json` & Final Audit

```bash
python3 "$SKILL_DIR/scripts/pack_result.py" \
  --brief /app/work/case_brief.json \
  --kg /app/work/kg_verified.json \
  --grounding /app/work/grounding_report.json \
  --alignment-audit /app/work/alignment_audit.json \
  --queries /app/work/query_results.json \
  --out-dir /app/output \
  --mode final
```

Check the printed JSON summary:
- Confirm `status == "completed"`, `grounding_passed == true`, `queries >= 3`, and `unmapped_contract_fields == []`.
- If `unmapped_contract_fields` is non-empty (meaning `/input/case.json` requires a bespoke top-level field name), write `/app/work/extra_fields.json` with honest, grounded values for those exact keys and re-run `pack_result.py --extra-fields /app/work/extra_fields.json --mode final`.

---

## Exception & Boundary Handling

Consult `$SKILL_DIR/references/edge_cases.md` whenever encountering:
- Missing/corrupted/encrypted/scanned PDF inputs (degrade honestly to `status: "partial"` or `"refused"` with exact failing paths).
- Single-paper input or duplicate multi-format files (never fabricate cross-paper evidence).
- Conflicting claims within a single paper or across papers (preserve both edges + record conflict explicitly).
- Queries with zero hits (return `status: "indeterminate"` with empty subgraph and clear rationale).

## Supporting Resources

- `references/schema.md` — Controlled entity/relation taxonomy, anchor schema, dual-track alignment rules, and draft JSON contract.
- `references/edge_cases.md` — Playbook for missing modalities, metadata pollution, homonyms, unparseable files, and budget safety.
- `examples/` — Minimal clearly-labeled dual-paper illustrative example (`input_example/`, `expected_workflow.md`, `sample_output_preview.json`) for verifying installation and interfaces (NOT formal competition cases or prepared answers).
