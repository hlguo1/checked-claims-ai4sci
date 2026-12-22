#!/usr/bin/env python3
"""Fetch Semantic Scholar citing papers & citation contexts for all in-scope frame studies."""

import gzip
import json
import os
import random
import time
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S2_CIT_CACHE = os.path.join(BASE, "data", "cache", "s2_citations")
OUT_SAMPLES = os.path.join(BASE, "data", "retest_samples.jsonl")
OUT_CONTEXTS = os.path.join(BASE, "data", "all_s2_contexts.jsonl.gz")
OUT_STATS = os.path.join(BASE, "data", "retest_fetch_stats.json")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}


def fetch_citations_for_study(doi: str, oa_id: str, oa_cit_count: int) -> tuple[list[dict], int, int]:
    os.makedirs(S2_CIT_CACHE, exist_ok=True)
    cpath = os.path.join(S2_CIT_CACHE, f"{oa_id}.json")
    if os.path.exists(cpath):
        saved = json.load(open(cpath))
        return saved.get("data", []), saved.get("offset", 0), saved.get("status", 200)

    rng = random.Random(f"retest|{oa_id}")
    if oa_cit_count <= 1000:
        offset = 0
    else:
        max_off = min(oa_cit_count, 10000) - 1000
        offset = rng.randint(0, max(0, max_off))

    url = (
        f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(doi, safe='')}/citations?"
        + urllib.parse.urlencode({
            "fields": "paperId,title,abstract,year,externalIds,authors,contexts,intents,venue",
            "limit": "1000",
            "offset": str(offset),
        })
    )
    wait = 1.5
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = json.loads(r.read().decode("utf-8"))
            data = raw.get("data") or []
            # If random offset overshot S2's count (empty page), retry offset=0 once
            if not data and offset > 0:
                offset = 0
                url0 = (
                    f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(doi, safe='')}/citations?"
                    + urllib.parse.urlencode({
                        "fields": "paperId,title,abstract,year,externalIds,authors,contexts,intents,venue",
                        "limit": "1000",
                        "offset": "0",
                    })
                )
                time.sleep(1.2)
                req0 = urllib.request.Request(url0, headers=HEADERS)
                with urllib.request.urlopen(req0, timeout=45) as r0:
                    data = (json.loads(r0.read().decode("utf-8"))).get("data") or []
            with open(cpath, "w") as f:
                json.dump({"offset": offset, "status": 200, "data": data}, f)
            time.sleep(1.1)
            return data, offset, 200
        except urllib.error.HTTPError as e:
            if e.code == 404:
                with open(cpath, "w") as f:
                    json.dump({"offset": offset, "status": 404, "data": []}, f)
                return [], offset, 404
            if e.code == 429:
                print(f"  S2 429 on {oa_id} (attempt {attempt+1}, sleep {wait:.1f}s)")
                time.sleep(wait)
                wait = min(wait * 2.0, 20.0)
            else:
                print(f"  S2 HTTP {e.code} on {oa_id} (attempt {attempt+1})")
                time.sleep(wait)
                wait = min(wait * 2.0, 15.0)
        except Exception as e:
            print(f"  S2 err on {oa_id}: {e} (attempt {attempt+1})")
            time.sleep(wait)
            wait = min(wait * 2.0, 15.0)
    return [], offset, -1


def author_surnames(authors) -> list[str]:
    out = []
    for a in authors or []:
        nm = (a.get("name") or "").strip()
        if nm:
            out.append(nm.split()[-1])
    return out


def main():
    frame = [json.loads(l) for l in open(os.path.join(BASE, "data", "frame_works.jsonl"))]
    la = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))}
    lb = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))}

    in_scope = [
        w for w in frame
        if la.get(w["id"], {}).get("scope") == "in" and lb.get(w["id"], {}).get("scope") == "in"
    ]
    print(f"Fetching S2 citations for {len(in_scope)} in-scope frame studies")

    samples_out = []
    ctx_out_f = gzip.open(OUT_CONTEXTS, "wt", encoding="utf-8")
    studies_with_sample = 0
    studies_404 = 0
    studies_failed = 0
    total_raw_citations = 0
    total_with_ctx = 0
    total_with_abs = 0

    import sys
    max_new = None
    if "--max-new" in sys.argv:
        max_new = int(sys.argv[sys.argv.index("--max-new") + 1])
    new_fetched = 0
    for idx, w in enumerate(in_scope, 1):
        doi = w.get("doi")
        if not doi:
            studies_404 += 1
            continue
        cpath = os.path.join(S2_CIT_CACHE, f"{w['id']}.json")
        is_new = not os.path.exists(cpath)
        if is_new and max_new is not None and new_fetched >= max_new:
            continue
        data, off, status = fetch_citations_for_study(doi, w["id"], w.get("cited_by_count") or 0)
        if is_new:
            new_fetched += 1
        if status == 404:
            studies_404 += 1
        elif status == -1:
            studies_failed += 1
        total_raw_citations += len(data)

        usable = []
        for entry in data:
            cp = entry.get("citingPaper") or {}
            ctxs = [c.strip() for c in (entry.get("contexts") or []) if c and c.strip()]
            abstr = (cp.get("abstract") or "").strip()
            if ctxs:
                ctx_out_f.write(json.dumps({
                    "study_id": w["id"],
                    "study_doi": doi,
                    "study_split": w["split"],
                    "study_title": w.get("title_clean") or w.get("title") or "",
                    "citing_paper_id": cp.get("paperId"),
                    "citing_doi": ((cp.get("externalIds") or {}).get("DOI") or "").lower() or None,
                    "citing_title": (cp.get("title") or "").strip(),
                    "citing_year": cp.get("year"),
                    "citing_venue": cp.get("venue") or "",
                    "citing_abstract": abstr[:1200],
                    "contexts": ctxs,
                }, ensure_ascii=False) + "\n")
            if abstr or ctxs:
                usable.append((cp, abstr, ctxs))

        rng = random.Random(f"retest|{w['id']}")
        if len(usable) > 12:
            chosen = rng.sample(usable, 12)[:8]
        else:
            rng.shuffle(usable)
            chosen = usable[:8]
        if chosen:
            studies_with_sample += 1
        for k, (cp, abstr, ctxs) in enumerate(chosen):
            if ctxs:
                total_with_ctx += 1
            if abstr:
                total_with_abs += 1
            ctx_joined = " | ".join(ctxs)[:700]
            ext = cp.get("externalIds") or {}
            samples_out.append({
                "id": f"RT_{w['id']}_{k}",
                "study_id": w["id"],
                "study_split": w["split"],
                "study_title": w.get("title_clean") or w.get("title") or "",
                "study_abstract": (w.get("abstract") or "")[:600],
                "study_authors_surnames": w.get("author_surnames") or [],
                "citing_paper_id": cp.get("paperId"),
                "citing_doi": (ext.get("DOI") or "").lower() or None,
                "citing_title": (cp.get("title") or "").strip(),
                "citing_year": cp.get("year"),
                "citing_venue": cp.get("venue") or "",
                "citing_abstract": abstr[:700],
                "citation_contexts": ctx_joined,
                "citing_authors_surnames": author_surnames(cp.get("authors")),
            })
        if idx % 25 == 0 or idx == len(in_scope):
            print(f"  S2 progress {idx}/{len(in_scope)} (new={new_fetched}): sampled={len(samples_out)}, with_sample={studies_with_sample}, fail={studies_failed}", flush=True)

    ctx_out_f.close()
    with open(OUT_SAMPLES, "w") as f:
        for r in samples_out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats = {
        "in_scope_studies": len(in_scope),
        "studies_with_usable_sample": studies_with_sample,
        "studies_404_or_no_doi": studies_404,
        "studies_failed": studies_failed,
        "total_raw_s2_citations_scanned": total_raw_citations,
        "sampled_citing_papers": len(samples_out),
        "sampled_with_context": total_with_ctx,
        "sampled_with_abstract": total_with_abs,
    }
    with open(OUT_STATS, "w") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
