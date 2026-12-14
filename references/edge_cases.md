# Edge Cases, Failure Modes & Honest Degradation Playbook

This playbook governs how the Literature Knowledge Graph Skill handles incomplete, noisy, conflicting, or non-standard inputs without fabricating facts.

## 1. Input & Metadata Anomalies

| Scenario | Detection Signal | Required Action |
|---|---|---|
| **Root metadata belongs only to primary paper** | `corpus-manifest.json` lists two papers while root `case.json` has one DOI/title/authors | Isolate metadata per `source_id`. Never copy primary's DOI/title/authors onto secondary. Record isolation in `change_records`. |
| **Same paper in multiple formats (JSON + MD)** | Identical DOI, title, or >= 85% text Jaccard overlap across files | Flag `same_paper_multi_format` in `ingest_brief.json`. Do NOT claim cross-paper evidence from duplicate representations of one paper. |
| **Single-paper input** | Only 1 unique paper exists in `/input` | Build single-paper grounded KG honestly; set cross-paper alignment to empty with explicit note `single_source_only`; run >= 3 meaningful intra-paper queries + 1 boundary query. |
| **Missing or unreadable files / corrupted PDF** | File missing, empty, encrypted PDF, or image-only PDF with 0 extractable chars | Do not guess content. Set `status: "partial"` or `"refused"` as appropriate, list exact failing file paths and errors, and specify what human/OCR intervention is needed. |
| **Wrong or misleading domain label in `case.json`** | `case.json` label contradicts actual text in `material.json` / `primary-material.json` | Always treat the actual paper text as ground truth. Never fabricate data matching the erroneous label; log the discrepancy under `uncertainty_and_not_reported`. |

## 2. Locator & Modality Boundaries

- **No PDF page numbers**: When inputs are JATS XML / JSON / Markdown paragraphs (`has_pdf_page_numbers: false`), use exact `source_id` + `paragraph_id` + verbatim `quote`. **Never** invent `page 1`, `p. 1`, or synthetic pagination.
- **Linearized inline formulas / subscripts / superscripts**: If `secondary-publisher.xml` (or any XML source) is present, check `xml_formula_check.json` before extracting chemical formulas, exponents, or variables so `H2O` / `CO2` / `10^-3` / `x_i` are not misread.
- **Missing visual & supplementary modalities**: If the input bundle contains no figure pixels, no supplementary files, and no raw clinical/experimental tables, explicitly record these in `uncertainty_and_not_reported` (`category: "missing_modality"`) and **never** infer numbers solely visible in plots or supplements.

## 3. Semantic & Alignment Traps

- **Co-occurrence is NOT a relation**: Two terms appearing in the same sentence do not justify `outperforms`, `causes`, or `supports`. Only assert relations explicitly stated in the quote.
- **Cited background vs. author finding**: Sentences like *"Previous studies showed X improves Y [12]"* MUST carry `epistemic_status: "cited_work"` and `evidence_strength: "secondary_citation"`, never `author_claim`.
- **Generic term != identical instance**: If both papers mention `"CNN"`, `"TiO2"`, `"control group"`, or `"DFT"`, do NOT merge their physical specimens, trained weights, datasets, or experimental results into a single conclusion. Either keep paper-scoped instance nodes linked by `do_not_merge` (`distinct_experimental_condition` / `distinct_physical_sample_or_cohort`) or merge only at the abstract concept level while keeping all empirical edges strictly separated by `source_id` and `condition_scope`.
- **Intra-source or cross-source conflict**: Preserve both conflicting statements as separate grounded edges (and add a `contradicts` edge or `do_not_merge` conflict record), rather than silently choosing one side.

## 4. Query Failure & Empty Results

- If a real query finds **0 matching nodes or edges**, do NOT fabricate a subgraph. Return `status: "indeterminate"`, `subgraph: {"nodes": [], "edges": []}`, and explain clearly what was queried and why the provided papers do not support an answer.
- Include at least one query that probes a cross-paper boundary or an unestablished relationship so reviewers can verify the Skill honestly distinguishes **supported** vs. **indeterminate** relations.

## 5. Execution Budget Safety (64 requests / 900s / 16384 tokens)

- Run `ingest_corpus.py` first (1 tool call) instead of reading huge raw files line-by-line.
- Save an honest verified baseline to `/app/output/result.json` as soon as initial extraction + alignment + grounding + queries finish (typically by turn 8–12), then refine any grounding errors/warnings and expand query/evidence depth incrementally.
