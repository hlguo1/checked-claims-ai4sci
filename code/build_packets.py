#!/usr/bin/env python3
"""Build blind coding packets (design, stage-1 screen, stage-2 judging, re-test, subtype)."""

import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKET_DIR = os.path.join(BASE, "data", "packets")


def clean_text(s: str, max_len: int = 1200) -> str:
    t = re.sub(r"\s+", " ", (s or "")).strip()
    if len(t) > max_len:
        t = t[: max_len - 3].rstrip() + "..."
    return t


def write_chunks(items: list[dict], prefix: str, chunk_size: int) -> list[str]:
    os.makedirs(PACKET_DIR, exist_ok=True)
    paths = []
    if len(items) <= chunk_size and prefix.endswith("purposive"):
        p = os.path.join(PACKET_DIR, f"{prefix}.jsonl")
        with open(p, "w") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        return [p]
    for idx in range(0, len(items), chunk_size):
        chunk = items[idx : idx + chunk_size]
        p = os.path.join(PACKET_DIR, f"{prefix}_{idx // chunk_size:02d}.jsonl")
        with open(p, "w") as f:
            for it in chunk:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        paths.append(p)
    return paths


def build_design_packets():
    frame = [json.loads(l) for l in open(os.path.join(BASE, "data", "frame_works.jsonl"))]
    sample = [
        {
            "id": w["id"],
            "title": w.get("title_clean") or w.get("title") or "",
            "abstract": clean_text(w.get("abstract") or "", 1200),
            "venue": w.get("venue") or "",
            "year": w.get("publication_year"),
            "force_code_design": False,
        }
        for w in frame
        if w["split"] == "sample" and not w.get("auto_out_no_abstract")
    ]
    comp = [
        {
            "id": w["id"],
            "title": w.get("title_clean") or w.get("title") or "",
            "abstract": clean_text(w.get("abstract") or "", 1200),
            "venue": w.get("venue") or "",
            "year": w.get("publication_year"),
            "force_code_design": False,
        }
        for w in frame
        if w["split"] == "completion" and not w.get("auto_out_no_abstract")
    ]
    purp_raw = [json.loads(l) for l in open(os.path.join(BASE, "data", "purposive_works.jsonl"))]
    purp = [
        {
            "id": w["study_key"],
            "title": w.get("title_clean") or w.get("title") or "",
            "abstract": clean_text(w.get("abstract") or "", 1200),
            "venue": w.get("venue") or "",
            "year": w.get("publication_year"),
            "force_code_design": True,
        }
        for w in purp_raw
    ]
    sp = write_chunks(sample, "design_sample", 100)
    cp = write_chunks(comp, "design_comp", 100)
    pp = write_chunks(purp, "design_purposive", 100)
    print(f"Design sample: {len(sample)} items -> {len(sp)} packets")
    print(f"Design completion: {len(comp)} items -> {len(cp)} packets")
    print(f"Design purposive: {len(purp)} items -> {len(pp)} packets")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "design"
    if mode == "design":
        build_design_packets()
    else:
        raise SystemExit(f"Unknown mode: {mode}")
