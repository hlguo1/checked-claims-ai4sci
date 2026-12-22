#!/usr/bin/env python3
"""Recover missing abstracts (<50 chars) for the 2016-2023 frame via PubMed, Semantic Scholar batch, and Crossref."""

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRAME_PATH = os.path.join(BASE, "data", "frame_works.jsonl")
PM_CACHE = os.path.join(BASE, "data", "cache", "pubmed")
S2_CACHE = os.path.join(BASE, "data", "cache", "s2")
CR_CACHE = os.path.join(BASE, "data", "cache", "crossref")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def fetch_pubmed_abstracts(pmids: list[str]) -> dict[str, str]:
    os.makedirs(PM_CACHE, exist_ok=True)
    pm_abs = {}
    uniq = sorted(set(pmids))
    for i in range(0, len(uniq), 200):
        batch = uniq[i : i + 200]
        bhash = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(PM_CACHE, f"abs_batch_{bhash}.xml")
        if os.path.exists(cpath):
            xml_txt = open(cpath).read()
        else:
            data = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(batch), "retmode": "xml"}).encode()
            req = urllib.request.Request("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", data=data, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=45) as r:
                xml_txt = r.read().decode("utf-8", errors="replace")
            with open(cpath, "w") as f:
                f.write(xml_txt)
            time.sleep(0.4)
        root = ET.fromstring(xml_txt)
        for art in root.findall(".//PubmedArticle"):
            pmid = art.findtext(".//MedlineCitation/PMID")
            parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
            if pmid and parts:
                txt = re.sub(r"\s+", " ", " ".join(parts)).strip()
                if len(txt) >= 50:
                    pm_abs[pmid] = txt
    return pm_abs


def fetch_s2_batch_abstracts(dois: list[str]) -> dict[str, dict]:
    os.makedirs(S2_CACHE, exist_ok=True)
    out = {}
    uniq = sorted(set(dois))
    for i in range(0, len(uniq), 300):
        batch = uniq[i : i + 300]
        bhash = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(S2_CACHE, f"frame_abs_batch_{bhash}.json")
        if os.path.exists(cpath):
            res = json.load(open(cpath))
        else:
            payload = json.dumps({"ids": [f"DOI:{d}" for d in batch]}).encode("utf-8")
            url = "https://api.semanticscholar.org/graph/v1/paper/batch?fields=paperId,abstract,externalIds,citationCount"
            for attempt in range(4):
                try:
                    req = urllib.request.Request(url, data=payload, headers={**HEADERS, "Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(req, timeout=60) as r:
                        res = json.loads(r.read().decode("utf-8"))
                    with open(cpath, "w") as f:
                        json.dump(res, f)
                    time.sleep(1.2)
                    break
                except Exception as e:
                    wait = 2 ** (attempt + 1)
                    print(f"  S2 batch retry {attempt+1}: {e} (sleep {wait}s)")
                    time.sleep(wait)
            else:
                res = [None] * len(batch)
        for d, item in zip(batch, res):
            if item:
                out[d] = item
    return out


def main():
    works = [json.loads(line) for line in open(FRAME_PATH)]
    missing_oa = [w for w in works if w.get("abstract_len_openalex", len(w.get("abstract") or "")) < 50]
    print(f"Total frame works: {len(works)}; missing OpenAlex abstract (<50 chars): {len(missing_oa)}")

    # Step 1: PubMed efetch FIRST for all missing-OA works that have a PMID (fast, reliable, no 429)
    pmids_missing = [w["pmid"] for w in missing_oa if w.get("pmid")]
    pm_abs = fetch_pubmed_abstracts(pmids_missing) if pmids_missing else {}
    print(f"PubMed returned >=50-char abstracts for {len(pm_abs)}/{len(set(pmids_missing))} PMIDs")

    still_need_s2 = [w for w in missing_oa if not (w.get("pmid") and w["pmid"] in pm_abs) and w.get("doi")]
    dois_s2 = [w["doi"] for w in still_need_s2]
    print(f"Querying S2 batch for {len(dois_s2)} works still lacking >=50-char abstract")
    s2_map = fetch_s2_batch_abstracts(dois_s2) if dois_s2 else {}
    print(f"S2 batch returned metadata for {len(s2_map)}/{len(dois_s2)} DOIs")

    # Update PMIDs discovered via S2 and fetch any newly discovered PMIDs from PubMed
    new_pmids = []
    for w in still_need_s2:
        if not w.get("pmid") and w.get("doi") in s2_map:
            pm = (s2_map[w["doi"]].get("externalIds") or {}).get("PubMed")
            if pm:
                w["pmid"] = str(pm)
                new_pmids.append(str(pm))
    if new_pmids:
        pm_abs.update(fetch_pubmed_abstracts(new_pmids))

    # Step 3: Assign in priority order pubmed -> semanticscholar -> crossref (only for remaining)
    recovered_pm = 0
    recovered_s2 = 0
    recovered_cr = 0
    still_missing = []
    for w in missing_oa:
        if w.get("pmid") and w["pmid"] in pm_abs:
            w["abstract"] = pm_abs[w["pmid"]]
            w["abstract_source"] = "pubmed"
            recovered_pm += 1
        elif w.get("doi") in s2_map and len((s2_map[w["doi"]].get("abstract") or "").strip()) >= 50:
            w["abstract"] = re.sub(r"\s+", " ", s2_map[w["doi"]]["abstract"]).strip()
            w["abstract_source"] = "semanticscholar"
            recovered_s2 += 1
        else:
            still_missing.append(w)

    # Check Crossref abstract for still_missing works (fast, polite)
    os.makedirs(CR_CACHE, exist_ok=True)
    for w in still_missing:
        d = w.get("doi")
        if not d:
            continue
        cpath = os.path.join(CR_CACHE, f"{hashlib.sha256(d.encode()).hexdigest()[:16]}.json")
        try:
            if os.path.exists(cpath):
                raw = open(cpath).read()
            else:
                req = urllib.request.Request(f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='')}", headers=HEADERS)
                with urllib.request.urlopen(req, timeout=15) as r:
                    raw = r.read().decode("utf-8", errors="replace")
                with open(cpath, "w") as f:
                    f.write(raw)
                time.sleep(0.05)
            msg = json.loads(raw).get("message") or {}
            cr_abs = strip_html(msg.get("abstract") or "")
            if len(cr_abs) >= 50:
                w["abstract"] = cr_abs
                w["abstract_source"] = "crossref"
                recovered_cr += 1
        except Exception:
            pass

    # Flag works that stay out automatically (no abstract AND < 25 references)
    auto_out_sample = 0
    auto_out_comp = 0
    for w in works:
        has_abs = len((w.get("abstract") or "").strip()) >= 50
        w["auto_out_no_abstract"] = (not has_abs) and (w.get("referenced_works_count", 0) < 25)
        if w["auto_out_no_abstract"]:
            if w["split"] == "sample":
                auto_out_sample += 1
            else:
                auto_out_comp += 1

    with open(FRAME_PATH, "w") as f:
        for w in works:
            f.write(json.dumps(w, ensure_ascii=False) + "\n")

    stats = {
        "recovered_pubmed": recovered_pm,
        "recovered_semanticscholar": recovered_s2,
        "recovered_crossref": recovered_cr,
        "total_recovered": recovered_pm + recovered_s2 + recovered_cr,
        "still_no_abstract": sum(1 for w in works if len((w.get("abstract") or "").strip()) < 50),
        "auto_out_no_abstract_sample": auto_out_sample,
        "auto_out_no_abstract_completion": auto_out_comp,
        "to_code_sample": sum(1 for w in works if w["split"] == "sample" and not w["auto_out_no_abstract"]),
        "to_code_completion": sum(1 for w in works if w["split"] == "completion" and not w["auto_out_no_abstract"]),
        "by_source": {},
    }
    for w in works:
        s = w.get("abstract_source", "none")
        stats["by_source"][s] = stats["by_source"].get(s, 0) + 1
    with open(os.path.join(BASE, "data", "abstract_recovery_stats.json"), "w") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
