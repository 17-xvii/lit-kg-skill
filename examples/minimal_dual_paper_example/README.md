# Minimal Dual-Paper Illustrative Example

> **Disclaimer**: Every file under `examples/minimal_dual_paper_example/` is a **synthetic illustrative example** designed purely to demonstrate the Skill's CLI interface, dual-track alignment logic, verbatim grounding verification, and output format. It is **NOT** a formal competition case or prepared answer.

## Reproducible End-to-End Invocation

Run from the repository root (`SKILL_DIR=.`):

```bash
python3 scripts/ingest_corpus.py \
  --input-dir examples/minimal_dual_paper_example/input \
  --work-dir /tmp/litkg_demo_work

python3 scripts/align_and_audit.py \
  --draft examples/minimal_dual_paper_example/sample_draft_kg.json \
  --index /tmp/litkg_demo_work/corpus_index.json \
  --clues /tmp/litkg_demo_work/clues.json \
  --out /tmp/litkg_demo_work/kg_aligned.json \
  --audit-out /tmp/litkg_demo_work/alignment_audit.json

python3 scripts/verify_grounding.py \
  --kg /tmp/litkg_demo_work/kg_aligned.json \
  --index /tmp/litkg_demo_work/corpus_index.json \
  --verified-out /tmp/litkg_demo_work/kg_verified.json \
  --report-out /tmp/litkg_demo_work/grounding_report.json \
  --strict

python3 scripts/query_kg.py \
  --kg /tmp/litkg_demo_work/kg_verified.json \
  --queries-spec examples/minimal_dual_paper_example/sample_queries_spec.json \
  --out-dir /tmp/litkg_demo_out \
  --queries-out /tmp/litkg_demo_work/query_results.json

python3 scripts/pack_result.py \
  --brief /tmp/litkg_demo_work/case_brief.json \
  --kg /tmp/litkg_demo_work/kg_verified.json \
  --grounding /tmp/litkg_demo_work/grounding_report.json \
  --alignment-audit /tmp/litkg_demo_work/alignment_audit.json \
  --queries /tmp/litkg_demo_work/query_results.json \
  --out-dir /tmp/litkg_demo_out \
  --mode final
```

## Expected Illustrative Output Summary

- `status`: `"completed"`
- `evidence_grounding_pass_rate`: `1.0` (`0` errors, all quotes backfilled with exact `char_span`)
- `merged_aliases`: `2` concept-level merges (`CO2RR`, `Ethylene Faradaic Efficiency`)
- `do_not_merge`: `2` explicit boundaries (`PC`: Porous Carbon ≠ Polycarbonate; `Cu-1`: pulsed H-cell catalyst ≠ oxide-derived flow-cell catalyst)
- `queries`: `4` real executed queries including `q4_indeterminate_head_to_head` returning `status: "indeterminate"`
- Output artifacts: `result.json`, `knowledge_graph.json`, `knowledge_graph.graphml`, `knowledge_graph.jsonld`, `kg_report.md`
