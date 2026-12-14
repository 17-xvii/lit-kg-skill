#!/usr/bin/env python3
"""Deterministic Literature Knowledge Graph query engine & multi-format exporter.

Executes real graph queries over /app/work/kg_verified.json (never LLM guesswork)
and exports machine-readable Graph JSON, GraphML, JSON-LD, and human-readable
Markdown report (with Mermaid subgraph visualization).
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape


def norm_str(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


class KnowledgeGraphEngine:
    def __init__(self, kg: dict[str, Any]) -> None:
        self.kg = kg
        self.nodes: dict[str, dict[str, Any]] = {
            n["entity_id"]: n for n in (kg.get("nodes") or []) if isinstance(n, dict) and n.get("entity_id")
        }
        self.edges: dict[str, dict[str, Any]] = {
            e["edge_id"]: e for e in (kg.get("edges") or []) if isinstance(e, dict) and e.get("edge_id")
        }
        self.out_adj: dict[str, list[str]] = defaultdict(list)
        self.in_adj: dict[str, list[str]] = defaultdict(list)
        for eid, e in self.edges.items():
            s, t = e.get("source_entity_id"), e.get("target_entity_id")
            if s in self.nodes and t in self.nodes:
                self.out_adj[s].append(eid)
                self.in_adj[t].append(eid)

        self.alignment = kg.get("alignment") or {}
        self.merged_aliases = self.alignment.get("merged_aliases") or []
        self.do_not_merge = self.alignment.get("do_not_merge") or []

    def resolve_entities(self, query_term: str) -> list[str]:
        """Resolve an entity_id, exact name/alias, or substring match deterministically."""
        if not query_term:
            return []
        if query_term in self.nodes:
            return [query_term]
        q = norm_str(query_term)
        exact: list[str] = []
        partial: list[str] = []
        for nid, n in self.nodes.items():
            names = [n.get("canonical_name", "")] + list(n.get("aliases") or [])
            norms = [norm_str(str(x)) for x in names if x]
            if q in norms:
                exact.append(nid)
            elif any(q in nm or nm in q for nm in norms if len(nm) >= 2):
                partial.append(nid)
        return exact if exact else partial

    def build_subgraph_payload(self, node_ids: set[str], edge_ids: set[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        ordered_nids = sorted(n for n in node_ids if n in self.nodes)
        ordered_eids = sorted(e for e in edge_ids if e in self.edges)
        sub_nodes = [
            {
                "entity_id": nid,
                "canonical_name": self.nodes[nid]["canonical_name"],
                "entity_type": self.nodes[nid]["entity_type"],
                "sources_present": self.nodes[nid].get("sources_present", []),
                "aliases": self.nodes[nid].get("aliases", []),
            }
            for nid in ordered_nids
        ]
        sub_edges = [
            {
                "edge_id": eid,
                "source_entity_id": self.edges[eid]["source_entity_id"],
                "source_name": self.nodes.get(self.edges[eid]["source_entity_id"], {}).get("canonical_name", ""),
                "relation_type": self.edges[eid]["relation_type"],
                "target_entity_id": self.edges[eid]["target_entity_id"],
                "target_name": self.nodes.get(self.edges[eid]["target_entity_id"], {}).get("canonical_name", ""),
                "epistemic_status": self.edges[eid].get("epistemic_status"),
                "condition_scope": self.edges[eid].get("condition_scope"),
                "quantitative_value": self.edges[eid].get("quantitative_value"),
            }
            for eid in ordered_eids
        ]

        # Collect deduplicated supporting evidence across all matched edges and nodes
        seen: set[tuple[str, str, str]] = set()
        evidence: list[dict[str, Any]] = []
        for eid in ordered_eids:
            for ev in self.edges[eid].get("evidence") or []:
                k = (str(ev.get("source_id")), str(ev.get("paragraph_id")), str(ev.get("quote", "")).strip())
                if k not in seen:
                    seen.add(k)
                    evidence.append({**ev, "bound_to": f"edge:{eid}"})
        for nid in ordered_nids:
            for ev in self.nodes[nid].get("evidence") or []:
                k = (str(ev.get("source_id")), str(ev.get("paragraph_id")), str(ev.get("quote", "")).strip())
                if k not in seen:
                    seen.add(k)
                    evidence.append({**ev, "bound_to": f"node:{nid}"})

        return {"node_ids": ordered_nids, "edge_ids": ordered_eids, "nodes": sub_nodes, "edges": sub_edges}, evidence

    def op_entity_neighborhood(self, params: dict[str, Any]) -> dict[str, Any]:
        target = str(params.get("entity") or params.get("entity_id") or "")
        max_hops = int(params.get("max_hops", 1))
        seeds = self.resolve_entities(target)
        if not seeds:
            return {
                "status": "indeterminate",
                "answer_summary": f"No entity matching '{target}' exists in the grounded knowledge graph.",
                "subgraph": {"node_ids": [], "edge_ids": [], "nodes": [], "edges": []},
                "supporting_evidence": [],
                "indeterminate_or_missing": [f"Entity '{target}' was not found in the indexed papers."],
            }

        visited_nodes: set[str] = set(seeds)
        visited_edges: set[str] = set()
        frontier = set(seeds)
        for _ in range(max_hops):
            nxt: set[str] = set()
            for nid in frontier:
                for eid in self.out_adj.get(nid, []):
                    visited_edges.add(eid)
                    t = self.edges[eid]["target_entity_id"]
                    if t not in visited_nodes:
                        visited_nodes.add(t)
                        nxt.add(t)
                for eid in self.in_adj.get(nid, []):
                    visited_edges.add(eid)
                    s = self.edges[eid]["source_entity_id"]
                    if s not in visited_nodes:
                        visited_nodes.add(s)
                        nxt.add(s)
            frontier = nxt

        subgraph, evidence = self.build_subgraph_payload(visited_nodes, visited_edges)
        seed_names = [self.nodes[s]["canonical_name"] for s in seeds]
        sources_hit = sorted({str(ev.get("source_id")) for ev in evidence if ev.get("source_id")})
        return {
            "status": "answered" if visited_edges else "partially_answered",
            "answer_summary": (
                f"Found {len(seeds)} seed node(s) ({', '.join(seed_names)}) with {len(visited_nodes)} node(s) and "
                f"{len(visited_edges)} grounded edge(s) within {max_hops} hop(s), backed by source(s): {sources_hit}."
            ),
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "indeterminate_or_missing": (
                [] if visited_edges else [f"Entity {seed_names} appears in text but has no direct extracted relational edges within {max_hops} hop(s)."]
            ),
        }

    def op_path_search(self, params: dict[str, Any]) -> dict[str, Any]:
        src_q = str(params.get("from_entity") or "")
        tgt_q = str(params.get("to_entity") or "")
        directed = bool(params.get("directed", False))
        max_hops = int(params.get("max_hops", 3))

        src_ids = self.resolve_entities(src_q)
        tgt_ids = set(self.resolve_entities(tgt_q))
        if not src_ids or not tgt_ids:
            missing = []
            if not src_ids:
                missing.append(f"Source entity '{src_q}' not found in graph.")
            if not tgt_ids:
                missing.append(f"Target entity '{tgt_q}' not found in graph.")
            return {
                "status": "indeterminate",
                "answer_summary": "Cannot establish a graph path because one or both endpoint entities are absent from the papers.",
                "subgraph": {"node_ids": [], "edge_ids": [], "nodes": [], "edges": []},
                "supporting_evidence": [],
                "indeterminate_or_missing": missing,
            }

        # BFS shortest path
        queue: deque[tuple[str, list[str], list[str]]] = deque()
        visited: set[str] = set()
        for s in src_ids:
            queue.append((s, [s], []))
            visited.add(s)

        found_paths: list[tuple[list[str], list[str]]] = []
        min_len: int | None = None
        while queue:
            cur, npath, epath = queue.popleft()
            if min_len is not None and len(epath) > min_len:
                break
            if cur in tgt_ids and epath:
                min_len = len(epath)
                found_paths.append((npath, epath))
                if len(found_paths) >= 3:
                    break
                continue
            if len(epath) >= max_hops:
                continue

            neighbors: list[tuple[str, str]] = []
            for eid in self.out_adj.get(cur, []):
                neighbors.append((self.edges[eid]["target_entity_id"], eid))
            if not directed:
                for eid in self.in_adj.get(cur, []):
                    neighbors.append((self.edges[eid]["source_entity_id"], eid))

            for nxt, eid in neighbors:
                if nxt not in npath:
                    if nxt in tgt_ids or nxt not in visited:
                        if nxt not in tgt_ids:
                            visited.add(nxt)
                        queue.append((nxt, npath + [nxt], epath + [eid]))

        if not found_paths:
            seed_sub, seed_ev = self.build_subgraph_payload(set(src_ids) | tgt_ids, set())
            return {
                "status": "indeterminate",
                "answer_summary": (
                    f"No grounded path exists between '{src_q}' and '{tgt_q}' within {max_hops} hops "
                    f"(directed={directed}). Their relationship cannot be determined from the provided papers."
                ),
                "subgraph": seed_sub,
                "supporting_evidence": seed_ev,
                "indeterminate_or_missing": [
                    f"No evidence-backed path connecting '{src_q}' to '{tgt_q}' within {max_hops} hops (directed={directed})."
                ],
            }

        all_n: set[str] = set()
        all_e: set[str] = set()
        path_descs: list[str] = []
        for npath, epath in found_paths:
            all_n.update(npath)
            all_e.update(epath)
            segs = []
            for i, eid in enumerate(epath):
                e = self.edges[eid]
                sn = self.nodes[e["source_entity_id"]]["canonical_name"]
                tn = self.nodes[e["target_entity_id"]]["canonical_name"]
                segs.append(f"{sn} --[{e['relation_type']}]--> {tn}")
            path_descs.append(" ; ".join(segs))

        subgraph, evidence = self.build_subgraph_payload(all_n, all_e)
        return {
            "status": "answered",
            "answer_summary": f"Found {len(found_paths)} shortest grounded path(s) of length {min_len}: " + " | ".join(path_descs),
            "paths": [{"node_ids": np, "edge_ids": ep} for np, ep in found_paths],
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "indeterminate_or_missing": [],
        }

    def op_cross_paper_compare(self, params: dict[str, Any]) -> dict[str, Any]:
        focus_entities = params.get("entities") or ([params["entity"]] if params.get("entity") else [])
        focus_types = set(params.get("entity_types") or [])

        matched_nids: set[str] = set()
        for term in focus_entities:
            matched_nids.update(self.resolve_entities(str(term)))
        if not matched_nids and focus_types:
            matched_nids = {nid for nid, n in self.nodes.items() if n.get("entity_type") in focus_types}
        if not matched_nids:
            # Default: all multi-source aligned nodes + all nodes referenced in do_not_merge
            matched_nids = {nid for nid, n in self.nodes.items() if len(n.get("sources_present") or []) >= 2}
            for rec in self.do_not_merge:
                for k in ("entity_a_id", "entity_b_id"):
                    if rec.get(k) in self.nodes:
                        matched_nids.add(rec[k])

        matched_eids: set[str] = set()
        expanded_nids = set(matched_nids)
        for nid in list(matched_nids):
            for eid in self.out_adj.get(nid, []) + self.in_adj.get(nid, []):
                matched_eids.add(eid)
                expanded_nids.add(self.edges[eid]["source_entity_id"])
                expanded_nids.add(self.edges[eid]["target_entity_id"])

        per_source_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for eid in sorted(matched_eids):
            e = self.edges[eid]
            sids = sorted({str(ev.get("source_id")) for ev in (e.get("evidence") or []) if ev.get("source_id")})
            for sid in sids:
                per_source_edges[sid].append({
                    "edge_id": eid,
                    "triple": f"{self.nodes[e['source_entity_id']]['canonical_name']} --[{e['relation_type']}]--> {self.nodes[e['target_entity_id']]['canonical_name']}",
                    "condition_scope": e.get("condition_scope"),
                    "quantitative_value": e.get("quantitative_value"),
                    "epistemic_status": e.get("epistemic_status"),
                })

        relevant_dnm = [
            rec for rec in self.do_not_merge
            if rec.get("entity_a_id") in expanded_nids or rec.get("entity_b_id") in expanded_nids
        ]
        relevant_merges = [
            rec for rec in self.merged_aliases
            if rec.get("canonical_entity_id") in expanded_nids
        ]

        subgraph, evidence = self.build_subgraph_payload(expanded_nids, matched_eids)
        sources_covered = sorted(per_source_edges.keys())
        indet = [
            "Cross-paper numerical results and experimental findings are kept strictly separated by source_id and condition_scope; "
            "no direct head-to-head superiority is inferred across papers unless explicitly tested under identical conditions."
        ]
        for rec in relevant_dnm:
            indet.append(
                f"Non-mergeable boundary ({rec.get('reason_code')}): {rec.get('entity_a_name')} vs. {rec.get('entity_b_name')} — {rec.get('rationale')}"
            )

        status = "answered" if len(sources_covered) >= 2 else ("partially_answered" if matched_eids else "indeterminate")
        return {
            "status": status,
            "answer_summary": (
                f"Compared {len(matched_nids)} focus node(s) across {len(sources_covered)} paper(s) ({sources_covered}), "
                f"retrieving {len(matched_eids)} condition-scoped edge(s), {len(relevant_merges)} concept-level alias merge(s), "
                f"and {len(relevant_dnm)} non-mergeable boundary/conflict record(s)."
            ),
            "per_source_findings": dict(per_source_edges),
            "relevant_merges": relevant_merges,
            "relevant_do_not_merge": relevant_dnm,
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "indeterminate_or_missing": indet,
        }

    def op_relation_filter(self, params: dict[str, Any]) -> dict[str, Any]:
        rel_types = set(params.get("relation_types") or [])
        epistemics = set(params.get("epistemic_statuses") or [])
        source_ids = set(params.get("source_ids") or [])

        matched_eids: set[str] = set()
        matched_nids: set[str] = set()
        for eid, e in self.edges.items():
            if rel_types and e.get("relation_type") not in rel_types:
                continue
            if epistemics and e.get("epistemic_status") not in epistemics:
                continue
            ev_sids = {str(ev.get("source_id")) for ev in (e.get("evidence") or []) if ev.get("source_id")}
            if source_ids and not (ev_sids & source_ids):
                continue
            matched_eids.add(eid)
            matched_nids.add(e["source_entity_id"])
            matched_nids.add(e["target_entity_id"])

        subgraph, evidence = self.build_subgraph_payload(matched_nids, matched_eids)
        return {
            "status": "answered" if matched_eids else "indeterminate",
            "answer_summary": (
                f"Matched {len(matched_eids)} grounded edge(s) across {len(matched_nids)} node(s) "
                f"for relation_types={sorted(rel_types) or 'ALL'}, epistemic_statuses={sorted(epistemics) or 'ALL'}, "
                f"source_ids={sorted(source_ids) or 'ALL'}."
            ),
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "indeterminate_or_missing": [] if matched_eids else ["No edges matched the specified filter criteria."],
        }

    def op_conflict_and_uncertainty(self, params: dict[str, Any]) -> dict[str, Any]:
        conflict_eids = {eid for eid, e in self.edges.items() if e.get("relation_type") in {"contradicts", "reports_limitation"}}
        node_ids: set[str] = set()
        for eid in conflict_eids:
            node_ids.add(self.edges[eid]["source_entity_id"])
            node_ids.add(self.edges[eid]["target_entity_id"])
        for rec in self.do_not_merge:
            for k in ("entity_a_id", "entity_b_id"):
                if rec.get(k) in self.nodes:
                    node_ids.add(rec[k])

        subgraph, evidence = self.build_subgraph_payload(node_ids, conflict_eids)
        for rec in self.do_not_merge:
            for ev in rec.get("evidence") or []:
                evidence.append({**ev, "bound_to": f"do_not_merge:{rec.get('conflict_id', '?')}"})

        unc_items = self.kg.get("uncertainty_and_not_reported") or []
        indet = [u.get("description", str(u)) if isinstance(u, dict) else str(u) for u in unc_items]
        return {
            "status": "answered" if (conflict_eids or self.do_not_merge or unc_items) else "partially_answered",
            "answer_summary": (
                f"Identified {len(conflict_eids)} contradiction/limitation edge(s), "
                f"{len(self.do_not_merge)} do-not-merge boundary/conflict record(s), and "
                f"{len(unc_items)} explicitly documented uncertainty/not-reported item(s)."
            ),
            "do_not_merge_records": self.do_not_merge,
            "uncertainty_items": unc_items,
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "indeterminate_or_missing": indet,
        }

    def op_unanswerable_probe(self, params: dict[str, Any]) -> dict[str, Any]:
        entity_a = str(params.get("entity_a") or "")
        entity_b = str(params.get("entity_b") or "")
        expected_rel = str(params.get("relation_type") or "")
        reason_hint = str(params.get("expected_boundary_note") or "")

        a_ids = set(self.resolve_entities(entity_a))
        b_ids = set(self.resolve_entities(entity_b))
        direct_edges: set[str] = set()
        for eid, e in self.edges.items():
            s, t = e["source_entity_id"], e["target_entity_id"]
            if ((s in a_ids and t in b_ids) or (s in b_ids and t in a_ids)):
                if not expected_rel or e.get("relation_type") == expected_rel:
                    direct_edges.add(eid)

        if direct_edges:
            nids = set()
            for eid in direct_edges:
                nids.add(self.edges[eid]["source_entity_id"])
                nids.add(self.edges[eid]["target_entity_id"])
            subgraph, evidence = self.build_subgraph_payload(nids, direct_edges)
            return {
                "status": "answered",
                "answer_summary": f"Direct grounded relation exists between '{entity_a}' and '{entity_b}' ({len(direct_edges)} edge(s)).",
                "subgraph": subgraph,
                "supporting_evidence": evidence,
                "indeterminate_or_missing": [],
            }

        rel_nids = a_ids | b_ids
        subgraph, evidence = self.build_subgraph_payload(rel_nids, set())
        msg = (
            f"Indeterminate: No direct grounded '{expected_rel or 'any'}' edge links '{entity_a}' and '{entity_b}' in the corpus."
        )
        if reason_hint:
            msg += f" {reason_hint}"
        return {
            "status": "indeterminate",
            "answer_summary": msg,
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "indeterminate_or_missing": [msg],
        }

    def run_query(self, spec: dict[str, Any], kg_path: str) -> dict[str, Any]:
        qid = str(spec.get("query_id") or "q")
        question = str(spec.get("question") or "")
        op = str(spec.get("operator") or "entity_neighborhood")
        params = dict(spec.get("parameters") or {})

        dispatch = {
            "entity_neighborhood": self.op_entity_neighborhood,
            "path_search": self.op_path_search,
            "cross_paper_compare": self.op_cross_paper_compare,
            "relation_filter": self.op_relation_filter,
            "conflict_and_uncertainty": self.op_conflict_and_uncertainty,
            "unanswerable_probe": self.op_unanswerable_probe,
        }
        fn = dispatch.get(op)
        if fn is None:
            res = {
                "status": "indeterminate",
                "answer_summary": f"Unsupported query operator '{op}'.",
                "subgraph": {"node_ids": [], "edge_ids": [], "nodes": [], "edges": []},
                "supporting_evidence": [],
                "indeterminate_or_missing": [f"Unknown operator: {op}"],
            }
        else:
            res = fn(params)

        return {
            "query_id": qid,
            "question": question,
            "operator": op,
            "parameters": params,
            "executed_command": f"python3 scripts/query_kg.py --kg {kg_path} --query-id {qid} --operator {op}",
            **res,
        }

    def generate_default_queries(self) -> list[dict[str, Any]]:
        """Generate 4 deterministic, topology-grounded queries when no custom spec is provided."""
        deg = Counter()
        for e in self.edges.values():
            deg[e["source_entity_id"]] += 1
            deg[e["target_entity_id"]] += 1
        top_nid = deg.most_common(1)[0][0] if deg else (next(iter(self.nodes), ""))
        top_name = self.nodes[top_nid]["canonical_name"] if top_nid in self.nodes else "core entity"

        return [
            {
                "query_id": "q1_core_neighborhood",
                "question": f"What grounded relations, conditions, and textual evidence surround the highest-connectivity entity '{top_name}'?",
                "operator": "entity_neighborhood",
                "parameters": {"entity_id": top_nid, "max_hops": 1},
            },
            {
                "query_id": "q2_cross_paper_comparison",
                "question": "How do the independent papers compare on shared concepts/methods while keeping paper-specific conditions and non-mergeable instances separate?",
                "operator": "cross_paper_compare",
                "parameters": {},
            },
            {
                "query_id": "q3_author_empirical_claims",
                "question": "Which direct author-claimed empirical comparisons, metric evaluations, or method usages are backed by verbatim textual evidence (excluding cited background)?",
                "operator": "relation_filter",
                "parameters": {
                    "relation_types": ["achieves_metric", "outperforms", "compares_with", "evaluates_on", "uses"],
                    "epistemic_statuses": ["author_claim"],
                },
            },
            {
                "query_id": "q4_conflicts_and_boundaries",
                "question": "What cross-paper non-mergeable objects, contradictions, limitations, and indeterminate/unreported boundaries exist in the corpus?",
                "operator": "conflict_and_uncertainty",
                "parameters": {},
            },
        ]


def export_graphml(kg: dict[str, Any], out_path: Path) -> None:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="d_name" for="node" attr.name="canonical_name" attr.type="string"/>',
        '  <key id="d_type" for="node" attr.name="entity_type" attr.type="string"/>',
        '  <key id="d_sources" for="node" attr.name="sources_present" attr.type="string"/>',
        '  <key id="d_aliases" for="node" attr.name="aliases" attr.type="string"/>',
        '  <key id="d_epistemic" for="node" attr.name="epistemic_status" attr.type="string"/>',
        '  <key id="e_rel" for="edge" attr.name="relation_type" attr.type="string"/>',
        '  <key id="e_epistemic" for="edge" attr.name="epistemic_status" attr.type="string"/>',
        '  <key id="e_cond" for="edge" attr.name="condition_scope" attr.type="string"/>',
        '  <key id="e_val" for="edge" attr.name="quantitative_value" attr.type="string"/>',
        '  <key id="e_sources" for="edge" attr.name="evidence_sources" attr.type="string"/>',
        '  <graph id="LiteratureKG" edgedefault="directed">',
    ]
    for n in kg.get("nodes") or []:
        nid = xml_escape(str(n["entity_id"]))
        lines.append(f'    <node id="{nid}">')
        lines.append(f'      <data key="d_name">{xml_escape(str(n.get("canonical_name", "")))}</data>')
        lines.append(f'      <data key="d_type">{xml_escape(str(n.get("entity_type", "")))}</data>')
        lines.append(f'      <data key="d_sources">{xml_escape(",".join(n.get("sources_present") or []))}</data>')
        lines.append(f'      <data key="d_aliases">{xml_escape("; ".join(n.get("aliases") or []))}</data>')
        lines.append(f'      <data key="d_epistemic">{xml_escape(str(n.get("epistemic_status", "")))}</data>')
        lines.append("    </node>")
    for e in kg.get("edges") or []:
        eid = xml_escape(str(e["edge_id"]))
        src = xml_escape(str(e["source_entity_id"]))
        tgt = xml_escape(str(e["target_entity_id"]))
        esrcs = sorted({str(ev.get("source_id")) for ev in (e.get("evidence") or []) if ev.get("source_id")})
        lines.append(f'    <edge id="{eid}" source="{src}" target="{tgt}">')
        lines.append(f'      <data key="e_rel">{xml_escape(str(e.get("relation_type", "")))}</data>')
        lines.append(f'      <data key="e_epistemic">{xml_escape(str(e.get("epistemic_status", "")))}</data>')
        lines.append(f'      <data key="e_cond">{xml_escape(str(e.get("condition_scope") or ""))}</data>')
        lines.append(f'      <data key="e_val">{xml_escape(str(e.get("quantitative_value") or ""))}</data>')
        lines.append(f'      <data key="e_sources">{xml_escape(",".join(esrcs))}</data>')
        lines.append("    </edge>")
    lines.append("  </graph>")
    lines.append("</graphml>")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def export_jsonld(kg: dict[str, Any], out_path: Path) -> None:
    graph_items: list[dict[str, Any]] = []
    for n in kg.get("nodes") or []:
        graph_items.append({
            "@id": f"urn:litkg:entity:{n['entity_id']}",
            "@type": f"litkg:{n.get('entity_type', 'Concept')}",
            "name": n.get("canonical_name"),
            "alternateName": n.get("aliases") or [],
            "sourcesPresent": n.get("sources_present") or [],
            "epistemicStatus": n.get("epistemic_status"),
            "evidence": n.get("evidence") or [],
        })
    for e in kg.get("edges") or []:
        graph_items.append({
            "@id": f"urn:litkg:edge:{e['edge_id']}",
            "@type": "litkg:GroundedRelation",
            "subject": f"urn:litkg:entity:{e['source_entity_id']}",
            "predicate": f"litkg:{e.get('relation_type')}",
            "object": f"urn:litkg:entity:{e['target_entity_id']}",
            "epistemicStatus": e.get("epistemic_status"),
            "conditionScope": e.get("condition_scope"),
            "quantitativeValue": e.get("quantitative_value"),
            "evidence": e.get("evidence") or [],
        })
    doc = {
        "@context": {
            "litkg": "https://example.org/litkg/vocab#",
            "name": "http://schema.org/name",
            "alternateName": "http://schema.org/alternateName",
            "subject": {"@id": "http://www.w3.org/1999/02/22-rdf-syntax-ns#subject", "@type": "@id"},
            "object": {"@id": "http://www.w3.org/1999/02/22-rdf-syntax-ns#object", "@type": "@id"},
            "predicate": "http://www.w3.org/1999/02/22-rdf-syntax-ns#predicate",
        },
        "case_id": kg.get("case_id"),
        "@graph": graph_items,
    }
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def export_markdown_report(kg: dict[str, Any], query_results: list[dict[str, Any]], out_path: Path) -> None:
    node_map = {n["entity_id"]: n for n in (kg.get("nodes") or [])}
    lines = [
        f"# Literature Knowledge Graph Report — `{kg.get('case_id')}`",
        "",
        f"> {kg.get('domain_summary', '')}",
        "",
        "## 1. Grounded Sources (Metadata Isolated)",
        "| source_id | role | DOI | Title | License | Location Scheme |",
        "|---|---|---|---|---|---|",
    ]
    for sid, s in (kg.get("sources") or {}).items():
        lines.append(
            f"| `{sid}` | {s.get('role', '')} | {s.get('doi') or 'N/A'} | "
            f"{str(s.get('title') or 'N/A').replace('|', '/')} | {s.get('license') or 'N/A'} | `{s.get('location_scheme', 'jats_paragraph_id')}` |"
        )

    lines.extend([
        "",
        f"## 2. Entities ({len(kg.get('nodes') or [])})",
        "| ID | Canonical Name | Type | Sources | Aliases | Primary Anchor |",
        "|---|---|---|---|---|---|",
    ])
    for n in kg.get("nodes") or []:
        ev0 = (n.get("evidence") or [{}])[0]
        anc = f"`{ev0.get('source_id', '?')}:{ev0.get('paragraph_id', '?')}`" if ev0 else "none"
        lines.append(
            f"| `{n['entity_id']}` | {n['canonical_name'].replace('|', '/')} | `{n['entity_type']}` | "
            f"{', '.join(n.get('sources_present') or [])} | {', '.join(n.get('aliases') or [])} | {anc} |"
        )

    lines.extend([
        "",
        f"## 3. Directed Evidence-Backed Relations ({len(kg.get('edges') or [])})",
        "| Edge | Source → Target | Relation | Epistemic | Condition Scope | Anchor |",
        "|---|---|---|---|---|---|",
    ])
    for e in kg.get("edges") or []:
        sn = node_map.get(e["source_entity_id"], {}).get("canonical_name", e["source_entity_id"])
        tn = node_map.get(e["target_entity_id"], {}).get("canonical_name", e["target_entity_id"])
        ev0 = (e.get("evidence") or [{}])[0]
        anc = f"`{ev0.get('source_id', '?')}:{ev0.get('paragraph_id', '?')}`" if ev0 else "none"
        cond = str(e.get("condition_scope") or "").replace("|", "/")
        lines.append(
            f"| `{e['edge_id']}` | {sn.replace('|', '/')} → {tn.replace('|', '/')} | `{e['relation_type']}` | "
            f"`{e.get('epistemic_status')}` | {cond} | {anc} |"
        )

    # Mermaid subgraph preview (capped at 28 edges for readability)
    lines.extend(["", "## 4. Visual Graph Overview (Mermaid)", "", "```mermaid", "graph LR"])
    for n in (kg.get("nodes") or [])[:40]:
        safe_lbl = f"{n['canonical_name']} ({n['entity_type']})".replace('"', "'")
        lines.append(f'  {n["entity_id"]}["{safe_lbl}"]')
    for e in (kg.get("edges") or [])[:35]:
        rel = str(e.get("relation_type", "rel")).replace('"', "'")
        lines.append(f'  {e["source_entity_id"]} -->|"{rel}"| {e["target_entity_id"]}')
    lines.append("```")

    alignment = kg.get("alignment") or {}
    lines.extend(["", "## 5. Dual-Track Cross-Paper Alignment & Non-Merge Audit"])
    lines.append(f"### 5.1 Permitted Concept-Level Merges ({len(alignment.get('merged_aliases') or [])})")
    for r in alignment.get("merged_aliases") or []:
        lines.append(
            f"- **`{r.get('canonical_entity_id')}` {r.get('canonical_name')}** (aliases: {r.get('aliases')}, sources: {r.get('sources_covered')}): {r.get('merge_rationale')}"
        )
    lines.append(f"\n### 5.2 Explicit Do-Not-Merge / Conflict Boundaries ({len(alignment.get('do_not_merge') or [])})")
    for r in alignment.get("do_not_merge") or []:
        lines.append(
            f"- **`{r.get('conflict_id', 'dnm')}` [{r.get('reason_code')}]**: "
            f"`{r.get('entity_a_id')}` ({r.get('entity_a_name')}) ≠ `{r.get('entity_b_id')}` ({r.get('entity_b_name')}) — {r.get('rationale')}"
        )

    lines.extend(["", f"## 6. Executed Graph Queries ({len(query_results)})"])
    for q in query_results:
        lines.extend([
            f"### {q['query_id']}: {q['question']}",
            f"- Operator: `{q['operator']}` | Status: **`{q['status']}`** | Matched: {len(q['subgraph']['nodes'])} nodes, {len(q['subgraph']['edges'])} edges",
            f"- Answer: {q['answer_summary']}",
        ])
        if q.get("supporting_evidence"):
            lines.append("- Key Supporting Evidence:")
            for ev in q["supporting_evidence"][:6]:
                lines.append(f'  - `{ev.get("source_id")}:{ev.get("paragraph_id")}`: "{str(ev.get("quote", ""))[:200]}"')
        if q.get("indeterminate_or_missing"):
            lines.append("- Indeterminate / Unestablished Boundaries:")
            for item in q["indeterminate_or_missing"]:
                lines.append(f"  - {item}")
        lines.append("")

    lines.append("## 7. Uncertainty, Missing Modalities & Not-Reported Items")
    for u in kg.get("uncertainty_and_not_reported") or []:
        if isinstance(u, dict):
            lines.append(f"- **[{u.get('category', 'note')}]** {u.get('description', '')}")
        else:
            lines.append(f"- {u}")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Execute deterministic KG queries and export graph artifacts.")
    parser.add_argument("--kg", type=Path, default=Path("/app/work/kg_verified.json"), help="Verified KG JSON input.")
    parser.add_argument("--queries-spec", type=Path, default=None, help="JSON file listing query specs (list or {'queries': [...]}).")
    parser.add_argument("--out-dir", type=Path, default=Path("/app/output"), help="Output directory for graph artifacts.")
    parser.add_argument("--queries-out", type=Path, default=Path("/app/work/query_results.json"), help="Output JSON for executed query results.")
    args = parser.parse_args()

    kg = json.loads(args.kg.read_text(encoding="utf-8"))
    engine = KnowledgeGraphEngine(kg)

    if args.queries_spec and args.queries_spec.exists():
        raw_spec = json.loads(args.queries_spec.read_text(encoding="utf-8"))
        specs = raw_spec["queries"] if isinstance(raw_spec, dict) and isinstance(raw_spec.get("queries"), list) else raw_spec
    else:
        specs = engine.generate_default_queries()

    # Ensure >= 3 executed queries by supplementing defaults if custom spec had fewer than 3
    if len(specs) < 3:
        existing_ids = {s.get("query_id") for s in specs}
        for d in engine.generate_default_queries():
            if d["query_id"] not in existing_ids:
                specs.append(d)
                if len(specs) >= 3:
                    break

    results = [engine.run_query(s, str(args.kg)) for s in specs]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.queries_out.parent.mkdir(parents=True, exist_ok=True)

    (args.out_dir / "knowledge_graph.json").write_text(json.dumps(kg, ensure_ascii=False, indent=2), encoding="utf-8")
    export_graphml(kg, args.out_dir / "knowledge_graph.graphml")
    export_jsonld(kg, args.out_dir / "knowledge_graph.jsonld")
    export_markdown_report(kg, results, args.out_dir / "kg_report.md")
    args.queries_out.write_text(json.dumps({"case_id": kg.get("case_id"), "queries": results}, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "ok",
        "queries_executed": len(results),
        "query_statuses": {r["query_id"]: r["status"] for r in results},
        "artifacts": [
            str(args.out_dir / "knowledge_graph.json"),
            str(args.out_dir / "knowledge_graph.graphml"),
            str(args.out_dir / "knowledge_graph.jsonld"),
            str(args.out_dir / "kg_report.md"),
            str(args.queries_out),
        ],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
