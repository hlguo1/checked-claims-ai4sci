#!/usr/bin/env python3
"""Enrich known_events.jsonl candidates lacking text via S2 batch, Crossref abstract cache, and open-access Nature/PNAS/etc. HTML."""

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KE_PATH = os.path.join(BASE, "data", "known_events.jsonl")
S2_CACHE = os.path.join(BASE, "data", "cache", "s2")
CR_CACHE = os.path.join(BASE, "data", "cache", "crossref")
OA_CACHE = os.path.join(BASE, "data", "cache", "openalex")
COST_LOG = os.path.join(BASE, "data", "cache", "openalex_cost.log")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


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


def log_cost(tag: str, cost: float):
    with open(COST_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "tag": tag, "cost_usd": cost}) + "\n")


def main():
    rows = [json.loads(l) for l in open(KE_PATH)]
    need = [r for r in rows if len((r.get("candidate_text") or "").strip()) < 80 and r.get("candidate_doi")]
    print(f"Known events needing text enrichment: {len(need)}/{len(rows)}")

    # 1. OpenAlex DOI batch (50 DOIs/query, $0.0001 each!)
    dois = sorted(set(r["candidate_doi"] for r in need))
    oa_abs = {}
    for i in range(0, len(dois), 50):
        batch = dois[i : i + 50]
        cp = os.path.join(OA_CACHE, f"ke_cand_doi_{i//50:02d}.json")
        if os.path.exists(cp):
            raw = open(cp).read()
        else:
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode({"filter": "doi:" + "|".join(batch), "per-page": "50", "select": "doi,abstract_inverted_index"})
            raw = urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30).read().decode()
            with open(cp, "w") as f:
                f.write(raw)
            log_cost(f"ke_cand_doi_{i//50:02d}", float((json.loads(raw).get("meta") or {}).get("cost_usd", 0.0) or 0.0))
            time.sleep(0.15)
        for w in (json.loads(raw).get("results") or []):
            d = (w.get("doi") or "").replace("https://doi.org/", "").strip().lower()
            ab = reconstruct_abstract(w.get("abstract_inverted_index"))
            if d and len(ab) >= 40:
                oa_abs[d] = ab

    # 2. Crossref abstract for still-missing DOIs (only CommentIn/RetractionIn/EoC first, or all)
    cr_abs = {}
    still = [d for d in dois if d not in oa_abs]
    print(f"  OpenAlex filled {len(oa_abs)}; querying S2 batch for {len(still)} remaining")
    s2_abs = {}
    for i in range(0, len(still), 200):
        batch = still[i : i + 200]
        bh = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cp = os.path.join(S2_CACHE, f"ke_abs_{bh}.json")
        if os.path.exists(cp):
            res = json.load(open(cp))
        else:
            for att in range(3):
                try:
                    req = urllib.request.Request(
                        "https://api.semanticscholar.org/graph/v1/paper/batch?fields=abstract",
                        data=json.dumps({"ids": [f"DOI:{d}" for d in batch]}).encode(),
                        headers={**HEADERS, "Content-Type": "application/json"},
                        method="POST",
                    )
                    res = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
                    with open(cp, "w") as f:
                        json.dump(res, f)
                    time.sleep(1.5)
                    break
                except Exception as e:
                    print(f"  S2 ke retry {att+1}: {e}")
                    time.sleep(3 * (att + 1))
            else:
                res = [None] * len(batch)
        for d, item in zip(batch, res):
            if item and len((item.get("abstract") or "").strip()) >= 40:
                s2_abs[d] = item["abstract"].strip()

    filled = 0
    for r in rows:
        d = r.get("candidate_doi")
        cur = (r.get("candidate_text") or "").strip()
        if len(cur) < 80 and d:
            if d in oa_abs:
                r["candidate_text"] = oa_abs[d]
                r["text_source"] = "openalex"
                filled += 1
            elif d in s2_abs:
                r["candidate_text"] = s2_abs[d]
                r["text_source"] = "semanticscholar"
                filled += 1
    with open(KE_PATH, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"Enriched {filled} known-event records; now {sum(len(r['candidate_text'])>=50 for r in rows)}/{len(rows)} have >=50 chars text")
    print(f"  CommentIn with >=50 chars: {sum(len(r['candidate_text'])>=50 for r in rows if r['ref_type']=='CommentIn')}/{sum(r['ref_type']=='CommentIn' for r in rows)}")
    print(f"  ErratumIn with >=50 chars: {sum(len(r['candidate_text'])>=50 for r in rows if r['ref_type']=='ErratumIn')}/{sum(r['ref_type']=='ErratumIn' for r in rows)}")


if __name__ == "__main__":
    main()
