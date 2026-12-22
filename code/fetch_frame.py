#!/usr/bin/env python3
"""Fetch the 2016-2023 five-journal AI-for-science frame from OpenAlex with strict caching."""

import hashlib
import json
import os
import random
import re
import time
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE, "data", "cache", "openalex")
COST_LOG = os.path.join(BASE, "data", "cache", "openalex_cost.log")
OUT_WORKS = os.path.join(BASE, "data", "frame_works.jsonl")
OUT_IDS = os.path.join(BASE, "data", "frame_ids.txt")
OUT_META = os.path.join(BASE, "data", "frame_meta.json")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

SOURCES = "S137773608|S3880285|S110447773|S125754415|S2737427234"
VENUE_MAP = {
    "S137773608": "Nature",
    "S3880285": "Science",
    "S110447773": "Cell",
    "S125754415": "PNAS",
    "S2737427234": "Science Advances",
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


def log_cost(tag: str, cost: float):
    os.makedirs(os.path.dirname(COST_LOG), exist_ok=True)
    with open(COST_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "tag": tag, "cost_usd": cost}) + "\n")


def cached_get_json(url: str, cache_key: str, tag: str, retries: int = 3) -> dict:
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"{cache_key}.json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode("utf-8")
            data = json.loads(raw)
            with open(path, "w") as f:
                f.write(raw)
            cost = float(data.get("meta", {}).get("cost_usd", 0.0) or 0.0)
            log_cost(tag, cost)
            return data
        except Exception as e:
            last_err = e
            wait = 2 ** (attempt + 1)
            print(f"  retry {attempt+1} for {tag}: {e} (sleep {wait}s)")
            time.sleep(wait)
    raise RuntimeError(f"Failed {tag}: {last_err}")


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
    text = " ".join(pos_map[i] for i in sorted(pos_map))
    return re.sub(r"\s+", " ", text).strip()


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
    if sid in VENUE_MAP:
        return VENUE_MAP[sid]
    return src.get("display_name") or ""


def extract_author_surnames(work: dict) -> list[str]:
    surnames = []
    for a in work.get("authorships") or []:
        name = (a.get("author") or {}).get("display_name") or ""
        parts = name.strip().split()
        if parts:
            surnames.append(parts[-1])
    return surnames


def main():
    page = 1
    seen = {}
    duplicates = 0
    total_cost = 0.0
    reported_total = None

    while True:
        params = {
            "filter": (
                f"type:article,publication_year:2016-2023,"
                f"primary_location.source.id:{SOURCES},"
                f"title_and_abstract.search:{SEARCH_QUERY}"
            ),
            "per-page": "200",
            "page": str(page),
            "select": SELECT_FIELDS,
        }
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
        data = cached_get_json(url, f"frame_page_{page:02d}_offset", f"frame_page_{page:02d}")
        meta = data.get("meta") or {}
        if reported_total is None:
            reported_total = meta.get("count")
        total_cost += float(meta.get("cost_usd", 0.0) or 0.0)
        results = data.get("results") or []
        print(f"Page {page}: {len(results)} works (meta.count={reported_total}, cost={meta.get('cost_usd')})")
        if not results:
            break
        for w in results:
            wid = (w.get("id") or "").split("/")[-1]
            if not wid:
                continue
            if wid in seen:
                duplicates += 1
                continue
            raw_title = (w.get("title") or "").strip()
            abs_text = reconstruct_abstract(w.get("abstract_inverted_index"))
            rec = {
                "id": wid,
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
            seen[wid] = rec
        if len(results) < 200 or (reported_total and page * 200 >= reported_total):
            break
        page += 1
        time.sleep(0.25)

    sorted_ids = sorted(seen.keys())
    ids_text = "\n".join(sorted_ids) + "\n"
    sha = hashlib.sha256(ids_text.encode("utf-8")).hexdigest()
    with open(OUT_IDS, "w") as f:
        f.write(ids_text)

    shuffled = list(sorted_ids)
    random.Random(20261114).shuffle(shuffled)
    sample_set = set(shuffled[:1279])

    order_rank = {wid: i for i, wid in enumerate(shuffled)}
    with open(OUT_WORKS, "w") as f:
        for wid in shuffled:
            rec = seen[wid]
            rec["shuffle_rank"] = order_rank[wid]
            rec["split"] = "sample" if wid in sample_set else "completion"
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    venue_counts = {}
    no_abs_sample = 0
    no_abs_comp = 0
    for rec in seen.values():
        v = rec["venue"]
        venue_counts[v] = venue_counts.get(v, 0) + 1
        if rec["abstract_len_openalex"] < 50:
            if rec["split"] == "sample":
                no_abs_sample += 1
            else:
                no_abs_comp += 1

    meta_out = {
        "query_date": "2026-12-21",
        "meta_count": reported_total,
        "unique_works": len(sorted_ids),
        "duplicates_dropped": duplicates,
        "sample_size": len(sample_set),
        "completion_size": len(sorted_ids) - len(sample_set),
        "frame_ids_sha256": sha,
        "seed": 20261114,
        "venue_counts": venue_counts,
        "missing_oa_abstract_sample": no_abs_sample,
        "missing_oa_abstract_completion": no_abs_comp,
        "openalex_cost_usd_this_run": round(total_cost, 6),
    }
    with open(OUT_META, "w") as f:
        json.dump(meta_out, f, indent=2)
    print(json.dumps(meta_out, indent=2))


if __name__ == "__main__":
    main()
