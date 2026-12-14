#!/usr/bin/env python3
"""One-stop orchestrator for the Literature Knowledge Graph Skill.

Collapses the full 6-stage deterministic pipeline into two concise commands
optimized for the 900s / 64-request Harbor DeepSeek Harness budget:

  1. prep  --input-dir /input --work-dir /app/work
     Isolates per-paper metadata, builds paragraph index & XML formula map,
     extracts Schwartz-Hearst abbreviations & homonym alerts, writes a compact
     brief (ingest_brief.md) and starter template (kg_draft.template.json).

  2. build --work-dir /app/work --out-dir /app/output --mode draft|final
     Runs dual-track alignment audit -> 12-rule verbatim grounding verifier ->
     executable graph queries (>=3) + JSON/GraphML/JSON-LD/Markdown export ->
     dynamic output_contract alignment & atomic publish to /app/output/result.json.

  3. read  --work-dir /app/work [--source <sid>] [--search <kw>]
     Paginated / keyword reader for long corpora (>45k chars).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import align_and_audit
import ingest_corpus
import pack_result
import query_kg
import verify_grounding


def cmd_prep(args: argparse.Namespace) -> int:
    brief = ingest_corpus.run_ingest(args.input_dir, args.work_dir)
    # Write a ready-to-fill starter template with isolated case_id & detected modality limits
    starter_unc = [
        {
            "item_id": f"mod_{i:02d}",
            "category": "missing_modality",
            "description": lim,
            "affected_sources": sorted((brief.get("sources") or {}).keys()),
            "evidence": [],
        }
        for i, lim in enumerate(brief.get("modality_limits") or [], start=1)
    ]
    template = {
        "case_id": brief["case_id"],
        "domain_summary": "<1-2 factual sentences grounded strictly in the actual paper files>",
        "nodes": [],
        "edges": [],
        "alignment": {
            "merged_aliases": [],
            "do_not_merge": [],
        },
        "uncertainty_and_not_reported": starter_unc,
    }
    tpl_path = args.work_dir / "kg_draft.template.json"
    tpl_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")

    xml_path = args.work_dir / "xml_formula_check.json"
    xml_items = json.loads(xml_path.read_text(encoding="utf-8")) if xml_path.exists() else []
    matched_xml = sum(1 for x in xml_items if x.get("matched_paragraph_id"))

    print(json.dumps({
        "stage": "prep_ok",
        "case_id": brief["case_id"],
        "source_count": brief["source_count"],
        "sources": {
            sid: {
                "role": s.get("role"),
                "paragraphs": s.get("paragraph_count"),
                "doi": s.get("doi"),
                "location_scheme": s.get("location_scheme"),
            }
            for sid, s in (brief.get("sources") or {}).items()
        },
        "has_pdf_page_numbers": brief["has_pdf_page_numbers"],
        "required_contract_fields": brief["contract"]["required_top_level_fields"],
        "queries_from_case": brief["contract"]["queries_from_case"],
        "xml_formula_checks": {"total": len(xml_items), "matched_to_paragraph_id": matched_xml},
        "potential_homonym_abbreviations": brief["clues_summary"]["potential_homonym_abbreviations"][:10],
        "top_shared_terms": [x["term"] for x in brief["clues_summary"]["cross_paper_shared_terms_top30"][:15]],
        "parse_errors": brief["parse_errors"],
        "next_read": [
            str(args.input_dir / "task.md"),
            str(args.work_dir / "ingest_brief.md"),
            str(tpl_path),
        ],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    sid = None if args.source in (None, "ALL") else args.source
    ingest_corpus.read_indexed_paragraphs(args.work_dir, sid, args.start, args.limit, args.search)
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    work = args.work_dir
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    brief_path = work / "case_brief.json"
    idx_path = work / "corpus_index.json"
    clues_path = work / "clues.json"
    draft_path = args.draft or (work / "kg_draft.json")
    qspec_path = args.queries_spec or (work / "queries_spec.json")
    extra_path = args.extra_fields or (work / "extra_fields.json")

    if not brief_path.exists() or not idx_path.exists():
        print("ERROR: Run `kg_studio.py prep` first to create case_brief.json and corpus_index.json.", file=sys.stderr)
        return 2
    if not draft_path.exists():
        print(f"ERROR: Draft KG not found at {draft_path}. Write /app/work/kg_draft.json first.", file=sys.stderr)
        return 2

    case_brief = json.loads(brief_path.read_text(encoding="utf-8"))
    corpus_index = json.loads(idx_path.read_text(encoding="utf-8"))
    clues = json.loads(clues_path.read_text(encoding="utf-8")) if clues_path.exists() else None
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    base_kg = json.loads(args.base_kg.read_text(encoding="utf-8")) if args.base_kg and args.base_kg.exists() else None

    # 1. Dual-track alignment & conflict audit
    aligned_kg, alignment_audit = align_and_audit.align_and_audit(draft, corpus_index, clues=clues, base_kg=base_kg)
    (work / "kg_aligned.json").write_text(json.dumps(aligned_kg, ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "alignment_audit.json").write_text(json.dumps(alignment_audit, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2. 12-rule deterministic verbatim grounding verification
    verified_kg, grounding_report = verify_grounding.verify_kg(aligned_kg, corpus_index)
    (work / "kg_verified.json").write_text(json.dumps(verified_kg, ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "grounding_report.json").write_text(json.dumps(grounding_report, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3. Executable graph queries (>=3 guaranteed) + multi-format graph export
    engine = query_kg.KnowledgeGraphEngine(verified_kg)
    if qspec_path.exists():
        raw_spec = json.loads(qspec_path.read_text(encoding="utf-8"))
        specs = raw_spec["queries"] if isinstance(raw_spec, dict) and isinstance(raw_spec.get("queries"), list) else raw_spec
    else:
        specs = engine.generate_default_queries()
    if len(specs) < 3:
        seen_qids = {s.get("query_id") for s in specs}
        for d in engine.generate_default_queries():
            if d["query_id"] not in seen_qids:
                specs.append(d)
                if len(specs) >= 3:
                    break
    q_results = [engine.run_query(s, str(work / "kg_verified.json")) for s in specs]
    query_payload = {"case_id": verified_kg.get("case_id"), "queries": q_results}
    (work / "query_results.json").write_text(json.dumps(query_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Export multi-format graph deliverables
    (out_dir / "knowledge_graph.json").write_text(json.dumps(verified_kg, ensure_ascii=False, indent=2), encoding="utf-8")
    query_kg.export_graphml(verified_kg, out_dir / "knowledge_graph.graphml")
    query_kg.export_jsonld(verified_kg, out_dir / "knowledge_graph.jsonld")
    query_kg.export_markdown_report(verified_kg, q_results, out_dir / "kg_report.md")

    # 4. Pack contract-aligned result.json atomically
    extra_fields = json.loads(extra_path.read_text(encoding="utf-8")) if extra_path.exists() else None
    result, unmapped = pack_result.build_result(
        case_brief=case_brief,
        kg=verified_kg,
        grounding_report=grounding_report,
        alignment_audit=alignment_audit,
        query_payload=query_payload,
        out_dir=out_dir,
        mode=args.mode,
        extra_fields=extra_fields,
    )
    res_path = out_dir / "result.json"
    tmp_path = out_dir / "result.json.tmp"
    tmp_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(res_path)

    # Compact actionable diagnostics for fast single-turn repair
    actionable_fixes: list[dict[str, Any]] = []
    for err in grounding_report.get("errors", [])[:12]:
        fix = {"type": "GROUNDING_ERROR", "code": err["code"], "owner": err["owner"], "message": err["message"]}
        if err.get("quote_actually_found_in"):
            fix["quote_actually_found_in"] = err["quote_actually_found_in"]
        elif err.get("closest_sentence_in_paragraph"):
            fix["closest_sentence_in_paragraph"] = err["closest_sentence_in_paragraph"]
        actionable_fixes.append(fix)
    for cand in alignment_audit.get("multi_source_nodes_missing_merge_record", [])[:5]:
        actionable_fixes.append({"type": "ALIGNMENT_AUDIT", **cand})
    for cand in alignment_audit.get("unaudited_cross_paper_candidates", [])[:5]:
        actionable_fixes.append({"type": "UNAUDITED_CROSS_PAIR", **cand})
    if unmapped:
        actionable_fixes.append({
            "type": "UNMAPPED_CONTRACT_FIELDS",
            "fields": unmapped,
            "fix": f"Write these keys to {work / 'extra_fields.json'} and re-run build.",
        })

    ready = (
        args.mode == "final"
        and grounding_report["passed"]
        and not unmapped
        and len(q_results) >= 3
        and result["status"] in ("completed", "complete")
    )

    print(json.dumps({
        "stage": "READY_COMPLETE" if ready else f"BUILD_{args.mode.upper()}_SAVED",
        "result_status": result["status"],
        "case_id": result["case_id"],
        "nodes": len(verified_kg.get("nodes") or []),
        "edges": len(verified_kg.get("edges") or []),
        "merged_aliases": alignment_audit["merged_aliases_count"],
        "do_not_merge": alignment_audit["do_not_merge_count"],
        "queries_executed": len(q_results),
        "query_statuses": {q["query_id"]: q["status"] for q in q_results},
        "grounding_passed": grounding_report["passed"],
        "evidence_grounding_pass_rate": grounding_report["evidence_grounding_pass_rate"],
        "error_count": grounding_report["error_count"],
        "warning_count": grounding_report["warning_count"],
        "unmapped_contract_fields": unmapped,
        "actionable_fixes": actionable_fixes,
        "output_result": str(res_path),
    }, ensure_ascii=False, indent=2))

    if args.mode == "final" and (not grounding_report["passed"] or bool(unmapped)):
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="One-stop Literature Knowledge Graph Studio CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="Ingest papers, isolate metadata, check XML formulas, write brief & starter template.")
    p_prep.add_argument("--input-dir", type=Path, default=Path("/input"))
    p_prep.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    p_prep.set_defaults(func=cmd_prep)

    p_read = sub.add_parser("read", help="Read paginated or keyword-filtered paragraphs from corpus_index.json.")
    p_read.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    p_read.add_argument("--source", type=str, default="ALL")
    p_read.add_argument("--search", type=str, default=None)
    p_read.add_argument("--start", type=int, default=0)
    p_read.add_argument("--limit", type=int, default=25)
    p_read.set_defaults(func=cmd_read)

    p_build = sub.add_parser("build", help="Align, verify verbatim grounding, run >=3 graph queries, export & atomically pack result.json.")
    p_build.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    p_build.add_argument("--out-dir", type=Path, default=Path("/app/output"))
    p_build.add_argument("--draft", type=Path, default=None)
    p_build.add_argument("--queries-spec", type=Path, default=None)
    p_build.add_argument("--extra-fields", type=Path, default=None)
    p_build.add_argument("--base-kg", type=Path, default=None, help="Optional existing KG JSON for incremental update.")
    p_build.add_argument("--mode", choices=("draft", "final"), default="final")
    p_build.set_defaults(func=cmd_build)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
