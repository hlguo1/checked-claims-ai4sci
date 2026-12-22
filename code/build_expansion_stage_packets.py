#!/usr/bin/env python3
"""Build Stage-1, Stage-2 (with calibration anchors), recovery, independent-set,
citation-screen, and re-test blind coding packets for Appendix H."""

import argparse
import gzip
import json
import os
import random

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKT_DIR = os.path.join(BASE, "data", "packets")
ANCHOR_MAP_PATH = os.path.join(BASE, "data", "exp_anchor_map.json")
CAL_SCORES_PATH = os.path.join(BASE, "data", "exp_calibration_scores.json")


def load_jsonl(path: str) -> list[dict]:
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def load_map(path: str) -> dict[str, dict]:
    return {r["id"]: r for r in load_jsonl(path)}


def write_chunks(rows: list[dict], prefix: str, chunk_size: int):
    os.makedirs(PKT_DIR, exist_ok=True)
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i : i + chunk_size]
        p = os.path.join(PKT_DIR, f"{prefix}_{i // chunk_size:02d}.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in chunk:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"  wrote {os.path.basename(p)}: {len(chunk)} items")


def blind_s1(rid: str, r: dict) -> dict:
    return {
        "id": rid,
        "study_title": r.get("study_title") or "",
        "candidate_title": r.get("candidate_title") or "",
        "candidate_venue": r.get("candidate_venue") or "",
        "candidate_year": r.get("candidate_year"),
        "candidate_type": r.get("candidate_type") or "",
    }


def blind_s2(rid: str, r: dict) -> dict:
    return {
        "id": rid,
        "study_title": r.get("study_title") or "",
        "study_abstract": (r.get("study_abstract") or "")[:900],
        "candidate_title": r.get("candidate_title") or "",
        "candidate_text": (r.get("candidate_text") or "")[:2500],
        "candidate_route": r.get("route") or r.get("candidate_route") or "",
        "candidate_venue": r.get("candidate_venue") or "",
        "candidate_year": r.get("candidate_year"),
        "candidate_type": r.get("candidate_type") or "",
    }


def draw_s1_anchors() -> list[tuple[dict, bool]]:
    cands = load_map(os.path.join(BASE, "data", "verdict_candidates.jsonl"))
    s1a = load_map(os.path.join(BASE, "data", "labels", "stage1_coder_a.jsonl"))
    s1b = load_map(os.path.join(BASE, "data", "labels", "stage1_coder_b.jsonl"))
    pos, neg = [], []
    for cid in sorted(set(s1a) & set(s1b) & set(cands)):
        if cands[cid].get("study_corpus") != "frame":
            continue
        pa, pb = s1a[cid]["pass_screen"], s1b[cid]["pass_screen"]
        if pa is True and pb is True:
            pos.append((cands[cid], True))
        elif pa is False and pb is False:
            neg.append((cands[cid], False))
    rng = random.Random(20261231)
    return rng.sample(pos, 6) + rng.sample(neg, 14)


def draw_s2_anchors() -> list[tuple[dict, bool]]:
    recs = load_map(os.path.join(BASE, "data", "stage2_records.jsonl"))
    api_a = load_map(os.path.join(BASE, "data", "labels", "stage2_api_coder_a.jsonl"))
    api_b = load_map(os.path.join(BASE, "data", "labels", "stage2_api_coder_b.jsonl"))
    CNT = {"correction", "critique"}
    pos, neg = [], []
    for cid in sorted(set(api_a) & set(api_b) & set(recs)):
        if recs[cid].get("study_corpus") != "frame":
            continue
        va, vb = api_a[cid]["verdict"], api_b[cid]["verdict"]
        if va in CNT and vb in CNT:
            pos.append((recs[cid], True))
        elif va == "neither" and vb == "neither":
            neg.append((recs[cid], False))
    rng = random.Random(20261232)
    return rng.sample(pos, 5) + rng.sample(neg, 15)


def load_anchor_map() -> dict:
    if os.path.exists(ANCHOR_MAP_PATH):
        return json.load(open(ANCHOR_MAP_PATH, encoding="utf-8"))
    return {}


def save_anchor_map(m: dict):
    with open(ANCHOR_MAP_PATH, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=2)


def build_stage1():
    cands = load_jsonl(os.path.join(BASE, "data", "exp_verdict_candidates.jsonl"))
    anchors = draw_s1_anchors()
    amap = load_anchor_map()
    for group, pfx, pool_seed, id_seed in (
        ("2024_25", "ES1A", 20261224, 20261234),
        ("ncomms", "ES1B", 20261225, 20261235),
    ):
        pool = [(c, None) for c in cands if c["source_group"] == group and not c["direct_stage2"]]
        random.Random(pool_seed).shuffle(pool)
        combined = pool + [(anc, truth) for anc, truth in anchors]
        # Assign indistinguishable sequential IDs in shuffled order
        random.Random(id_seed).shuffle(combined)
        rows = []
        mapping = {}
        for idx, (rec, truth) in enumerate(combined, 1):
            oid = f"{pfx}_{idx:04d}"
            rows.append(blind_s1(oid, rec))
            mapping[oid] = {
                "is_anchor": truth is not None,
                "anchor_truth": truth,
                "orig_id": rec["id"],
            }
        amap[f"stage1_{group}"] = mapping
        print(f"stage1_{group}: {len(pool)} real + {len(anchors)} anchors = {len(rows)}")
        write_chunks(rows, f"exp_s1_{group}", 250)
    save_anchor_map(amap)


def decode_and_score_stage1():
    amap = load_anchor_map()
    cal = json.load(open(CAL_SCORES_PATH, encoding="utf-8")) if os.path.exists(CAL_SCORES_PATH) else {}
    out_a, out_b = [], []
    for group in ("2024_25", "ncomms"):
        mapping = amap[f"stage1_{group}"]
        la, lb = {}, {}
        import glob
        for p in sorted(glob.glob(os.path.join(BASE, "data", "labels", f"exp_s1_{group}_*_a.jsonl"))):
            for r in load_jsonl(p):
                la[r["id"]] = r
        for p in sorted(glob.glob(os.path.join(BASE, "data", "labels", f"exp_s1_{group}_*_b.jsonl"))):
            for r in load_jsonl(p):
                lb[r["id"]] = r
        assert set(la) == set(mapping) and set(lb) == set(mapping), f"ID mismatch in stage1_{group}"
        anc_a_ok = anc_b_ok = anc_n = 0
        for oid, info in sorted(mapping.items()):
            if info["is_anchor"]:
                anc_n += 1
                if bool(la[oid]["pass_screen"]) == bool(info["anchor_truth"]):
                    anc_a_ok += 1
                if bool(lb[oid]["pass_screen"]) == bool(info["anchor_truth"]):
                    anc_b_ok += 1
            else:
                out_a.append({"id": info["orig_id"], "pass_screen": la[oid]["pass_screen"]})
                out_b.append({"id": info["orig_id"], "pass_screen": lb[oid]["pass_screen"]})
        cal[f"stage1_{group}"] = {"coder_a": anc_a_ok, "coder_b": anc_b_ok, "total": anc_n}
        print(f"Stage-1 anchors {group}: Coder A {anc_a_ok}/{anc_n}, Coder B {anc_b_ok}/{anc_n}")

    with open(os.path.join(BASE, "data", "labels", "exp_stage1_coder_a.jsonl"), "w", encoding="utf-8") as f:
        for r in out_a:
            f.write(json.dumps(r) + "\n")
    with open(os.path.join(BASE, "data", "labels", "exp_stage1_coder_b.jsonl"), "w", encoding="utf-8") as f:
        for r in out_b:
            f.write(json.dumps(r) + "\n")
    with open(CAL_SCORES_PATH, "w", encoding="utf-8") as f:
        json.dump(cal, f, indent=2)
    print(f"Wrote {len(out_a)} decoded Stage-1 labels per coder.")


def build_stage2():
    cands = load_jsonl(os.path.join(BASE, "data", "exp_verdict_candidates.jsonl"))
    s1a = load_map(os.path.join(BASE, "data", "labels", "exp_stage1_coder_a.jsonl"))
    s1b = load_map(os.path.join(BASE, "data", "labels", "exp_stage1_coder_b.jsonl"))
    anchors = draw_s2_anchors()
    amap = load_anchor_map()

    s2_recs = []
    for c in cands:
        cid = c["id"]
        if c["direct_stage2"] or s1a.get(cid, {}).get("pass_screen") or s1b.get(cid, {}).get("pass_screen"):
            s2_recs.append(c)

    with open(os.path.join(BASE, "data", "exp_stage2_records.jsonl"), "w", encoding="utf-8") as f:
        for r in s2_recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    for group, pfx, pool_seed, id_seed in (
        ("2024_25", "ES2A", 20261226, 20261236),
        ("ncomms", "ES2B", 20261227, 20261237),
    ):
        pool = [(c, None) for c in s2_recs if c["source_group"] == group]
        random.Random(pool_seed).shuffle(pool)
        combined = pool + [(anc, truth) for anc, truth in anchors]
        random.Random(id_seed).shuffle(combined)
        rows = []
        mapping = {}
        for idx, (rec, truth) in enumerate(combined, 1):
            oid = f"{pfx}_{idx:04d}"
            rows.append(blind_s2(oid, rec))
            mapping[oid] = {
                "is_anchor": truth is not None,
                "anchor_truth": truth,
                "orig_id": rec["id"],
            }
        amap[f"stage2_{group}"] = mapping
        print(f"stage2_{group}: {len(pool)} real + {len(anchors)} anchors = {len(rows)}")
        write_chunks(rows, f"exp_s2_{group}", 60)
    save_anchor_map(amap)


def decode_and_score_stage2():
    amap = load_anchor_map()
    cal = json.load(open(CAL_SCORES_PATH, encoding="utf-8")) if os.path.exists(CAL_SCORES_PATH) else {}
    CNT = {"correction", "critique"}
    out_a, out_b = [], []
    import glob
    for group in ("2024_25", "ncomms"):
        mapping = amap[f"stage2_{group}"]
        la, lb = {}, {}
        for p in sorted(glob.glob(os.path.join(BASE, "data", "labels", f"exp_s2_{group}_*_a.jsonl"))):
            for r in load_jsonl(p):
                la[r["id"]] = r
        for p in sorted(glob.glob(os.path.join(BASE, "data", "labels", f"exp_s2_{group}_*_b.jsonl"))):
            for r in load_jsonl(p):
                lb[r["id"]] = r
        assert set(la) == set(mapping) and set(lb) == set(mapping), f"ID mismatch in stage2_{group}"
        anc_a_ok = anc_b_ok = anc_n = 0
        for oid, info in sorted(mapping.items()):
            if info["is_anchor"]:
                anc_n += 1
                if (la[oid]["verdict"] in CNT) == bool(info["anchor_truth"]):
                    anc_a_ok += 1
                if (lb[oid]["verdict"] in CNT) == bool(info["anchor_truth"]):
                    anc_b_ok += 1
            else:
                out_a.append({"id": info["orig_id"], "verdict": la[oid]["verdict"], "rationale": la[oid].get("rationale", "")})
                out_b.append({"id": info["orig_id"], "verdict": lb[oid]["verdict"], "rationale": lb[oid].get("rationale", "")})
        cal[f"stage2_{group}"] = {"coder_a": anc_a_ok, "coder_b": anc_b_ok, "total": anc_n}
        print(f"Stage-2 anchors {group}: Coder A {anc_a_ok}/{anc_n}, Coder B {anc_b_ok}/{anc_n}")

    with open(os.path.join(BASE, "data", "labels", "exp_stage2_api_coder_a.jsonl"), "w", encoding="utf-8") as f:
        for r in out_a:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(BASE, "data", "labels", "exp_stage2_api_coder_b.jsonl"), "w", encoding="utf-8") as f:
        for r in out_b:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(CAL_SCORES_PATH, "w", encoding="utf-8") as f:
        json.dump(cal, f, indent=2)
    print(f"Wrote {len(out_a)} decoded Stage-2 API labels per coder.")


def build_rec_packets():
    recs = load_jsonl(os.path.join(BASE, "data", "exp_stage2_recovered.jsonl"))
    rows = [blind_s2(r["id"], r) for r in recs]
    print(f"exp_stage2_rec: {len(rows)} recovered records")
    write_chunks(rows, "exp_s2_rec", 60)


def build_indep_packets():
    recs = load_jsonl(os.path.join(BASE, "data", "exp_independent_set_raw.jsonl"))
    random.Random(20261230).shuffle(recs)
    rows = [
        {
            "id": r["id"],
            "study_title": r.get("study_title") or "",
            "study_abstract": (r.get("study_abstract") or "")[:900],
            "candidate_title": r.get("candidate_title") or "",
            "candidate_text": (r.get("candidate_text") or "")[:2500],
            "candidate_route": ",".join(r.get("indep_routes") or []),
            "candidate_venue": r.get("candidate_venue") or "",
            "candidate_year": r.get("candidate_year"),
            "candidate_type": r.get("candidate_type") or "",
        }
        for r in recs
    ]
    print(f"exp_indep: {len(rows)} records (seed 20261230)")
    write_chunks(rows, "exp_indep", 60)


def build_retest_packets():
    exp = load_jsonl(os.path.join(BASE, "data", "expansion_works.jsonl"))
    clar_in = set()
    for g in ("2024_25", "ncomms"):
        da = load_map(os.path.join(BASE, "data", "labels", f"exp_design_{g}_coder_a.jsonl"))
        db = load_map(os.path.join(BASE, "data", "labels", f"exp_design_{g}_coder_b.jsonl"))
        ha = load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{g}_coder_a.jsonl"))
        hb = load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{g}_coder_b.jsonl"))
        for w in exp:
            if w["source_group"] != g:
                continue
            wid = w["id"]
            if (
                da.get(wid, {}).get("scope") == "in"
                and db.get(wid, {}).get("scope") == "in"
                and not ha.get(wid, {}).get("ai_hardware")
                and not hb.get(wid, {}).get("ai_hardware")
            ):
                clar_in.add(wid)

    rt_all = load_jsonl(os.path.join(BASE, "data", "exp_retest_samples.jsonl.gz"))
    rows = []
    for r in rt_all:
        if r["study_id"] not in clar_in:
            continue
        rows.append({
            "id": r["id"],
            "study_title": r.get("study_title") or "",
            "study_abstract": (r.get("study_abstract") or "")[:400],
            "study_authors_surnames": (r.get("study_authors_surnames") or [])[:12],
            "citing_title": r.get("citing_title") or "",
            "citing_venue": r.get("citing_venue") or "",
            "citing_year": r.get("citing_year"),
            "citing_abstract": (r.get("citing_abstract") or "")[:550],
            "citation_contexts": (r.get("citation_contexts") or "")[:700],
            "citing_authors_surnames": (r.get("citing_authors_surnames") or [])[:12],
        })
    random.Random(20261228).shuffle(rows)
    print(f"exp_retest: {len(rows)} citing papers across {len({r['id'].split('_')[1] for r in rows})} clarified in-scope studies (seed 20261228)")
    write_chunks(rows, "exp_retest", 200)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=[
        "stage1", "decode_stage1", "stage2", "decode_stage2", "rec", "indep", "retest"
    ])
    args = ap.parse_args()
    fn = {
        "stage1": build_stage1,
        "decode_stage1": decode_and_score_stage1,
        "stage2": build_stage2,
        "decode_stage2": decode_and_score_stage2,
        "rec": build_rec_packets,
        "indep": build_indep_packets,
        "retest": build_retest_packets,
    }[args.stage]
    fn()


if __name__ == "__main__":
    main()
