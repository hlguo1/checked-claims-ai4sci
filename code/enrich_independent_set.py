#!/usr/bin/env python3
"""Enrich or clean existing non-S2 (Crossref) rows already inside data/independent_set_raw.jsonl
whose text is short (<100 chars) or fails lexical overlap with titles (OpenAlex abstract collisions).

Strictly preserves the 457-pair independent set: zero new DOIs or target-searched items are added.
Writes:
  - Updated data/independent_set_raw.jsonl (saving candidate_text_orig on enriched/cleaned rows)
  - data/packets/indep_enriched.jsonl (blind packet of all enriched/cleaned rows)
  - data/packets/indep_enriched_batch2.jsonl (blind packet of ONLY rows newly modified in this run)
  - data/indep_enrichment_stats.json
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import text_recovery as tr


def load_known_pmcids() -> dict[str, str]:
    """Collect doi -> pmcid mappings already recorded in verdict_candidates/stage2_records."""
    out: dict[str, str] = {}
    for fn in ("verdict_candidates.jsonl", "stage2_records.jsonl", "stage2_recovered.jsonl"):
        p = os.path.join(BASE, "data", fn)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            for l in f:
                if not l.strip():
                    continue
                r = json.loads(l)
                d = tr.norm_doi(r.get("candidate_doi"))
                pmc = r.get("candidate_pmcid")
                if d and pmc:
                    out[d] = str(pmc).strip()
    return out


def make_blind(r: dict) -> dict:
    return {
        "id": r["id"],
        "study_title": r.get("study_title") or "",
        "study_abstract": r.get("study_abstract") or "",
        "candidate_title": r.get("candidate_title") or "",
        "candidate_text": r.get("candidate_text") or "",
        "candidate_venue": r.get("candidate_venue") or "",
        "candidate_year": r.get("candidate_year"),
        "candidate_type": r.get("candidate_type") or "",
    }


def main():
    raw_path = os.path.join(BASE, "data", "independent_set_raw.jsonl")
    with open(raw_path, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    assert len(rows) == 457, f"Expected 457 independent-set pairs, got {len(rows)}"

    oa_map = tr.load_cached_openalex()
    known_pmc = load_known_pmcids()
    cr_dois = [
        r["candidate_doi"]
        for r in rows
        if r.get("indep_routes") != ["indep_s2_context"] and r.get("candidate_doi")
    ]
    pm_map = tr.fetch_pubmed_batch_by_doi(cr_dois, allow_live=False)
    pmc_id_map = tr.fetch_pmc_idconv_batch(cr_dois)
    s2_cache = tr.load_cached_s2_papers()
    web_map = tr.load_web_snippets()

    checked = 0
    newly_modified = []
    all_enriched = []
    by_src: dict[str, int] = {}

    for r in rows:
        if r.get("indep_routes") == ["indep_s2_context"]:
            continue
        if r.get("enrichment_source"):
            all_enriched.append(r)
            src = r["enrichment_source"]
            by_src[src] = by_src.get(src, 0) + 1
            continue

        orig_raw = (r.get("candidate_text_orig") if "candidate_text_orig" in r else r.get("candidate_text") or "").strip()
        cand_title = r.get("candidate_title") or ""
        study_title = r.get("study_title") or ""
        is_short = len(orig_raw) < 100
        doi_norm_check = tr.norm_doi(r.get("candidate_doi")) or ""
        is_collision = (
            doi_norm_check.startswith("10.1073/pnas.")
            and len(orig_raw) >= 80
            and (not tr.has_lexical_overlap(cand_title, study_title, orig_raw))
        )
        if not (is_short or is_collision):
            continue

        checked += 1
        doi = tr.norm_doi(r.get("candidate_doi"))
        if not doi:
            continue

        base_orig = "" if is_collision else orig_raw
        best_text, best_src = base_orig, "original"

        if doi in oa_map:
            ot = oa_map[doi].get("text") or ""
            if len(ot) > len(best_text) and (
                oa_map[doi].get("has_title") or tr.has_lexical_overlap(cand_title, study_title, ot)
            ):
                best_text, best_src = ot, "openalex"

        if doi in pm_map:
            pt = (pm_map[doi].get("text") or "").strip()
            if len(pt) > len(best_text):
                best_text, best_src = pt, "pubmed"

        pmcid = (
            known_pmc.get(doi)
            or (oa_map.get(doi) or {}).get("pmcid")
            or (pm_map.get(doi) or {}).get("pmcid")
            or pmc_id_map.get(doi)
        )
        if pmcid:
            pmc_txt = tr.fetch_pmc_text(pmcid)
            if len(pmc_txt) > len(best_text) + 40:
                best_text, best_src = pmc_txt, "pmc_fulltext"

        if doi in s2_cache:
            st = (s2_cache[doi].get("abstract") or "").strip()
            if len(st) >= 60 and len(st) > len(best_text):
                best_text, best_src = st, "semanticscholar_abstract"

        if len(best_text) < 100:
            ut = tr.fetch_unpaywall_pdf_text(doi)
            if len(ut) > len(best_text) + 40 and tr.has_lexical_overlap(cand_title, study_title, ut):
                best_text, best_src = ut, "unpaywall_pdf"

        if doi in web_map and len(best_text) < 150:
            ws = web_map[doi]["text"]
            if len(ws) > len(best_text) + 20:
                best_text, best_src = "[Public web abstract/notice snippet]: " + ws, "web_snippet"

        if best_src != "original" and len(best_text) > len(base_orig) + 20:
            if "candidate_text_orig" not in r:
                r["candidate_text_orig"] = orig_raw
            r["candidate_text"] = best_text[:2500]
            r["enrichment_source"] = best_src
            by_src[best_src] = by_src.get(best_src, 0) + 1
            newly_modified.append(r)
            all_enriched.append(r)
            print(f"  NEW {r['id']} {doi:30s} {len(orig_raw):3d} -> {len(r['candidate_text']):4d} col={int(is_collision)} src={best_src}")
        elif is_collision:
            if "candidate_text_orig" not in r:
                r["candidate_text_orig"] = orig_raw
            r["candidate_text"] = ""
            r["enrichment_source"] = "collision_cleared"
            by_src["collision_cleared"] = by_src.get("collision_cleared", 0) + 1
            newly_modified.append(r)
            all_enriched.append(r)
            print(f"  CLR {r['id']} {doi:30s} {len(orig_raw):3d} ->    0 col=1 src=collision_cleared")

    with open(raw_path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    os.makedirs(os.path.join(BASE, "data", "packets"), exist_ok=True)
    pkt_all = os.path.join(BASE, "data", "packets", "indep_enriched.jsonl")
    with open(pkt_all, "w", encoding="utf-8") as f:
        for r in all_enriched:
            f.write(json.dumps(make_blind(r), ensure_ascii=False) + "\n")

    pkt_b2 = os.path.join(BASE, "data", "packets", "indep_enriched_batch2.jsonl")
    with open(pkt_b2, "w", encoding="utf-8") as f:
        for r in newly_modified:
            f.write(json.dumps(make_blind(r), ensure_ascii=False) + "\n")

    stats = {
        "total_indep_pairs": len(rows),
        "newly_checked": checked,
        "newly_modified_count": len(newly_modified),
        "newly_modified_ids": [r["id"] for r in newly_modified],
        "enriched_total_count": len(all_enriched),
        "by_source": by_src,
        "enriched_ids": [r["id"] for r in all_enriched],
    }
    with open(os.path.join(BASE, "data", "indep_enrichment_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(f"Batch 2 modified {len(newly_modified)}/{checked}; total enriched/cleaned={len(all_enriched)}; by_source={by_src}")


if __name__ == "__main__":
    main()
