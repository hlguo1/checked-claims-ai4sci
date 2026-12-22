#!/usr/bin/env python3
"""Build the Appendix H independent set in newer works (clarified in-scope)
WITHOUT using the verdict check's 6 routes:
  1. Crossref Nature Communications listings (issn:2041-1723, from 2016-01-01)
  2. Crossref 5-journal listings (from 2024-01-01)
  3. Semantic Scholar dispute-sentence screen (data/exp_s2_dispute_contexts.jsonl.gz)
"""

import argparse
import gzip
import json
import os
import random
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

CR_CACHE = os.path.join(BASE, "data", "cache", "crossref_exp_indep")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}


def norm_doi(d):
    return tr.norm_doi(d)


def norm_t(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def load_jsonl(path: str) -> list[dict]:
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def load_map(path: str) -> dict[str, dict]:
    return {r["id"]: r for r in load_jsonl(path)}


def cr_query_all(tag: str, params: dict, max_rows: int = 1200) -> list[dict]:
    os.makedirs(CR_CACHE, exist_ok=True)
    cp = os.path.join(CR_CACHE, f"{tag}.json")
    if os.path.exists(cp):
        return json.load(open(cp, encoding="utf-8"))
    items = []
    offset = 0
    rows = 200
    while offset < max_rows:
        p = dict(params)
        p["rows"] = str(rows)
        p["offset"] = str(offset)
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode(p)
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=35) as r:
                d = json.loads(r.read().decode("utf-8"))
            batch = (d.get("message") or {}).get("items") or []
            tot = (d.get("message") or {}).get("total-results") or 0
            items.extend(batch)
            offset += len(batch)
            if not batch or offset >= tot or len(batch) < rows:
                break
            time.sleep(0.15)
        except Exception as e:
            print(f"  CR exp indep err {tag} offset={offset}: {type(e).__name__}", flush=True)
            break
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(items, f)
    return items


def extract_year(it: dict):
    for k in ("published-print", "published-online", "issued", "created"):
        dp = (it.get(k) or {}).get("date-parts")
        if dp and dp[0]:
            return dp[0][0]
    return None


def get_clarified_in_scope():
    exp = load_jsonl(os.path.join(BASE, "data", "expansion_works.jsonl"))
    out = []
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
                out.append(w)
    return out


def prepare_citscreen_or_direct(screen_threshold: int = 450):
    in_scope = get_clarified_in_scope()
    by_id = {w["id"]: w for w in in_scope}
    disp_path = os.path.join(BASE, "data", "exp_s2_dispute_contexts.jsonl.gz")
    rows = []
    if os.path.exists(disp_path):
        for r in load_jsonl(disp_path):
            if r["study_id"] in by_id:
                rows.append(r)
    print(f"Clarified in-scope S2 dispute-context hits: {len(rows)}", flush=True)
    if len(rows) > screen_threshold:
        rng = random.Random(20261229)
        indexed = []
        for idx, r in enumerate(rows, 1):
            w = by_id[r["study_id"]]
            indexed.append({
                "id": f"ECS_{idx:05d}",
                "study_id": r["study_id"],
                "study_title": w.get("title_clean") or w.get("title") or "",
                "citing_title": r.get("citing_title") or "",
                "citing_venue": r.get("citing_venue") or "",
                "citing_year": r.get("citing_year"),
                "dispute_contexts": " | ".join(r.get("dispute_contexts") or [])[:800],
            })
        raw_map_path = os.path.join(BASE, "data", "exp_citscreen_items.jsonl.gz")
        with gzip.open(raw_map_path, "wt", encoding="utf-8") as f:
            for item, orig in zip(indexed, rows):
                rec = dict(orig)
                rec["cs_id"] = item["id"]
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        rng.shuffle(indexed)
        pkt_dir = os.path.join(BASE, "data", "packets")
        os.makedirs(pkt_dir, exist_ok=True)
        for i in range(0, len(indexed), 250):
            chunk = indexed[i : i + 250]
            p = os.path.join(pkt_dir, f"exp_citscreen_{i // 250:02d}.jsonl")
            with open(p, "w", encoding="utf-8") as f:
                for it in chunk:
                    f.write(json.dumps(it, ensure_ascii=False) + "\n")
            print(f"  wrote {os.path.basename(p)}: {len(chunk)} items", flush=True)
        print("NEED_CITSCREEN=1")
    else:
        print("NEED_CITSCREEN=0")


def build_final_indep():
    in_scope = get_clarified_in_scope()
    by_id = {w["id"]: w for w in in_scope}
    by_venue = {}
    for w in in_scope:
        by_venue.setdefault(w["venue"], []).append(w)

    found = {}

    def add_hit(w: dict, cdoi, ctitle, ctext, cvenue, cyr, src_route):
        if cdoi and cdoi == norm_doi(w.get("doi")):
            return
        dk = f"doi:{cdoi}" if cdoi else f"title:{norm_t(ctitle)[:90]}"
        key = (w["id"], dk)
        if key not in found:
            found[key] = {
                "study_id": w["id"],
                "source_group": w["source_group"],
                "study_doi": w.get("doi"),
                "study_title": w.get("title_clean") or w.get("title") or "",
                "study_abstract": (w.get("abstract") or "")[:900],
                "candidate_doi": cdoi,
                "candidate_title": ctitle,
                "candidate_text": ctext,
                "candidate_venue": cvenue,
                "candidate_year": cyr,
                "indep_routes": [src_route],
            }
        else:
            if src_route not in found[key]["indep_routes"]:
                found[key]["indep_routes"].append(src_route)
            if len(ctext or "") > len(found[key]["candidate_text"] or ""):
                found[key]["candidate_text"] = ctext

    def match_cr_items(items: list[dict], venue_filter: str, route_tag: str):
        cands_v = by_venue.get(venue_filter, [])
        doi_set = {norm_doi(w["doi"]): w for w in cands_v if w.get("doi")}
        matched = 0
        for it in items:
            cdoi = norm_doi(it.get("DOI"))
            ctitle = ((it.get("title") or [""])[0] or "").strip()
            if not ctitle:
                continue
            ctext = tr.strip_html(it.get("abstract") or "")
            cvenue = ((it.get("container-title") or [""])[0] or "").strip()
            cyr = extract_year(it)
            hit_s = set()
            for ref in it.get("reference") or []:
                rd = norm_doi(ref.get("DOI"))
                if rd and rd in doi_set:
                    hit_s.add(doi_set[rd]["id"])
            nt_c = norm_t(ctitle)
            for w in cands_v:
                nt_w = norm_t(w.get("title_clean") or w.get("title") or "")
                if len(nt_w) >= 24 and nt_w[:40] in nt_c:
                    hit_s.add(w["id"])
            for sid in hit_s:
                add_hit(by_id[sid], cdoi, ctitle, ctext, cvenue, cyr, route_tag)
                matched += 1
        print(f"  {route_tag}: scanned {len(items)} -> {matched} matched", flush=True)

    # Nature Communications (2016+)
    for qw in ("Matters Arising", "Author Correction", "Publisher Correction", "Retraction"):
        items = cr_query_all(
            f"ncomms_{qw.lower().replace(' ', '_')}",
            {"filter": "issn:2041-1723,from-pub-date:2016-01-01", "query.title": qw, "select": "DOI,title,abstract,container-title,issued,reference"},
            1200,
        )
        match_cr_items(items, "Nature Communications", f"indep_ncomms_{qw.lower().replace(' ', '_')}")

    # Five journals (2024+)
    five_specs = [
        ("Nature", "1476-4687", ("Author Correction", "Publisher Correction", "Matters Arising", "Retraction")),
        ("Science", "0036-8075", ("Comment on", "Erratum", "Retraction")),
        ("PNAS", "0027-8424", ("Correction", "Reply", "Retraction", "Letter")),
        ("Cell", "0092-8674", ("Correction", "Erratum", "Retraction")),
        ("Science Advances", "2375-2548", ("Correction", "Erratum", "Retraction")),
    ]
    for vname, issn, qws in five_specs:
        for qw in qws:
            items = cr_query_all(
                f"f2425_{vname.lower().replace(' ', '_')}_{qw.lower().replace(' ', '_')}",
                {"filter": f"issn:{issn},from-pub-date:2024-01-01", "query.title": qw, "select": "DOI,title,abstract,container-title,issued,reference"},
                600,
            )
            match_cr_items(items, vname, f"indep_{vname.lower().replace(' ', '_')}_{qw.lower().replace(' ', '_')}")

    # S2 dispute contexts (either screened or direct)
    cs_map_path = os.path.join(BASE, "data", "exp_citscreen_items.jsonl.gz")
    cs_a_path = os.path.join(BASE, "data", "labels", "exp_citscreen_coder_a.jsonl")
    cs_b_path = os.path.join(BASE, "data", "labels", "exp_citscreen_coder_b.jsonl")
    disp_screened_in = 0
    disp_total_raw = 0
    if os.path.exists(cs_map_path) and os.path.exists(cs_a_path) and os.path.exists(cs_b_path):
        cs_items = load_jsonl(cs_map_path)
        csa = load_map(cs_a_path)
        csb = load_map(cs_b_path)
        disp_total_raw = len(cs_items)
        for r in cs_items:
            cid = r["cs_id"]
            if csa.get(cid, {}).get("pass_screen") or csb.get(cid, {}).get("pass_screen"):
                disp_screened_in += 1
                w = by_id[r["study_id"]]
                ctx_txt = " | ".join(r.get("dispute_contexts") or [])[:900]
                abs_txt = (r.get("citing_abstract") or "")[:500]
                combined = f"DISPUTE CONTEXTS: {ctx_txt}" + (f" || ABSTRACT: {abs_txt}" if abs_txt else "")
                add_hit(w, norm_doi(r.get("citing_doi")), r.get("citing_title") or "", combined, r.get("citing_venue") or "", r.get("citing_year"), "indep_s2_context")
    else:
        disp_path = os.path.join(BASE, "data", "exp_s2_dispute_contexts.jsonl.gz")
        if os.path.exists(disp_path):
            for r in load_jsonl(disp_path):
                if r["study_id"] not in by_id:
                    continue
                disp_total_raw += 1
                disp_screened_in += 1
                w = by_id[r["study_id"]]
                ctx_txt = " | ".join(r.get("dispute_contexts") or [])[:900]
                abs_txt = (r.get("citing_abstract") or "")[:500]
                combined = f"DISPUTE CONTEXTS: {ctx_txt}" + (f" || ABSTRACT: {abs_txt}" if abs_txt else "")
                add_hit(w, norm_doi(r.get("citing_doi")), r.get("citing_title") or "", combined, r.get("citing_venue") or "", r.get("citing_year"), "indep_s2_context")

    # Enrich short Crossref notices cleanly (PubMed + PMC XML + Unpaywall, zero collisions)
    cr_rows = [r for r in found.values() if r["indep_routes"] != ["indep_s2_context"] and r.get("candidate_doi") and len((r.get("candidate_text") or "").strip()) < 100]
    if cr_rows:
        cdois = [r["candidate_doi"] for r in cr_rows]
        pm_map = tr.fetch_pubmed_batch_by_doi(cdois, allow_live=True)
        pmc_map = tr.fetch_pmc_idconv_batch(cdois)
        enr_n = 0
        for r in cr_rows:
            d = r["candidate_doi"]
            orig = (r.get("candidate_text") or "").strip()
            best_t, best_s = orig, None
            if d in pm_map and len((pm_map[d].get("text") or "").strip()) > len(best_t):
                best_t, best_s = pm_map[d]["text"].strip(), "pubmed"
            pmcid = (pm_map.get(d, {}).get("pmcid")) or pmc_map.get(d)
            if pmcid and len(best_t) < 200:
                ft = tr.fetch_pmc_text(pmcid)
                if ft and len(ft) > len(best_t):
                    best_t, best_s = ft[:2500], "pmc_xml"
            if len(best_t) < 100:
                pdf_t = tr.fetch_unpaywall_pdf_text(d)
                if pdf_t and len(pdf_t) > len(best_t):
                    best_t, best_s = pdf_t[:2500], "unpaywall_pdf"
            if best_s:
                r["candidate_text_orig"] = orig
                r["candidate_text"] = best_t
                r["enrichment_source"] = best_s
                enr_n += 1
        print(f"Enriched {enr_n}/{len(cr_rows)} short Crossref independent-set notices", flush=True)

    out = []
    for idx, rec in enumerate(found.values(), 1):
        rec["id"] = f"EIND_{idx:04d}"
        out.append(rec)
    out_path = os.path.join(BASE, "data", "exp_independent_set_raw.jsonl")
    with open(out_path, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats = {
        "total_pairs": len(out),
        "dispute_hits_raw_in_scope": disp_total_raw,
        "dispute_hits_kept": disp_screened_in,
        "crossref_only_pairs": sum(1 for r in out if r["indep_routes"] != ["indep_s2_context"]),
        "by_group": {g: sum(r["source_group"] == g for r in out) for g in ("2024_25", "ncomms")},
    }
    with open(os.path.join(BASE, "data", "exp_indep_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["prep_citscreen", "build"])
    args = ap.parse_args()
    if args.mode == "prep_citscreen":
        prepare_citscreen_or_direct()
    else:
        build_final_indep()


if __name__ == "__main__":
    main()
