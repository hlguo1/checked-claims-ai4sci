#!/usr/bin/env python3
"""Build Stage-1, Stage-2 API, Recovery, Independent-set, Re-test, and Subtype blind coding packets."""

import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKDIR = os.path.join(BASE, "data", "packets")
LDIR = os.path.join(BASE, "data", "labels")
os.makedirs(PKDIR, exist_ok=True)


def clip(s: str, n: int) -> str:
    t = re.sub(r"\s+", " ", s or "").strip()
    return t[: n - 3].rstrip() + "..." if len(t) > n else t


def write_chunks(items: list[dict], prefix: str, size: int):
    if not items:
        print(f"{prefix}: 0 items")
        return 0
    for i in range(0, len(items), size):
        p = os.path.join(PKDIR, f"{prefix}_{i // size:02d}.jsonl")
        with open(p, "w") as f:
            for it in items[i : i + size]:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    n_pk = (len(items) + size - 1) // size
    print(f"{prefix}: {len(items)} items -> {n_pk} packets")
    return n_pk


def build_stage1():
    cands = [json.loads(l) for l in open(os.path.join(BASE, "data", "verdict_candidates.jsonl"))]
    s1 = [
        {
            "id": c["id"],
            "study_title": clip(c.get("study_title"), 300),
            "candidate_title": clip(c.get("candidate_title"), 300),
            "candidate_venue": c.get("candidate_venue") or "",
            "candidate_year": c.get("candidate_year"),
            "candidate_route": c.get("route"),
        }
        for c in cands
        if not c.get("direct_stage2")
    ]
    write_chunks(s1, "stage1", 250)


def build_stage2_api():
    cands = [json.loads(l) for l in open(os.path.join(BASE, "data", "verdict_candidates.jsonl"))]
    s1a = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(LDIR, "stage1_coder_a.jsonl"))}
    s1b = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(LDIR, "stage1_coder_b.jsonl"))}
    selected = []
    for c in cands:
        cid = c["id"]
        if c.get("direct_stage2") or s1a.get(cid, {}).get("pass_screen") or s1b.get(cid, {}).get("pass_screen"):
            selected.append(c)
    out_raw = os.path.join(BASE, "data", "stage2_records.jsonl")
    with open(out_raw, "w") as f:
        for r in selected:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    items = [
        {
            "id": c["id"],
            "study_title": clip(c.get("study_title"), 300),
            "study_abstract": clip(c.get("study_abstract"), 700),
            "candidate_title": clip(c.get("candidate_title"), 300),
            "candidate_text": clip(c.get("candidate_text"), 1500),
            "candidate_route": c.get("route"),
            "candidate_venue": c.get("candidate_venue") or "",
            "candidate_year": c.get("candidate_year"),
        }
        for c in selected
    ]
    write_chunks(items, "stage2_api", 60)


def build_stage2_rec():
    recs = [json.loads(l) for l in open(os.path.join(BASE, "data", "stage2_recovered.jsonl"))]
    items = [
        {
            "id": c["id"],
            "study_title": clip(c.get("study_title"), 300),
            "study_abstract": clip(c.get("study_abstract"), 700),
            "candidate_title": clip(c.get("candidate_title"), 300),
            "candidate_text": clip(c.get("candidate_text"), 2200),
            "candidate_route": c.get("route"),
            "candidate_venue": c.get("candidate_venue") or "",
            "candidate_year": c.get("candidate_year"),
        }
        for c in recs
    ]
    write_chunks(items, "stage2_rec", 60)


def build_indep():
    rows = [json.loads(l) for l in open(os.path.join(BASE, "data", "independent_set_raw.jsonl"))]
    items = [
        {
            "id": r["id"],
            "study_title": clip(r.get("study_title"), 300),
            "study_abstract": clip(r.get("study_abstract"), 700),
            "candidate_title": clip(r.get("candidate_title"), 300),
            "candidate_text": clip(r.get("candidate_text"), 1600),
            "candidate_route": ",".join(r.get("indep_routes") or []),
            "candidate_venue": r.get("candidate_venue") or "",
            "candidate_year": r.get("candidate_year"),
        }
        for r in rows
    ]
    write_chunks(items, "indep", 80)


def build_retest():
    rows = [json.loads(l) for l in open(os.path.join(BASE, "data", "retest_samples.jsonl"))]
    items = [
        {
            "id": r["id"],
            "study_title": clip(r.get("study_title"), 300),
            "study_abstract": clip(r.get("study_abstract"), 500),
            "study_authors_surnames": (r.get("study_authors_surnames") or [])[:15],
            "citing_title": clip(r.get("citing_title"), 300),
            "citing_abstract": clip(r.get("citing_abstract"), 700),
            "citation_contexts": clip(r.get("citation_contexts"), 700),
            "citing_authors_surnames": (r.get("citing_authors_surnames") or [])[:15],
        }
        for r in rows
    ]
    write_chunks(items, "retest", 150)


def build_retest_subtype():
    rows = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "retest_samples.jsonl"))}
    ra = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(LDIR, "retest_coder_a.jsonl"))}
    rb = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(LDIR, "retest_coder_b.jsonl"))}
    RETEST = {"retest_agree", "retest_disagree", "retest_mixed"}
    items = []
    for rid, r in rows.items():
        if ra.get(rid, {}).get("label") in RETEST or rb.get(rid, {}).get("label") in RETEST:
            items.append({
                "id": rid,
                "study_title": clip(r.get("study_title"), 300),
                "study_abstract": clip(r.get("study_abstract"), 500),
                "citing_title": clip(r.get("citing_title"), 300),
                "citing_abstract": clip(r.get("citing_abstract"), 700),
                "citation_contexts": clip(r.get("citation_contexts"), 700),
            })
    p = os.path.join(PKDIR, "retest_subtype.jsonl")
    with open(p, "w") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    print(f"retest_subtype: {len(items)} items -> {p}")


if __name__ == "__main__":
    mode = sys.argv[1]
    {
        "stage1": build_stage1,
        "stage2_api": build_stage2_api,
        "stage2_rec": build_stage2_rec,
        "indep": build_indep,
        "retest": build_retest,
        "subtype": build_retest_subtype,
    }[mode]()
