#!/usr/bin/env python3
"""Dual-track entity alignment, do-not-merge conflict auditing, and incremental KG updater.

Implements:
1. Safe intra-document exact duplicate consolidation (repointing edges cleanly).
2. Dual-track cross-paper alignment audit:
   - Track A (`merged_aliases`): concept-level canonical merges with explicit rationale & evidence.
   - Track B (`do_not_merge`): homonyms, distinct physical samples/cohorts, distinct model/dataset
     instances, distinct experimental conditions, and cross-paper conflicting findings.
3. Detection of unaudited cross-paper near-duplicate or homonym candidates.
4. Incremental update mode (`--base-kg`) preserving existing canonical IDs and recording full diffs.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


VALID_DNM_REASONS = {
    "homonym_different_referent",
    "distinct_physical_sample_or_cohort",
    "distinct_model_or_dataset_instance",
    "distinct_experimental_condition",
    "cross_paper_finding_conflict",
}


def norm_key(text: str) -> str:
    s = (text or "").lower().strip()
    s = re.sub(r"[\-_/,;:()\[\]{}]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def surface_similarity(a: str, b: str) -> float:
    na, nb = norm_key(a), norm_key(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = token_set(na), token_set(nb)
    jacc = len(ta & tb) / len(ta | tb) if (ta and tb) else 0.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    return max(jacc, seq)


def dedup_evidence(ev_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    out: list[dict[str, Any]] = []
    for ev in ev_list or []:
        if not isinstance(ev, dict):
            continue
        key = (
            str(ev.get("source_id", "")),
            str(ev.get("paragraph_id", "")),
            str(ev.get("quote", "")).strip(),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(ev)
    return out


def align_and_audit(
    draft: dict[str, Any],
    corpus_index: dict[str, Any],
    clues: dict[str, Any] | None = None,
    base_kg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    nodes: list[dict[str, Any]] = [dict(n) for n in (draft.get("nodes") or []) if isinstance(n, dict)]
    edges: list[dict[str, Any]] = [dict(e) for e in (draft.get("edges") or []) if isinstance(e, dict)]
    alignment = dict(draft.get("alignment") or {})
    merged_aliases: list[dict[str, Any]] = [dict(x) for x in (alignment.get("merged_aliases") or []) if isinstance(x, dict)]
    do_not_merge: list[dict[str, Any]] = [dict(x) for x in (alignment.get("do_not_merge") or []) if isinstance(x, dict)]

    actions: list[dict[str, Any]] = []
    warnings: list[str] = []

    # Step 1: Normalize node fields & derive factual sources_present from evidence
    for i, n in enumerate(nodes, start=1):
        n.setdefault("entity_id", f"ent_{i:03d}")
        n["canonical_name"] = str(n.get("canonical_name") or n.get("name") or n["entity_id"]).strip()
        n["entity_type"] = str(n.get("entity_type") or n.get("type") or "Concept").strip()
        n["evidence"] = dedup_evidence(n.get("evidence") or [])
        ev_sources = sorted({str(ev["source_id"]) for ev in n["evidence"] if ev.get("source_id")})
        declared_sources = sorted({str(s) for s in (n.get("sources_present") or []) if s})
        if ev_sources and declared_sources and set(declared_sources) != set(ev_sources):
            warnings.append(
                f"Node {n['entity_id']} ({n['canonical_name']}): declared sources_present={declared_sources} "
                f"synced to evidence-backed sources={ev_sources}."
            )
        n["sources_present"] = ev_sources if ev_sources else declared_sources
        raw_aliases = [str(a).strip() for a in (n.get("aliases") or []) if str(a).strip()]
        # Remove canonical_name duplicate from aliases while preserving distinct surface variants
        canon_low = n["canonical_name"].lower()
        seen_al: set[str] = set()
        clean_aliases: list[str] = []
        for a in raw_aliases:
            if a.lower() == canon_low or a.lower() in seen_al:
                continue
            seen_al.add(a.lower())
            clean_aliases.append(a)
        n["aliases"] = clean_aliases
        n.setdefault("epistemic_status", "author_claim")
        n.setdefault("attributes", {})

    # Collect declared do-not-merge entity_id pairs
    dnm_pairs: set[tuple[str, str]] = set()
    dnm_name_pairs: set[tuple[str, str]] = set()
    for rec in do_not_merge:
        a_id = str(rec.get("entity_a_id") or "")
        b_id = str(rec.get("entity_b_id") or "")
        if a_id and b_id:
            dnm_pairs.add(tuple(sorted((a_id, b_id))))  # type: ignore[arg-type]
        a_nm = norm_key(str(rec.get("entity_a_name") or ""))
        b_nm = norm_key(str(rec.get("entity_b_name") or ""))
        if a_nm and b_nm:
            dnm_name_pairs.add(tuple(sorted((a_nm, b_nm))))  # type: ignore[arg-type]
        rc = str(rec.get("reason_code") or "")
        if rc not in VALID_DNM_REASONS:
            warnings.append(
                f"do_not_merge record {rec.get('conflict_id', '?')} has non-standard reason_code='{rc}'; "
                f"recommended one of {sorted(VALID_DNM_REASONS)}."
            )

    # Step 2: Consolidate exact duplicate nodes within the SAME source_id & same entity_type
    # (never auto-merge across different papers or anything listed in do_not_merge)
    id_remap: dict[str, str] = {}
    consolidated_nodes: list[dict[str, Any]] = []
    intra_key_to_node: dict[tuple[str, str, tuple[str, ...]], dict[str, Any]] = {}

    for n in nodes:
        key = (norm_key(n["canonical_name"]), n["entity_type"].lower(), tuple(n["sources_present"]))
        if len(n["sources_present"]) == 1 and key in intra_key_to_node:
            keeper = intra_key_to_node[key]
            pair = tuple(sorted((keeper["entity_id"], n["entity_id"])))
            if pair not in dnm_pairs:
                id_remap[n["entity_id"]] = keeper["entity_id"]
                keeper["evidence"] = dedup_evidence(keeper["evidence"] + n["evidence"])
                for a in [n["canonical_name"]] + n["aliases"]:
                    if a.lower() != keeper["canonical_name"].lower() and a.lower() not in {x.lower() for x in keeper["aliases"]}:
                        keeper["aliases"].append(a)
                actions.append({
                    "action": "intra_source_exact_dedup",
                    "kept_entity_id": keeper["entity_id"],
                    "removed_entity_id": n["entity_id"],
                    "canonical_name": keeper["canonical_name"],
                    "source_id": n["sources_present"][0],
                })
                continue
        intra_key_to_node[key] = n
        consolidated_nodes.append(n)

    # Step 3: Optional incremental update mode preserving base_kg IDs
    incremental_changelog: dict[str, Any] | None = None
    if base_kg is not None:
        base_nodes = [dict(n) for n in (base_kg.get("nodes") or []) if isinstance(n, dict)]
        base_edges = [dict(e) for e in (base_kg.get("edges") or []) if isinstance(e, dict)]
        base_by_id = {n["entity_id"]: n for n in base_nodes}
        base_name_index: dict[tuple[str, str], str] = {}
        for bn in base_nodes:
            et = str(bn.get("entity_type", "Concept")).lower()
            for nm in [bn.get("canonical_name", "")] + list(bn.get("aliases") or []):
                nk = norm_key(str(nm))
                if nk:
                    base_name_index[(nk, et)] = bn["entity_id"]

        preserved_ids: list[str] = []
        added_ids: list[str] = []
        inc_merges: list[dict[str, Any]] = []
        merged_nodes_map: dict[str, dict[str, Any]] = {bid: dict(bn) for bid, bn in base_by_id.items()}

        # Build set of names blocked from merging into base
        for cn in consolidated_nodes:
            old_id = cn["entity_id"]
            et = cn["entity_type"].lower()
            matched_base_id = None
            for nm in [cn["canonical_name"]] + cn["aliases"]:
                cand_bid = base_name_index.get((norm_key(nm), et))
                if cand_bid:
                    pair = tuple(sorted((cand_bid, old_id)))
                    if pair not in dnm_pairs:
                        matched_base_id = cand_bid
                        break
            if matched_base_id:
                id_remap[old_id] = matched_base_id
                target = merged_nodes_map[matched_base_id]
                target["evidence"] = dedup_evidence((target.get("evidence") or []) + cn["evidence"])
                target["sources_present"] = sorted(set(target.get("sources_present") or []) | set(cn["sources_present"]))
                for al in [cn["canonical_name"]] + cn["aliases"]:
                    if al.lower() != target["canonical_name"].lower() and al.lower() not in {x.lower() for x in target.get("aliases") or []}:
                        target.setdefault("aliases", []).append(al)
                if matched_base_id not in preserved_ids:
                    preserved_ids.append(matched_base_id)
                inc_merges.append({
                    "preserved_entity_id": matched_base_id,
                    "incoming_entity_id": old_id,
                    "canonical_name": target["canonical_name"],
                    "incoming_sources": cn["sources_present"],
                })
            else:
                new_id = old_id
                while new_id in merged_nodes_map:
                    new_id = f"ent_inc_{len(merged_nodes_map) + 1:03d}"
                if new_id != old_id:
                    id_remap[old_id] = new_id
                    cn["entity_id"] = new_id
                merged_nodes_map[new_id] = cn
                added_ids.append(new_id)

        consolidated_nodes = list(merged_nodes_map.values())
        # Preserve base edges + append new edges
        existing_edge_ids = {e.get("edge_id") for e in base_edges}
        combined_edges = list(base_edges)
        added_edge_ids: list[str] = []
        conflict_edge_ids: list[str] = []
        for e in edges:
            eid = e.get("edge_id") or f"edge_inc_{len(combined_edges) + 1:03d}"
            while eid in existing_edge_ids:
                eid = f"edge_inc_{len(combined_edges) + 1:03d}"
            e["edge_id"] = eid
            existing_edge_ids.add(eid)
            combined_edges.append(e)
            added_edge_ids.append(eid)
            if e.get("relation_type") == "contradicts":
                conflict_edge_ids.append(eid)
        edges = combined_edges
        incremental_changelog = {
            "mode": "incremental_update",
            "base_node_count": len(base_nodes),
            "base_edge_count": len(base_edges),
            "preserved_node_ids": preserved_ids,
            "added_node_ids": added_ids,
            "incremental_merges": inc_merges,
            "added_edge_ids": added_edge_ids,
            "conflict_edge_ids": conflict_edge_ids,
            "do_not_merge_count": len(do_not_merge),
        }

    # Step 4: Remap edge endpoints & alignment references if any IDs were consolidated
    for i, e in enumerate(edges, start=1):
        e.setdefault("edge_id", f"edge_{i:03d}")
        e["source_entity_id"] = id_remap.get(str(e.get("source_entity_id", "")), str(e.get("source_entity_id", "")))
        e["target_entity_id"] = id_remap.get(str(e.get("target_entity_id", "")), str(e.get("target_entity_id", "")))
        e["evidence"] = dedup_evidence(e.get("evidence") or [])
        e.setdefault("epistemic_status", "author_claim")
        if "condition_scope" not in e:
            e["condition_scope"] = ""

    for rec in merged_aliases:
        cid = str(rec.get("canonical_entity_id") or "")
        if cid in id_remap:
            rec["canonical_entity_id"] = id_remap[cid]
    for rec in do_not_merge:
        for k in ("entity_a_id", "entity_b_id"):
            val = str(rec.get(k) or "")
            if val in id_remap:
                rec[k] = id_remap[val]

    # Step 5: Audit cross-paper candidate pairs that were NEITHER merged NOR explicitly put in do_not_merge
    node_by_id = {n["entity_id"]: n for n in consolidated_nodes}
    merged_ids = {str(r.get("canonical_entity_id")) for r in merged_aliases if r.get("canonical_entity_id")}

    # Check if multi-source nodes lack an entry in merged_aliases
    multi_source_unexplained: list[dict[str, Any]] = []
    for n in consolidated_nodes:
        if len(n.get("sources_present") or []) >= 2 and n["entity_id"] not in merged_ids:
            multi_source_unexplained.append({
                "entity_id": n["entity_id"],
                "canonical_name": n["canonical_name"],
                "sources_present": n["sources_present"],
                "suggestion": "Document this cross-paper concept alignment in alignment.merged_aliases with explicit merge_rationale and evidence from both papers.",
            })

    # Find cross-paper similar node pairs that lack a do_not_merge record
    unaudited_cross_candidates: list[dict[str, Any]] = []
    n_len = len(consolidated_nodes)
    for i in range(n_len):
        na = consolidated_nodes[i]
        sa = set(na.get("sources_present") or [])
        names_a = [na["canonical_name"]] + list(na.get("aliases") or [])
        for j in range(i + 1, n_len):
            nb = consolidated_nodes[j]
            sb = set(nb.get("sources_present") or [])
            if not sa or not sb or sa == sb:
                continue
            pair = tuple(sorted((na["entity_id"], nb["entity_id"])))
            if pair in dnm_pairs:
                continue
            names_b = [nb["canonical_name"]] + list(nb.get("aliases") or [])
            best_sim = 0.0
            best_pair = ("", "")
            for xa in names_a:
                for xb in names_b:
                    sim = surface_similarity(xa, xb)
                    if sim > best_sim:
                        best_sim = sim
                        best_pair = (xa, xb)
            if best_sim >= 0.78:
                npair = tuple(sorted((norm_key(best_pair[0]), norm_key(best_pair[1]))))
                if npair in dnm_name_pairs:
                    continue
                unaudited_cross_candidates.append({
                    "entity_a_id": na["entity_id"],
                    "entity_a_name": na["canonical_name"],
                    "entity_a_sources": sorted(sa),
                    "entity_b_id": nb["entity_id"],
                    "entity_b_name": nb["canonical_name"],
                    "entity_b_sources": sorted(sb),
                    "matched_surfaces": list(best_pair),
                    "similarity": round(best_sim, 3),
                    "action_needed": "Either merge into a concept-level node with merged_aliases rationale OR add an explicit do_not_merge record explaining why instances/conditions/referents differ.",
                })

    # Check quantitative/comparative edges on multi-source merged nodes for condition isolation
    condition_warnings: list[str] = []
    for e in edges:
        if e.get("relation_type") in {"achieves_metric", "outperforms", "compares_with", "contradicts"}:
            ev_sids = sorted({str(ev.get("source_id")) for ev in e.get("evidence") or [] if ev.get("source_id")})
            if len(ev_sids) > 1 and e.get("relation_type") in {"achieves_metric", "outperforms"}:
                condition_warnings.append(
                    f"Edge {e['edge_id']} ({e['relation_type']}) mixes evidence from multiple papers {ev_sids}. "
                    "Keep empirical numeric/performance edges separated per paper and per experimental condition!"
                )
            if not str(e.get("condition_scope") or "").strip():
                condition_warnings.append(
                    f"Edge {e['edge_id']} ({e['relation_type']}) has empty condition_scope; specify experimental setting/dataset/sample."
                )

    # Check clue homonyms against do_not_merge
    homonym_coverage_notes: list[dict[str, Any]] = []
    if clues:
        for h in clues.get("potential_homonym_abbreviations") or []:
            if h.get("cross_paper"):
                abbr = h.get("abbr", "")
                covered = any(
                    abbr.lower() in (str(r.get("entity_a_name", "")) + " " + str(r.get("entity_b_name", "")) + " " + str(r.get("rationale", ""))).lower()
                    for r in do_not_merge
                )
                if not covered:
                    homonym_coverage_notes.append({
                        "abbr": abbr,
                        "expansions": h.get("distinct_expansions"),
                        "note": "Potential cross-paper homonym abbreviation detected during ingest; verify whether it belongs in alignment.do_not_merge.",
                    })

    aligned_kg = {
        "case_id": draft.get("case_id") or corpus_index.get("case_id"),
        "domain_summary": draft.get("domain_summary", ""),
        "sources": corpus_index.get("sources", {}),
        "nodes": consolidated_nodes,
        "edges": edges,
        "alignment": {
            "merged_aliases": merged_aliases,
            "do_not_merge": do_not_merge,
            "incremental_changelog": incremental_changelog,
        },
        "uncertainty_and_not_reported": draft.get("uncertainty_and_not_reported") or [],
    }

    audit_report = {
        "case_id": aligned_kg["case_id"],
        "node_count": len(consolidated_nodes),
        "edge_count": len(edges),
        "merged_aliases_count": len(merged_aliases),
        "do_not_merge_count": len(do_not_merge),
        "consolidation_actions": actions,
        "multi_source_nodes_missing_merge_record": multi_source_unexplained,
        "unaudited_cross_paper_candidates": unaudited_cross_candidates,
        "homonym_clues_to_verify": homonym_coverage_notes,
        "condition_isolation_warnings": condition_warnings,
        "warnings": warnings,
        "incremental_changelog": incremental_changelog,
    }
    return aligned_kg, audit_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run dual-track entity alignment and conflict audit.")
    parser.add_argument("--draft", type=Path, default=Path("/app/work/kg_draft.json"), help="Input draft KG JSON.")
    parser.add_argument("--index", type=Path, default=Path("/app/work/corpus_index.json"), help="Corpus paragraph index JSON.")
    parser.add_argument("--clues", type=Path, default=Path("/app/work/clues.json"), help="Optional ingest clues JSON.")
    parser.add_argument("--base-kg", type=Path, default=None, help="Optional existing KG JSON for incremental update.")
    parser.add_argument("--out", type=Path, default=Path("/app/work/kg_aligned.json"), help="Output aligned KG JSON.")
    parser.add_argument("--audit-out", type=Path, default=Path("/app/work/alignment_audit.json"), help="Output alignment audit JSON.")
    args = parser.parse_args()

    draft = json.loads(args.draft.read_text(encoding="utf-8"))
    corpus_index = json.loads(args.index.read_text(encoding="utf-8"))
    clues = json.loads(args.clues.read_text(encoding="utf-8")) if args.clues and args.clues.exists() else None
    base_kg = json.loads(args.base_kg.read_text(encoding="utf-8")) if args.base_kg and args.base_kg.exists() else None

    aligned_kg, audit = align_and_audit(draft, corpus_index, clues=clues, base_kg=base_kg)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(aligned_kg, ensure_ascii=False, indent=2), encoding="utf-8")
    args.audit_out.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "ok",
        "nodes": audit["node_count"],
        "edges": audit["edge_count"],
        "merged_aliases": audit["merged_aliases_count"],
        "do_not_merge": audit["do_not_merge_count"],
        "multi_source_missing_merge_record": len(audit["multi_source_nodes_missing_merge_record"]),
        "unaudited_cross_paper_candidates": len(audit["unaudited_cross_paper_candidates"]),
        "condition_isolation_warnings": len(audit["condition_isolation_warnings"]),
        "outputs": [str(args.out), str(args.audit_out)],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
