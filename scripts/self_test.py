#!/usr/bin/env python3
"""End-to-end & adversarial self-test suite for the Literature Knowledge Graph Skill.

Validates:
1. Full 6-step pipeline on the illustrative dual-paper example (ingest -> align -> verify -> query -> pack).
2. XML subscript/superscript formula verification extraction (`secondary-publisher.xml`).
3. Adversarial guard A: non-verbatim paraphrased quote rejection (`QUOTE_NOT_VERBATIM`).
4. Adversarial guard B: fabricated PDF page rejection (`FABRICATED_PDF_PAGE`).
5. Adversarial guard C: cross-paper DOI metadata pollution rejection (`CROSS_PAPER_DOI_POLLUTION`).
6. Adversarial guard D: cross-paper merged empirical edge rejection (`CROSS_PAPER_MERGED_EMPIRICAL_EDGE`).
7. Duplicate-format detection: JSON + Markdown copy of same paper NOT treated as two papers.
8. Incremental update (`--base-kg`): preserves existing canonical IDs and logs incremental diffs.
9. Submission package hygiene: UTF-8 text only, <= 50 files, <= 500KB/file, <= 2MB total, no binaries/symlinks.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXAMPLE_DIR = ROOT / "examples" / "minimal_dual_paper_example"


def run_py(script_name: str, args: list[str], expect_rc: int = 0) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPTS / script_name)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != expect_rc:
        raise AssertionError(
            f"Command failed: {' '.join(cmd)}\nExpected rc={expect_rc}, got rc={proc.returncode}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def test_full_pipeline(tmp: Path) -> dict:
    work = tmp / "work"
    out = tmp / "output"

    # Step 1: Ingest
    run_py("ingest_corpus.py", ["--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work)])
    brief = json.loads((work / "case_brief.json").read_text(encoding="utf-8"))
    xml_checks = json.loads((work / "xml_formula_check.json").read_text(encoding="utf-8"))
    assert brief["source_count"] == 2, f"Expected 2 sources, got {brief['source_count']}"
    assert brief["has_pdf_page_numbers"] is False
    assert len(xml_checks) >= 1, "Expected XML subscript/superscript formula check entry"
    assert any("^{-2}" in x["xml_structured_text"] and "_{2}" in x["xml_structured_text"] for x in xml_checks)
    assert any(h["abbr"] == "PC" and h["cross_paper"] for h in brief["clues_summary"]["potential_homonym_abbreviations"])

    # Step 2 -> 3: Align & Audit
    run_py("align_and_audit.py", [
        "--draft", str(EXAMPLE_DIR / "sample_draft_kg.json"),
        "--index", str(work / "corpus_index.json"),
        "--clues", str(work / "clues.json"),
        "--out", str(work / "kg_aligned.json"),
        "--audit-out", str(work / "alignment_audit.json"),
    ])
    audit = json.loads((work / "alignment_audit.json").read_text(encoding="utf-8"))
    assert audit["merged_aliases_count"] == 2
    assert audit["do_not_merge_count"] == 2
    assert len(audit["unaudited_cross_paper_candidates"]) == 0, f"Unexpected unaudited pairs: {audit['unaudited_cross_paper_candidates']}"

    # Step 4: Grounding verification (strict)
    run_py("verify_grounding.py", [
        "--kg", str(work / "kg_aligned.json"),
        "--index", str(work / "corpus_index.json"),
        "--verified-out", str(work / "kg_verified.json"),
        "--report-out", str(work / "grounding_report.json"),
        "--strict",
    ])
    g_rep = json.loads((work / "grounding_report.json").read_text(encoding="utf-8"))
    assert g_rep["passed"] is True, f"Grounding failed: {g_rep['errors']}"
    assert g_rep["evidence_grounding_pass_rate"] == 1.0

    # Step 5: Queries + multi-format export
    run_py("query_kg.py", [
        "--kg", str(work / "kg_verified.json"),
        "--queries-spec", str(EXAMPLE_DIR / "sample_queries_spec.json"),
        "--out-dir", str(out),
        "--queries-out", str(work / "query_results.json"),
    ])
    q_res = json.loads((work / "query_results.json").read_text(encoding="utf-8"))
    assert len(q_res["queries"]) == 4
    q_by_id = {q["query_id"]: q for q in q_res["queries"]}
    assert q_by_id["q1_metric_cross_paper"]["status"] == "answered"
    assert q_by_id["q4_indeterminate_head_to_head"]["status"] == "indeterminate"

    # Validate GraphML XML well-formedness & JSON-LD validity
    ET.parse(out / "knowledge_graph.graphml")
    jld = json.loads((out / "knowledge_graph.jsonld").read_text(encoding="utf-8"))
    assert "@graph" in jld and len(jld["@graph"]) > 0
    assert (out / "kg_report.md").stat().st_size > 500

    # Step 6: Pack final result.json
    run_py("pack_result.py", [
        "--brief", str(work / "case_brief.json"),
        "--kg", str(work / "kg_verified.json"),
        "--grounding", str(work / "grounding_report.json"),
        "--alignment-audit", str(work / "alignment_audit.json"),
        "--queries", str(work / "query_results.json"),
        "--out-dir", str(out),
        "--mode", "final",
    ])
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert res["status"] == "completed"
    assert res["case_id"] == "example_co2rr_dual_paper_demo"
    for req_field in brief["contract"]["required_top_level_fields"]:
        assert req_field in res, f"Missing required contract field: {req_field}"

    return {"nodes": len(res["knowledge_graph"]["nodes"]), "edges": len(res["knowledge_graph"]["edges"]), "queries": len(res["queries"])}


def test_adversarial_guards(tmp: Path) -> None:
    work = tmp / "work"
    base_kg = json.loads((work / "kg_aligned.json").read_text(encoding="utf-8"))
    base_idx = json.loads((work / "corpus_index.json").read_text(encoding="utf-8"))

    # Guard A: Non-verbatim quote
    kg_a = copy.deepcopy(base_kg)
    kg_a["nodes"][0]["evidence"][0]["quote"] = "This paraphrased sentence does not exist verbatim in the paper."
    p_a = tmp / "kg_bad_quote.json"
    r_a = tmp / "rep_a.json"
    p_a.write_text(json.dumps(kg_a, ensure_ascii=False), encoding="utf-8")
    run_py("verify_grounding.py", ["--kg", str(p_a), "--index", str(work / "corpus_index.json"), "--verified-out", str(tmp / "v_a.json"), "--report-out", str(r_a), "--strict"], expect_rc=1)
    rep_a = json.loads(r_a.read_text(encoding="utf-8"))
    assert any(e["code"] == "QUOTE_NOT_VERBATIM" and e.get("closest_sentence_in_paragraph") for e in rep_a["errors"])

    # Guard B: Fabricated PDF page number
    kg_b = copy.deepcopy(base_kg)
    kg_b["nodes"][0]["evidence"][0]["location_type"] = "pdf_page"
    kg_b["nodes"][0]["evidence"][0]["paragraph_id"] = "page 1"
    p_b = tmp / "kg_bad_page.json"
    r_b = tmp / "rep_b.json"
    p_b.write_text(json.dumps(kg_b, ensure_ascii=False), encoding="utf-8")
    run_py("verify_grounding.py", ["--kg", str(p_b), "--index", str(work / "corpus_index.json"), "--verified-out", str(tmp / "v_b.json"), "--report-out", str(r_b), "--strict"], expect_rc=1)
    rep_b = json.loads(r_b.read_text(encoding="utf-8"))
    assert any(e["code"] == "FABRICATED_PDF_PAGE" for e in rep_b["errors"])

    # Guard C: Cross-paper DOI pollution
    idx_c = copy.deepcopy(base_idx)
    idx_c["sources"]["demo_secondary"]["doi"] = idx_c["sources"]["demo_primary"]["doi"]
    p_ic = tmp / "idx_bad_doi.json"
    r_c = tmp / "rep_c.json"
    p_ic.write_text(json.dumps(idx_c, ensure_ascii=False), encoding="utf-8")
    run_py("verify_grounding.py", ["--kg", str(work / "kg_aligned.json"), "--index", str(p_ic), "--verified-out", str(tmp / "v_c.json"), "--report-out", str(r_c), "--strict"], expect_rc=1)
    rep_c = json.loads(r_c.read_text(encoding="utf-8"))
    assert any(e["code"] == "CROSS_PAPER_DOI_POLLUTION" for e in rep_c["errors"])

    # Guard D: Cross-paper merged empirical edge
    kg_d = copy.deepcopy(base_kg)
    kg_d["edges"][1]["evidence"].append(copy.deepcopy(kg_d["edges"][3]["evidence"][0]))
    p_d = tmp / "kg_bad_edge.json"
    r_d = tmp / "rep_d.json"
    p_d.write_text(json.dumps(kg_d, ensure_ascii=False), encoding="utf-8")
    run_py("verify_grounding.py", ["--kg", str(p_d), "--index", str(work / "corpus_index.json"), "--verified-out", str(tmp / "v_d.json"), "--report-out", str(r_d), "--strict"], expect_rc=1)
    rep_d = json.loads(r_d.read_text(encoding="utf-8"))
    assert any(e["code"] == "CROSS_PAPER_MERGED_EMPIRICAL_EDGE" for e in rep_d["errors"])

    # Guard E: Mistyped paragraph_id gives exact quote_actually_found_in hint
    kg_e = copy.deepcopy(base_kg)
    kg_e["nodes"][1]["evidence"][0]["paragraph_id"] = "p1-res-1"  # real quote is in p1-meth-1
    p_e = tmp / "kg_wrong_pid.json"
    r_e = tmp / "rep_e.json"
    p_e.write_text(json.dumps(kg_e, ensure_ascii=False), encoding="utf-8")
    run_py("verify_grounding.py", ["--kg", str(p_e), "--index", str(work / "corpus_index.json"), "--verified-out", str(tmp / "v_e.json"), "--report-out", str(r_e), "--strict"], expect_rc=1)
    rep_e = json.loads(r_e.read_text(encoding="utf-8"))
    assert any(
        e["code"] == "QUOTE_NOT_VERBATIM" and e.get("quote_actually_found_in") == {"source_id": "demo_primary", "paragraph_id": "p1-meth-1"}
        for e in rep_e["errors"]
    )


def test_extra_query_operators_and_contract(tmp: Path) -> None:
    work = tmp / "work"
    q_spec = [
        {
            "query_id": "q_neigh",
            "question": "1-hop neighborhood of Porous Carbon",
            "operator": "entity_neighborhood",
            "parameters": {"entity": "Porous Carbon", "max_hops": 1},
        },
        {
            "query_id": "q_path_ok",
            "question": "Undirected path from Porous Carbon to Bare Copper Foil Baseline",
            "operator": "path_search",
            "parameters": {"from_entity": "Porous Carbon", "to_entity": "Bare Copper Foil Baseline", "directed": False, "max_hops": 3},
        },
        {
            "query_id": "q_path_missing",
            "question": "Path from Polycarbonate to Bare Copper Foil Baseline",
            "operator": "path_search",
            "parameters": {"from_entity": "Polycarbonate", "to_entity": "Bare Copper Foil Baseline", "directed": False, "max_hops": 3},
        },
    ]
    sp = tmp / "extra_q.json"
    qo = tmp / "extra_q_out.json"
    sp.write_text(json.dumps(q_spec, ensure_ascii=False), encoding="utf-8")
    run_py("query_kg.py", ["--kg", str(work / "kg_verified.json"), "--queries-spec", str(sp), "--out-dir", str(tmp / "q_out"), "--queries-out", str(qo)])
    qres = {q["query_id"]: q for q in json.loads(qo.read_text(encoding="utf-8"))["queries"]}
    assert qres["q_neigh"]["status"] == "answered"
    assert qres["q_path_ok"]["status"] == "answered" and len(qres["q_path_ok"]["paths"]) >= 1
    assert qres["q_path_missing"]["status"] == "indeterminate"

    # Custom output_contract field mapping + --extra-fields override
    brief = json.loads((work / "case_brief.json").read_text(encoding="utf-8"))
    brief["contract"]["required_top_level_fields"] = ["case_id", "entities", "relations", "custom_domain_note"]
    b_path = tmp / "custom_brief.json"
    b_path.write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
    ef_path = tmp / "extra_fields.json"
    ef_path.write_text(json.dumps({"custom_domain_note": "Verified custom field"}), encoding="utf-8")
    pack_out = tmp / "custom_out"
    run_py("pack_result.py", [
        "--brief", str(b_path),
        "--kg", str(work / "kg_verified.json"),
        "--grounding", str(work / "grounding_report.json"),
        "--alignment-audit", str(work / "alignment_audit.json"),
        "--queries", str(work / "query_results.json"),
        "--extra-fields", str(ef_path),
        "--out-dir", str(pack_out),
        "--mode", "final",
    ])
    packed = json.loads((pack_out / "result.json").read_text(encoding="utf-8"))
    assert len(packed["entities"]) == 9 and len(packed["relations"]) == 7
    assert packed["custom_domain_note"] == "Verified custom field"


def test_long_corpus_and_refused_degradation(tmp: Path) -> None:
    # Long corpus (>45,000 chars) high-signal preview & chunked read/search
    long_in = tmp / "long_in"
    long_work = tmp / "long_work"
    long_in.mkdir(parents=True)
    paras = [
        {"paragraph_id": f"lp-{i}", "section": "Abstract" if i == 1 else ("Results" if i % 5 == 0 else "Discussion"),
         "text": f"Paragraph {i} evaluates method AlphaNet against baseline BetaNet reaching {50 + i % 20}.5% accuracy in 100 K conditions. " + ("detail " * 80)}
        for i in range(1, 95)
    ]
    (long_in / "primary-material.json").write_text(json.dumps({"source_id": "long_p1", "title": "Long Study", "paragraphs": paras}), encoding="utf-8")
    run_py("ingest_corpus.py", ["--input-dir", str(long_in), "--work-dir", str(long_work)])
    brief_md = (long_work / "ingest_brief.md").read_text(encoding="utf-8")
    assert "High-Signal Core Paragraphs Preview" in brief_md
    search_proc = run_py("ingest_corpus.py", ["--work-dir", str(long_work), "--search", "AlphaNet", "--limit", "5"])
    assert "Showing 5 of" in search_proc.stdout

    # Broken/unreadable input -> honest refused status
    bad_brief = {
        "case_id": "broken_case",
        "sources": {},
        "parse_errors": ["PDF is encrypted: locked.pdf"],
        "modality_limits": [],
        "contract": {"required_top_level_fields": ["case_id", "status"]},
    }
    bad_kg = {"case_id": "broken_case", "nodes": [], "edges": [], "alignment": {"merged_aliases": [], "do_not_merge": []}}
    bad_gr = {"passed": False, "error_count": 1, "warning_count": 0, "evidence_grounding_pass_rate": 0.0, "errors": [], "warnings": [], "stats": {}}
    (tmp / "b_brief.json").write_text(json.dumps(bad_brief), encoding="utf-8")
    (tmp / "b_kg.json").write_text(json.dumps(bad_kg), encoding="utf-8")
    (tmp / "b_gr.json").write_text(json.dumps(bad_gr), encoding="utf-8")
    (tmp / "b_q.json").write_text(json.dumps({"queries": []}), encoding="utf-8")
    run_py("pack_result.py", [
        "--brief", str(tmp / "b_brief.json"),
        "--kg", str(tmp / "b_kg.json"),
        "--grounding", str(tmp / "b_gr.json"),
        "--alignment-audit", str(tmp / "missing_audit.json"),
        "--queries", str(tmp / "b_q.json"),
        "--out-dir", str(tmp / "bad_out"),
        "--mode", "final",
    ])
    bad_res = json.loads((tmp / "bad_out" / "result.json").read_text(encoding="utf-8"))
    assert bad_res["status"] == "refused" and "locked.pdf" in bad_res["status_reason"]


def test_kg_studio_two_command_and_unicode_and_jsonschema(tmp: Path) -> None:
    # 1. Two-command kg_studio.py prep + build (draft early save + final READY_COMPLETE)
    s_work = tmp / "studio_work"
    s_out = tmp / "studio_out"
    p_prep = run_py("kg_studio.py", ["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(s_work)])
    prep_out = json.loads(p_prep.stdout)
    assert prep_out["stage"] == "prep_ok" and (s_work / "kg_draft.template.json").exists()

    # Early draft save without custom queries_spec (tests auto-queries + partial early fallback)
    p_draft = run_py("kg_studio.py", [
        "build", "--work-dir", str(s_work),
        "--draft", str(EXAMPLE_DIR / "sample_draft_kg.json"),
        "--out-dir", str(s_out), "--mode", "draft",
    ])
    draft_out = json.loads(p_draft.stdout)
    assert draft_out["result_status"] == "partial" and draft_out["queries_executed"] >= 3

    # Final atomic publish with custom queries_spec
    p_final = run_py("kg_studio.py", [
        "build", "--work-dir", str(s_work),
        "--draft", str(EXAMPLE_DIR / "sample_draft_kg.json"),
        "--queries-spec", str(EXAMPLE_DIR / "sample_queries_spec.json"),
        "--out-dir", str(s_out), "--mode", "final",
    ])
    final_out = json.loads(p_final.stdout)
    assert final_out["stage"] == "READY_COMPLETE" and final_out["grounding_passed"] is True

    # 2. Scientific Unicode normalization (U+2010 hyphen, U+2212 minus, U+2032 prime, U+00B5 micro sign)
    uni_in = tmp / "uni_in"
    uni_work = tmp / "uni_work"
    uni_in.mkdir(parents=True)
    (uni_in / "case.json").write_text(json.dumps({
        "case_id": "unicode_schema_test",
        "output_contract": {
            "schema": {
                "required": ["case_id", "status", "entities", "relations"],
                "properties": {"status": {"enum": ["complete", "partial", "refused"]}},
            }
        },
    }), encoding="utf-8")
    (uni_in / "primary-material.json").write_text(json.dumps({
        "source_id": "uni_p1",
        "title": "Unicode Scientific Symbols Study",
        "paragraphs": [{
            "paragraph_id": "u-p1",
            "section": "Results",
            "text": "CRISPR\u2010Cas9 editing at 5\u2032 sites achieved \u221212.5 kcal/mol binding with 10\u2009\u03bcm probes.",
        }],
    }, ensure_ascii=False), encoding="utf-8")
    run_py("kg_studio.py", ["prep", "--input-dir", str(uni_in), "--work-dir", str(uni_work)])
    # Draft uses ASCII hyphen, ASCII apostrophe, ASCII minus, normal space, and U+00B5 micro sign
    uni_draft = {
        "case_id": "unicode_schema_test",
        "domain_summary": "Tests scientific Unicode quote grounding and JSON Schema status enum.",
        "nodes": [
            {
                "entity_id": "e1", "canonical_name": "CRISPR-Cas9", "entity_type": "Method",
                "sources_present": ["uni_p1"], "epistemic_status": "author_claim",
                "evidence": [{"source_id": "uni_p1", "paragraph_id": "u-p1", "quote": "CRISPR-Cas9 editing at 5' sites achieved -12.5 kcal/mol binding with 10 \u00b5m probes."}],
            },
            {
                "entity_id": "e2", "canonical_name": "Binding Energy", "entity_type": "Metric",
                "sources_present": ["uni_p1"], "epistemic_status": "author_claim",
                "evidence": [{"source_id": "uni_p1", "paragraph_id": "u-p1", "quote": "-12.5 kcal/mol binding with 10 \u00b5m probes."}],
            },
        ],
        "edges": [{
            "edge_id": "r1", "source_entity_id": "e1", "target_entity_id": "e2",
            "relation_type": "achieves_metric", "epistemic_status": "author_claim",
            "condition_scope": "5' editing sites, 10 um probes", "quantitative_value": "-12.5 kcal/mol",
            "evidence": [{"source_id": "uni_p1", "paragraph_id": "u-p1", "quote": "CRISPR-Cas9 editing at 5' sites achieved -12.5 kcal/mol binding with 10 \u00b5m probes."}],
        }],
        "alignment": {"merged_aliases": [], "do_not_merge": []},
        "uncertainty_and_not_reported": [{"item_id": "u1", "category": "missing_modality", "description": "Single paper demo; no PDF pages."}],
    }
    uni_draft_p = uni_work / "kg_draft.json"
    uni_draft_p.write_text(json.dumps(uni_draft, ensure_ascii=False), encoding="utf-8")
    p_uni = run_py("kg_studio.py", ["build", "--work-dir", str(uni_work), "--out-dir", str(tmp / "uni_out"), "--mode", "final"])
    uni_res = json.loads(p_uni.stdout)
    assert uni_res["stage"] == "READY_COMPLETE" and uni_res["result_status"] == "complete", f"Expected JSON-Schema enum 'complete', got {uni_res}"


def test_duplicate_format_detection(tmp: Path) -> None:
    dup_in = tmp / "dup_in"
    dup_work = tmp / "dup_work"
    dup_in.mkdir(parents=True)
    # Place primary JSON + an identical Markdown copy of the exact same paper
    p1 = json.loads((EXAMPLE_DIR / "input" / "primary-material.json").read_text(encoding="utf-8"))
    (dup_in / "primary-material.json").write_text(json.dumps(p1, ensure_ascii=False), encoding="utf-8")
    md_text = "\n\n".join(f"## {p['section']}\n{p['text']}" for p in p1["paragraphs"])
    (dup_in / "primary-copy.md").write_text(md_text, encoding="utf-8")
    run_py("ingest_corpus.py", ["--input-dir", str(dup_in), "--work-dir", str(dup_work)])
    brief = json.loads((dup_work / "case_brief.json").read_text(encoding="utf-8"))
    assert brief["source_count"] == 1, f"Duplicate format should collapse to 1 source, got {brief['source_count']}"
    assert len(brief["duplicate_format_warnings"]) == 1


def test_incremental_update(tmp: Path) -> None:
    work = tmp / "work"
    full_draft = json.loads((EXAMPLE_DIR / "sample_draft_kg.json").read_text(encoding="utf-8"))
    # Split into Paper 1 base KG and Paper 2 incoming draft
    base_nodes = [n for n in full_draft["nodes"] if "demo_primary" in n["sources_present"]]
    for n in base_nodes:
        n = copy.deepcopy(n)
    base_kg = {
        "case_id": full_draft["case_id"],
        "nodes": [
            {**n, "sources_present": ["demo_primary"], "evidence": [ev for ev in n["evidence"] if ev["source_id"] == "demo_primary"]}
            for n in full_draft["nodes"] if "demo_primary" in n["sources_present"]
        ],
        "edges": [e for e in full_draft["edges"] if all(ev["source_id"] == "demo_primary" for ev in e["evidence"])],
    }
    incoming = {
        "case_id": full_draft["case_id"],
        "nodes": [
            {**n, "entity_id": f"new_{n['entity_id']}", "sources_present": ["demo_secondary"], "evidence": [ev for ev in n["evidence"] if ev["source_id"] == "demo_secondary"]}
            for n in full_draft["nodes"] if "demo_secondary" in n["sources_present"]
        ],
        "edges": [
            {
                **e,
                "source_entity_id": f"new_{e['source_entity_id']}",
                "target_entity_id": f"new_{e['target_entity_id']}",
            }
            for e in full_draft["edges"] if all(ev["source_id"] == "demo_secondary" for ev in e["evidence"])
        ],
        "alignment": {"merged_aliases": [], "do_not_merge": []},
    }
    base_p = tmp / "inc_base.json"
    in_p = tmp / "inc_new.json"
    out_p = tmp / "inc_out.json"
    aud_p = tmp / "inc_audit.json"
    base_p.write_text(json.dumps(base_kg, ensure_ascii=False), encoding="utf-8")
    in_p.write_text(json.dumps(incoming, ensure_ascii=False), encoding="utf-8")

    run_py("align_and_audit.py", [
        "--draft", str(in_p),
        "--index", str(work / "corpus_index.json"),
        "--base-kg", str(base_p),
        "--out", str(out_p),
        "--audit-out", str(aud_p),
    ])
    aud = json.loads(aud_p.read_text(encoding="utf-8"))
    cl = aud["incremental_changelog"]
    assert cl is not None
    assert "ent_001" in cl["preserved_node_ids"], "Expected CO2RR canonical ID ent_001 to be preserved"
    assert "ent_005" in cl["preserved_node_ids"], "Expected FE canonical ID ent_005 to be preserved"


def test_package_hygiene() -> dict:
    skip_dirs = {".git", "__pycache__", ".venv", "venv", "node_modules"}
    files: list[Path] = []
    for p in ROOT.rglob("*"):
        if any(part in skip_dirs for part in p.parts):
            continue
        if p.is_symlink():
            raise AssertionError(f"Symlink prohibited in Skill submission: {p}")
        if p.is_file():
            files.append(p)

    assert len(files) <= 50, f"Too many files ({len(files)} > 50)"
    total_bytes = 0
    for f in files:
        sz = f.stat().st_size
        assert sz <= 500 * 1024, f"File exceeds 500KB: {f} ({sz} bytes)"
        total_bytes += sz
        # Must be valid UTF-8 text (no binary files)
        try:
            content = f.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise AssertionError(f"Non-UTF-8 / binary file found: {f}") from exc
        assert "\x00" not in content, f"Null byte found in file: {f}"
    assert total_bytes <= 2 * 1024 * 1024, f"Total package size exceeds 2MB ({total_bytes} bytes)"
    return {"file_count": len(files), "total_bytes": total_bytes}


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="litkg_selftest_") as td:
        tmp = Path(td)
        pipe_stats = test_full_pipeline(tmp)
        test_adversarial_guards(tmp)
        test_extra_query_operators_and_contract(tmp)
        test_long_corpus_and_refused_degradation(tmp)
        test_kg_studio_two_command_and_unicode_and_jsonschema(tmp)
        test_duplicate_format_detection(tmp)
        test_incremental_update(tmp)
        hygiene = test_package_hygiene()

    checks = [
        "full_6_step_dual_paper_pipeline",
        "xml_formula_subscript_superscript_check",
        "guard_A_non_verbatim_quote_rejected",
        "guard_B_fabricated_pdf_page_rejected",
        "guard_C_cross_paper_doi_pollution_rejected",
        "guard_D_cross_paper_merged_empirical_edge_rejected",
        "guard_E_mistyped_paragraph_id_locates_true_paragraph",
        "query_entity_neighborhood_and_path_search",
        "query_disconnected_path_returns_indeterminate",
        "dynamic_output_contract_alias_and_extra_fields",
        "long_corpus_high_signal_preview_and_search",
        "unreadable_input_honest_refused_degradation",
        "kg_studio_two_command_draft_and_final_atomic_publish",
        "scientific_unicode_hyphen_minus_prime_micro_grounding",
        "json_schema_output_contract_status_enum_adaptation",
        "duplicate_format_same_paper_collapse",
        "incremental_update_id_preservation",
        "submission_package_hygiene_utf8_limits",
    ]
    print(json.dumps({
        "self_test": "ALL_PASSED",
        "total_checks": len(checks),
        "checks_passed": checks,
        "pipeline_demo_stats": pipe_stats,
        "package_hygiene": hygiene,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
