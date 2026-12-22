#!/usr/bin/env python3
"""Fetch Semantic Scholar citing papers & dispute contexts for newer-works studies.

Outputs:
  - data/exp_retest_samples.jsonl.gz      (up to 8 sampled citing papers per study)
  - data/exp_s2_dispute_contexts.jsonl.gz (ONLY contexts matching DISPUTE_RE)
  - data/exp_retest_fetch_stats.json      (exact scanned totals & failure counts)
"""

import gzip
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S2_CIT_CACHE = os.path.join(BASE, "data", "cache", "s2_citations")
OUT_SAMPLES = os.path.join(BASE, "data", "exp_retest_samples.jsonl.gz")
OUT_DISPUTE = os.path.join(BASE, "data", "exp_s2_dispute_contexts.jsonl.gz")
OUT_STATS = os.path.join(BASE, "data", "exp_retest_fetch_stats.json")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

DISPUTE_RE = re.compile(
    r"(?:\bdisput\w*|\brefut\w*|\brebut\w*|\bcontradict\w*|\bre-?analys\w*|"
    r"\bfail(?:s|ed|ure)?\s+to\s+reproduc\w*|\bdoes\s+not\s+reproduc\w*|\bcannot\s+reproduc\w*|"
    r"\bflaw(?:s|ed)?\b|\berroneous\b|\boverestimat\w*|\bincorrect\w*|"
    r"\bmatters\s+arising\b|\breinvestigat\w*|\brevisit\w*|\bspurious\b|\bart[ei]fact\w*|"
    r"\bchallenge[sd]?\s+(?:the|this|these|their)\b|\bcast(?:s|ing)?\s+doubt\b|"
    r"\bquestion(?:s|ed|ing)?\s+(?:the|this|these|their)\b|\bdo(?:es)?\s+not\s+support\b|"
    r"\binconsistent\s+with\b|\bcontrary\s+to\b|\bauthor\s+correction\b|\bcorrigend\w*|\bretract(?:ed|ion)\b)",
    flags=re.IGNORECASE,
)


def fetch_citations_for_study(doi: str, oa_id: str, oa_cit_count: int) -> tuple[list[dict], int, int]:
    os.makedirs(S2_CIT_CACHE, exist_ok=True)
    cpath = os.path.join(S2_CIT_CACHE, f"{oa_id}.json")
    if os.path.exists(cpath):
        saved = json.load(open(cpath, encoding="utf-8"))
        return saved.get("data", []), saved.get("offset", 0), saved.get("status", 200)

    rng = random.Random(f"retest|{oa_id}")
    if oa_cit_count <= 1000:
        offset = 0
    else:
        max_off = min(oa_cit_count, 10000) - 1000
        offset = rng.randint(0, max(0, max_off))

    def _build_url(off: int) -> str:
        return (
            f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(doi, safe='')}/citations?"
            + urllib.parse.urlencode({
                "fields": "paperId,title,abstract,year,externalIds,authors,contexts,intents,venue",
                "limit": "1000",
                "offset": str(off),
            })
        )

    wait = 3.0
    last_code = -1
    for attempt in range(5):
        try:
            req = urllib.request.Request(_build_url(offset), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = json.loads(r.read().decode("utf-8"))
            data = raw.get("data") or []
            if not data and offset > 0:
                offset = 0
                time.sleep(1.5)
                req0 = urllib.request.Request(_build_url(0), headers=HEADERS)
                with urllib.request.urlopen(req0, timeout=45) as r0:
                    data = (json.loads(r0.read().decode("utf-8"))).get("data") or []
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump({"offset": offset, "status": 200, "data": data}, f)
            time.sleep(1.5)
            return data, offset, 200
        except urllib.error.HTTPError as e:
            last_code = e.code
            if e.code == 404:
                with open(cpath, "w", encoding="utf-8") as f:
                    json.dump({"offset": offset, "status": 404, "data": []}, f)
                time.sleep(0.5)
                return [], offset, 404
            if e.code == 429:
                print(f"  S2 429 on {oa_id} (attempt {attempt+1}, sleep {wait:.1f}s)", flush=True)
                time.sleep(wait)
                wait = min(wait * 2.0, 30.0)
            else:
                print(f"  S2 HTTP {e.code} on {oa_id} (attempt {attempt+1})", flush=True)
                time.sleep(wait)
                wait = min(wait * 2.0, 20.0)
        except Exception as e:
            last_code = -1
            print(f"  S2 err on {oa_id}: {type(e).__name__} (attempt {attempt+1})", flush=True)
            time.sleep(wait)
            wait = min(wait * 2.0, 20.0)
    return [], offset, -429 if last_code == 429 else -1


def author_surnames(authors) -> list[str]:
    out = []
    for a in authors or []:
        nm = (a.get("name") or "").strip()
        if nm:
            out.append(nm.split()[-1])
    return out


def load_map(path: str) -> dict[str, dict]:
    with open(path, encoding="utf-8") as f:
        return {json.loads(l)["id"]: json.loads(l) for l in f if l.strip()}


def main():
    exp = [json.loads(l) for l in open(os.path.join(BASE, "data", "expansion_works.jsonl"), encoding="utf-8") if l.strip()]
    population = []
    for group in ("2024_25", "ncomms"):
        da = load_map(os.path.join(BASE, "data", "labels", f"exp_design_{group}_coder_a.jsonl"))
        db = load_map(os.path.join(BASE, "data", "labels", f"exp_design_{group}_coder_b.jsonl"))
        ha = load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{group}_coder_a.jsonl"))
        hb = load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{group}_coder_b.jsonl"))
        for w in exp:
            wid = w["id"]
            if (
                w["source_group"] == group
                and da.get(wid, {}).get("scope") == "in"
                and db.get(wid, {}).get("scope") == "in"
                and not ha.get(wid, {}).get("ai_hardware", False)
                and not hb.get(wid, {}).get("ai_hardware", False)
            ):
                population.append(w)

    population.sort(key=lambda x: x["id"])
    sample_seed = 20261228
    sample_n = min(200, len(population))
    targets = sorted(random.Random(sample_seed).sample(population, sample_n), key=lambda x: x["id"])
    id_list_path = os.path.join(BASE, "data", "exp_retest_sampled_study_ids.txt")
    with open(id_list_path, "w", encoding="utf-8") as f:
        for w in targets:
            f.write(w["id"] + "\n")

    print(
        f"Fetching S2 citations for seeded sample of {len(targets)}/{len(population)} "
        f"clarified in-scope newer studies (seed={sample_seed})",
        flush=True,
    )

    studies_with_sample = 0
    studies_404 = 0
    studies_failed = 0
    consec_429_fail = 0
    stopped_early_429 = False
    total_raw_citations = 0
    total_ctx_papers = 0
    total_dispute_hits = 0
    total_sampled = 0
    total_with_ctx = 0
    total_with_abs = 0

    samp_f = gzip.open(OUT_SAMPLES, "wt", encoding="utf-8")
    disp_f = gzip.open(OUT_DISPUTE, "wt", encoding="utf-8")

    for idx, w in enumerate(targets, 1):
        doi = w.get("doi")
        if not doi:
            studies_404 += 1
            continue
        data, off, status = fetch_citations_for_study(doi, w["id"], w.get("cited_by_count") or 0)
        if status == 404:
            studies_404 += 1
            consec_429_fail = 0
            continue
        elif status < 0:
            studies_failed += 1
            if status == -429:
                consec_429_fail += 1
                if consec_429_fail >= 15:
                    print(f"STOPPING EARLY: 15 consecutive S2 429 failures at {idx}/{len(targets)}", flush=True)
                    stopped_early_429 = True
                    break
            else:
                consec_429_fail = 0
            continue
        else:
            consec_429_fail = 0

        total_raw_citations += len(data)
        usable = []
        for entry in data:
            cp = entry.get("citingPaper") or {}
            ctxs = [c.strip() for c in (entry.get("contexts") or []) if c and c.strip()]
            abstr = (cp.get("abstract") or "").strip()
            if ctxs:
                total_ctx_papers += 1
                disp = [c for c in ctxs if DISPUTE_RE.search(c)]
                if disp:
                    total_dispute_hits += 1
                    disp_f.write(json.dumps({
                        "study_id": w["id"],
                        "source_group": w["source_group"],
                        "study_doi": doi,
                        "study_title": w.get("title_clean") or w.get("title") or "",
                        "citing_paper_id": cp.get("paperId"),
                        "citing_doi": ((cp.get("externalIds") or {}).get("DOI") or "").lower() or None,
                        "citing_title": (cp.get("title") or "").strip(),
                        "citing_year": cp.get("year"),
                        "citing_venue": cp.get("venue") or "",
                        "citing_abstract": abstr[:1000],
                        "dispute_contexts": disp,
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
            total_sampled += 1
            ext = cp.get("externalIds") or {}
            samp_f.write(json.dumps({
                "id": f"ERT_{w['id']}_{k}",
                "study_id": w["id"],
                "source_group": w["source_group"],
                "study_title": w.get("title_clean") or w.get("title") or "",
                "study_abstract": (w.get("abstract") or "")[:600],
                "study_authors_surnames": w.get("author_surnames") or [],
                "citing_paper_id": cp.get("paperId"),
                "citing_doi": (ext.get("DOI") or "").lower() or None,
                "citing_title": (cp.get("title") or "").strip(),
                "citing_year": cp.get("year"),
                "citing_venue": cp.get("venue") or "",
                "citing_abstract": abstr[:700],
                "citation_contexts": " | ".join(ctxs)[:700],
                "citing_authors_surnames": author_surnames(cp.get("authors")),
            }, ensure_ascii=False) + "\n")

        if idx % 50 == 0 or idx == len(targets):
            print(
                f"  S2 exp {idx}/{len(targets)}: raw={total_raw_citations}, ctx={total_ctx_papers}, "
                f"disp={total_dispute_hits}, sampled={total_sampled}, fail={studies_failed}",
                flush=True,
            )

    samp_f.close()
    disp_f.close()
    stats = {
        "population_clarified_in_scope": len(population),
        "sample_size_studies": len(targets),
        "sample_seed": sample_seed,
        "target_rubric_in_scope": len(targets),
        "processed_studies": idx if targets else 0,
        "stopped_early_429": stopped_early_429,
        "studies_with_usable_sample": studies_with_sample,
        "studies_404_or_no_doi": studies_404,
        "studies_failed": studies_failed,
        "total_raw_s2_citations_scanned": total_raw_citations,
        "total_citing_papers_with_context": total_ctx_papers,
        "total_dispute_context_hits": total_dispute_hits,
        "sampled_citing_papers": total_sampled,
        "sampled_with_context": total_with_ctx,
        "sampled_with_abstract": total_with_abs,
    }
    with open(OUT_STATS, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2), flush=True)


if __name__ == "__main__":
    main()
