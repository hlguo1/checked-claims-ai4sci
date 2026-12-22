#!/usr/bin/env python3
"""Fetch Appendix H expansion corpora from OpenAlex and recover missing abstracts.

Corpora:
  1. 2024_25: Nature, Science, Cell, PNAS, Science Advances (2024-2025)
  2. ncomms:  Nature Communications (S64187185, 2016-2025)

Reads OPENALEX_API_KEY from the environment only; never prints or saves the key.
"""

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OA_CACHE = os.path.join(BASE, "data", "cache", "openalex_exp")
PM_CACHE = os.path.join(BASE, "data", "cache", "pubmed")
S2_CACHE = os.path.join(BASE, "data", "cache", "s2_exp_abs")
OUT_IDS_2425 = os.path.join(BASE, "data", "expansion_ids_2024_25.txt")
OUT_IDS_NC = os.path.join(BASE, "data", "expansion_ids_ncomms.txt")
OUT_WORKS = os.path.join(BASE, "data", "expansion_works.jsonl")
OUT_META = os.path.join(BASE, "data", "expansion_meta.json")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

FIVE_SOURCES = "S137773608|S3880285|S110447773|S125754415|S2737427234"
NC_SOURCE = "S64187185"
VENUE_MAP = {
    "S137773608": "Nature",
    "S3880285": "Science",
    "S110447773": "Cell",
    "S125754415": "PNAS",
    "S2737427234": "Science Advances",
    "S64187185": "Nature Communications",
}
SEARCH_QUERY = (
    '"machine learning" OR "deep learning" OR "neural network" OR "neural networks" '
    'OR "artificial intelligence" OR "Bayesian optimization" OR "active learning" '
    'OR "reinforcement learning" OR "generative model" OR "language model"'
)
SELECT_FIELDS = (
    "id,doi,ids,title,publication_year,publication_date,type,cited_by_count,"
    "referenced_works_count,primary_location,abstract_inverted_index,authorships"
)


def oa_cursor_get(params_no_key: dict, cache_name: str, api_key: str, retries: int = 5) -> dict:
    os.makedirs(OA_CACHE, exist_ok=True)
    path = os.path.join(OA_CACHE, f"{cache_name}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    params = dict(params_no_key)
    if api_key:
        params["api_key"] = api_key
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read().decode("utf-8")
            data = json.loads(raw)
            with open(path, "w", encoding="utf-8") as f:
                f.write(raw)
            return data
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            wait = min(30.0, (2 ** (attempt + 1)) * 1.5)
            print(f"  retry {attempt+1} for {cache_name}: HTTP {e.code} (sleep {wait:.1f}s)", flush=True)
            time.sleep(wait)
        except Exception as e:
            last_err = type(e).__name__
            wait = min(20.0, 2 ** (attempt + 1))
            print(f"  retry {attempt+1} for {cache_name}: {type(e).__name__} (sleep {wait:.1f}s)", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"Failed OpenAlex request {cache_name}: {last_err}")


def reconstruct_abstract(inv_idx) -> str:
    if not inv_idx or not isinstance(inv_idx, dict):
        return ""
    pos_map = {}
    for word, positions in inv_idx.items():
        if not isinstance(positions, list):
            continue
        for p in positions:
            pos_map[p] = word
    if not pos_map:
        return ""
    return re.sub(r"\s+", " ", " ".join(pos_map[i] for i in sorted(pos_map))).strip()


def normalize_doi(doi) -> str | None:
    if not doi:
        return None
    d = str(doi).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(pfx):
            d = d[len(pfx):]
    return d.strip() or None


def extract_pmid(ids_dict) -> str | None:
    if not ids_dict:
        return None
    pm = ids_dict.get("pmid")
    if not pm:
        return None
    m = re.search(r"(\d+)$", str(pm).strip())
    return m.group(1) if m else None


def strip_retracted_prefix(title: str) -> str:
    if not title:
        return ""
    t = re.sub(
        r"^\s*(?:\[?\s*retracted(?:\s+article)?\s*\]?\s*[:\-–—]?\s*|retraction\s*[:\-–—]\s*)",
        "",
        title,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", t).strip()


def extract_venue(work: dict) -> str:
    pl = work.get("primary_location") or {}
    src = pl.get("source") or {}
    sid = (src.get("id") or "").split("/")[-1]
    return VENUE_MAP.get(sid, src.get("display_name") or "")


def extract_author_surnames(work: dict) -> list[str]:
    surnames = []
    for a in work.get("authorships") or []:
        name = (a.get("author") or {}).get("display_name") or ""
        parts = name.strip().split()
        if parts:
            surnames.append(parts[-1])
    return surnames


def fetch_group(group_name: str, sources: str, year_range: str, api_key: str) -> tuple[list[dict], dict]:
    cursor = "*"
    page = 1
    seen = {}
    dups = 0
    reported_total = None
    total_cost = 0.0
    flt = (
        f"type:article,publication_year:{year_range},"
        f"primary_location.source.id:{sources},"
        f"title_and_abstract.search:{SEARCH_QUERY}"
    )
    while cursor:
        params = {
            "filter": flt,
            "per-page": "200",
            "cursor": cursor,
            "select": SELECT_FIELDS,
        }
        data = oa_cursor_get(params, f"{group_name}_p{page:02d}", api_key)
        meta = data.get("meta") or {}
        if reported_total is None:
            reported_total = meta.get("count")
        total_cost += float(meta.get("cost_usd", 0.0) or 0.0)
        results = data.get("results") or []
        print(f"[{group_name}] page {page}: {len(results)} works (meta.count={reported_total})", flush=True)
        if not results:
            break
        for w in results:
            wid = (w.get("id") or "").split("/")[-1]
            if not wid:
                continue
            if wid in seen:
                dups += 1
                continue
            raw_title = (w.get("title") or "").strip()
            abs_text = reconstruct_abstract(w.get("abstract_inverted_index"))
            seen[wid] = {
                "id": wid,
                "source_group": group_name,
                "doi": normalize_doi(w.get("doi")),
                "pmid": extract_pmid(w.get("ids")),
                "pmcid": (w.get("ids") or {}).get("pmcid"),
                "title": raw_title,
                "title_clean": strip_retracted_prefix(raw_title),
                "abstract": abs_text,
                "abstract_source": "openalex" if len(abs_text) >= 50 else "none",
                "abstract_len_openalex": len(abs_text),
                "venue": extract_venue(w),
                "publication_year": w.get("publication_year"),
                "publication_date": w.get("publication_date") or f"{w.get('publication_year')}-07-01",
                "type": w.get("type"),
                "cited_by_count": w.get("cited_by_count") or 0,
                "referenced_works_count": w.get("referenced_works_count") or 0,
                "author_surnames": extract_author_surnames(w),
            }
        next_cursor = meta.get("next_cursor")
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
        page += 1
        time.sleep(0.12)

    sorted_ids = sorted(seen.keys())
    works_sorted = [seen[wid] for wid in sorted_ids]
    venue_counts = {}
    for w in works_sorted:
        v = w["venue"]
        venue_counts[v] = venue_counts.get(v, 0) + 1
    meta_out = {
        "meta_count": reported_total,
        "unique_works": len(sorted_ids),
        "duplicates_dropped": dups,
        "venue_counts": venue_counts,
        "missing_oa_abstract": sum(1 for w in works_sorted if w["abstract_len_openalex"] < 50),
        "openalex_cost_usd": round(total_cost, 6),
    }
    return works_sorted, meta_out


def fetch_pubmed_abstracts(pmids: list[str]) -> dict[str, str]:
    os.makedirs(PM_CACHE, exist_ok=True)
    pm_abs = {}
    uniq = sorted(set(str(p) for p in pmids if p and str(p).isdigit()))
    for i in range(0, len(uniq), 200):
        batch = uniq[i : i + 200]
        bhash = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(PM_CACHE, f"exp_abs_batch_{bhash}.xml")
        if os.path.exists(cpath):
            xml_txt = open(cpath, encoding="utf-8").read()
        else:
            data = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(batch), "retmode": "xml"}).encode()
            req = urllib.request.Request(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
                data=data,
                headers=HEADERS,
                method="POST",
            )
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=60) as r:
                        xml_txt = r.read().decode("utf-8", errors="replace")
                    with open(cpath, "w", encoding="utf-8") as f:
                        f.write(xml_txt)
                    time.sleep(0.35)
                    break
                except Exception as e:
                    print(f"  PM retry {attempt+1}: {e}", flush=True)
                    time.sleep(2 * (attempt + 1))
            else:
                continue
        try:
            root = ET.fromstring(xml_txt)
            for art in root.findall(".//PubmedArticle"):
                pmid = art.findtext(".//MedlineCitation/PMID")
                parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
                if pmid and parts:
                    txt = re.sub(r"\s+", " ", " ".join(parts)).strip()
                    if len(txt) >= 50:
                        pm_abs[pmid] = txt
        except Exception as e:
            print(f"  PM XML parse err {cpath}: {e}", flush=True)
    return pm_abs


def fetch_s2_batch_abstracts(dois: list[str]) -> dict[str, dict]:
    os.makedirs(S2_CACHE, exist_ok=True)
    out = {}
    uniq = sorted(set(d for d in dois if d))
    for i in range(0, len(uniq), 200):
        batch = uniq[i : i + 200]
        bhash = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(S2_CACHE, f"s2_abs_{bhash}.json")
        if os.path.exists(cpath):
            res = json.load(open(cpath, encoding="utf-8"))
        else:
            payload = json.dumps({"ids": [f"DOI:{d}" for d in batch]}).encode("utf-8")
            url = "https://api.semanticscholar.org/graph/v1/paper/batch?fields=paperId,abstract,externalIds,citationCount"
            for attempt in range(4):
                try:
                    req = urllib.request.Request(
                        url,
                        data=payload,
                        headers={**HEADERS, "Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=60) as r:
                        res = json.loads(r.read().decode("utf-8"))
                    with open(cpath, "w", encoding="utf-8") as f:
                        json.dump(res, f)
                    time.sleep(1.1)
                    break
                except Exception as e:
                    wait = min(20.0, 2 ** (attempt + 1))
                    print(f"  S2 batch retry {attempt+1}: {e} (sleep {wait:.1f}s)", flush=True)
                    time.sleep(wait)
            else:
                res = [None] * len(batch)
        for d, item in zip(batch, res):
            if item:
                out[d] = item
    return out


def main():
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("ERROR: OPENALEX_API_KEY environment variable is required.")

    works_2425, meta_2425 = fetch_group("2024_25", FIVE_SOURCES, "2024-2025", api_key)
    works_nc, meta_nc = fetch_group("ncomms", NC_SOURCE, "2016-2025", api_key)

    ids_2425_txt = "\n".join(w["id"] for w in works_2425) + "\n"
    sha_2425 = hashlib.sha256(ids_2425_txt.encode("utf-8")).hexdigest()
    with open(OUT_IDS_2425, "w", encoding="utf-8") as f:
        f.write(ids_2425_txt)

    ids_nc_txt = "\n".join(w["id"] for w in works_nc) + "\n"
    sha_nc = hashlib.sha256(ids_nc_txt.encode("utf-8")).hexdigest()
    with open(OUT_IDS_NC, "w", encoding="utf-8") as f:
        f.write(ids_nc_txt)

    all_works = works_2425 + works_nc
    missing_oa = [w for w in all_works if w["abstract_len_openalex"] < 50]
    print(f"Missing OpenAlex abstracts (<50 chars): {len(missing_oa)}/{len(all_works)}", flush=True)

    pmids_missing = [w["pmid"] for w in missing_oa if w.get("pmid")]
    pm_abs = fetch_pubmed_abstracts(pmids_missing) if pmids_missing else {}
    print(f"PubMed recovered >=50-char abstracts: {len(pm_abs)}/{len(set(pmids_missing))}", flush=True)

    still_need_s2 = [w for w in missing_oa if not (w.get("pmid") and w["pmid"] in pm_abs) and w.get("doi")]
    s2_map = fetch_s2_batch_abstracts([w["doi"] for w in still_need_s2]) if still_need_s2 else {}
    print(f"S2 batch returned metadata for {len(s2_map)}/{len(still_need_s2)} DOIs", flush=True)

    new_pmids = []
    for w in still_need_s2:
        if not w.get("pmid") and w.get("doi") in s2_map:
            pm = (s2_map[w["doi"]].get("externalIds") or {}).get("PubMed")
            if pm:
                w["pmid"] = str(pm)
                new_pmids.append(str(pm))
    if new_pmids:
        pm_abs.update(fetch_pubmed_abstracts(new_pmids))

    rec_pm = 0
    rec_s2 = 0
    for w in missing_oa:
        if w.get("pmid") and w["pmid"] in pm_abs:
            w["abstract"] = pm_abs[w["pmid"]]
            w["abstract_source"] = "pubmed"
            rec_pm += 1
        elif w.get("doi") in s2_map and len((s2_map[w["doi"]].get("abstract") or "").strip()) >= 50:
            w["abstract"] = re.sub(r"\s+", " ", s2_map[w["doi"]]["abstract"]).strip()
            w["abstract_source"] = "semanticscholar"
            rec_s2 += 1

    # Flag auto-out identical to recover_abstracts.py
    for w in all_works:
        has_abs = len((w.get("abstract") or "").strip()) >= 50
        w["auto_out_no_abstract"] = (not has_abs) and (w.get("referenced_works_count", 0) < 25)

    with open(OUT_WORKS, "w", encoding="utf-8") as f:
        for w in all_works:
            f.write(json.dumps(w, ensure_ascii=False) + "\n")

    def group_stats(ws):
        return {
            "total": len(ws),
            "missing_oa_abstract": sum(1 for w in ws if w["abstract_len_openalex"] < 50),
            "recovered_pubmed": sum(1 for w in ws if w["abstract_source"] == "pubmed"),
            "recovered_semanticscholar": sum(1 for w in ws if w["abstract_source"] == "semanticscholar"),
            "still_no_abstract": sum(1 for w in ws if len((w.get("abstract") or "").strip()) < 50),
            "auto_out_no_abstract": sum(1 for w in ws if w["auto_out_no_abstract"]),
            "to_code": sum(1 for w in ws if not w["auto_out_no_abstract"]),
        }

    meta_out = {
        "query_date": "2026-12-21",
        "groups": {
            "2024_25": {**meta_2425, "ids_sha256": sha_2425, "abstract_recovery": group_stats(works_2425)},
            "ncomms": {**meta_nc, "ids_sha256": sha_nc, "abstract_recovery": group_stats(works_nc)},
        },
        "total_works": len(all_works),
        "total_recovered_pubmed": rec_pm,
        "total_recovered_s2": rec_s2,
    }
    with open(OUT_META, "w", encoding="utf-8") as f:
        json.dump(meta_out, f, indent=2)
    print(json.dumps(meta_out, indent=2))


if __name__ == "__main__":
    main()
