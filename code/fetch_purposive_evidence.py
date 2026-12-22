#!/usr/bin/env python3
"""Fetch richest available text for the 12 non-posthoc purposive evidence records (Table 4)
and write data/purposive_evidence.jsonl + blind coding packet data/packets/purposive_evidence.jsonl.

Chanussot et al. (2021b) is a post-hoc audit and is excluded from judging/counting (matching original).
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import text_recovery as tr

CR_CACHE = os.path.join(BASE, "data", "cache", "crossref")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

# Exact 12 evidence DOIs for the 9 purposive studies with hand_evidence_dois or minor_evidence_dois
EVIDENCE_ITEMS = [
    ("Granda2018", "10.1038/s41586-019-1176-5"),
    ("Granda2018", "10.1038/s41586-019-1218-z"),
    ("Shallue2018", "10.3847/2041-8213/aaf23b"),
    ("Shallue2018", "10.1142/S2251171722500118"),
    ("Zhavoronkov2019", "10.1038/s41587-020-0418-2"),
    ("Stokes2020a", "10.1016/j.cell.2020.04.001"),
    ("Jumper2021", "10.1038/s41592-023-02087-4"),
    ("Bi2023a", "10.1038/s41586-023-06545-z"),
    ("Merchant2023", "10.1021/acs.chemmater.4c00643"),
    ("Szymanski2023", "10.1103/PRXEnergy.3.011002"),
    ("Szymanski2023", "10.1038/s41586-025-09992-y"),
    ("Zeni2025", "10.1039/d6mh00268d"),
]


def fetch_crossref_meta(doi: str) -> dict:
    d = tr.norm_doi(doi)
    os.makedirs(CR_CACHE, exist_ok=True)
    dh = hashlib.sha256(d.encode()).hexdigest()[:16]
    cp = os.path.join(CR_CACHE, f"{dh}.json")
    if os.path.exists(cp):
        try:
            with open(cp, encoding="utf-8") as f:
                return (json.load(f) or {}).get("message") or {}
        except Exception:
            pass
    for wait_s in (0, 2, 5, 12):
        if wait_s:
            time.sleep(wait_s)
        try:
            url = f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='')}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=20) as r:
                raw = json.loads(r.read().decode("utf-8", errors="replace"))
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(raw, f)
            time.sleep(0.5)
            return raw.get("message") or {}
        except urllib.error.HTTPError as e:
            if e.code == 429:
                continue
            return {}
        except Exception:
            return {}
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-s2", action="store_true", help="Allow live Semantic Scholar paper lookups")
    args = ap.parse_args()

    with open(os.path.join(BASE, "data", "purposive_works.jsonl"), encoding="utf-8") as f:
        purp = {json.loads(l)["study_key"]: json.loads(l) for l in f if l.strip()}

    # Index cached text from verdict_candidates.jsonl and stage2_recovered.jsonl
    cached_by_doi: dict[str, dict] = {}
    for fname in ("verdict_candidates.jsonl", "stage2_recovered.jsonl"):
        p = os.path.join(BASE, "data", fname)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            for l in f:
                if not l.strip():
                    continue
                r = json.loads(l)
                d = tr.norm_doi(r.get("candidate_doi"))
                if not d:
                    continue
                prev = cached_by_doi.get(d, {})
                txt = (r.get("candidate_text") or "").strip()
                if len(txt) >= len(prev.get("candidate_text") or ""):
                    cached_by_doi[d] = {
                        "candidate_title": r.get("candidate_title") or prev.get("candidate_title") or "",
                        "candidate_text": txt,
                        "candidate_venue": r.get("candidate_venue") or prev.get("candidate_venue") or "",
                        "candidate_year": r.get("candidate_year") or prev.get("candidate_year"),
                        "candidate_type": r.get("candidate_type") or prev.get("candidate_type") or "",
                        "source": r.get("recovery_source") or fname,
                    }

    all_dois = [d for _, d in EVIDENCE_ITEMS]
    pm_map = tr.fetch_pubmed_batch_by_doi(all_dois, allow_live=True)
    pmc_map = tr.fetch_pmc_idconv_batch(all_dois)
    s2_cache = tr.load_cached_s2_papers()
    web_map = tr.load_web_snippets()
    s2_stats = {"live_attempts": 0, "live_ok": 0, "live_404": 0, "live_429_exhausted": 0, "live_other_err": 0}

    rows = []
    for idx, (sk, doi_raw) in enumerate(EVIDENCE_ITEMS, 1):
        doi = tr.norm_doi(doi_raw)
        pw = purp[sk]
        base = cached_by_doi.get(doi, {})
        title = base.get("candidate_title") or ""
        venue = base.get("candidate_venue") or ""
        year = base.get("candidate_year")
        ctype = base.get("candidate_type") or ""
        best_text = base.get("candidate_text") or ""
        best_src = base.get("source") or "none"

        cr = fetch_crossref_meta(doi)
        if cr:
            if not title and cr.get("title"):
                title = cr["title"][0]
            if not venue and cr.get("container-title"):
                venue = cr["container-title"][0]
            if not year:
                for dk in ("published-print", "published-online", "issued", "created"):
                    dp = (cr.get(dk) or {}).get("date-parts") or []
                    if dp and dp[0]:
                        year = dp[0][0]
                        break
            if not ctype:
                ctype = cr.get("type") or ""
            cr_abs = tr.strip_html(cr.get("abstract") or "")
            if len(cr_abs) > len(best_text):
                best_text, best_src = cr_abs, "crossref"

        if doi in pm_map:
            pt = (pm_map[doi].get("text") or "").strip()
            if len(pt) > len(best_text):
                best_text, best_src = pt, "pubmed"

        pmcid = (pm_map.get(doi) or {}).get("pmcid") or pmc_map.get(doi)
        if pmcid:
            pmc_txt = tr.fetch_pmc_text(pmcid)
            if len(pmc_txt) > len(best_text) + 40:
                best_text, best_src = pmc_txt, "pmc_fulltext"

        if len(best_text) < 100:
            upw_txt = tr.fetch_unpaywall_pdf_text(doi)
            if len(upw_txt) > len(best_text) + 40:
                best_text, best_src = upw_txt, "unpaywall_pdf"

        if doi in s2_cache:
            s2 = s2_cache[doi]
            if not title and s2.get("title"):
                title = s2["title"]
            ab = re.sub(r"\s+", " ", (s2.get("abstract") or "")).strip()
            tldr = re.sub(r"\s+", " ", ((s2.get("tldr") or {}).get("text") or "")).strip()
            if len(ab) >= 60 and len(ab) > len(best_text):
                best_text, best_src = ab, "semanticscholar_abstract"
            elif len(tldr) >= 40 and len(best_text) < 40:
                best_text = "[Semantic Scholar machine summary (TLDR)]: " + tldr
                best_src = "semanticscholar_tldr"
        elif args.with_s2 and len(best_text) < 100:
            s2 = tr.fetch_s2_paper(doi, s2_stats)
            if s2:
                if not title and s2.get("title"):
                    title = s2["title"]
                ab = re.sub(r"\s+", " ", (s2.get("abstract") or "")).strip()
                tldr = re.sub(r"\s+", " ", ((s2.get("tldr") or {}).get("text") or "")).strip()
                if len(ab) >= 60 and len(ab) > len(best_text):
                    best_text, best_src = ab, "semanticscholar_abstract"
                elif len(tldr) >= 40 and len(best_text) < 40:
                    best_text = "[Semantic Scholar machine summary (TLDR)]: " + tldr
                    best_src = "semanticscholar_tldr"

        if doi in web_map and len(best_text) < 150:
            ws_txt = "[Public web abstract/notice snippet]: " + web_map[doi]["text"]
            if len(web_map[doi]["text"]) > len(best_text) + 20:
                best_text, best_src = ws_txt, "web_snippet"

        rec = {
            "id": f"PE_{idx:02d}",
            "study_key": sk,
            "study_title": pw.get("title_clean") or pw.get("title") or "",
            "study_abstract": pw.get("abstract") or "",
            "candidate_doi": doi,
            "candidate_title": title,
            "candidate_text": best_text[:2500],
            "candidate_venue": venue,
            "candidate_year": year,
            "candidate_type": ctype,
            "recovery_source": best_src,
        }
        rows.append(rec)
        print(f"  {rec['id']} {sk:16s} {doi:30s} len={len(rec['candidate_text']):4d} src={best_src:24s} title={title[:50]}")

    out_full = os.path.join(BASE, "data", "purposive_evidence.jsonl")
    with open(out_full, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Blind packet omits study_key (to avoid any recognition cue) and arm/hand labels
    out_pkt = os.path.join(BASE, "data", "packets", "purposive_evidence.jsonl")
    os.makedirs(os.path.dirname(out_pkt), exist_ok=True)
    with open(out_pkt, "w", encoding="utf-8") as f:
        for r in rows:
            blind = {
                "id": r["id"],
                "study_title": r["study_title"],
                "study_abstract": r["study_abstract"],
                "candidate_title": r["candidate_title"],
                "candidate_text": r["candidate_text"],
                "candidate_venue": r["candidate_venue"],
                "candidate_year": r["candidate_year"],
                "candidate_type": r["candidate_type"],
            }
            f.write(json.dumps(blind, ensure_ascii=False) + "\n")
    print(f"Wrote {len(rows)} rows to {out_full} and blind packet {out_pkt}")


if __name__ == "__main__":
    main()
