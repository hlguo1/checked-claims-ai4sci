#!/usr/bin/env python3
"""Fetch metadata and abstracts for the 36 purposive studies (OpenAlex + Crossref + PubMed + S2)."""

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAND_PATH = os.path.join(BASE, "data", "purposive_hand_record.json")
OUT_PATH = os.path.join(BASE, "data", "purposive_works.jsonl")
OA_CACHE = os.path.join(BASE, "data", "cache", "openalex")
COST_LOG = os.path.join(BASE, "data", "cache", "openalex_cost.log")
S2_CACHE = os.path.join(BASE, "data", "cache", "s2")
CR_CACHE = os.path.join(BASE, "data", "cache", "crossref")
PM_CACHE = os.path.join(BASE, "data", "cache", "pubmed")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}
SELECT_FIELDS = (
    "id,doi,ids,title,publication_year,publication_date,type,cited_by_count,"
    "referenced_works_count,primary_location,abstract_inverted_index,authorships"
)


def log_cost(tag: str, cost: float):
    with open(COST_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "tag": tag, "cost_usd": cost}) + "\n")


def cached_get(url: str, cache_path: str, tag: str = "", log_oa: bool = False) -> str:
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            return f.read()
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode("utf-8", errors="replace")
    with open(cache_path, "w") as f:
        f.write(raw)
    if log_oa:
        try:
            cost = float(json.loads(raw).get("meta", {}).get("cost_usd", 0.0) or 0.0)
            log_cost(tag, cost)
        except Exception:
            pass
    return raw


def reconstruct_abstract(inv_idx) -> str:
    if not inv_idx or not isinstance(inv_idx, dict):
        return ""
    pos_map = {}
    for w, ps in inv_idx.items():
        if isinstance(ps, list):
            for p in ps:
                pos_map[p] = w
    if not pos_map:
        return ""
    return re.sub(r"\s+", " ", " ".join(pos_map[i] for i in sorted(pos_map))).strip()


def norm_doi(d) -> str | None:
    if not d:
        return None
    d = str(d).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(pfx):
            d = d[len(pfx):]
    return d.strip() or None


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def strip_retracted_prefix(title: str) -> str:
    return re.sub(
        r"^\s*(?:\[?\s*retracted(?:\s+article)?\s*\]?\s*[:\-–—]?\s*|retraction\s*[:\-–—]\s*)",
        "",
        title or "",
        flags=re.IGNORECASE,
    ).strip()


def extract_pmid(ids_dict) -> str | None:
    if not ids_dict or not ids_dict.get("pmid"):
        return None
    m = re.search(r"(\d+)$", str(ids_dict["pmid"]))
    return m.group(1) if m else None


def main():
    with open(HAND_PATH) as f:
        hand = json.load(f)

    dois = [norm_doi(h["doi"]) for h in hand if h["doi"]]
    # One batched OpenAlex filter query for all 34 DOIs ($0.0001)
    url = (
        "https://api.openalex.org/works?"
        + urllib.parse.urlencode({"filter": "doi:" + "|".join(dois), "per-page": "50", "select": SELECT_FIELDS})
    )
    raw = cached_get(url, os.path.join(OA_CACHE, "purposive_dois.json"), "purposive_dois", log_oa=True)
    oa_by_doi = {}
    for w in json.loads(raw).get("results", []):
        d = norm_doi(w.get("doi"))
        if d:
            oa_by_doi[d] = w
    print(f"OpenAlex DOI batch matched {len(oa_by_doi)}/{len(dois)} purposive DOIs")

    # Fetch the 2 non-DOI studies via OpenAlex title search
    oa_by_key = {}
    for h in hand:
        if h["doi"]:
            continue
        q = urllib.parse.urlencode({"search": h["title"], "filter": f"publication_year:{h['year']}", "per-page": "3", "select": SELECT_FIELDS})
        raw_t = cached_get(
            f"https://api.openalex.org/works?{q}",
            os.path.join(OA_CACHE, f"purposive_title_{h['study_key']}.json"),
            f"purposive_title_{h['study_key']}",
            log_oa=True,
        )
        res = json.loads(raw_t).get("results", [])
        if res:
            oa_by_key[h["study_key"]] = res[0]
            print(f"  title match {h['study_key']}: {res[0]['id']} | {res[0].get('title')}")
        else:
            print(f"  NO title match for {h['study_key']}")

    # S2 batch for missing abstracts and metadata
    s2_path = os.path.join(S2_CACHE, "purposive_batch.json")
    if os.path.exists(s2_path):
        with open(s2_path) as f:
            s2_data = json.load(f)
    else:
        payload = json.dumps({"ids": [f"DOI:{d}" for d in dois]}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.semanticscholar.org/graph/v1/paper/batch?fields=paperId,title,abstract,externalIds,citationCount,publicationDate,authors,venue",
            data=payload,
            headers={**HEADERS, "Content-Type": "application/json"},
            method="POST",
        )
        s2_data = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    s2_data = json.loads(r.read().decode("utf-8"))
                os.makedirs(S2_CACHE, exist_ok=True)
                with open(s2_path, "w") as f:
                    json.dump(s2_data, f)
                break
            except Exception as e:
                wait = 3 * (attempt + 1)
                print(f"  S2 batch retry {attempt+1}: {e} (sleep {wait}s)")
                time.sleep(wait)
        if s2_data is None:
            print("  S2 batch unavailable; continuing with OpenAlex/PubMed/Crossref")
            s2_data = [None] * len(dois)
    s2_by_doi = {}
    for d, item in zip(dois, s2_data):
        if item:
            s2_by_doi[d] = item
    print(f"S2 batch matched {len(s2_by_doi)}/{len(dois)} purposive DOIs")

    # PubMed abstracts for PMIDs we have
    pmids = []
    for h in hand:
        w = oa_by_doi.get(norm_doi(h["doi"])) if h["doi"] else oa_by_key.get(h["study_key"])
        pmid = extract_pmid((w or {}).get("ids"))
        if not pmid and h["doi"] and norm_doi(h["doi"]) in s2_by_doi:
            pmid = (s2_by_doi[norm_doi(h["doi"])].get("externalIds") or {}).get("PubMed")
        if pmid:
            pmids.append(str(pmid))
    pm_abs = {}
    if pmids:
        pm_cache = os.path.join(PM_CACHE, "purposive_efetch.xml")
        if os.path.exists(pm_cache):
            xml_txt = open(pm_cache).read()
        else:
            data = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(sorted(set(pmids))), "retmode": "xml"}).encode()
            req = urllib.request.Request("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", data=data, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=30) as r:
                xml_txt = r.read().decode("utf-8", errors="replace")
            os.makedirs(PM_CACHE, exist_ok=True)
            with open(pm_cache, "w") as f:
                f.write(xml_txt)
        root = ET.fromstring(xml_txt)
        for art in root.findall(".//PubmedArticle"):
            pmid = art.findtext(".//MedlineCitation/PMID")
            parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
            if pmid and parts:
                pm_abs[pmid] = re.sub(r"\s+", " ", " ".join(parts)).strip()

    # Crossref fallback for any study still missing abstract
    out = []
    for h in hand:
        d = norm_doi(h["doi"])
        w = oa_by_doi.get(d) if d else oa_by_key.get(h["study_key"])
        s2 = s2_by_doi.get(d) if d else None
        wid = (w.get("id") or "").split("/")[-1] if w else f"PURP_{h['study_key']}"
        pmid = extract_pmid((w or {}).get("ids")) or ((s2 or {}).get("externalIds") or {}).get("PubMed")
        if pmid:
            pmid = str(pmid)
        abs_oa = reconstruct_abstract((w or {}).get("abstract_inverted_index"))
        abs_pm = pm_abs.get(pmid, "") if pmid else ""
        abs_s2 = (s2 or {}).get("abstract") or ""
        abs_text, abs_src = "", "none"
        for src_name, txt in (("openalex", abs_oa), ("pubmed", abs_pm), ("semanticscholar", abs_s2)):
            if len(txt) >= 50:
                abs_text, abs_src = txt, src_name
                break
        if len(abs_text) < 50 and d:
            try:
                cr_raw = cached_get(
                    f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='')}",
                    os.path.join(CR_CACHE, f"{hashlib.sha256(d.encode()).hexdigest()[:16]}.json"),
                )
                cr_msg = json.loads(cr_raw).get("message") or {}
                cr_abs = strip_html(cr_msg.get("abstract") or "")
                if len(cr_abs) >= 50:
                    abs_text, abs_src = cr_abs, "crossref"
            except Exception:
                pass
        # For Cranmer/Nguyen if still missing abstract, query S2 search once
        if len(abs_text) < 50 and not d:
            try:
                sp = os.path.join(S2_CACHE, f"title_{h['study_key']}.json")
                sraw = cached_get(
                    "https://api.semanticscholar.org/graph/v1/paper/search?"
                    + urllib.parse.urlencode({"query": h["title"], "limit": "2", "fields": "paperId,title,abstract,citationCount,authors,venue,year,externalIds"}),
                    sp,
                )
                sd = json.loads(sraw).get("data") or []
                if sd and sd[0].get("abstract"):
                    abs_text, abs_src = sd[0]["abstract"], "semanticscholar"
                    s2 = sd[0]
            except Exception as e:
                print(f"  S2 title fallback failed for {h['study_key']}: {e}")

        pl = (w or {}).get("primary_location") or {}
        src = pl.get("source") or {}
        venue = src.get("display_name") or (s2 or {}).get("venue") or ""
        surnames = []
        for a in (w or {}).get("authorships") or []:
            nm = (a.get("author") or {}).get("display_name") or ""
            if nm.strip():
                surnames.append(nm.strip().split()[-1])
        if not surnames and s2:
            for a in s2.get("authors") or []:
                nm = a.get("name") or ""
                if nm.strip():
                    surnames.append(nm.strip().split()[-1])

        pub_date = (w or {}).get("publication_date") or (s2 or {}).get("publicationDate") or f"{h['year']}-07-01"
        cited_by = (w or {}).get("cited_by_count")
        if cited_by is None and s2:
            cited_by = s2.get("citationCount")
        rec = {
            "id": wid,
            "study_key": h["study_key"],
            "citation_label": h["citation_label"],
            "doi": d,
            "pmid": pmid,
            "pmcid": ((w or {}).get("ids") or {}).get("pmcid"),
            "title": (w or {}).get("title") or h["title"],
            "title_clean": strip_retracted_prefix((w or {}).get("title") or h["title"]),
            "abstract": abs_text,
            "abstract_source": abs_src,
            "venue": venue,
            "publication_year": h["year"],
            "publication_date": pub_date,
            "cited_by_count": cited_by or 0,
            "author_surnames": surnames,
            "original_codes": h["original_codes"],
            "hand_arm": h["hand_arm"],
            "hand_outcome": h["hand_outcome"],
            "hand_evidence_dois": h["hand_evidence_dois"],
            "minor_evidence_dois": h["minor_evidence_dois"],
            "posthoc_audit_dois": h["posthoc_audit_dois"],
            "added_dagger": h["added_dagger"],
        }
        out.append(rec)
        print(f"  {h['study_key']:16s} oa={wid:14s} pmid={str(pmid):10s} abs_src={abs_src:15s} len={len(abs_text)}")

    with open(OUT_PATH, "w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"Wrote {len(out)} purposive records to {OUT_PATH}")


if __name__ == "__main__":
    main()
