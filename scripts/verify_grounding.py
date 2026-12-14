#!/usr/bin/env python3
"""Deterministic zero-hallucination grounding & contract verifier for Literature KG.

Verifies every node, edge, and alignment record against /app/work/corpus_index.json:
- Exact source_id and paragraph_id membership
- Verbatim substring matching (with automatic char_span backfill)
- Prohibition of fabricated PDF page numbers when no real PDF pages exist
- Cross-paper metadata isolation (no primary DOI/title copied onto secondary)
- Controlled entity/relation taxonomy & graph referential integrity
- Epistemic status vs. citation-cue audit (author_claim vs. cited_work)
- Cross-paper numeric/condition isolation on empirical edges
- Dual-paper coverage & honest modality/uncertainty reporting
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


CONTROLLED_ENTITY_TYPES = {
    "Researcher", "Material", "Method", "Task", "Dataset",
    "Metric", "Condition", "Finding", "Concept",
}
CONTROLLED_RELATION_TYPES = {
    "uses", "evaluates_on", "measured_by", "achieves_metric",
    "compares_with", "outperforms", "supports", "contradicts",
    "modifies_or_controls", "part_of", "derived_from", "reports_limitation",
}
CONDITION_REQUIRED_RELS = {"achieves_metric", "outperforms", "compares_with", "contradicts"}
VALID_EPISTEMIC = {"author_claim", "cited_work", "hypothesis", "unverified_or_not_reported"}

FAKE_PAGE_RE = re.compile(
    r"(?<!no\s)(?<!without\s)(?<!not\s)\b(?:pdf\s*page\s*\d+|page\s+\d+|p\.\s*\d+|pp\.\s*\d+)\b|第\s*\d+\s*页",
    re.IGNORECASE,
)
DISCLAIMER_RE = re.compile(r"(?:no\s+pdf\s+page|without\s+pdf\s+page|not\s+(?:a\s+)?pdf\s+page|无\s*pdf\s*页|不是.*pdf\s*页|不得把自建页)", re.IGNORECASE)
CITED_CUE_RE = re.compile(
    r"\b(?:et\s+al\.|previous\s+(?:work|stud(?:y|ies))|prior\s+(?:work|stud(?:y|ies))|earlier\s+stud(?:y|ies)|"
    r"has\s+been\s+reported|have\s+been\s+reported|was\s+reported\s+by|according\s+to)\b",
    re.IGNORECASE,
)


def canonicalize_for_match(text: str) -> tuple[str, list[int]]:
    """Normalize scientific Unicode punctuation/dashes/micro-sign/spaces while keeping exact char index map."""
    char_map = {
        "\u2018": "'", "\u2019": "'", "\u2032": "'",
        "\u201c": '"', "\u201d": '"', "\u2033": '"',
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
        "\u00b5": "\u03bc",  # MICRO SIGN -> GREEK SMALL LETTER MU
        "\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u200a": " ", "\u2002": " ", "\u2003": " ",
    }
    ligatures = {"\ufb01": "fi", "\ufb02": "fl", "\ufb00": "ff", "\ufb03": "ffi", "\ufb04": "ffl"}
    drop_chars = {"\u200b", "\u200c", "\u200d", "\ufeff", "\u00ad"}
    norm_chars: list[str] = []
    idx_map: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        if ch in drop_chars:
            continue
        if ch in ligatures:
            for lc in ligatures[ch]:
                norm_chars.append(lc)
                idx_map.append(i)
            prev_space = False
            continue
        ch = char_map.get(ch, ch)
        if ch.isspace():
            if not prev_space:
                norm_chars.append(" ")
                idx_map.append(i)
                prev_space = True
        else:
            norm_chars.append(ch)
            idx_map.append(i)
            prev_space = False
    if norm_chars and norm_chars[-1] == " ":
        norm_chars.pop()
        idx_map.pop()
    return "".join(norm_chars), idx_map


def find_verbatim_span(paragraph_text: str, quote: str) -> tuple[bool, list[int] | None, str]:
    """Verify quote is a verbatim substring of paragraph_text. Returns (ok, [start, end], mode)."""
    q = (quote or "").strip()
    if not q:
        return False, None, "empty_quote"
    if len(q) < 8:
        return False, None, "quote_too_short"

    # 1. Exact substring match
    pos = paragraph_text.find(q)
    if pos >= 0:
        return True, [pos, pos + len(q)], "exact"

    # 2. Normalized whitespace/punctuation match (still verbatim wording)
    norm_p, p_map = canonicalize_for_match(paragraph_text)
    norm_q, _ = canonicalize_for_match(q)
    if norm_q:
        npos = norm_p.find(norm_q)
        if npos >= 0:
            orig_start = p_map[npos]
            orig_end = p_map[min(npos + len(norm_q) - 1, len(p_map) - 1)] + 1
            return True, [orig_start, orig_end], "normalized_exact"
        # Case-insensitive fallback check only if exact case differed at sentence start
        npos_ci = norm_p.lower().find(norm_q.lower())
        if npos_ci >= 0:
            orig_start = p_map[npos_ci]
            orig_end = p_map[min(npos_ci + len(norm_q) - 1, len(p_map) - 1)] + 1
            return True, [orig_start, orig_end], "case_insensitive_exact"

    return False, None, "mismatch"


def best_sentence_hint(paragraph_text: str, quote: str) -> str:
    sents = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", paragraph_text) if s.strip()]
    if not sents:
        return paragraph_text[:220]
    best = max(sents, key=lambda s: difflib.SequenceMatcher(None, quote.lower(), s.lower()).ratio())
    return best[:260]


def verify_kg(kg: dict[str, Any], corpus_index: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    verified_kg = copy.deepcopy(kg)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    has_pdf_pages = bool(corpus_index.get("has_pdf_page_numbers", False))
    sources = corpus_index.get("sources") or {}
    valid_sources = set(sources.keys())

    # Build O(1) lookup: (source_id, paragraph_id) -> paragraph dict
    para_map: dict[tuple[str, str], dict[str, Any]] = {}
    paras_by_source: dict[str, list[str]] = {}
    for p in corpus_index.get("paragraphs") or []:
        sid = str(p["source_id"])
        pid = str(p["paragraph_id"])
        para_map[(sid, pid)] = p
        paras_by_source.setdefault(sid, []).append(pid)

    stats = {
        "total_evidence_items": 0,
        "verified_evidence_items": 0,
        "failed_evidence_items": 0,
        "nodes_total": len(verified_kg.get("nodes") or []),
        "nodes_verified": 0,
        "edges_total": len(verified_kg.get("edges") or []),
        "edges_verified": 0,
        "node_counts_by_source": Counter(),
        "edge_counts_by_source": Counter(),
        "epistemic_counts": Counter(),
    }

    def check_evidence_list(owner_kind: str, owner_id: str, ev_list: list[dict[str, Any]], epistemic: str | None = None) -> int:
        passed = 0
        if not ev_list:
            errors.append({
                "code": "MISSING_EVIDENCE",
                "owner": f"{owner_kind}:{owner_id}",
                "message": f"{owner_kind} '{owner_id}' has no evidence anchors.",
            })
            return 0
        for idx, ev in enumerate(ev_list):
            stats["total_evidence_items"] += 1
            sid = str(ev.get("source_id") or "")
            pid = str(ev.get("paragraph_id") or "")
            quote = str(ev.get("quote") or "")
            loc_type = str(ev.get("location_type") or "")

            if not has_pdf_pages:
                if loc_type.lower() == "pdf_page" or (FAKE_PAGE_RE.search(pid) and not DISCLAIMER_RE.search(pid)):
                    errors.append({
                        "code": "FABRICATED_PDF_PAGE",
                        "owner": f"{owner_kind}:{owner_id}[ev#{idx}]",
                        "message": f"No PDF pages exist in corpus, but evidence uses location_type='{loc_type}', paragraph_id='{pid}'.",
                    })
                    stats["failed_evidence_items"] += 1
                    ev["verified"] = False
                    continue

            if sid not in valid_sources:
                errors.append({
                    "code": "INVALID_SOURCE_ID",
                    "owner": f"{owner_kind}:{owner_id}[ev#{idx}]",
                    "message": f"Unknown source_id='{sid}'. Valid source_ids: {sorted(valid_sources)}.",
                })
                stats["failed_evidence_items"] += 1
                ev["verified"] = False
                continue

            para = para_map.get((sid, pid))
            if para is None:
                sample_pids = paras_by_source.get(sid, [])[:8]
                errors.append({
                    "code": "INVALID_PARAGRAPH_ID",
                    "owner": f"{owner_kind}:{owner_id}[ev#{idx}]",
                    "message": f"paragraph_id='{pid}' not found in source '{sid}'. Example valid IDs: {sample_pids}.",
                })
                stats["failed_evidence_items"] += 1
                ev["verified"] = False
                continue

            ok, span, mode = find_verbatim_span(para["text"], quote)
            if not ok:
                hint = best_sentence_hint(para["text"], quote)
                # Scan other paragraphs in same/other source to catch mistyped paragraph_id quickly
                found_elsewhere = None
                for cand_pid in paras_by_source.get(sid, []):
                    if cand_pid == pid:
                        continue
                    c_ok, _, _ = find_verbatim_span(para_map[(sid, cand_pid)]["text"], quote)
                    if c_ok:
                        found_elsewhere = {"source_id": sid, "paragraph_id": cand_pid}
                        break
                if found_elsewhere is None:
                    for (other_sid, other_pid), other_para in para_map.items():
                        if other_sid == sid:
                            continue
                        c_ok, _, _ = find_verbatim_span(other_para["text"], quote)
                        if c_ok:
                            found_elsewhere = {"source_id": other_sid, "paragraph_id": other_pid}
                            break
                err_item: dict[str, Any] = {
                    "code": "QUOTE_NOT_VERBATIM",
                    "owner": f"{owner_kind}:{owner_id}[ev#{idx}]",
                    "source_id": sid,
                    "paragraph_id": pid,
                    "quote": quote[:180],
                    "reason": mode,
                    "closest_sentence_in_paragraph": hint,
                    "message": f"Quote in {owner_kind}:{owner_id} is not a verbatim substring of {sid}:{pid} ({mode}).",
                }
                if found_elsewhere is not None:
                    err_item["quote_actually_found_in"] = found_elsewhere
                errors.append(err_item)
                stats["failed_evidence_items"] += 1
                ev["verified"] = False
                continue

            ev["verified"] = True
            ev["match_mode"] = mode
            ev["char_span"] = span
            ev["section"] = para.get("section", "Body")
            if not ev.get("location_type"):
                ev["location_type"] = para.get("location_type", "jats_paragraph_id")
            stats["verified_evidence_items"] += 1
            passed += 1

            # Audit epistemic status vs. citation cues
            if epistemic == "author_claim" and CITED_CUE_RE.search(quote):
                warnings.append({
                    "code": "POSSIBLE_CITED_WORK_AS_AUTHOR_CLAIM",
                    "owner": f"{owner_kind}:{owner_id}[ev#{idx}]",
                    "message": f"Quote contains citation cue ('{CITED_CUE_RE.search(quote).group(0)}') while epistemic_status='author_claim'; confirm this is not prior work.",
                })
        return passed

    # 1. Metadata isolation check across papers
    if len(valid_sources) >= 2:
        s_list = list(sources.values())
        for i in range(len(s_list)):
            for j in range(i + 1, len(s_list)):
                a, b = s_list[i], s_list[j]
                if a.get("doi") and b.get("doi") and str(a["doi"]).strip().lower() == str(b["doi"]).strip().lower():
                    errors.append({
                        "code": "CROSS_PAPER_DOI_POLLUTION",
                        "owner": f"{a['source_id']} vs {b['source_id']}",
                        "message": f"Two supposedly independent sources share identical DOI '{a['doi']}'; verify primary DOI was not copied onto secondary.",
                    })
                if a.get("title") and b.get("title") and str(a["title"]).strip().lower() == str(b["title"]).strip().lower():
                    errors.append({
                        "code": "CROSS_PAPER_TITLE_POLLUTION",
                        "owner": f"{a['source_id']} vs {b['source_id']}",
                        "message": f"Two sources share identical title '{a['title']}'.",
                    })

    # 2. Verify nodes
    node_ids: set[str] = set()
    for n in verified_kg.get("nodes") or []:
        nid = str(n.get("entity_id") or "")
        if not nid:
            errors.append({"code": "MISSING_ENTITY_ID", "owner": "node", "message": "Node missing entity_id."})
            continue
        if nid in node_ids:
            errors.append({"code": "DUPLICATE_ENTITY_ID", "owner": f"node:{nid}", "message": f"Duplicate entity_id '{nid}'."})
        node_ids.add(nid)

        et = str(n.get("entity_type") or "")
        if et not in CONTROLLED_ENTITY_TYPES:
            warnings.append({
                "code": "NON_STANDARD_ENTITY_TYPE",
                "owner": f"node:{nid}",
                "message": f"entity_type='{et}' is outside controlled set {sorted(CONTROLLED_ENTITY_TYPES)}.",
            })

        ep = str(n.get("epistemic_status") or "author_claim")
        if ep not in VALID_EPISTEMIC:
            warnings.append({"code": "NON_STANDARD_EPISTEMIC", "owner": f"node:{nid}", "message": f"epistemic_status='{ep}' not in {sorted(VALID_EPISTEMIC)}."})
        stats["epistemic_counts"][ep] += 1

        passed = check_evidence_list("node", nid, n.get("evidence") or [], epistemic=ep)
        if passed > 0:
            stats["nodes_verified"] += 1
        for sid in sorted({str(ev.get("source_id")) for ev in (n.get("evidence") or []) if ev.get("verified")}):
            stats["node_counts_by_source"][sid] += 1

    # 3. Verify edges
    edge_ids: set[str] = set()
    for e in verified_kg.get("edges") or []:
        eid = str(e.get("edge_id") or "")
        if eid in edge_ids:
            errors.append({"code": "DUPLICATE_EDGE_ID", "owner": f"edge:{eid}", "message": f"Duplicate edge_id '{eid}'."})
        edge_ids.add(eid)

        src = str(e.get("source_entity_id") or "")
        tgt = str(e.get("target_entity_id") or "")
        if src not in node_ids:
            errors.append({"code": "DANGLING_EDGE_SOURCE", "owner": f"edge:{eid}", "message": f"source_entity_id='{src}' does not exist in nodes."})
        if tgt not in node_ids:
            errors.append({"code": "DANGLING_EDGE_TARGET", "owner": f"edge:{eid}", "message": f"target_entity_id='{tgt}' does not exist in nodes."})

        rel = str(e.get("relation_type") or "")
        if rel not in CONTROLLED_RELATION_TYPES:
            warnings.append({
                "code": "NON_STANDARD_RELATION_TYPE",
                "owner": f"edge:{eid}",
                "message": f"relation_type='{rel}' is outside controlled taxonomy {sorted(CONTROLLED_RELATION_TYPES)}.",
            })

        ep = str(e.get("epistemic_status") or "author_claim")
        if ep not in VALID_EPISTEMIC:
            warnings.append({"code": "NON_STANDARD_EPISTEMIC", "owner": f"edge:{eid}", "message": f"epistemic_status='{ep}' invalid."})

        cond = str(e.get("condition_scope") or "").strip()
        if rel in CONDITION_REQUIRED_RELS and not cond:
            errors.append({
                "code": "MISSING_CONDITION_SCOPE",
                "owner": f"edge:{eid}",
                "message": f"Empirical/comparative relation '{rel}' requires non-empty condition_scope.",
            })

        ev_list = e.get("evidence") or []
        passed = check_evidence_list("edge", eid, ev_list, epistemic=ep)
        if passed > 0:
            stats["edges_verified"] += 1

        ev_sids = sorted({str(ev.get("source_id")) for ev in ev_list if ev.get("verified")})
        for sid in ev_sids:
            stats["edge_counts_by_source"][sid] += 1
        if len(ev_sids) > 1 and rel in {"achieves_metric", "outperforms"}:
            errors.append({
                "code": "CROSS_PAPER_MERGED_EMPIRICAL_EDGE",
                "owner": f"edge:{eid}",
                "message": f"Edge '{eid}' ({rel}) combines evidence from multiple papers {ev_sids}. Split into per-paper condition-scoped edges.",
            })

    # 4. Verify alignment records (merged_aliases & do_not_merge)
    alignment = verified_kg.get("alignment") or {}
    merged_aliases = alignment.get("merged_aliases") or []
    do_not_merge = alignment.get("do_not_merge") or []

    for idx, rec in enumerate(merged_aliases):
        cid = str(rec.get("canonical_entity_id") or "")
        if cid and cid not in node_ids:
            errors.append({"code": "INVALID_ALIGNMENT_NODE_ID", "owner": f"merged_aliases[{idx}]", "message": f"canonical_entity_id='{cid}' not in nodes."})
        if not str(rec.get("merge_rationale") or "").strip():
            errors.append({"code": "MISSING_MERGE_RATIONALE", "owner": f"merged_aliases[{idx}]", "message": "merged_aliases record lacks merge_rationale."})
        check_evidence_list("merged_alias", cid or f"idx_{idx}", rec.get("evidence") or [])

    for idx, rec in enumerate(do_not_merge):
        cid = str(rec.get("conflict_id") or f"dnm_{idx}")
        for k in ("entity_a_id", "entity_b_id"):
            val = str(rec.get(k) or "")
            if val and val not in node_ids:
                errors.append({"code": "INVALID_DNM_NODE_ID", "owner": f"do_not_merge:{cid}", "message": f"{k}='{val}' not in nodes."})
        if not str(rec.get("rationale") or "").strip():
            errors.append({"code": "MISSING_DNM_RATIONALE", "owner": f"do_not_merge:{cid}", "message": "do_not_merge record lacks rationale."})
        check_evidence_list("do_not_merge", cid, rec.get("evidence") or [])

    # 5. Check multi-paper coverage & dual-track completeness
    non_empty_sources = [sid for sid, pids in paras_by_source.items() if pids]
    if len(non_empty_sources) >= 2:
        for sid in non_empty_sources:
            if stats["node_counts_by_source"][sid] == 0:
                errors.append({
                    "code": "UNCOVERED_SOURCE_NODES",
                    "owner": f"source:{sid}",
                    "message": f"Source '{sid}' has {len(paras_by_source[sid])} paragraphs but 0 verified KG nodes.",
                })
            if stats["edge_counts_by_source"][sid] == 0:
                errors.append({
                    "code": "UNCOVERED_SOURCE_EDGES",
                    "owner": f"source:{sid}",
                    "message": f"Source '{sid}' has {len(paras_by_source[sid])} paragraphs but 0 verified KG edges.",
                })
        if len(do_not_merge) == 0:
            warnings.append({
                "code": "EMPTY_DO_NOT_MERGE",
                "owner": "alignment.do_not_merge",
                "message": "Multi-paper KG has 0 do_not_merge records; verify whether any shared generic terms/samples/conditions or conflicts must be explicitly separated.",
            })

    # 6. Check honest uncertainty & fake page claims in free text fields
    unc = verified_kg.get("uncertainty_and_not_reported") or []
    if not unc:
        warnings.append({
            "code": "EMPTY_UNCERTAINTY_LIST",
            "owner": "uncertainty_and_not_reported",
            "message": "uncertainty_and_not_reported is empty; explicitly note missing modalities (figure pixels, supplementary files, PDF page numbers) and unestablished relations.",
        })

    if not has_pdf_pages:
        for field_name, text_val in [("domain_summary", str(verified_kg.get("domain_summary") or ""))]:
            if FAKE_PAGE_RE.search(text_val) and not DISCLAIMER_RE.search(text_val):
                errors.append({
                    "code": "FABRICATED_PDF_PAGE_IN_TEXT",
                    "owner": field_name,
                    "message": f"Text in '{field_name}' mentions a PDF page number even though no PDF pages exist.",
                })

    pass_rate = (
        round(stats["verified_evidence_items"] / stats["total_evidence_items"], 4)
        if stats["total_evidence_items"] > 0
        else 0.0
    )

    report = {
        "case_id": verified_kg.get("case_id"),
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "evidence_grounding_pass_rate": pass_rate,
        "stats": {
            **stats,
            "node_counts_by_source": dict(stats["node_counts_by_source"]),
            "edge_counts_by_source": dict(stats["edge_counts_by_source"]),
            "epistemic_counts": dict(stats["epistemic_counts"]),
        },
        "errors": errors,
        "warnings": warnings,
    }
    return verified_kg, report


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify KG grounding against indexed original papers.")
    parser.add_argument("--kg", type=Path, default=Path("/app/work/kg_aligned.json"), help="Aligned KG JSON path.")
    parser.add_argument("--index", type=Path, default=Path("/app/work/corpus_index.json"), help="Corpus index JSON path.")
    parser.add_argument("--verified-out", type=Path, default=Path("/app/work/kg_verified.json"), help="Output KG JSON with verified char_span annotations.")
    parser.add_argument("--report-out", type=Path, default=Path("/app/work/grounding_report.json"), help="Output grounding report JSON.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any blocking grounding errors remain.")
    args = parser.parse_args()

    kg = json.loads(args.kg.read_text(encoding="utf-8"))
    corpus_index = json.loads(args.index.read_text(encoding="utf-8"))

    verified_kg, report = verify_kg(kg, corpus_index)
    args.verified_out.parent.mkdir(parents=True, exist_ok=True)
    args.verified_out.write_text(json.dumps(verified_kg, ensure_ascii=False, indent=2), encoding="utf-8")
    args.report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "passed": report["passed"],
        "error_count": report["error_count"],
        "warning_count": report["warning_count"],
        "evidence_grounding_pass_rate": report["evidence_grounding_pass_rate"],
        "node_counts_by_source": report["stats"]["node_counts_by_source"],
        "edge_counts_by_source": report["stats"]["edge_counts_by_source"],
        "errors_preview": report["errors"][:10],
        "warnings_preview": report["warnings"][:10],
    }, ensure_ascii=False, indent=2))

    if args.strict and not report["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
