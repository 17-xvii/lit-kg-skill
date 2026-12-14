# Minimal Dual-Paper Illustrative Example

> **Disclaimer**: Every file under `examples/minimal_dual_paper_example/` is a **synthetic illustrative example** designed purely to demonstrate the Skill's CLI interface, dual-track alignment logic, verbatim grounding verification, and output format. It is **NOT** a formal competition case or prepared answer.

## Reproducible Two-Command Invocation (`kg_studio.py`)

Run from the repository root:

```bash
# Step 1: Ingest, isolate metadata, check XML formulas, build starter template
python3 scripts/kg_studio.py prep \
  --input-dir examples/minimal_dual_paper_example/input \
  --work-dir /tmp/litkg_demo_work

# Step 2: Align, verify 12 grounding rules, run >=3 real queries, export & atomically pack result.json
python3 scripts/kg_studio.py build \
  --work-dir /tmp/litkg_demo_work \
  --draft examples/minimal_dual_paper_example/sample_draft_kg.json \
  --queries-spec examples/minimal_dual_paper_example/sample_queries_spec.json \
  --out-dir /tmp/litkg_demo_out \
  --mode final
```

## Expected Illustrative Output Summary

- `stage`: `"READY_COMPLETE"`, `result_status`: `"completed"`
- `evidence_grounding_pass_rate`: `1.0` (`0` errors, exact `char_span` backfilled on every quote)
- `merged_aliases`: `2` concept-level merges (`CO2RR`, `Ethylene Faradaic Efficiency`)
- `do_not_merge`: `2` explicit boundaries (`PC`: Porous Carbon ≠ Polycarbonate; `Cu-1`: pulsed H-cell catalyst ≠ oxide-derived flow-cell catalyst)
- `queries`: `4` real executed queries including `q4_indeterminate_head_to_head` returning `status: "indeterminate"`
- Output artifacts: `result.json`, `knowledge_graph.json`, `knowledge_graph.graphml`, `knowledge_graph.jsonld`, `kg_report.md` (see `sample_output_preview.md`)
