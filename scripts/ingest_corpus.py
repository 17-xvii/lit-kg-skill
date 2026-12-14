#!/usr/bin/env python3
"""Deterministic corpus ingestion, metadata isolation, JATS/XML formula check,
and paragraph indexing for the Literature Knowledge Graph Skill.

Zero third-party dependencies required (Python 3.9+ stdlib only); optional
PDF tools (fitz/pypdf/pdfplumber/pdftotext) are invoked only if a real PDF
is present in the input directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


TEXT_EXTS = {".json", ".md", ".markdown", ".txt", ".xml", ".jats", ".nxml", ".csv", ".tsv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".svg"}
ABBR_PATTERN_1 = re.compile(r"\b([A-Za-z][A-Za-z0-9\-/ ]{4,75}?)\s*\(([A-Z][A-Za-z0-9\-]{1,14})\)")
ABBR_PATTERN_2 = re.compile(r"\b([A-Z][A-Za-z0-9\-]{1,14})\s*\(([A-Za-z][A-Za-z0-9\-/ ]{4,75}?)\)")
FIG_SUPP_PATTERN = re.compile(
    r"\b(Fig(?:ure|\.)?\s*\d+[A-Za-z]?|Extended\s+Data\s+Fig\.\s*\d+|"
    r"Supplementary\s+(?:Fig(?:ure|\.)?|Table|Information|Data|Material|Note|File|Appendix)\s*[A-Za-z0-9]*|"
    r"Table\s+[S]?\d+|Appendix\s+[A-Z0-9]+)\b",
    re.IGNORECASE,
)
CIT_PATTERN = re.compile(r"(\[\s*\d+(?:\s*[-–,]\s*\d+)*\s*\]|\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,?\s*\d{4}[a-z]?\))")
NUM_UNIT_PATTERN = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|±|\+/-|K|°C|nm|μm|um|mm|cm|mL|mg|kg|eV|meV|GPa|MPa|Hz|kHz|MHz|GHz|mA|V|W|s|ms|min|h|hr|days?|months?|years?|mol|M|mM|μM|uM|nM|p\s*[<=>]\s*0?\.\d+)\b")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def read_json_safe(path: Path) -> tuple[Any | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        try:
            return json.loads(path.read_text(encoding="utf-8-sig")), None
        except Exception:
            return None, str(exc)


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def xml_elem_to_readable(elem: ET.Element) -> str:
    """Render XML element preserving subscripts, superscripts, and formula markers."""
    parts: list[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        cname = strip_ns(child.tag).lower()
        inner = xml_elem_to_readable(child)
        if cname == "sub":
            parts.append(f"_{{{inner.strip()}}}")
        elif cname == "sup":
            parts.append(f"^{{{inner.strip()}}}")
        elif cname in ("inline-formula", "disp-formula"):
            parts.append(f"[FORMULA: {normalize_ws(inner)}]")
        elif cname == "tex-math":
            parts.append(f"[TEX: {normalize_ws(inner)}]")
        else:
            parts.append(inner)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def xml_elem_plain(elem: ET.Element) -> str:
    return normalize_ws("".join(elem.itertext()))


def parse_jats_xml(xml_path: Path, default_source_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse JATS/publisher XML into metadata, paragraphs, and formula-check records."""
    meta: dict[str, Any] = {"source_id": default_source_id, "file": xml_path.name}
    paragraphs: list[dict[str, Any]] = []
    formula_checks: list[dict[str, Any]] = []

    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except Exception as exc:
        return {**meta, "parse_error": str(exc)}, [], []

    # Metadata extraction
    for elem in root.iter():
        tag = strip_ns(elem.tag).lower()
        if tag == "article-id" and elem.attrib.get("pub-id-type", "").lower() == "doi":
            doi = normalize_ws("".join(elem.itertext()))
            if doi and not meta.get("doi"):
                meta["doi"] = doi
        elif tag == "article-title" and not meta.get("title"):
            meta["title"] = normalize_ws("".join(elem.itertext()))

    authors: list[str] = []
    for contrib in root.iter():
        if strip_ns(contrib.tag).lower() == "contrib" and contrib.attrib.get("contrib-type", "author") == "author":
            surname = ""
            given = ""
            for sub in contrib.iter():
                st = strip_ns(sub.tag).lower()
                if st == "surname":
                    surname = normalize_ws("".join(sub.itertext()))
                elif st == "given-names":
                    given = normalize_ws("".join(sub.itertext()))
            full = normalize_ws(f"{given} {surname}")
            if full:
                authors.append(full)
    if authors:
        meta["authors"] = authors

    # Paragraph + formula extraction
    idx = 0
    def walk(node: ET.Element, sec_title: str) -> None:
        nonlocal idx
        tag = strip_ns(node.tag).lower()
        cur_sec = sec_title
        if tag in ("sec", "abstract"):
            if tag == "abstract":
                cur_sec = "Abstract"
            else:
                for ch in node:
                    if strip_ns(ch.tag).lower() == "title":
                        t = xml_elem_plain(ch)
                        if t:
                            cur_sec = t
                        break
        if tag == "p":
            plain = xml_elem_plain(node)
            if plain:
                idx += 1
                pid = node.attrib.get("id") or f"xml-p{idx}"
                readable = normalize_ws(xml_elem_to_readable(node))
                has_special = any(
                    strip_ns(sub.tag).lower() in ("sub", "sup", "inline-formula", "disp-formula", "tex-math", "mml:math", "math")
                    for sub in node.iter()
                )
                paragraphs.append({
                    "source_id": default_source_id,
                    "paragraph_id": pid,
                    "section": cur_sec or "Body",
                    "text": plain,
                    "location_type": "xml_paragraph_id" if node.attrib.get("id") else "xml_paragraph_index",
                })
                if has_special and readable != plain:
                    formula_checks.append({
                        "source_id": default_source_id,
                        "xml_file": xml_path.name,
                        "paragraph_id": pid,
                        "section": cur_sec or "Body",
                        "linearized_text": plain[:600],
                        "xml_structured_text": readable[:700],
                    })
            return
        for ch in node:
            walk(ch, cur_sec)

    walk(root, "Document")
    return meta, paragraphs, formula_checks


def extract_paragraphs_from_json_obj(
    obj: Any,
    default_source_id: str,
    default_location_type: str = "jats_paragraph_id",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Flexibly extract metadata and ordered paragraphs from diverse JSON paper schemas."""
    meta: dict[str, Any] = {}
    paragraphs: list[dict[str, Any]] = []

    if isinstance(obj, dict):
        for k in ("source_id", "paper_id", "doc_id", "id", "doi", "title", "authors", "year", "journal", "venue", "license", "abstract", "sha256", "url"):
            if k in obj and obj[k] not in (None, "", []):
                meta[k] = obj[k]
        # Check nested metadata dicts
        for mk in ("metadata", "paper_metadata", "bibliographic", "header"):
            if isinstance(obj.get(mk), dict):
                for k, v in obj[mk].items():
                    if v not in (None, "", []) and k not in meta:
                        meta[k] = v

    seen_keys: set[tuple[str, str]] = set()
    auto_counter: dict[str, int] = defaultdict(int)

    def add_para(src: str, pid: str | None, section: str, text: str, loc_type: str | None = None) -> None:
        cleaned = normalize_ws(text)
        if not cleaned:
            return
        use_src = str(src or default_source_id)
        if not pid:
            auto_counter[use_src] += 1
            pid = f"p{auto_counter[use_src]}"
        key = (use_src, str(pid))
        if key in seen_keys:
            # Disambiguate duplicate paragraph IDs without dropping content
            suffix = 2
            while (use_src, f"{pid}#{suffix}") in seen_keys:
                suffix += 1
            pid = f"{pid}#{suffix}"
            key = (use_src, str(pid))
        seen_keys.add(key)
        paragraphs.append({
            "source_id": use_src,
            "paragraph_id": str(pid),
            "section": str(section or "Body"),
            "text": cleaned,
            "location_type": loc_type or default_location_type,
        })

    def visit(node: Any, cur_src: str, cur_sec: str) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item, cur_src, cur_sec)
            return
        if not isinstance(node, dict):
            return

        raw_src = (
            node.get("source_id")
            or node.get("paper_id")
            or node.get("doc_id")
            or node.get("document_id")
            or node.get("article_id")
            or node.get("corpus_id")
            or (node.get("source") if isinstance(node.get("source"), str) else None)
            or (node.get("paper") if isinstance(node.get("paper"), str) else None)
            or cur_src
        )
        node_src = str(raw_src)
        node_sec = str(
            node.get("section")
            or node.get("section_title")
            or node.get("heading")
            or node.get("sec_title")
            or cur_sec
        )

        # Case 1: Paragraph-like object
        text_val = None
        for tk in ("text", "content", "paragraph", "body_text", "raw_text"):
            if isinstance(node.get(tk), str) and node[tk].strip():
                text_val = node[tk]
                break
        pid_val = (
            node.get("paragraph_id")
            or node.get("jats_paragraph_id")
            or node.get("para_id")
            or node.get("jats_id")
            or node.get("pid")
            or node.get("p_id")
            or node.get("loc_id")
            or node.get("chunk_id")
            or node.get("block_id")
            or (node.get("id") if text_val is not None else None)
        )
        loc_type = node.get("location_type") or (
            "jats_paragraph_id"
            if (node.get("paragraph_id") or node.get("jats_paragraph_id") or node.get("jats_id") or node.get("para_id") or node.get("pid"))
            else default_location_type
        )
        if text_val is not None and not any(isinstance(node.get(ck), list) for ck in ("paragraphs", "sections", "chunks", "blocks", "documents", "papers")):
            add_para(node_src, str(pid_val) if pid_val else None, node_sec, text_val, loc_type)
            return

        # Case 2: Abstract as standalone string if present at paper level
        if isinstance(node.get("abstract"), str) and node["abstract"].strip():
            add_para(node_src, "abstract-p1", "Abstract", node["abstract"], default_location_type)

        # Case 3: Recurse into known container keys
        container_keys = ("documents", "papers", "sources", "corpus", "sections", "paragraphs", "chunks", "blocks", "items", "entries", "body")
        recursed = False
        for ck in container_keys:
            val = node.get(ck)
            if isinstance(val, list):
                recursed = True
                for elem in val:
                    if isinstance(elem, str) and elem.strip():
                        add_para(node_src, None, node_sec, elem, default_location_type)
                    else:
                        visit(elem, node_src, node_sec)
            elif isinstance(val, dict):
                recursed = True
                # Dict mapping paragraph_id -> text or sub-dict
                if all(isinstance(v, str) for v in val.values()):
                    for k, v in val.items():
                        add_para(node_src, str(k), node_sec, v, default_location_type)
                else:
                    for k, v in val.items():
                        sub_src = k if ck in ("documents", "papers", "sources", "corpus") else node_src
                        sub_sec = k if ck in ("sections",) else node_sec
                        visit(v, sub_src, sub_sec)
            elif isinstance(val, str) and ck == "body" and val.strip():
                recursed = True
                for i, chunk in enumerate(re.split(r"\n\s*\n", val), start=1):
                    add_para(node_src, f"body-p{i}", node_sec, chunk, "text_paragraph_index")

        if not recursed and text_val is not None:
            add_para(node_src, str(pid_val) if pid_val else None, node_sec, text_val, loc_type)

    visit(obj, default_source_id, "Body")
    return meta, paragraphs


def parse_markdown_or_text(path: Path, source_id: str) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    paragraphs: list[dict[str, Any]] = []
    cur_sec = "Document"
    buf: list[str] = []
    p_idx = 0

    def flush() -> None:
        nonlocal p_idx
        if not buf:
            return
        text = normalize_ws(" ".join(buf))
        buf.clear()
        if text:
            p_idx += 1
            paragraphs.append({
                "source_id": source_id,
                "paragraph_id": f"md-p{p_idx}",
                "section": cur_sec,
                "text": text,
                "location_type": "markdown_paragraph",
            })

    for line in raw.splitlines():
        s = line.strip()
        if not s:
            flush()
            continue
        if s.startswith("#"):
            flush()
            cur_sec = s.lstrip("#").strip() or cur_sec
            continue
        buf.append(s)
    flush()
    return paragraphs


def parse_pdf_fallback(path: Path, source_id: str) -> tuple[list[dict[str, Any]], str | None]:
    """Attempt PDF extraction if real PDF exists; report honest error if unreadable."""
    # Try PyMuPDF
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        if doc.is_encrypted:
            return [], f"PDF is encrypted: {path.name}"
        paras: list[dict[str, Any]] = []
        total_chars = 0
        for pno in range(len(doc)):
            txt = doc[pno].get_text("text") or ""
            total_chars += len(txt.strip())
            for idx, chunk in enumerate(re.split(r"\n\s*\n", txt), start=1):
                c = normalize_ws(chunk)
                if c:
                    paras.append({
                        "source_id": source_id,
                        "paragraph_id": f"pdf-p{pno+1}-b{idx}",
                        "page_number": pno + 1,
                        "section": f"Page {pno+1}",
                        "text": c,
                        "location_type": "pdf_page",
                    })
        if total_chars < 30:
            return [], f"PDF has no extractable text layer (likely scanned image): {path.name}"
        return paras, None
    except ImportError:
        pass
    except Exception as exc:
        return [], f"PyMuPDF failed on {path.name}: {exc}"

    # Try pypdf
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(path))
        if reader.is_encrypted:
            return [], f"PDF is encrypted: {path.name}"
        paras = []
        total_chars = 0
        for pno, page in enumerate(reader.pages, start=1):
            txt = page.extract_text() or ""
            total_chars += len(txt.strip())
            for idx, chunk in enumerate(re.split(r"\n\s*\n", txt), start=1):
                c = normalize_ws(chunk)
                if c:
                    paras.append({
                        "source_id": source_id,
                        "paragraph_id": f"pdf-p{pno}-b{idx}",
                        "page_number": pno,
                        "section": f"Page {pno}",
                        "text": c,
                        "location_type": "pdf_page",
                    })
        if total_chars < 30:
            return [], f"PDF has no extractable text layer (likely scanned image): {path.name}"
        return paras, None
    except ImportError:
        pass
    except Exception as exc:
        return [], f"pypdf failed on {path.name}: {exc}"

    # Try pdftotext
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run([pdftotext, str(path), "-"], capture_output=True, text=True, timeout=60)
            if proc.returncode == 0 and len(proc.stdout.strip()) >= 30:
                paras = []
                for pno, page_txt in enumerate(proc.stdout.split("\f"), start=1):
                    for idx, chunk in enumerate(re.split(r"\n\s*\n", page_txt), start=1):
                        c = normalize_ws(chunk)
                        if c:
                            paras.append({
                                "source_id": source_id,
                                "paragraph_id": f"pdf-p{pno}-b{idx}",
                                "page_number": pno,
                                "section": f"Page {pno}",
                                "text": c,
                                "location_type": "pdf_page",
                            })
                return paras, None
            return [], f"pdftotext extracted no usable text from {path.name}: {proc.stderr.strip()}"
        except Exception as exc:
            return [], f"pdftotext failed on {path.name}: {exc}"

    return [], f"No PDF text extractor available (fitz/pypdf/pdftotext unavailable) for {path.name}"


def token_shingles(text: str, k: int = 5) -> set[tuple[str, ...]]:
    toks = re.findall(r"[a-z0-9]+", text.lower())
    if len(toks) < k:
        return {tuple(toks)} if toks else set()
    return {tuple(toks[i : i + k]) for i in range(0, min(len(toks) - k + 1, 2500))}


def jaccard(a: set[Any], b: set[Any]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def parse_manifest(manifest_obj: Any) -> list[dict[str, Any]]:
    """Normalize corpus-manifest.json into a list of paper entries."""
    entries: list[dict[str, Any]] = []
    if isinstance(manifest_obj, list):
        raw_list = manifest_obj
    elif isinstance(manifest_obj, dict):
        raw_list = None
        for key in ("papers", "documents", "sources", "corpus", "items", "entries"):
            if isinstance(manifest_obj.get(key), list):
                raw_list = manifest_obj[key]
                break
        if raw_list is None:
            # Handle {"primary": {...}, "secondary": {...}} style
            raw_list = []
            for k, v in manifest_obj.items():
                if isinstance(v, dict) and any(f in v for f in ("doi", "title", "file", "path", "filename", "source_id")):
                    item = dict(v)
                    item.setdefault("source_id", k)
                    raw_list.append(item)
    else:
        raw_list = []

    for i, item in enumerate(raw_list, start=1):
        if not isinstance(item, dict):
            continue
        sid = str(
            item.get("source_id")
            or item.get("paper_id")
            or item.get("doc_id")
            or item.get("id")
            or item.get("role")
            or f"paper_{i}"
        )
        entries.append({
            "source_id": sid,
            "role": item.get("role") or ("primary" if i == 1 else "secondary" if i == 2 else f"doc_{i}"),
            "doi": item.get("doi"),
            "title": item.get("title"),
            "authors": item.get("authors"),
            "year": item.get("year"),
            "license": item.get("license"),
            "sha256": item.get("sha256") or item.get("source_hash") or item.get("hash"),
            "file": item.get("file") or item.get("path") or item.get("material_file") or item.get("filename"),
            "xml_file": item.get("xml_file") or item.get("publisher_xml"),
            "raw": item,
        })
    return entries


STOP_SURFACE_TERMS = {
    "THE", "AND", "FOR", "WITH", "FROM", "THAT", "THIS", "THESE", "THOSE", "THEIR", "THERE", "HERE",
    "THUS", "HENCE", "HOWEVER", "THEREFORE", "FURTHERMORE", "MOREOVER", "CONSEQUENTLY", "ALTHOUGH",
    "BECAUSE", "BETWEEN", "DURING", "AFTER", "BEFORE", "WHILE", "WHERE", "WHEN", "WHICH", "WHAT",
    "BOTH", "EACH", "SUCH", "OTHER", "ALSO", "ONLY", "MOST", "MORE", "MANY", "SOME", "ALL", "ANY",
    "FIRST", "SECOND", "THIRD", "FINALLY", "OVERALL", "RECENT", "RECENTLY", "NOTABLY", "IMPORTANTLY",
    "SPECIFICALLY", "ADDITIONALLY", "FURTHER", "BEYOND", "BESIDES", "SIMILARLY", "CONTRAST",
    "INDEED", "INSTEAD", "MEANWHILE", "OTHERWISE", "DESPITE", "UNLIKE", "GIVEN", "USING", "BASED",
    "FIGURE", "FIG", "TABLE", "SECTION", "SEC", "REF", "EQ", "PDF", "XML", "DOI", "URL", "APPENDIX",
    "SUPPLEMENTARY", "SUPPORTING", "DATA", "RESULTS", "METHODS", "DISCUSSION", "CONCLUSION",
    "CONCLUSIONS", "INTRODUCTION", "ABSTRACT", "MATERIALS", "EXPERIMENTAL", "OVERVIEW", "SUMMARY",
    "LTD", "INC", "CORP", "USA", "CHINA", "UNIVERSITY", "INSTITUTE", "DEPARTMENT", "NATIONAL",
    "SCIENCE", "NATURE", "CELL", "PRESS", "SPRINGER", "ELSEVIER", "WILEY", "MDPI", "FRONTIERS",
    "JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER",
    "OCTOBER", "NOVEMBER", "DECEMBER",
}
ADMIN_SECTION_RE = re.compile(
    r"\b(acknowledg|funding|author\s+contribution|conflict|competing\s+interest|ethics|"
    r"institutional\s+review|informed\s+consent|data\s+availability|reference|bibliography|"
    r"abbreviations|publisher.?s?\s+note|disclaimer|copyright|supplementary\s+material)\b",
    re.IGNORECASE,
)


def schwartz_hearst_find_long_form(short_form: str, candidate_window: str) -> str | None:
    """Classical Schwartz-Hearst backward alignment to locate exact abbreviation expansion."""
    sf = re.sub(r"[^A-Za-z0-9]", "", short_form).lower()
    if len(sf) < 2 or len(sf) > 12 or sf.isdigit():
        return None
    words = candidate_window.strip().split()
    max_words = min(len(words), len(sf) + 5, 12)
    if max_words < 1:
        return None
    window = " ".join(words[-max_words:])
    lf = window.lower()

    s_idx = len(sf) - 1
    l_idx = len(lf) - 1
    while s_idx >= 0:
        cur = sf[s_idx]
        while l_idx >= 0:
            if lf[l_idx] == cur and (s_idx > 0 or l_idx == 0 or not lf[l_idx - 1].isalnum()):
                break
            l_idx -= 1
        if l_idx < 0:
            return None
        s_idx -= 1
        l_idx -= 1
    # Snap start index to word boundary
    start = l_idx + 1
    while start > 0 and window[start - 1].isalnum():
        start -= 1
    result = normalize_ws(window[start:].strip(" ,;:-–—()[]"))
    # Trim leading stop-words like "the", "a", "an", "of", "for", "in"
    result = re.sub(r"^(?:the|an?|of|for|in|to|with|by|from|that|this|its)\s+", "", result, flags=re.I).strip()
    # Allow single compound chemical/bio words (e.g. Polycarbonate -> PC) if strictly longer than abbreviation
    if not result or len(result) < len(short_form) + 3 or len(result) > 95:
        return None
    if result.lower() == short_form.lower():
        return None
    return result


def extract_abbreviations_and_clues(paragraphs: list[dict[str, Any]]) -> dict[str, Any]:
    abbr_defs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    term_sources: dict[str, set[str]] = defaultdict(set)
    term_counts: Counter[str] = Counter()
    modality_mentions: dict[str, list[dict[str, Any]]] = defaultdict(list)

    paren_abbr_re = re.compile(r"\(([A-Za-z][A-Za-z0-9\-/]{1,11})\)")
    # Technical tokens: acronyms/mixed-case/chemical formulas/hyphenated scientific names
    tech_tok_re = re.compile(r"\b(?:[A-Z]{2,}[0-9A-Za-z\-]*|[A-Z][a-z]+[A-Z][A-Za-z0-9\-]*|[A-Z][a-z]+-[A-Za-z0-9\-]+|[A-Z][a-z]{0,2}[0-9]+[A-Za-z0-9\-]*)\b")

    for p in paragraphs:
        sid = p["source_id"]
        pid = p["paragraph_id"]
        txt = p["text"]
        if ADMIN_SECTION_RE.search(p.get("section", "")):
            continue

        # 1. Schwartz-Hearst precision abbreviation extraction
        for m in paren_abbr_re.finditer(txt):
            abbr = m.group(1).strip()
            if abbr.upper() in STOP_SURFACE_TERMS or abbr.isdigit():
                continue
            if not any(ch.isupper() for ch in abbr):
                continue
            left_start = max(0, m.start() - 120)
            left_ctx = txt[left_start : m.start()]
            # Stop at sentence boundary so we never cross clauses
            left_ctx = re.split(r"[.!?;:\n]", left_ctx)[-1]
            lf = schwartz_hearst_find_long_form(abbr, left_ctx)
            if lf:
                abbr_defs[abbr].append({
                    "abbr": abbr,
                    "expansion": lf,
                    "source_id": sid,
                    "paragraph_id": pid,
                })

        # 2. High-signal scientific tokens (skip generic sentence-start words)
        for tok in set(tech_tok_re.findall(txt)):
            if tok.upper() in STOP_SURFACE_TERMS or len(tok) <= 2 or tok.isdigit():
                continue
            term_sources[tok].add(sid)
            term_counts[tok] += 1

        for fm in FIG_SUPP_PATTERN.finditer(txt):
            label = normalize_ws(fm.group(1))
            if len(modality_mentions[sid]) < 30:
                modality_mentions[sid].append({"mention": label, "paragraph_id": pid})

    # Detect true potential abbreviation homonyms (only when expansions have low token overlap!)
    potential_homonyms: list[dict[str, Any]] = []
    dedup_abbrs: list[dict[str, Any]] = []
    for abbr, defs in sorted(abbr_defs.items()):
        clusters: list[dict[str, Any]] = []
        for d in defs:
            exp_toks = set(re.findall(r"[a-z0-9]{3,}", d["expansion"].lower()))
            merged_into_cluster = False
            for c in clusters:
                c_toks = c["_toks"]
                overlap = len(exp_toks & c_toks) / max(1, min(len(exp_toks), len(c_toks))) if (exp_toks and c_toks) else 0.0
                if overlap >= 0.5 or d["expansion"].lower() in c["expansion"].lower() or c["expansion"].lower() in d["expansion"].lower():
                    # Same meaning variant across occurrences; keep first representative + record sources
                    c.setdefault("all_sources", sorted({c["source_id"]}))
                    if d["source_id"] not in c["all_sources"]:
                        c["all_sources"].append(d["source_id"])
                    merged_into_cluster = True
                    break
            if not merged_into_cluster:
                clusters.append({**d, "all_sources": [d["source_id"]], "_toks": exp_toks})
        clean_clusters = [{k: v for k, v in c.items() if k != "_toks"} for c in clusters]
        dedup_abbrs.extend(clean_clusters)
        if len(clean_clusters) > 1:
            sources_involved = sorted({s for c in clean_clusters for s in c.get("all_sources", [c["source_id"]])})
            potential_homonyms.append({
                "abbr": abbr,
                "distinct_expansions": clean_clusters,
                "cross_paper": len(sources_involved) > 1,
            })

    shared_terms = sorted(
        [{"term": t, "sources": sorted(sids), "paragraph_hits": term_counts[t]}
         for t, sids in term_sources.items() if len(sids) >= 2],
        key=lambda x: (-x["paragraph_hits"], x["term"]),
    )[:60]

    return {
        "abbreviation_definitions": dedup_abbrs[:120],
        "potential_homonym_abbreviations": potential_homonyms,
        "cross_paper_shared_surface_terms": shared_terms,
        "figure_table_supplement_mentions": dict(modality_mentions),
    }


def extract_contract_info(case_obj: Any, task_md: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "case_id": None,
        "output_contract": None,
        "required_top_level_fields": [],
        "queries_from_case": [],
        "declared_domain_label": None,
    }
    if isinstance(case_obj, dict):
        info["case_id"] = case_obj.get("case_id") or case_obj.get("id") or case_obj.get("task_id")
        info["declared_domain_label"] = case_obj.get("domain") or case_obj.get("discipline") or case_obj.get("field")
        if "output_contract" in case_obj:
            info["output_contract"] = case_obj["output_contract"]
            oc = case_obj["output_contract"]
            if isinstance(oc, dict):
                # Support multiple contract encodings: required_fields, JSON Schema properties/required, nested result_json
                req_list: list[str] = []
                if isinstance(oc.get("required_fields"), list):
                    req_list.extend(str(x) for x in oc["required_fields"])
                if isinstance(oc.get("required"), list):
                    req_list.extend(str(x) for x in oc["required"])
                if isinstance(oc.get("result_json_fields"), list):
                    req_list.extend(str(x) for x in oc["result_json_fields"])
                if isinstance(oc.get("fields"), dict):
                    req_list.extend(str(k) for k in oc["fields"].keys())
                if isinstance(oc.get("properties"), dict):
                    req_list.extend(str(k) for k in oc["properties"].keys())
                if isinstance(oc.get("schema"), dict):
                    sc = oc["schema"]
                    if isinstance(sc.get("required"), list):
                        req_list.extend(str(x) for x in sc["required"])
                    elif isinstance(sc.get("properties"), dict):
                        req_list.extend(str(k) for k in sc["properties"].keys())
                if isinstance(oc.get("result_json"), dict):
                    rj = oc["result_json"]
                    if isinstance(rj.get("required_fields"), list):
                        req_list.extend(str(x) for x in rj["required_fields"])
                    elif isinstance(rj.get("required"), list):
                        req_list.extend(str(x) for x in rj["required"])
                    elif isinstance(rj.get("properties"), dict):
                        req_list.extend(str(k) for k in rj["properties"].keys())
                if not req_list:
                    meta_keys = {"version", "format", "path", "description", "notes", "file", "files", "required_files", "type"}
                    req_list = [k for k in oc.keys() if k not in meta_keys]
                # Preserve order without duplicates
                seen_f: set[str] = set()
                info["required_top_level_fields"] = [x for x in req_list if not (x in seen_f or seen_f.add(x))]
                # Detect preferred completed status token if contract declares status enum
                status_spec = None
                if isinstance(oc.get("properties"), dict) and isinstance(oc["properties"].get("status"), dict):
                    status_spec = oc["properties"]["status"]
                elif isinstance(oc.get("schema"), dict) and isinstance(oc["schema"].get("properties"), dict):
                    status_spec = oc["schema"]["properties"].get("status")
                if isinstance(status_spec, dict) and isinstance(status_spec.get("enum"), list):
                    info["status_enum"] = [str(x) for x in status_spec["enum"]]
        for qk in ("queries", "questions", "required_queries", "evaluation_queries"):
            if isinstance(case_obj.get(qk), list):
                info["queries_from_case"].extend(case_obj[qk])

    # Scan task.md for backticked JSON field names near output_contract / result.json
    if task_md and not info["required_top_level_fields"]:
        m = re.search(r"result\.json.*?(?:\n\n|\Z)", task_md, re.DOTALL | re.IGNORECASE)
        if m:
            found = re.findall(r"`([a-z][a-z0-9_]{2,40})`", m.group(0))
            if found:
                info["required_top_level_fields"] = sorted(set(found))
    return info


def run_ingest(input_dir: Path, work_dir: Path) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    all_files = sorted([p for p in input_dir.rglob("*") if p.is_file()]) if input_dir.exists() else []
    rel_files = [str(p.relative_to(input_dir)).replace("\\", "/") for p in all_files]

    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    manifest_path = input_dir / "corpus-manifest.json"
    material_path = input_dir / "material.json"
    primary_path = input_dir / "primary-material.json"
    secondary_path = input_dir / "secondary-material.json"

    case_obj, case_err = read_json_safe(case_path) if case_path.exists() else (None, None)
    task_md = task_path.read_text(encoding="utf-8", errors="replace") if task_path.exists() else ""
    contract_info = extract_contract_info(case_obj, task_md)
    if not contract_info["case_id"]:
        contract_info["case_id"] = input_dir.name or "unknown_case"

    parse_errors: list[str] = []
    if case_err:
        parse_errors.append(f"case.json parse error: {case_err}")

    sources: dict[str, dict[str, Any]] = {}
    paragraphs: list[dict[str, Any]] = []
    xml_formula_checks: list[dict[str, Any]] = []
    duplicate_format_warnings: list[dict[str, Any]] = []

    # 1. Load corpus-manifest.json first (authoritative metadata isolation)
    manifest_entries: list[dict[str, Any]] = []
    if manifest_path.exists():
        m_obj, m_err = read_json_safe(manifest_path)
        if m_err:
            parse_errors.append(f"corpus-manifest.json parse error: {m_err}")
        elif m_obj is not None:
            manifest_entries = parse_manifest(m_obj)
            for ent in manifest_entries:
                sources[ent["source_id"]] = {
                    "source_id": ent["source_id"],
                    "role": ent["role"],
                    "doi": ent.get("doi"),
                    "title": ent.get("title"),
                    "authors": ent.get("authors"),
                    "year": ent.get("year"),
                    "license": ent.get("license"),
                    "sha256": ent.get("sha256"),
                    "file": ent.get("file"),
                    "xml_file": ent.get("xml_file"),
                    "metadata_origin": "corpus-manifest.json",
                }

    # Map filenames to source_ids from manifest
    file_to_sid: dict[str, str] = {}
    for sid, sinfo in sources.items():
        if sinfo.get("file"):
            file_to_sid[Path(str(sinfo["file"])).name.lower()] = sid
        if sinfo.get("xml_file"):
            file_to_sid[Path(str(sinfo["xml_file"])).name.lower()] = sid

    # Determine primary/secondary source IDs
    ordered_sids = list(sources.keys())
    primary_sid = ordered_sids[0] if len(ordered_sids) >= 1 else "primary"
    secondary_sid = ordered_sids[1] if len(ordered_sids) >= 2 else "secondary"
    for sid, sinfo in sources.items():
        if str(sinfo.get("role", "")).lower() == "primary" or (sinfo.get("file") and "primary" in str(sinfo["file"]).lower()):
            primary_sid = sid
        if str(sinfo.get("role", "")).lower() == "secondary" or (sinfo.get("file") and "secondary" in str(sinfo["file"]).lower()):
            secondary_sid = sid

    # 2. Parse primary-material.json & secondary-material.json if present
    consumed_files: set[str] = {"case.json", "task.md", "corpus-manifest.json"}
    per_source_paras: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def register_source_meta(sid: str, role: str, file_name: str, meta: dict[str, Any]) -> None:
        if sid not in sources:
            sources[sid] = {"source_id": sid, "role": role, "file": file_name, "metadata_origin": file_name}
        s = sources[sid]
        # NEVER overwrite existing manifest metadata or copy primary meta onto secondary
        for k in ("doi", "title", "authors", "year", "license", "sha256"):
            if not s.get(k) and meta.get(k):
                s[k] = meta[k]
        if not s.get("file"):
            s["file"] = file_name

    # First check material.json (often the authoritative combined index with official source_id & JATS paragraph_id)
    material_paras_by_sid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if material_path.exists():
        consumed_files.add("material.json")
        mat_obj, mat_err = read_json_safe(material_path)
        if mat_err:
            parse_errors.append(f"material.json parse error: {mat_err}")
        elif mat_obj is not None:
            mat_meta, mat_paras = extract_paragraphs_from_json_obj(mat_obj, default_source_id=primary_sid)
            for p in mat_paras:
                material_paras_by_sid[p["source_id"]].append(p)
            # Only apply root metadata from material.json to primary_sid, NEVER to secondary_sid
            if mat_meta:
                register_source_meta(primary_sid, "primary", "material.json", mat_meta)

    for special_path, role, default_sid in (
        (primary_path, "primary", primary_sid),
        (secondary_path, "secondary", secondary_sid),
    ):
        if special_path.exists():
            consumed_files.add(special_path.name)
            obj, err = read_json_safe(special_path)
            if err:
                parse_errors.append(f"{special_path.name} parse error: {err}")
                continue
            sid = file_to_sid.get(special_path.name.lower(), default_sid)
            meta, ps = extract_paragraphs_from_json_obj(obj, default_source_id=sid)
            # If the json itself declares an explicit source_id, honor it if consistent
            if ps and len({p["source_id"] for p in ps}) == 1:
                sid = ps[0]["source_id"]
            register_source_meta(sid, role, special_path.name, meta)
            # Prefer material.json's official IDs ONLY if material.json distinguishes multiple sources
            # and actually covers this source_id cleanly
            if len(material_paras_by_sid) >= 2 and sid in material_paras_by_sid and len(material_paras_by_sid[sid]) >= len(ps) * 0.8:
                per_source_paras[sid] = material_paras_by_sid[sid]
            else:
                per_source_paras[sid] = ps

    # Incorporate any sources present in material.json that were not covered by primary/secondary files
    for sid, ps in material_paras_by_sid.items():
        if sid not in per_source_paras and ps:
            per_source_paras[sid] = ps
            if sid not in sources:
                sources[sid] = {"source_id": sid, "role": "indexed_in_material", "file": "material.json", "metadata_origin": "material.json"}

    # 3. Parse XML files (e.g., secondary-publisher.xml) for formula/sub/sup verification & fallback paragraphs
    for fp in all_files:
        if fp.suffix.lower() in {".xml", ".jats", ".nxml"}:
            consumed_files.add(fp.name)
            xml_sid = file_to_sid.get(fp.name.lower())
            if not xml_sid:
                xml_sid = secondary_sid if "secondary" in fp.name.lower() else (primary_sid if "primary" in fp.name.lower() else fp.stem)
            xmeta, xparas, xformulas = parse_jats_xml(fp, xml_sid)
            xml_formula_checks.extend(xformulas)
            if xml_sid in sources and not sources[xml_sid].get("xml_file"):
                sources[xml_sid]["xml_file"] = fp.name
            if xml_sid not in per_source_paras and xparas:
                register_source_meta(xml_sid, "xml_source", fp.name, xmeta)
                per_source_paras[xml_sid] = xparas

    # 4. Parse any remaining unconsumed text/JSON/MD/PDF files in input_dir
    for fp in all_files:
        rel = str(fp.relative_to(input_dir)).replace("\\", "/")
        if fp.name in consumed_files or rel in consumed_files:
            continue
        ext = fp.suffix.lower()
        if ext in IMAGE_EXTS:
            continue
        sid = file_to_sid.get(fp.name.lower(), re.sub(r"[^a-zA-Z0-9_\-]+", "_", fp.stem))
        if ext == ".json":
            obj, err = read_json_safe(fp)
            if err:
                parse_errors.append(f"{rel} parse error: {err}")
                continue
            meta, ps = extract_paragraphs_from_json_obj(obj, default_source_id=sid)
            if ps:
                # Check if duplicate format of an existing source
                cand_text = " ".join(p["text"] for p in ps[:40])
                cand_sh = token_shingles(cand_text)
                dup_of = None
                for ex_sid, ex_ps in per_source_paras.items():
                    ex_sh = token_shingles(" ".join(p["text"] for p in ex_ps[:40]))
                    if jaccard(cand_sh, ex_sh) >= 0.80:
                        dup_of = ex_sid
                        break
                if dup_of:
                    duplicate_format_warnings.append({
                        "file": rel,
                        "duplicate_of_source_id": dup_of,
                        "note": "Same paper in another file format; NOT treated as a separate cross-paper source.",
                    })
                else:
                    register_source_meta(sid, "additional", rel, meta)
                    per_source_paras[sid] = ps
        elif ext in {".md", ".markdown", ".txt"}:
            ps = parse_markdown_or_text(fp, sid)
            if ps:
                cand_sh = token_shingles(" ".join(p["text"] for p in ps[:40]))
                dup_of = None
                for ex_sid, ex_ps in per_source_paras.items():
                    ex_sh = token_shingles(" ".join(p["text"] for p in ex_ps[:40]))
                    if jaccard(cand_sh, ex_sh) >= 0.80:
                        dup_of = ex_sid
                        break
                if dup_of:
                    duplicate_format_warnings.append({
                        "file": rel,
                        "duplicate_of_source_id": dup_of,
                        "note": "Same paper in Markdown/Text format; NOT treated as a separate cross-paper source.",
                    })
                else:
                    register_source_meta(sid, "text_document", rel, {"title": fp.stem})
                    per_source_paras[sid] = ps
        elif ext == ".pdf":
            ps, pdf_err = parse_pdf_fallback(fp, sid)
            if pdf_err:
                parse_errors.append(pdf_err)
            if ps:
                register_source_meta(sid, "pdf_document", rel, {"title": fp.stem})
                per_source_paras[sid] = ps

    # 5. Also verify root metadata from case.json is ONLY attached to primary if missing (never secondary)
    if isinstance(case_obj, dict) and primary_sid in sources:
        for k in ("doi", "title", "authors"):
            if not sources[primary_sid].get(k) and case_obj.get(k):
                sources[primary_sid][k] = case_obj[k]

    # Map xml_formula_checks to exact indexed paragraph_id in per_source_paras (avoid raw xml-pN confusion!)
    for xf in xml_formula_checks:
        sid = xf.get("source_id")
        xpid = xf.get("paragraph_id")
        ps = per_source_paras.get(sid, [])
        if any(p["paragraph_id"] == xpid for p in ps):
            xf["matched_paragraph_id"] = xpid
            continue
        # Fuzzy/prefix match linearized_text against indexed paragraphs of same source
        probe = normalize_ws(xf.get("linearized_text", ""))[:80].lower()
        matched_pid = None
        if probe and len(probe) >= 20:
            for p in ps:
                if probe in p["text"].lower():
                    matched_pid = p["paragraph_id"]
                    break
        xf["matched_paragraph_id"] = matched_pid

    # Flatten ordered paragraphs with enriched features
    for sid, ps in per_source_paras.items():
        for p in ps:
            txt = p["text"]
            enriched = {
                **p,
                "char_len": len(txt),
                "has_numbers_or_units": bool(NUM_UNIT_PATTERN.search(txt)),
                "has_citations": bool(CIT_PATTERN.search(txt)),
                "is_admin_section": bool(ADMIN_SECTION_RE.search(p.get("section", ""))),
            }
            paragraphs.append(enriched)

    # Check whether real PDF page numbers exist
    has_pdf_pages = any(p.get("location_type") == "pdf_page" for p in paragraphs)
    has_images = any(Path(f).suffix.lower() in IMAGE_EXTS for f in rel_files)
    has_supp_files = any("supp" in f.lower() or "appendix" in f.lower() or f.lower().endswith((".xlsx", ".csv", ".tsv")) for f in rel_files)

    clues = extract_abbreviations_and_clues(paragraphs)

    # Detect modality boundaries honestly
    modality_limits: list[str] = []
    if not has_pdf_pages:
        modality_limits.append(
            "No PDF page numbers exist in this input bundle; all locators are paragraph IDs (e.g., JATS paragraph_id). "
            "NEVER fabricate or refer to synthetic 'page 1' as an original PDF page."
        )
    if not has_images:
        modality_limits.append(
            "No figure/image pixel files are provided in /input; do not infer quantitative values exclusively shown inside figures."
        )
    if not has_supp_files:
        modality_limits.append(
            "No supplementary attachment files or raw external experimental/clinical tables are provided; do not infer unprinted supplementary values."
        )
    if xml_formula_checks:
        modality_limits.append(
            f"Inline formulas/subscripts/superscripts in plain JSON text are linearized; {len(xml_formula_checks)} XML-backed paragraphs are indexed in xml_formula_check.json for verification."
        )

    # Source summary counts
    para_counts = Counter(p["source_id"] for p in paragraphs)
    for sid, sinfo in sources.items():
        sinfo["paragraph_count"] = para_counts.get(sid, 0)
        sinfo["location_scheme"] = (
            "pdf_page" if any(p["source_id"] == sid and p.get("location_type") == "pdf_page" for p in paragraphs)
            else "jats_paragraph_id"
        )

    corpus_index = {
        "case_id": contract_info["case_id"],
        "has_pdf_page_numbers": has_pdf_pages,
        "source_count": len(per_source_paras),
        "sources": sources,
        "paragraphs": paragraphs,
    }
    case_brief = {
        "case_id": contract_info["case_id"],
        "input_dir": str(input_dir),
        "input_files": rel_files,
        "contract": contract_info,
        "source_count": len(per_source_paras),
        "sources": sources,
        "metadata_isolation_note": "Primary root DOI/title/authors belong strictly to the primary paper and must NEVER be copied onto secondary papers.",
        "has_pdf_page_numbers": has_pdf_pages,
        "duplicate_format_warnings": duplicate_format_warnings,
        "modality_limits": modality_limits,
        "parse_errors": parse_errors,
        "clues_summary": {
            "abbreviation_count": len(clues["abbreviation_definitions"]),
            "potential_homonym_abbreviations": clues["potential_homonym_abbreviations"],
            "cross_paper_shared_terms_top30": clues["cross_paper_shared_surface_terms"][:30],
            "xml_formula_paragraphs_count": len(xml_formula_checks),
        },
    }

    (work_dir / "corpus_index.json").write_text(json.dumps(corpus_index, ensure_ascii=False, indent=2), encoding="utf-8")
    (work_dir / "case_brief.json").write_text(json.dumps(case_brief, ensure_ascii=False, indent=2), encoding="utf-8")
    (work_dir / "xml_formula_check.json").write_text(json.dumps(xml_formula_checks, ensure_ascii=False, indent=2), encoding="utf-8")
    (work_dir / "clues.json").write_text(json.dumps(clues, ensure_ascii=False, indent=2), encoding="utf-8")

    # Generate compact human/agent-readable markdown brief
    md_lines = [
        f"# Corpus Ingest Brief — `{contract_info['case_id']}`",
        "",
        "## 1. Input Files & Contract",
        f"- Input files ({len(rel_files)}): {', '.join(f'`{f}`' for f in rel_files)}",
        f"- Unique independent sources indexed: **{len(per_source_paras)}**",
        f"- Real PDF page numbers available: **{has_pdf_pages}**",
        f"- Required top-level `output_contract` fields detected: `{contract_info['required_top_level_fields']}`",
        f"- Queries specified in case input: {len(contract_info['queries_from_case'])}",
        "",
        "## 2. Isolated Source Metadata",
    ]
    for sid, sinfo in sources.items():
        md_lines.append(
            f"- **`{sid}`** (role=`{sinfo.get('role')}`, paras={sinfo.get('paragraph_count', 0)}, "
            f"loc=`{sinfo.get('location_scheme')}`): "
            f"DOI=`{sinfo.get('doi')}` | Title=`{sinfo.get('title')}` | License=`{sinfo.get('license')}`"
        )
    if duplicate_format_warnings:
        md_lines.append("\n## Duplicate Format Warnings (NOT Separate Cross-Paper Sources)")
        for w in duplicate_format_warnings:
            md_lines.append(f"- `{w['file']}` duplicates `{w['duplicate_of_source_id']}`: {w['note']}")

    md_lines.append("\n## 3. Modality & Honesty Boundaries")
    for lim in modality_limits:
        md_lines.append(f"- {lim}")
    if parse_errors:
        md_lines.append("\n## Parse Errors")
        for pe in parse_errors:
            md_lines.append(f"- ERROR: {pe}")

    md_lines.append("\n## 4. Alignment & Conflict Clues")
    if clues["potential_homonym_abbreviations"]:
        md_lines.append("### Potential Homonym Abbreviations (CHECK FOR DO-NOT-MERGE!)")
        for h in clues["potential_homonym_abbreviations"][:15]:
            exps = "; ".join(f"{d['source_id']}:{d['paragraph_id']} -> {d['expansion']}" for d in h["distinct_expansions"])
            md_lines.append(f"- **`{h['abbr']}`** (cross_paper={h['cross_paper']}): {exps}")
    if clues["cross_paper_shared_surface_terms"]:
        top_shared = ", ".join(f"{x['term']}({x['paragraph_hits']})" for x in clues["cross_paper_shared_surface_terms"][:25])
        md_lines.append(f"- Cross-paper shared surface terms (audit each as canonical merge OR do-not-merge): {top_shared}")

    # Include compact paragraph digest (full text if <= 45000 chars total, else section outline + command hint)
    total_chars = sum(p["char_len"] for p in paragraphs)
    md_lines.append(f"\n## 5. Indexed Paragraphs (total={len(paragraphs)}, chars={total_chars})")
    if total_chars <= 45000:
        for p in paragraphs:
            md_lines.append(f"\n### [{p['source_id']} | {p['paragraph_id']} | {p['section']}]\n{p['text']}")
    else:
        md_lines.append(
            "Corpus exceeds 45,000 chars. Below are section outlines plus high-signal core paragraphs per source. "
            "Use `python3 \"$SKILL_DIR/scripts/kg_studio.py\" read --work-dir /app/work "
            "--source <source_id> --start 0 --limit 25` or `--search <keyword>` to inspect full sections."
        )
        for sid, ps in per_source_paras.items():
            secs = Counter(p["section"] for p in ps)
            sec_str = ", ".join(f"{s}({c})" for s, c in secs.items())
            md_lines.append(f"- `{sid}`: {len(ps)} paragraphs | sections: {sec_str}")
        # Select high-signal paragraphs (abstract/results/conclusion/methods + numbers/comparisons) per source
        md_lines.append("\n### High-Signal Core Paragraphs Preview (per source)")
        comp_cue = re.compile(r"\b(outperform|compar|significan|limit|conclu|method|experiment|dataset|baseline|conflict|contrary|versus|vs\.)\b", re.I)
        for sid, ps in per_source_paras.items():
            scored: list[tuple[int, int, dict[str, Any]]] = []
            for idx_p, p in enumerate(ps):
                sec_low = p["section"].lower()
                if ADMIN_SECTION_RE.search(sec_low):
                    continue
                if len(p["text"]) < 80 or p["text"].lower().startswith(("correspondence:", "keywords:")):
                    continue
                sc = 0
                if "abstract" in sec_low:
                    sc += 6
                if any(k in sec_low for k in ("result", "conclusion", "discussion", "method", "experiment", "limitation", "summary", "mechanism")):
                    sc += 3
                if p.get("has_numbers_or_units"):
                    sc += 2
                if comp_cue.search(p["text"]):
                    sc += 2
                scored.append((sc, idx_p, p))
            top_ps = sorted(sorted(scored, key=lambda x: (-x[0], x[1]))[:14], key=lambda x: x[1])
            for _, _, p in top_ps:
                md_lines.append(f"\n#### [{p['source_id']} | {p['paragraph_id']} | {p['section']}]\n{p['text'][:750]}")

    (work_dir / "ingest_brief.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return case_brief


def read_indexed_paragraphs(work_dir: Path, source_id: str | None, start: int, limit: int, search: str | None) -> None:
    idx_path = work_dir / "corpus_index.json"
    if not idx_path.exists():
        print(f"ERROR: {idx_path} not found. Run ingest first.", file=sys.stderr)
        sys.exit(2)
    data = json.loads(idx_path.read_text(encoding="utf-8"))
    paras = data.get("paragraphs", [])
    if source_id:
        paras = [p for p in paras if p["source_id"] == source_id]
    if search:
        q = search.lower()
        paras = [p for p in paras if q in p["text"].lower() or q in p["section"].lower() or q in p["paragraph_id"].lower()]
    sliced = paras[start : start + limit]
    print(f"Showing {len(sliced)} of {len(paras)} matching paragraphs (offset={start}):")
    for p in sliced:
        print(f"\n[{p['source_id']} | {p['paragraph_id']} | {p['section']}]")
        print(p["text"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest research papers into an isolated, grounded paragraph index.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Input directory containing case.json and papers.")
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"), help="Working directory for index and brief outputs.")
    parser.add_argument("--read-source", type=str, default=None, help="Read indexed paragraphs for a source_id (or 'ALL').")
    parser.add_argument("--search", type=str, default=None, help="Filter indexed paragraphs by case-insensitive substring.")
    parser.add_argument("--start", type=int, default=0, help="Start offset for --read-source/--search.")
    parser.add_argument("--limit", type=int, default=25, help="Max paragraphs to display.")
    args = parser.parse_args()

    if args.read_source is not None or args.search is not None:
        sid = None if args.read_source in (None, "ALL") else args.read_source
        read_indexed_paragraphs(args.work_dir, sid, args.start, args.limit, args.search)
        return

    brief = run_ingest(args.input_dir, args.work_dir)
    print(json.dumps({
        "status": "ok",
        "case_id": brief["case_id"],
        "source_count": brief["source_count"],
        "sources": {k: {"role": v.get("role"), "paragraphs": v.get("paragraph_count"), "doi": v.get("doi")} for k, v in brief["sources"].items()},
        "has_pdf_page_numbers": brief["has_pdf_page_numbers"],
        "required_contract_fields": brief["contract"]["required_top_level_fields"],
        "xml_formula_paragraphs": brief["clues_summary"]["xml_formula_paragraphs_count"],
        "potential_homonyms": len(brief["clues_summary"]["potential_homonym_abbreviations"]),
        "parse_errors": brief["parse_errors"],
        "outputs": [
            str(args.work_dir / "case_brief.json"),
            str(args.work_dir / "corpus_index.json"),
            str(args.work_dir / "xml_formula_check.json"),
            str(args.work_dir / "ingest_brief.md"),
        ],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
