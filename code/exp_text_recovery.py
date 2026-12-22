#!/usr/bin/env python3
"""Recover expanded/full text for Appendix H linked notices (R7) and short (<100 char) Stage-2 records (R12).

Reuses collision-guarded helpers from text_recovery.py; reads OPENALEX_API_KEY from env if set.
"""

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import text_recovery as tr


def reconstruct_abs(inv_idx) -> str:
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


def fetch_oa_by_dois(dois: list[str], api_key: str) -> dict[str, dict]:
    out = {}
    if not api_key or not dois:
        return out
    uniq = sorted(set(tr.norm_doi(d) for d in dois if d and tr.norm_doi(d)))
    cache_dir = os.path.join(BASE, "data", "cache", "openalex_exp_rec")
    os.makedirs(cache_dir, exist_ok=True)
    for i in range(0, len(uniq), 40):
        batch = uniq[i : i + 40]
        cpath = os.path.join(cache_dir, f"rec_b{i // 40:02d}.json")
        if os.path.exists(cpath):
            data = json.load(open(cpath, encoding="utf-8"))
        else:
            flt = "doi:" + "|".join(f"https://doi.org/{d}" for d in batch)
            params = {
                "filter": flt,
                "per-page": "100",
                "select": "doi,title,ids,abstract_inverted_index",
                "api_key": api_key,
            }
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
            try:
                req = urllib.request.Request(url, headers=tr.HEADERS)
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = r.read().decode("utf-8", errors="replace")
                with open(cpath, "w", encoding="utf-8") as f:
                    f.write(raw)
                data = json.loads(raw)
                time.sleep(0.15)
            except Exception as e:
                print(f"  OA rec err b{i // 40}: {type(e).__name__}", flush=True)
                continue
        for w in data.get("results") or []:
            d = tr.norm_doi(w.get("doi"))
            txt = reconstruct_abs(w.get("abstract_inverted_index"))
            if d and txt:
                out[d] = {"text": txt, "has_title": bool((w.get("title") or "").strip())}
    return out


def main():
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    s2_recs = [json.loads(l) for l in open(os.path.join(BASE, "data", "exp_stage2_records.jsonl"), encoding="utf-8") if l.strip()]

    targets = []
    for r in s2_recs:
        linked = tr.is_linked_notice(r)
        short = len((r.get("candidate_text") or "").strip()) < 100
        if linked or short:
            targets.append((r, linked))
    print(f"Appendix H Stage-2 recovery targets: {len(targets)}/{len(s2_recs)} (linked={sum(l for _, l in targets)})", flush=True)

    dois = [r["candidate_doi"] for r, _ in targets if r.get("candidate_doi")]
    oa_map = fetch_oa_by_dois(dois, api_key)
    pm_map = tr.fetch_pubmed_batch_by_doi(dois, allow_live=True)
    pmc_id_map = tr.fetch_pmc_idconv_batch(dois)
    s2_cache = tr.load_cached_s2_papers()

    recovered = []
    by_src = {}
    collisions_skipped = 0
    linked_total = sum(1 for _, l in targets if l)
    linked_rec = 0

    for r, linked in targets:
        orig_txt = (r.get("candidate_text") or "").strip()
        best_txt, best_src = orig_txt, "original"
        doi = tr.norm_doi(r.get("candidate_doi"))
        ct = r.get("candidate_title") or ""
        st = r.get("study_title") or ""

        if doi and doi in oa_map:
            ot = oa_map[doi]["text"]
            if len(ot) > len(best_txt):
                if oa_map[doi]["has_title"] or tr.has_lexical_overlap(ct, st, ot):
                    best_txt, best_src = ot, "openalex"
                else:
                    collisions_skipped += 1

        if doi and doi in pm_map:
            pt = (pm_map[doi].get("text") or "").strip()
            if len(pt) > len(best_txt):
                best_txt, best_src = pt, "pubmed"

        pmcid = r.get("candidate_pmcid") or (pm_map.get(doi, {}).get("pmcid") if doi else None) or (pmc_id_map.get(doi) if doi else None)
        if pmcid and (linked or len(best_txt) < 100):
            ft = tr.fetch_pmc_text(pmcid)
            if ft and len(ft) > len(best_txt):
                best_txt, best_src = ft[:2500], "pmc_xml"

        if doi and doi in s2_cache:
            stxt = (s2_cache[doi].get("abstract") or "").strip()
            if len(stxt) > len(best_txt):
                best_txt, best_src = stxt, "semanticscholar_cache"

        if doi and len(best_txt) < 100:
            pdf_txt = tr.fetch_unpaywall_pdf_text(doi)
            if pdf_txt and len(pdf_txt) > len(best_txt):
                best_txt, best_src = pdf_txt[:2500], "unpaywall_pdf"

        if best_src != "original" and len(best_txt) >= max(40, len(orig_txt) + 30):
            rec = dict(r)
            rec["candidate_text_orig"] = orig_txt
            rec["candidate_text"] = best_txt
            rec["recovery_source"] = best_src
            rec["is_linked_notice"] = linked
            recovered.append(rec)
            by_src[best_src] = by_src.get(best_src, 0) + 1
            if linked:
                linked_rec += 1

    out_path = os.path.join(BASE, "data", "exp_stage2_recovered.jsonl")
    with open(out_path, "w", encoding="utf-8") as f:
        for rec in recovered:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    stats = {
        "stage2_total": len(s2_recs),
        "inspected": len(targets),
        "linked_notices_total": linked_total,
        "linked_notices_recovered": linked_rec,
        "total_recovered": len(recovered),
        "by_source": by_src,
        "collisions_skipped": collisions_skipped,
    }
    with open(os.path.join(BASE, "data", "exp_text_recovery_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2), flush=True)


if __name__ == "__main__":
    main()
