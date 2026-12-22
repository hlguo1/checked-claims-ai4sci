#!/usr/bin/env python3
"""Build blind coding packets for Appendix H (AI-hardware clarification & newer-works design)."""

import argparse
import json
import os
import random

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKT_DIR = os.path.join(BASE, "data", "packets")


def write_chunks(rows: list[dict], prefix: str, chunk_size: int) -> list[str]:
    os.makedirs(PKT_DIR, exist_ok=True)
    paths = []
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i : i + chunk_size]
        p = os.path.join(PKT_DIR, f"{prefix}_{i // chunk_size:02d}.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in chunk:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        paths.append(p)
        print(f"  wrote {os.path.basename(p)}: {len(chunk)} items")
    return paths


def load_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_map(path: str) -> dict[str, dict]:
    return {r["id"]: r for r in load_jsonl(path)}


def build_hw_2016_23():
    frame = load_jsonl(os.path.join(BASE, "data", "frame_works.jsonl"))
    la = load_map(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))
    lb = load_map(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))
    targets = [
        w for w in frame
        if la.get(w["id"], {}).get("scope") == "in" or lb.get(w["id"], {}).get("scope") == "in"
    ]
    rows = [
        {
            "id": w["id"],
            "title": w.get("title_clean") or w.get("title") or "",
            "abstract": (w.get("abstract") or "")[:2500],
            "venue": w.get("venue") or "",
            "year": w.get("publication_year"),
        }
        for w in targets
    ]
    random.Random(20261219).shuffle(rows)
    print(f"hw_2016_23: {len(rows)} works (seed 20261219)")
    write_chunks(rows, "hw_2016_23", 150)


def build_design_newer(group: str, seed: int, prefix: str):
    exp = load_jsonl(os.path.join(BASE, "data", "expansion_works.jsonl"))
    targets = [w for w in exp if w["source_group"] == group and not w.get("auto_out_no_abstract")]
    rows = [
        {
            "id": w["id"],
            "title": w.get("title_clean") or w.get("title") or "",
            "abstract": (w.get("abstract") or "")[:900],
            "venue": w.get("venue") or "",
            "year": w.get("publication_year"),
            "referenced_works_count": w.get("referenced_works_count", 0),
        }
        for w in targets
    ]
    random.Random(seed).shuffle(rows)
    print(f"design_{group}: {len(rows)} works to code (seed {seed})")
    write_chunks(rows, prefix, 125)


def build_hw_newer():
    exp = load_jsonl(os.path.join(BASE, "data", "expansion_works.jsonl"))
    for group, seed, prefix in (
        ("2024_25", 20261222, "exp_hw_2024_25"),
        ("ncomms", 20261223, "exp_hw_ncomms"),
    ):
        la = load_map(os.path.join(BASE, "data", "labels", f"exp_design_{group}_coder_a.jsonl"))
        lb = load_map(os.path.join(BASE, "data", "labels", f"exp_design_{group}_coder_b.jsonl"))
        targets = [
            w for w in exp
            if w["source_group"] == group
            and (la.get(w["id"], {}).get("scope") == "in" or lb.get(w["id"], {}).get("scope") == "in")
        ]
        rows = [
            {
                "id": w["id"],
                "title": w.get("title_clean") or w.get("title") or "",
                "abstract": (w.get("abstract") or "")[:2500],
                "venue": w.get("venue") or "",
                "year": w.get("publication_year"),
            }
            for w in targets
        ]
        random.Random(seed).shuffle(rows)
        print(f"hw_{group}: {len(rows)} works (seed {seed})")
        write_chunks(rows, prefix, 180)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["hw_2016_23", "design_2024_25", "design_ncomms", "hw_newer"])
    args = ap.parse_args()
    if args.stage == "hw_2016_23":
        build_hw_2016_23()
    elif args.stage == "design_2024_25":
        build_design_newer("2024_25", 20261220, "exp_design_2024_25")
    elif args.stage == "design_ncomms":
        build_design_newer("ncomms", 20261221, "exp_design_ncomms")
    elif args.stage == "hw_newer":
        build_hw_newer()


if __name__ == "__main__":
    main()
