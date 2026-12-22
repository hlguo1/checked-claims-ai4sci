#!/usr/bin/env python3
"""Recall benchmark (a): PubMed known events (6 journals incl. Nature Comm, 2016-2023 originals, notices 2016-06-01 to 2026-12-21)."""

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM_CACHE = os.path.join(BASE, "data", "cache", "pubmed")
OA_CACHE = os.path.join(BASE, "data", "cache", "openalex")
CR_CACHE = os.path.join(BASE, "data", "cache", "crossref")
COST_LOG = os.path.join(BASE, "data", "cache", "openalex_cost.log")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

TITLE_RE = re.compile(
    r"(?:\bcomment on\b|\breply to\b|\bresponse to\b|\bmatters arising\b|"
    r"\breinvestigat\w*|\bre-?analys\w*|\bperspective on the article\b|"
    r"\ba closer look\b|\brevisit\w*|\bcritique\b|\brebuttal\b|"
    r"\bdoes not\b|\bdo not\b|\bfail\w*|\boverstat\w*|\bcaveat\w*|"
    r"\breproduc\w*|\breplicat\w*)",
    flags=re.IGNORECASE,
)


def norm_doi(d):
    if not d:
        return None
    s = str(d).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(pfx):
            s = s[len(pfx):]
    return s.strip() or None


def log_cost(tag: str, cost: float):
    with open(COST_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "tag": tag, "cost_usd": cost}) + "\n")


def efetch_batch(pmids: list[str], prefix: str) -> dict[str, ET.Element]:
    os.makedirs(PM_CACHE, exist_ok=True)
    out = {}
    uniq = sorted(set(str(p) for p in pmids if p and str(p).isdigit()))
    for i in range(0, len(uniq), 200):
        batch = uniq[i : i + 200]
        bh = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(PM_CACHE, f"{prefix}_{bh}.xml")
        if os.path.exists(cpath):
            xml_txt = open(cpath).read()
        else:
            data = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(batch), "retmode": "xml"}).encode()
            req = urllib.request.Request("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", data=data, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=60) as r:
                xml_txt = r.read().decode("utf-8", errors="replace")
            with open(cpath, "w") as f:
                f.write(xml_txt)
            time.sleep(0.35)
        root = ET.fromstring(xml_txt)
        for art in root.findall(".//PubmedArticle"):
            pm = art.findtext(".//MedlineCitation/PMID")
            if pm:
                out[pm] = art
    return out


def parse_art(art: ET.Element) -> dict:
    title_el = art.find(".//ArticleTitle")
    title = re.sub(r"\s+", " ", "".join(title_el.itertext())).strip() if title_el is not None else ""
    abs_parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
    abs_text = re.sub(r"\s+", " ", " ".join(abs_parts)).strip()
    doi, pmcid = None, None
    for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
        if aid.attrib.get("IdType") == "doi":
            doi = norm_doi(aid.text)
        elif aid.attrib.get("IdType") == "pmc":
            pmcid = (aid.text or "").strip()
    yr = art.findtext(".//Journal/JournalIssue/PubDate/Year")
    if not yr:
        m = re.search(r"(\d{4})", art.findtext(".//Journal/JournalIssue/PubDate/MedlineDate") or "")
        yr = m.group(1) if m else None
    venue = art.findtext(".//Journal/ISOAbbreviation") or art.findtext(".//Journal/Title") or ""
    ptypes = [pt.text or "" for pt in art.findall(".//PublicationTypeList/PublicationType")]
    return {"title": title, "text": abs_text, "doi": doi, "pmcid": pmcid, "year": int(yr) if yr and yr.isdigit() else None, "venue": venue, "ptypes": ptypes}


def main():
    ai_terms = [
        '"machine learning"[Title/Abstract]',
        '"deep learning"[Title/Abstract]',
        '"neural network"[Title/Abstract]',
        '"neural networks"[Title/Abstract]',
        '"artificial intelligence"[Title/Abstract]',
        '"Bayesian optimization"[Title/Abstract]',
        '"Bayesian optimisation"[Title/Abstract]',
        '"active learning"[Title/Abstract]',
        '"reinforcement learning"[Title/Abstract]',
        '"generative model"[Title/Abstract]',
        '"language model"[Title/Abstract]',
    ]
    journals = '("Nature"[Journal] OR "Science"[Journal] OR "Cell"[Journal] OR "Proc Natl Acad Sci U S A"[Journal] OR "Sci Adv"[Journal] OR "Nat Commun"[Journal])'
    q_pm = f'{journals} AND ({" OR ".join(ai_terms)}) AND ("2016/01/01"[PDAT] : "2023/12/31"[PDAT])'
    cpath = os.path.join(PM_CACHE, "known_orig_esearch.json")
    if os.path.exists(cpath):
        es = json.load(open(cpath))
    else:
        url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode({"db": "pubmed", "term": q_pm, "retmax": "10000", "retmode": "json"})
        es = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30).read().decode())
        with open(cpath, "w") as f:
            json.dump(es, f)
    pmids = es["esearchresult"]["idlist"]
    print(f"Known events: {len(pmids)} original AI-term PubMed records (count={es['esearchresult']['count']})")

    orig_map = efetch_batch(pmids, "known_orig")
    WANT = {"CommentIn", "ErratumIn", "RetractionIn", "ExpressionOfConcernIn"}
    pairs = []
    linked_pmids = set()
    for pm, art in orig_map.items():
        om = parse_art(art)
        # Skip non-article notice types if tagged solely as erratum/comment
        if any(pt in ("Published Erratum", "Retraction of Publication", "Comment") for pt in om["ptypes"]):
            continue
        for cc in art.findall(".//CommentsCorrectionsList/CommentsCorrections"):
            rt = cc.attrib.get("RefType")
            if rt not in WANT:
                continue
            lpm = (cc.findtext("PMID") or "").strip()
            rsrc = (cc.findtext("RefSource") or "").strip()
            if lpm:
                linked_pmids.add(lpm)
            pairs.append({"orig_pmid": pm, "orig": om, "ref_type": rt, "notice_pmid": lpm, "ref_source": rsrc})

    print(f"Extracted {len(pairs)} CommentsCorrections pairs ({len(linked_pmids)} unique linked notices)")
    notice_map = efetch_batch(list(linked_pmids), "known_notice")

    # Map original PMIDs with links to OpenAlex IDs via batched doi lookup ($0.0001 per 50 DOIs)
    linked_orig_dois = sorted(set(p["orig"]["doi"] for p in pairs if p["orig"].get("doi")))
    oa_id_by_doi = {}
    for i in range(0, len(linked_orig_dois), 50):
        batch = linked_orig_dois[i : i + 50]
        cp = os.path.join(OA_CACHE, f"known_oa_dois_{i//50:02d}.json")
        if os.path.exists(cp):
            raw = open(cp).read()
        else:
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode({"filter": "doi:" + "|".join(batch), "per-page": "50", "select": "id,doi"})
            raw = urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30).read().decode()
            with open(cp, "w") as f:
                f.write(raw)
            log_cost(f"known_oa_dois_{i//50:02d}", float((json.loads(raw).get("meta") or {}).get("cost_usd", 0.0) or 0.0))
            time.sleep(0.15)
        for w in (json.loads(raw).get("results") or []):
            d = norm_doi(w.get("doi"))
            if d:
                oa_id_by_doi[d] = (w.get("id") or "").split("/")[-1]

    # Check OpenAlex letter route (filter-only = $0.0001/batch!) on those original OpenAlex IDs
    orig_oa_ids = sorted(set(oa_id_by_doi.values()))
    letter_hits_by_target_and_doi = set()
    letter_hits_by_target_and_title = set()
    for i in range(0, len(orig_oa_ids), 50):
        batch = orig_oa_ids[i : i + 50]
        bset = set(batch)
        page = 1
        while True:
            cp = os.path.join(OA_CACHE, f"known_letters_b{i//50:02d}_p{page}.json")
            if os.path.exists(cp):
                raw = open(cp).read()
            else:
                url = "https://api.openalex.org/works?" + urllib.parse.urlencode({
                    "filter": f"cites:{'|'.join(batch)},type:letter",
                    "per-page": "200", "page": str(page),
                    "select": "id,doi,title,referenced_works",
                })
                raw = urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30).read().decode()
                with open(cp, "w") as f:
                    f.write(raw)
                log_cost(f"known_letters_b{i//50:02d}_p{page}", float((json.loads(raw).get("meta") or {}).get("cost_usd", 0.0) or 0.0))
                time.sleep(0.15)
            d = json.loads(raw) or {}
            res = d.get("results") or []
            for w in res:
                wdoi = norm_doi(w.get("doi"))
                wt = re.sub(r"[^a-z0-9]+", " ", (w.get("title") or "").lower()).strip()[:80]
                refs = {(r or "").split("/")[-1] for r in (w.get("referenced_works") or [])}
                for tid in refs & bset:
                    if wdoi:
                        letter_hits_by_target_and_doi.add((tid, wdoi))
                    if wt:
                        letter_hits_by_target_and_title.add((tid, wt))
            tot = (d.get("meta") or {}).get("count") or 0
            if len(res) < 200 or page * 200 >= tot or page >= 30:
                break
            page += 1

    # Check Crossref updated-by for unique original DOIs with errata/retractions/EoCs (and comments)
    cr_found_pairs = set()
    os.makedirs(CR_CACHE, exist_ok=True)
    for d in linked_orig_dois:
        dh = hashlib.sha256(d.encode()).hexdigest()[:16]
        cp = os.path.join(CR_CACHE, f"{dh}.json")
        if os.path.exists(cp):
            raw = open(cp).read()
        else:
            try:
                raw = urllib.request.urlopen(urllib.request.Request(f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='')}", headers=HEADERS), timeout=20).read().decode()
                with open(cp, "w") as f:
                    f.write(raw)
                time.sleep(0.03)
            except Exception:
                raw = "{}"
        msg = (json.loads(raw) or {}).get("message") or {}
        for u in msg.get("updated-by") or []:
            ud = norm_doi(u.get("DOI"))
            if ud:
                cr_found_pairs.add((d, ud))

    # Build final deduplicated known-event records
    records = []
    seen_keys = set()
    for idx, p in enumerate(pairs, 1):
        nm = parse_art(notice_map[p["notice_pmid"]]) if p["notice_pmid"] in notice_map else {"title": p["ref_source"], "text": "", "doi": None, "pmcid": None, "year": None, "venue": "", "ptypes": []}
        ndoi = nm.get("doi")
        if not ndoi:
            m = re.search(r"doi:\s*(10\.\S+?)\.?$", p["ref_source"], flags=re.IGNORECASE)
            if m:
                ndoi = norm_doi(m.group(1).rstrip("."))
        yr = nm.get("year")
        if not yr:
            m = re.search(r"\b(20\d{2})\b", p["ref_source"])
            if m:
                yr = int(m.group(1))
        if yr and yr < 2016:
            continue
        k = (p["orig_pmid"], ndoi or p["notice_pmid"] or nm["title"][:60])
        if k in seen_keys:
            continue
        seen_keys.add(k)
        orig_oa = oa_id_by_doi.get(p["orig"].get("doi"))
        nt_norm = re.sub(r"[^a-z0-9]+", " ", (nm["title"] or "").lower()).strip()[:80]
        title_hit = bool(TITLE_RE.search(nm["title"] or ""))
        letter_hit = bool(orig_oa and ((ndoi and (orig_oa, ndoi) in letter_hits_by_target_and_doi) or (nt_norm and (orig_oa, nt_norm) in letter_hits_by_target_and_title)))
        cr_hit = bool(p["orig"].get("doi") and ndoi and (p["orig"]["doi"], ndoi) in cr_found_pairs)
        records.append({
            "id": f"KE_{idx:04d}",
            "orig_pmid": p["orig_pmid"],
            "orig_doi": p["orig"].get("doi"),
            "orig_oa_id": orig_oa,
            "study_title": p["orig"]["title"],
            "study_abstract": p["orig"]["text"][:900],
            "orig_venue": p["orig"]["venue"],
            "orig_year": p["orig"]["year"],
            "ref_type": p["ref_type"],
            "notice_pmid": p["notice_pmid"],
            "candidate_doi": ndoi,
            "candidate_title": nm["title"] or p["ref_source"],
            "candidate_text": nm["text"],
            "candidate_venue": nm["venue"],
            "candidate_year": yr,
            "candidate_route": f"pubmed:{p['ref_type']}",
            "found_by_title_screen": title_hit,
            "found_by_letter_route": letter_hit,
            "found_by_either_citation": (title_hit or letter_hit),
            "found_by_crossref": cr_hit,
        })

    out_path = os.path.join(BASE, "data", "known_events.jsonl")
    with open(out_path, "w") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_rt = {}
    for r in records:
        by_rt[r["ref_type"]] = by_rt.get(r["ref_type"], 0) + 1
    print(f"Wrote {len(records)} deduplicated known-event pairs: {by_rt}")


if __name__ == "__main__":
    main()
