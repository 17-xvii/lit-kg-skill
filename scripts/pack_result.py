#!/usr/bin/env python3
"""Pack verified KG, dual-track alignment, executed queries, and grounding report
into /app/output/result.json while dynamically satisfying all /input/case.json
output_contract fields and case_id.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def build_result(
    case_brief: dict[str, Any],
    kg: dict[str, Any],
    grounding_report: dict[str, Any],
    alignment_audit: dict[str, Any] | None,
    query_payload: dict[str, Any],
    out_dir: Path,
    mode: str = "final",
    extra_fields: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    case_id = str(case_brief.get("case_id") or kg.get("case_id") or "unknown_case")
    parse_errors = case_brief.get("parse_errors") or []
    nodes = kg.get("nodes") or []
    edges = kg.get("edges") or []
    queries = query_payload.get("queries") or []
    alignment = kg.get("alignment") or {}
    merged_aliases = alignment.get("merged_aliases") or []
    do_not_merge = alignment.get("do_not_merge") or []

    # Honor contract status_enum if declared (e.g. "complete" vs "completed")
    status_enum = (case_brief.get("contract") or {}).get("status_enum") or []
    ok_status = "complete" if ("complete" in status_enum and "completed" not in status_enum) else "completed"

    # Determine honest status
    if not nodes and parse_errors:
        status = "refused"
        status_reason = f"Unable to extract grounded graph due to input parse failures: {'; '.join(parse_errors)}"
    elif mode == "draft":
        status = "partial"
        status_reason = "Early incremental draft saved before final verification/refinement."
    elif not grounding_report.get("passed", False) or parse_errors or len(queries) < 3:
        reasons = []
        if not grounding_report.get("passed", False):
            reasons.append(f"{grounding_report.get('error_count', 0)} unresolved grounding error(s)")
        if parse_errors:
            reasons.append(f"{len(parse_errors)} input parse error(s)")
        if len(queries) < 3:
            reasons.append(f"only {len(queries)} queries executed (< 3 required)")
        status = "partial"
        status_reason = "Partial completion with explicit limits: " + "; ".join(reasons)
    else:
        status = ok_status
        status_reason = (
            f"All {len(nodes)} nodes, {len(edges)} edges, {len(merged_aliases)} alias merges, "
            f"{len(do_not_merge)} non-merge conflict boundaries, and {len(queries)} executable graph queries "
            f"passed deterministic verbatim grounding verification ({grounding_report.get('evidence_grounding_pass_rate', 0)*100:.1f}%)."
        )

    # Merge explicit modality limits from ingest with Agent-authored uncertainty items
    combined_uncertainty: list[dict[str, Any]] = []
    seen_desc: set[str] = set()
    for idx, lim in enumerate(case_brief.get("modality_limits") or [], start=1):
        d = str(lim).strip()
        if d and d.lower() not in seen_desc:
            seen_desc.add(d.lower())
            combined_uncertainty.append({
                "item_id": f"mod_limit_{idx:02d}",
                "category": "missing_modality",
                "description": d,
                "affected_sources": sorted((case_brief.get("sources") or {}).keys()),
                "evidence": [],
            })
    for idx, item in enumerate(kg.get("uncertainty_and_not_reported") or [], start=1):
        if isinstance(item, dict):
            d = str(item.get("description") or "").strip()
            if d and d.lower() not in seen_desc:
                seen_desc.add(d.lower())
                combined_uncertainty.append(item)
        else:
            d = str(item).strip()
            if d and d.lower() not in seen_desc:
                seen_desc.add(d.lower())
                combined_uncertainty.append({
                    "item_id": f"unc_extra_{idx:02d}",
                    "category": "not_reported_parameter",
                    "description": d,
                    "affected_sources": sorted((case_brief.get("sources") or {}).keys()),
                    "evidence": [],
                })

    # Collect structured source provenance list
    sources_list: list[dict[str, Any]] = []
    for sid, sinfo in (case_brief.get("sources") or {}).items():
        sources_list.append({
            "source_id": sid,
            "role": sinfo.get("role"),
            "doi": sinfo.get("doi"),
            "title": sinfo.get("title"),
            "authors": sinfo.get("authors"),
            "year": sinfo.get("year"),
            "license": sinfo.get("license"),
            "sha256": sinfo.get("sha256"),
            "file": sinfo.get("file"),
            "xml_file": sinfo.get("xml_file"),
            "location_scheme": sinfo.get("location_scheme", "jats_paragraph_id"),
            "paragraph_count": sinfo.get("paragraph_count", 0),
        })

    # Collect verified evidence flat index (useful for contract mapping)
    flat_evidence: list[dict[str, Any]] = []
    for n in nodes:
        for ev in n.get("evidence") or []:
            flat_evidence.append({"owner_type": "node", "owner_id": n["entity_id"], **ev})
    for e in edges:
        for ev in e.get("evidence") or []:
            flat_evidence.append({"owner_type": "edge", "owner_id": e["edge_id"], **ev})

    # Artifact inventory
    artifact_candidates = [
        ("result.json", "Primary contract-aligned structured result"),
        ("knowledge_graph.json", "Verified machine-readable property knowledge graph"),
        ("knowledge_graph.graphml", "Standard GraphML export (Gephi/Cytoscape/NetworkX compatible)"),
        ("knowledge_graph.jsonld", "Semantic JSON-LD graph export"),
        ("kg_report.md", "Human-readable grounded KG report with Mermaid visualization and query proofs"),
    ]
    artifacts = [
        {"path": name, "purpose": purpose, "exists": (out_dir / name).exists() or name == "result.json"}
        for name, purpose in artifact_candidates
    ]

    # Change & audit records
    change_records: list[dict[str, Any]] = [
        {
            "stage": "ingest_and_metadata_isolation",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "details": (
                f"Indexed {case_brief.get('source_count', 0)} independent source(s); "
                f"has_pdf_page_numbers={case_brief.get('has_pdf_page_numbers', False)}; "
                f"duplicate_format_warnings={len(case_brief.get('duplicate_format_warnings') or [])}."
            ),
        },
        {
            "stage": "dual_track_alignment_and_conflict_audit",
            "details": (
                f"Produced {len(nodes)} nodes, {len(edges)} edges, {len(merged_aliases)} permitted alias merges, "
                f"and {len(do_not_merge)} explicit do-not-merge/conflict records."
                + (
                    f" Consolidation actions: {len(alignment_audit.get('consolidation_actions') or [])}."
                    if alignment_audit else ""
                )
            ),
        },
        {
            "stage": "deterministic_verbatim_grounding_verification",
            "details": (
                f"passed={grounding_report.get('passed')}, pass_rate={grounding_report.get('evidence_grounding_pass_rate')}, "
                f"errors={grounding_report.get('error_count')}, warnings={grounding_report.get('warning_count')}."
            ),
        },
        {
            "stage": "executable_graph_queries_and_export",
            "details": f"Executed {len(queries)} deterministic graph queries and exported JSON/GraphML/JSON-LD/Markdown.",
        },
    ]
    if alignment.get("incremental_changelog"):
        change_records.append({
            "stage": "incremental_update",
            "details": alignment["incremental_changelog"],
        })

    summary_text = (
        f"{kg.get('domain_summary', '').strip()} "
        f"Constructed a dual-paper grounded knowledge graph with {len(nodes)} verified entities and {len(edges)} directed relations "
        f"across {len(sources_list)} isolated source(s), {len(merged_aliases)} concept-level alias merge(s), "
        f"{len(do_not_merge)} explicit do-not-merge/conflict boundary record(s), and {len(queries)} executed graph queries "
        f"(verbatim grounding pass rate: {grounding_report.get('evidence_grounding_pass_rate', 0)*100:.1f}%)."
    ).strip()

    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "summary": summary_text,
        "sources": sources_list,
        "knowledge_graph": {
            "schema_version": "lit-kg-v1",
            "nodes": nodes,
            "edges": edges,
            "stats": {
                "node_count": len(nodes),
                "edge_count": len(edges),
                "node_counts_by_source": grounding_report.get("stats", {}).get("node_counts_by_source", {}),
                "edge_counts_by_source": grounding_report.get("stats", {}).get("edge_counts_by_source", {}),
                "epistemic_counts": grounding_report.get("stats", {}).get("epistemic_counts", {}),
            },
        },
        "alignment_and_conflicts": {
            "merged_aliases": merged_aliases,
            "do_not_merge": do_not_merge,
            "incremental_changelog": alignment.get("incremental_changelog"),
            "unaudited_cross_paper_candidates": (alignment_audit or {}).get("unaudited_cross_paper_candidates", []),
        },
        "queries": queries,
        "grounding_verification": {
            "passed": grounding_report.get("passed", False),
            "evidence_grounding_pass_rate": grounding_report.get("evidence_grounding_pass_rate", 0.0),
            "error_count": grounding_report.get("error_count", 0),
            "warning_count": grounding_report.get("warning_count", 0),
            "errors": grounding_report.get("errors", []),
            "warnings": grounding_report.get("warnings", []),
        },
        "uncertainty_and_not_reported": combined_uncertainty,
        "uncertainty": combined_uncertainty,
        "change_records": change_records,
        "artifacts": artifacts,
    }

    # Dynamic output_contract field mapping so NO required top-level field from case.json is ever missing
    alias_registry: dict[str, Any] = {
        "entities": nodes,
        "nodes": nodes,
        "relations": edges,
        "edges": edges,
        "triples": edges,
        "graph": result["knowledge_graph"],
        "kg": result["knowledge_graph"],
        "query_results": queries,
        "executed_queries": queries,
        "alignment": result["alignment_and_conflicts"],
        "entity_alignment": result["alignment_and_conflicts"],
        "conflicts": do_not_merge,
        "do_not_merge": do_not_merge,
        "merged_aliases": merged_aliases,
        "evidence": flat_evidence,
        "provenance": sources_list,
        "papers": sources_list,
        "documents": sources_list,
        "limitations": combined_uncertainty,
        "not_reported": combined_uncertainty,
        "answer": summary_text,
        "conclusion": summary_text,
        "findings": [q.get("answer_summary") for q in queries],
        "verification": result["grounding_verification"],
        "metadata": {"case_id": case_id, "sources": sources_list, "has_pdf_page_numbers": case_brief.get("has_pdf_page_numbers", False)},
        "files": [a["path"] for a in artifacts if a["exists"]],
        "deliverables": [a["path"] for a in artifacts if a["exists"]],
        "notes": status_reason,
    }

    if extra_fields:
        for k, v in extra_fields.items():
            result[k] = v

    required_fields = (case_brief.get("contract") or {}).get("required_top_level_fields") or []
    unmapped: list[str] = []
    for rf in required_fields:
        if rf in result:
            continue
        if rf in alias_registry:
            result[rf] = alias_registry[rf]
        else:
            unmapped.append(rf)

    return result, unmapped


def main() -> None:
    parser = argparse.ArgumentParser(description="Pack verified KG outputs into contract-compliant /app/output/result.json.")
    parser.add_argument("--brief", type=Path, default=Path("/app/work/case_brief.json"))
    parser.add_argument("--kg", type=Path, default=Path("/app/work/kg_verified.json"))
    parser.add_argument("--grounding", type=Path, default=Path("/app/work/grounding_report.json"))
    parser.add_argument("--alignment-audit", type=Path, default=Path("/app/work/alignment_audit.json"))
    parser.add_argument("--queries", type=Path, default=Path("/app/work/query_results.json"))
    parser.add_argument("--extra-fields", type=Path, default=None, help="Optional JSON dict of custom case-specific contract fields.")
    parser.add_argument("--out-dir", type=Path, default=Path("/app/output"))
    parser.add_argument("--mode", choices=("draft", "final"), default="final")
    args = parser.parse_args()

    case_brief = json.loads(args.brief.read_text(encoding="utf-8"))
    kg = json.loads(args.kg.read_text(encoding="utf-8"))
    grounding_report = json.loads(args.grounding.read_text(encoding="utf-8"))
    alignment_audit = json.loads(args.alignment_audit.read_text(encoding="utf-8")) if args.alignment_audit.exists() else None
    query_payload = json.loads(args.queries.read_text(encoding="utf-8")) if args.queries.exists() else {"queries": []}
    extra_fields = json.loads(args.extra_fields.read_text(encoding="utf-8")) if args.extra_fields and args.extra_fields.exists() else None

    args.out_dir.mkdir(parents=True, exist_ok=True)
    result, unmapped = build_result(
        case_brief=case_brief,
        kg=kg,
        grounding_report=grounding_report,
        alignment_audit=alignment_audit,
        query_payload=query_payload,
        out_dir=args.out_dir,
        mode=args.mode,
        extra_fields=extra_fields,
    )

    out_path = args.out_dir / "result.json"
    tmp_path = args.out_dir / "result.json.tmp"
    tmp_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(out_path)

    print(json.dumps({
        "status": result["status"],
        "case_id": result["case_id"],
        "result_path": str(out_path),
        "nodes": len(result["knowledge_graph"]["nodes"]),
        "edges": len(result["knowledge_graph"]["edges"]),
        "queries": len(result["queries"]),
        "grounding_passed": result["grounding_verification"]["passed"],
        "unmapped_contract_fields": unmapped,
    }, ensure_ascii=False, indent=2))

    if unmapped and args.mode == "final":
        print(
            f"WARNING: Unmapped required output_contract fields: {unmapped}. "
            "Supply them via --extra-fields /app/work/extra_fields.json and rerun pack_result.py.",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
