#!/usr/bin/env python3
"""Appendix H extension analysis (secondary): 2024-2025 five journals + Nature Communications 2016-2025.

Pure Python 3 standard library. Called from code/analyze.py and writes summary['expansion'].
"""

from collections import Counter
import datetime
import gzip
import json
import math
import os
import random
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import stats_lib as sl

CUTOFF_DATE = datetime.date(2026, 12, 21)
COUNTING_LABELS = {"correction", "critique"}
RETEST_LABELS = {"retest_agree", "retest_disagree", "retest_mixed"}


def load_json(path: str, default=None):
    if not os.path.exists(path):
        return {} if default is None else default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def load_map(path: str, key: str = "id") -> dict[str, dict]:
    return {r[key]: r for r in load_jsonl(path)}


def parse_date(s: str | None, fallback_year: int | None = None) -> datetime.date:
    if s:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s))
        if m:
            try:
                return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                pass
        m = re.match(r"(\d{4})", str(s))
        if m:
            return datetime.date(int(m.group(1)), 7, 1)
    if fallback_year:
        return datetime.date(int(fallback_year), 7, 1)
    return datetime.date(2022, 7, 1)


def exposure_years(pub_date: str | None, year: int | None) -> float:
    d = parse_date(pub_date, year)
    return max(0.5, (CUTOFF_DATE - d).days / 365.25)


def norm_doi(d):
    if not d:
        return None
    s = str(d).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(pfx):
            s = s[len(pfx):]
    return s.strip() or None


def rule_r2_arm(ca, cb) -> str:
    if ca == 2 and cb == 2:
        return "high"
    if ca == 0 and cb == 0:
        return "low"
    return "middle"


def rule_r3_primary(va: str, vb: str) -> str | None:
    if va in COUNTING_LABELS and vb in COUNTING_LABELS:
        return "correction" if (va == "correction" and vb == "correction") else "critique"
    return None


def rule_r4_lenient(va: str, vb: str) -> str | None:
    if va in COUNTING_LABELS or vb in COUNTING_LABELS:
        return "critique" if (va == "critique" or vb == "critique") else "correction"
    return None


def era_3(year: int | None) -> str:
    y = year or 2020
    if y <= 2019:
        return "2016-2019"
    if y <= 2023:
        return "2020-2023"
    return "2024-2025"


def venue_group(venue: str) -> str:
    if venue in ("Nature", "Science", "Cell"):
        return "NSC"
    if venue == "Nature Communications":
        return "NC"
    return "PSA"


def wdict(x: int, n: int) -> dict:
    p, l, u = sl.wilson_ci(x, n)
    return {"x": x, "n": n, "pct": 100.0 * p, "lo_pct": 100.0 * l, "hi_pct": 100.0 * u}


def mh_contrast(studies: list[dict], carriers: set[str], arm_key: str = "arm", strata_mode: str = "9") -> dict:
    hi_s = [s for s in studies if s[arm_key] == "high"]
    lo_s = [s for s in studies if s[arm_key] == "low"]
    mid_s = [s for s in studies if s[arm_key] == "middle"]
    xh = sum(s["id"] in carriers for s in hi_s)
    xl = sum(s["id"] in carriers for s in lo_s)
    xm = sum(s["id"] in carriers for s in mid_s)
    rd, rd_lo, rd_hi = sl.newcombe_rd_ci(xh, len(hi_s), xl, len(lo_s))
    fisher_p = sl.fisher_exact_two_sided(xh, len(hi_s), xl, len(lo_s))

    eras = ("2016-2019", "2020-2023", "2024-2025")
    vgs = ("NSC", "PSA", "NC") if strata_mode == "9" else ("NSC", "PSA")
    strata = []
    strata_dict = {}
    for e in eras:
        for vg in vgs:
            sh = [s for s in hi_s if s["era3"] == e and s["vgroup"] == vg]
            sl_ = [s for s in lo_s if s["era3"] == e and s["vgroup"] == vg]
            if not sh and not sl_:
                continue
            a = sum(s["id"] in carriers for s in sh)
            b = len(sh) - a
            c = sum(s["id"] in carriers for s in sl_)
            d = len(sl_) - c
            strata.append((a, b, c, d))
            strata_dict[f"{e}_{vg}"] = [a, b, c, d]
    mh_or, mh_lo, mh_hi = sl.mantel_haenszel_or(strata) if strata else (None, None, None)

    th = sum(s["exposure"] for s in hi_s)
    tl = sum(s["exposure"] for s in lo_s)
    rr, rr_lo, rr_hi = sl.exact_rate_ratio_ci(xh, th, xl, tl)
    return {
        "n_total": len(studies),
        "high": {**wdict(xh, len(hi_s)), "exposure_yr": th, "rate_100sy": 100.0 * xh / th if th else 0.0},
        "low": {**wdict(xl, len(lo_s)), "exposure_yr": tl, "rate_100sy": 100.0 * xl / tl if tl else 0.0},
        "middle": {"x": xm, "n": len(mid_s)},
        "risk_diff_pct": {"pt": 100.0 * rd, "lo": 100.0 * rd_lo, "hi": 100.0 * rd_hi},
        "fisher_p": fisher_p,
        "mh_or": {"or": mh_or, "lo": mh_lo, "hi": mh_hi, "n_strata": len(strata), "strata": strata_dict},
        "rate_ratio": {"rr": rr, "lo": rr_lo, "hi": rr_hi},
    }


def logistic_combined(studies: list[dict], carriers: set[str]) -> dict:
    sub = [s for s in studies if s["arm"] in ("high", "low")]
    X, y = [], []
    for s in sub:
        arm_hi = 1.0 if s["arm"] == "high" else 0.0
        yr_c = float((s["publication_year"] or 2020) - 2020)
        cpy = float(s.get("cited_by_count") or 0) / max(0.5, s["exposure"])
        lcpy = math.log(1.0 + cpy)
        is_psa = 1.0 if s["vgroup"] == "PSA" else 0.0
        is_nc = 1.0 if s["vgroup"] == "NC" else 0.0
        lexp = math.log(max(0.5, s["exposure"]))
        X.append([1.0, arm_hi, yr_c, lcpy, is_psa, is_nc, lexp])
        y.append(1 if s["id"] in carriers else 0)
    ev_hi = sum(yi for xi, yi in zip(X, y) if xi[1] == 1.0)
    ev_lo = sum(yi for xi, yi in zip(X, y) if xi[1] == 0.0)
    if ev_hi == 0 or ev_lo == 0 or sum(y) < 2:
        return {"or": None, "lo": None, "hi": None, "n": len(y), "events": sum(y), "converged": False}
    fit = sl.irls_logistic(X, y)
    b, se = fit["beta"][1], fit["se"][1]
    if not fit["converged"] or math.isnan(se) or abs(b) >= 10 or se >= 10:
        return {"or": None, "lo": None, "hi": None, "n": fit["n"], "events": fit["events"], "converged": fit["converged"]}
    return {
        "or": math.exp(b),
        "lo": math.exp(b - sl.Z95 * se),
        "hi": math.exp(b + sl.Z95 * se),
        "n": fit["n"],
        "events": fit["events"],
        "converged": fit["converged"],
    }


def cluster_bootstrap_rd(papers_by_study: dict[str, list[tuple[bool, bool]]], arm_map: dict[str, str], mode: str, seed: int = 7, n_boot: int = 4000) -> dict:
    hi_ids = [sid for sid, ps in papers_by_study.items() if ps and arm_map.get(sid) == "high"]
    lo_ids = [sid for sid, ps in papers_by_study.items() if ps and arm_map.get(sid) == "low"]

    def _stats(ids):
        hits = tot = 0
        for sid in ids:
            for a, b in papers_by_study[sid]:
                tot += 1
                if (a and b) if mode == "primary" else (a or b):
                    hits += 1
        return hits, tot

    hi_h, hi_t = _stats(hi_ids)
    lo_h, lo_t = _stats(lo_ids)
    pt = (hi_h / hi_t - lo_h / lo_t) if (hi_t and lo_t) else 0.0
    rng = random.Random(seed)
    diffs = []
    if hi_ids and lo_ids:
        hi_pairs = [
            (sum((a and b) if mode == "primary" else (a or b) for a, b in papers_by_study[s]), len(papers_by_study[s]))
            for s in hi_ids
        ]
        lo_pairs = [
            (sum((a and b) if mode == "primary" else (a or b) for a, b in papers_by_study[s]), len(papers_by_study[s]))
            for s in lo_ids
        ]
        nh, nl = len(hi_pairs), len(lo_pairs)
        for _ in range(n_boot):
            sh = th = 0
            for _ in range(nh):
                h, t = hi_pairs[rng.randrange(nh)]
                sh += h
                th += t
            sl_ = tl = 0
            for _ in range(nl):
                h, t = lo_pairs[rng.randrange(nl)]
                sl_ += h
                tl += t
            diffs.append((sh / th if th else 0.0) - (sl_ / tl if tl else 0.0))
    return {
        "high": {"hits": hi_h, "papers": hi_t, "pct": 100.0 * hi_h / hi_t if hi_t else 0.0, "studies": len(hi_ids)},
        "low": {"hits": lo_h, "papers": lo_t, "pct": 100.0 * lo_h / lo_t if lo_t else 0.0, "studies": len(lo_ids)},
        "rd_pct": 100.0 * pt,
        "rd_lo_pct": 100.0 * sl.quantile(diffs, 0.025) if diffs else 0.0,
        "rd_hi_pct": 100.0 * sl.quantile(diffs, 0.975) if diffs else 0.0,
    }


def compute_expansion(primary_summary: dict) -> dict:
    exp_meta_path = os.path.join(BASE, "data", "expansion_meta.json")
    if not os.path.exists(exp_meta_path):
        return {"available": False}

    exp_meta = load_json(exp_meta_path)
    exp_works = load_jsonl(os.path.join(BASE, "data", "expansion_works.jsonl"))
    frame_works = load_jsonl(os.path.join(BASE, "data", "frame_works.jsonl"))

    # 2016-2023 design + AI-hardware labels
    da16 = load_map(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))
    db16 = load_map(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))
    ha16 = load_map(os.path.join(BASE, "data", "labels", "hw_2016_23_coder_a.jsonl"))
    hb16 = load_map(os.path.join(BASE, "data", "labels", "hw_2016_23_coder_b.jsonl"))

    # Newer works design + AI-hardware labels
    da_new, db_new, ha_new, hb_new = {}, {}, {}, {}
    for g in ("2024_25", "ncomms"):
        da_new.update(load_map(os.path.join(BASE, "data", "labels", f"exp_design_{g}_coder_a.jsonl")))
        db_new.update(load_map(os.path.join(BASE, "data", "labels", f"exp_design_{g}_coder_b.jsonl")))
        ha_new.update(load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{g}_coder_a.jsonl")))
        hb_new.update(load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{g}_coder_b.jsonl")))

    # Primary carriers (2016-2023)
    cands16 = load_jsonl(os.path.join(BASE, "data", "verdict_candidates.jsonl"))
    api16_a = load_map(os.path.join(BASE, "data", "labels", "stage2_api_coder_a.jsonl"))
    api16_b = load_map(os.path.join(BASE, "data", "labels", "stage2_api_coder_b.jsonl"))
    rec16_a = load_map(os.path.join(BASE, "data", "labels", "stage2_rec_coder_a.jsonl"))
    rec16_b = load_map(os.path.join(BASE, "data", "labels", "stage2_rec_coder_b.jsonl"))
    recm16 = load_map(os.path.join(BASE, "data", "stage2_recovered.jsonl"))

    c16_r7_p, c16_r7_l, c16_r12_p = set(), set(), set()
    for c in cands16:
        if c["study_corpus"] != "frame":
            continue
        cid, sid = c["id"], c["study_id"]
        if cid not in api16_a or cid not in api16_b:
            continue
        is_l = bool(cid in recm16 and recm16[cid].get("is_linked_notice"))
        va7 = rec16_a[cid]["verdict"] if (is_l and cid in rec16_a) else api16_a[cid]["verdict"]
        vb7 = rec16_b[cid]["verdict"] if (is_l and cid in rec16_b) else api16_b[cid]["verdict"]
        va12 = rec16_a[cid]["verdict"] if cid in rec16_a else api16_a[cid]["verdict"]
        vb12 = rec16_b[cid]["verdict"] if cid in rec16_b else api16_b[cid]["verdict"]
        if rule_r3_primary(va7, vb7):
            c16_r7_p.add(sid)
        if rule_r4_lenient(va7, vb7):
            c16_r7_l.add(sid)
        if rule_r3_primary(va12, vb12):
            c16_r12_p.add(sid)

    # Indep 2016-2023 adverse studies
    ind16_studies = {d["study_id"] for d in primary_summary["recall"]["indep_details"]}

    # Newer verdict check & labels
    exp_cands = load_jsonl(os.path.join(BASE, "data", "exp_verdict_candidates.jsonl"))
    exp_s1_a = load_map(os.path.join(BASE, "data", "labels", "exp_stage1_coder_a.jsonl"))
    exp_s1_b = load_map(os.path.join(BASE, "data", "labels", "exp_stage1_coder_b.jsonl"))
    exp_api_a = load_map(os.path.join(BASE, "data", "labels", "exp_stage2_api_coder_a.jsonl"))
    exp_api_b = load_map(os.path.join(BASE, "data", "labels", "exp_stage2_api_coder_b.jsonl"))
    exp_rec_a = load_map(os.path.join(BASE, "data", "labels", "exp_stage2_rec_coder_a.jsonl"))
    exp_rec_b = load_map(os.path.join(BASE, "data", "labels", "exp_stage2_rec_coder_b.jsonl"))
    exp_recm = load_map(os.path.join(BASE, "data", "exp_stage2_recovered.jsonl"))
    exp_rec_stats = load_json(os.path.join(BASE, "data", "exp_text_recovery_stats.json"))
    exp_cal = load_json(os.path.join(BASE, "data", "exp_calibration_scores.json"))
    exp_pp = load_json(os.path.join(BASE, "data", "exp_pubpeer_counts.json"))
    exp_rw = load_json(os.path.join(BASE, "data", "exp_rw_all_hits.json"), {"rw_rows": 0, "hits": []})

    cnew_api_p, cnew_api_l = set(), set()
    cnew_r7_p, cnew_r7_l, cnew_r12_p, cnew_r12_l = set(), set(), set(), set()
    cnew_r7_rec_p, cnew_r7_rec_l = 0, 0
    cnew_changes_r7, cnew_changes_r12 = 0, 0
    cnew_details = []

    for c in exp_cands:
        cid, sid = c["id"], c["study_id"]
        if cid not in exp_api_a or cid not in exp_api_b:
            continue
        is_l = bool(cid in exp_recm and exp_recm[cid].get("is_linked_notice"))
        va_api, vb_api = exp_api_a[cid]["verdict"], exp_api_b[cid]["verdict"]
        va7 = exp_rec_a[cid]["verdict"] if (is_l and cid in exp_rec_a) else va_api
        vb7 = exp_rec_b[cid]["verdict"] if (is_l and cid in exp_rec_b) else vb_api
        va12 = exp_rec_a[cid]["verdict"] if cid in exp_rec_a else va_api
        vb12 = exp_rec_b[cid]["verdict"] if cid in exp_rec_b else vb_api
        pa, la_ = rule_r3_primary(va_api, vb_api), rule_r4_lenient(va_api, vb_api)
        p7, l7 = rule_r3_primary(va7, vb7), rule_r4_lenient(va7, vb7)
        p12, l12 = rule_r3_primary(va12, vb12), rule_r4_lenient(va12, vb12)
        if is_l and cid in exp_rec_a and (pa != p7 or la_ != l7):
            cnew_changes_r7 += 1
        if cid in exp_rec_a and (pa != p12 or la_ != l12):
            cnew_changes_r12 += 1
        if pa:
            cnew_api_p.add(sid)
        if la_:
            cnew_api_l.add(sid)
        if p7:
            cnew_r7_p.add(sid)
        if l7:
            cnew_r7_l.add(sid)
        if p12:
            cnew_r12_p.add(sid)
        if l12:
            cnew_r12_l.add(sid)
        if p7 or l7 or p12 or l12:
            cnew_details.append({
                "cand_id": cid, "study_id": sid, "source_group": c["source_group"],
                "in_scope_clarified_both": c["in_scope_clarified_both"],
                "in_scope_rubric_both": c["in_scope_rubric_both"],
                "route": c["route"], "candidate_doi": c.get("candidate_doi"),
                "candidate_title": c.get("candidate_title"),
                "api_a": va_api, "api_b": vb_api, "r7_a": va7, "r7_b": vb7, "r12_a": va12, "r12_b": vb12,
                "primary_r7": p7, "lenient_r7": l7, "primary_r12": p12,
                "recovery_source": exp_recm[cid].get("recovery_source") if cid in exp_recm else None,
            })

    # Enrich 2016-2023 and newer works under both rubric-only and AI-hardware-clarified scope
    def _enrich_work(w, da_m, db_m, ha_m, hb_m, corpus_tag):
        wid = w["id"]
        a, b = da_m.get(wid, {}), db_m.get(wid, {})
        sa_r = a.get("scope") == "in"
        sb_r = b.get("scope") == "in"
        hwa = bool(ha_m.get(wid, {}).get("ai_hardware", False))
        hwb = bool(hb_m.get(wid, {}).get("ai_hardware", False))
        sa_c = sa_r and not hwa
        sb_c = sb_r and not hwb
        arm = rule_r2_arm(a.get("c2d"), b.get("c2d")) if (sa_r and sb_r) else (
            "high" if (a.get("c2d") == 2 or b.get("c2d") == 2) else ("low" if (a.get("c2d") == 0 or b.get("c2d") == 0) else "middle")
        )
        return {
            "id": wid, "corpus": corpus_tag, "split": w.get("split"),
            "venue": w.get("venue") or "", "vgroup": venue_group(w.get("venue") or ""),
            "publication_year": w.get("publication_year"),
            "era3": era_3(w.get("publication_year")),
            "exposure": exposure_years(w.get("publication_date"), w.get("publication_year")),
            "cited_by_count": w.get("cited_by_count") or 0,
            "doi": norm_doi(w.get("doi")),
            "auto_out": bool(w.get("auto_out_no_abstract")),
            "sa_rubric": sa_r, "sb_rubric": sb_r,
            "hw_a": hwa, "hw_b": hwb,
            "sa_clar": sa_c, "sb_clar": sb_c,
            "in_rubric_both": sa_r and sb_r,
            "in_clar_both": sa_c and sb_c,
            "in_clar_either": sa_c or sb_c,
            "in_rubric_either": sa_r or sb_r,
            "arm": arm,
        }

    w16 = [_enrich_work(w, da16, db16, ha16, hb16, "2016_23") for w in frame_works]
    w2425 = [_enrich_work(w, da_new, db_new, ha_new, hb_new, "2024_25") for w in exp_works if w["source_group"] == "2024_25"]
    wnc = [_enrich_work(w, da_new, db_new, ha_new, hb_new, "ncomms") for w in exp_works if w["source_group"] == "ncomms"]
    all_w = w16 + w2425 + wnc
    w_by_id = {w["id"]: w for w in all_w}

    # AI-hardware clarification summary stats
    def _hw_stats(ws, hw_a_m, hw_b_m):
        ids = [w["id"] for w in ws if w["id"] in hw_a_m and w["id"] in hw_b_m]
        ay = sum(bool(hw_a_m[i]["ai_hardware"]) for i in ids)
        by = sum(bool(hw_b_m[i]["ai_hardware"]) for i in ids)
        ag = sum(bool(hw_a_m[i]["ai_hardware"]) == bool(hw_b_m[i]["ai_hardware"]) for i in ids)
        rub_in = [w for w in ws if w["in_rubric_both"]]
        left_out = sum(not w["sa_clar"] and not w["sb_clar"] for w in rub_in)
        to_disp = sum(w["sa_clar"] != w["sb_clar"] for w in rub_in)
        rub_disp = [w for w in ws if w["sa_rubric"] != w["sb_rubric"]]
        disp_out = sum(not w["sa_clar"] and not w["sb_clar"] for w in rub_disp)
        return {
            "coded": len(ids), "coder_a_yes": ay, "coder_b_yes": by, "agree": ag,
            "rubric_in_both": len(rub_in),
            "clarified_in_both": sum(w["in_clar_both"] for w in ws),
            "left_to_out": left_out, "left_to_disputed": to_disp,
            "rubric_disputed": len(rub_disp), "disputed_became_out": disp_out,
        }

    hw_summary = {
        "2016_23": _hw_stats(w16, ha16, hb16),
        "2024_25": _hw_stats(w2425, ha_new, hb_new),
        "ncomms": _hw_stats(wnc, ha_new, hb_new),
    }
    hw_summary["2016_23"]["sample_rubric_in"] = sum(w["split"] == "sample" and w["in_rubric_both"] for w in w16)
    hw_summary["2016_23"]["sample_clar_in"] = sum(w["split"] == "sample" and w["in_clar_both"] for w in w16)
    hw_summary["2016_23"]["comp_rubric_in"] = sum(w["split"] == "completion" and w["in_rubric_both"] for w in w16)
    hw_summary["2016_23"]["comp_clar_in"] = sum(w["split"] == "completion" and w["in_clar_both"] for w in w16)

    # Scope / C2d kappa for newer sources (clarified and rubric-only)
    def _kappa_group(ws):
        coded = [w for w in ws if not w["auto_out"]]
        in_c = [w for w in ws if w["in_clar_both"]]
        return {
            "scope_clar_kappa": sl.cohens_kappa([w["sa_clar"] for w in coded], [w["sb_clar"] for w in coded]),
            "scope_rubric_kappa": sl.cohens_kappa([w["sa_rubric"] for w in coded], [w["sb_rubric"] for w in coded]),
            "c2d_clar_kappa": sl.cohens_kappa(
                [da_new[w["id"]]["c2d"] for w in in_c], [db_new[w["id"]]["c2d"] for w in in_c]
            ) if in_c else 0.0,
        }

    kappas_new = {"2024_25": _kappa_group(w2425), "ncomms": _kappa_group(wnc)}

    # Table 7: Flow in newer sources (clarified in-scope)
    def _table7_col(group: str, ws: list[dict]) -> dict:
        in_c_ids = {w["id"] for w in ws if w["in_clar_both"]}
        disp_c = sum(w["sa_clar"] != w["sb_clar"] for w in ws)
        in_c = [w for w in ws if w["in_clar_both"]]
        arms = {a: sum(w["arm"] == a for w in in_c) for a in ("high", "low", "middle")}
        cands_g = [c for c in exp_cands if c["source_group"] == group and c["study_id"] in in_c_ids]
        by_rt = dict(Counter(c["route"] for c in cands_g))
        s1_g = [c for c in cands_g if not c["direct_stage2"] and c["id"] in exp_s1_a and c["id"] in exp_s1_b]
        s1_pass = sum(bool(exp_s1_a[c["id"]]["pass_screen"] or exp_s1_b[c["id"]]["pass_screen"]) for c in s1_g)
        s2_g = [c for c in cands_g if c["id"] in exp_api_a and c["id"] in exp_api_b]
        cnt_both_r7 = cnt_either_r7 = cnt_both_api = cnt_either_api = 0
        short_rec = short_chg_r7 = short_chg_r12 = 0
        for c in s2_g:
            cid = c["id"]
            va_api, vb_api = exp_api_a[cid]["verdict"], exp_api_b[cid]["verdict"]
            is_l = bool(cid in exp_recm and exp_recm[cid].get("is_linked_notice"))
            va7 = exp_rec_a[cid]["verdict"] if (is_l and cid in exp_rec_a) else va_api
            vb7 = exp_rec_b[cid]["verdict"] if (is_l and cid in exp_rec_b) else vb_api
            va12 = exp_rec_a[cid]["verdict"] if cid in exp_rec_a else va_api
            vb12 = exp_rec_b[cid]["verdict"] if cid in exp_rec_b else vb_api
            if rule_r3_primary(va_api, vb_api):
                cnt_both_api += 1
            if rule_r4_lenient(va_api, vb_api):
                cnt_either_api += 1
            if rule_r3_primary(va7, vb7):
                cnt_both_r7 += 1
            if rule_r4_lenient(va7, vb7):
                cnt_either_r7 += 1
            if cid in exp_recm and cid in exp_rec_a:
                short_rec += 1
                if is_l and (rule_r3_primary(va_api, vb_api) != rule_r3_primary(va7, vb7) or rule_r4_lenient(va_api, vb_api) != rule_r4_lenient(va7, vb7)):
                    short_chg_r7 += 1
                if rule_r3_primary(va_api, vb_api) != rule_r3_primary(va12, vb12) or rule_r4_lenient(va_api, vb_api) != rule_r4_lenient(va12, vb12):
                    short_chg_r12 += 1
        pp_n = sum(1 for w in in_c if w["doi"] and exp_pp.get(w["doi"], {}).get("total_comments", 0) > 0)
        rw_n = sum(1 for h in exp_rw.get("hits", []) if h["id"] in in_c_ids)
        return {
            "works": len(ws),
            "auto_out": sum(w["auto_out"] for w in ws),
            "clarified_in_scope": len(in_c),
            "scope_disputed": disp_c,
            "arms": arms,
            "mean_exposure_yr": statistics.mean(w["exposure"] for w in in_c) if in_c else 0.0,
            "candidates": len(cands_g),
            "by_route": by_rt,
            "stage1_screened": len(s1_g),
            "stage1_passed_either": s1_pass,
            "stage2_judged": len(s2_g),
            "counting_records_api_both": cnt_both_api,
            "counting_records_api_either": cnt_either_api,
            "counting_records_r7_both": cnt_both_r7,
            "counting_records_r7_either": cnt_either_r7,
            "short_or_linked_recovered": short_rec,
            "labels_changed_r7": short_chg_r7,
            "labels_changed_r12": short_chg_r12,
            "cal_stage1": exp_cal.get(f"stage1_{group}"),
            "cal_stage2": exp_cal.get(f"stage2_{group}"),
            "pubpeer_threads": pp_n,
            "retraction_watch_matches": rw_n,
        }

    table7 = {
        "2024_25": _table7_col("2024_25", w2425),
        "ncomms": _table7_col("ncomms", wnc),
    }

    # Independent set in newer works
    eind_raw = load_jsonl(os.path.join(BASE, "data", "exp_independent_set_raw.jsonl"))
    eind_a = load_map(os.path.join(BASE, "data", "labels", "exp_indep_coder_a.jsonl"))
    eind_b = load_map(os.path.join(BASE, "data", "labels", "exp_indep_coder_b.jsonl"))
    eind_stats_file = load_json(os.path.join(BASE, "data", "exp_indep_stats.json"))
    chk_by_s = {}
    for c in exp_cands:
        chk_by_s.setdefault(c["study_id"], []).append(c)

    eind_counted_studies = set()
    eind_found_studies = set()
    eind_counted_r7 = set()
    eind_counted_r12 = set()
    eind_details = []
    for r in eind_raw:
        rid = r["id"]
        if rid not in eind_a or rid not in eind_b:
            continue
        p = rule_r3_primary(eind_a[rid]["verdict"], eind_b[rid]["verdict"])
        if not p:
            continue
        sid = r["study_id"]
        rdoi = norm_doi(r.get("candidate_doi"))
        matched = any(
            (rdoi and norm_doi(c.get("candidate_doi")) == rdoi)
            or ((r.get("candidate_title") or "").lower()[:35] and (r.get("candidate_title") or "").lower()[:35] == (c.get("candidate_title") or "").lower()[:35])
            for c in chk_by_s.get(sid, [])
        )
        eind_counted_studies.add(sid)
        if matched or sid in cnew_r12_p or sid in cnew_r12_l:
            eind_found_studies.add(sid)
        if sid in cnew_r7_p:
            eind_counted_r7.add(sid)
        if sid in cnew_r12_p:
            eind_counted_r12.add(sid)
        eind_details.append({
            "id": rid, "study_id": sid, "source_group": r["source_group"],
            "arm": w_by_id[sid]["arm"] if sid in w_by_id else None,
            "candidate_doi": rdoi, "candidate_title": r.get("candidate_title"),
            "routes": r.get("indep_routes"), "label_a": eind_a[rid]["verdict"],
            "label_b": eind_b[rid]["verdict"], "primary": p,
            "study_counted_r7": sid in cnew_r7_p,
        })

    # Union carrier sets
    all_r7_p = c16_r7_p | cnew_r7_p
    all_r7_l = c16_r7_l | cnew_r7_l
    all_r12_p = c16_r12_p | cnew_r12_p
    all_ind = ind16_studies | eind_counted_studies
    all_r7_plus_ind = all_r7_p | all_ind

    # Combined-frame study subsets (Table 8 & Table 9)
    comb_clar = [w for w in all_w if w["in_clar_both"]]
    s16_sample_raw = [w for w in w16 if w["split"] == "sample" and w["in_rubric_both"]]
    s16_full_raw = [w for w in w16 if w["in_rubric_both"]]
    s16_full_clar = [w for w in w16 if w["in_clar_both"]]
    s_five_25_clar = [w for w in (w16 + w2425) if w["in_clar_both"]]
    s_nc_clar = [w for w in wnc if w["in_clar_both"]]
    s_2425_clar = [w for w in w2425 if w["in_clar_both"]]
    s_newer_clar = [w for w in (w2425 + wnc) if w["in_clar_both"]]
    s_excl_2425 = [w for w in (w16 + wnc) if w["in_clar_both"] and w["era3"] != "2024-2025"]
    s_comb_disp = [w for w in all_w if w["in_clar_either"]]
    s_comb_noclar = [w for w in all_w if w["in_rubric_both"]]

    table8_adverse = {
        "combined_primary_r7": mh_contrast(comb_clar, all_r7_p, strata_mode="9"),
        "combined_lenient_r7": mh_contrast(comb_clar, all_r7_l, strata_mode="9"),
        "combined_logistic_primary": logistic_combined(comb_clar, all_r7_p),
        "2024_25_primary_r7": mh_contrast(s_2425_clar, cnew_r7_p, strata_mode="9"),
        "ncomms_primary_r7": mh_contrast(s_nc_clar, cnew_r7_p, strata_mode="9"),
        "newer_primary_r7": mh_contrast(s_newer_clar, cnew_r7_p, strata_mode="9"),
    }

    table9 = {
        "combined_primary_r7": mh_contrast(comb_clar, all_r7_p, strata_mode="9"),
        "combined_lenient_r7": mh_contrast(comb_clar, all_r7_l, strata_mode="9"),
        "combined_after_recovery_r12": mh_contrast(comb_clar, all_r12_p, strata_mode="9"),
        "independent_set_added": mh_contrast(comb_clar, all_r7_plus_ind, strata_mode="9"),
        "2016_23_sample_main_text": mh_contrast(s16_sample_raw, c16_r7_p, strata_mode="4"),
        "2016_23_works_main_text_full": mh_contrast(s16_full_raw, c16_r7_p, strata_mode="4"),
        "2016_23_works_with_clarification": mh_contrast(s16_full_clar, c16_r7_p, strata_mode="4"),
        "five_journals_2016_25": mh_contrast(s_five_25_clar, all_r7_p, strata_mode="9"),
        "ncomms_alone": mh_contrast(s_nc_clar, cnew_r7_p, strata_mode="9"),
        "excluding_2024_25": mh_contrast(s_excl_2425, all_r7_p, strata_mode="9"),
        "scope_disputed_included": mh_contrast(s_comb_disp, all_r7_p, strata_mode="9"),
        "without_ai_hardware_clarification": mh_contrast(s_comb_noclar, all_r7_p, strata_mode="9"),
    }

    # Re-tests: 2016-23 (clarified) + 200-study newer seeded sample
    rt16 = load_jsonl(os.path.join(BASE, "data", "retest_samples.jsonl"))
    rt16_a = load_map(os.path.join(BASE, "data", "labels", "retest_coder_a.jsonl"))
    rt16_b = load_map(os.path.join(BASE, "data", "labels", "retest_coder_b.jsonl"))
    rt_new = load_jsonl(os.path.join(BASE, "data", "exp_retest_samples.jsonl.gz"))
    rt_new_a = load_map(os.path.join(BASE, "data", "labels", "exp_retest_coder_a.jsonl.gz"))
    rt_new_b = load_map(os.path.join(BASE, "data", "labels", "exp_retest_coder_b.jsonl.gz"))
    rt_fetch_new = load_json(os.path.join(BASE, "data", "exp_retest_fetch_stats.json"))

    clar_ids = {w["id"] for w in comb_clar}
    arm_map_all = {w["id"]: w["arm"] for w in all_w}
    papers_by_study = {}
    new_la, new_lb, new_has_ctx = [], [], []

    for r in rt16:
        sid, rid = r["study_id"], r["id"]
        if sid not in clar_ids or rid not in rt16_a or rid not in rt16_b:
            continue
        papers_by_study.setdefault(sid, []).append((rt16_a[rid]["label"] in RETEST_LABELS, rt16_b[rid]["label"] in RETEST_LABELS))

    for r in rt_new:
        sid, rid = r["study_id"], r["id"]
        if sid not in clar_ids or rid not in rt_new_a or rid not in rt_new_b:
            continue
        la_l, lb_l = rt_new_a[rid]["label"], rt_new_b[rid]["label"]
        new_la.append(la_l)
        new_lb.append(lb_l)
        new_has_ctx.append(bool((r.get("citation_contexts") or "").strip()))
        papers_by_study.setdefault(sid, []).append((la_l in RETEST_LABELS, lb_l in RETEST_LABELS))

    rt_classes = ["retest_agree", "retest_disagree", "retest_mixed", "uses", "background", "unclear"]
    new_bin_a = [x in RETEST_LABELS for x in new_la]
    new_bin_b = [x in RETEST_LABELS for x in new_lb]
    ctx_idx = [i for i, h in enumerate(new_has_ctx) if h]
    noctx_idx = [i for i, h in enumerate(new_has_ctx) if not h]

    retest_new_stats = {
        "fetch_stats": rt_fetch_new,
        "coded_papers": len(new_la),
        "coded_studies": sum(1 for s in papers_by_study if w_by_id[s]["corpus"] != "2016_23"),
        "primary_retests": sum(a and b for a, b in zip(new_bin_a, new_bin_b)),
        "lenient_retests": sum(a or b for a, b in zip(new_bin_a, new_bin_b)),
        "six_class_agree": sum(a == b for a, b in zip(new_la, new_lb)),
        "six_class_agree_pct": 100.0 * sum(a == b for a, b in zip(new_la, new_lb)) / len(new_la) if new_la else 0.0,
        "six_class_kappa": sl.cohens_kappa(new_la, new_lb, categories=rt_classes) if new_la else 0.0,
        "binary_retest_kappa": sl.cohens_kappa(new_bin_a, new_bin_b) if new_la else 0.0,
        "with_ctx_n": len(ctx_idx),
        "with_ctx_agree_pct": 100.0 * sum(new_la[i] == new_lb[i] for i in ctx_idx) / len(ctx_idx) if ctx_idx else 0.0,
        "without_ctx_n": len(noctx_idx),
        "without_ctx_agree_pct": 100.0 * sum(new_la[i] == new_lb[i] for i in noctx_idx) / len(noctx_idx) if noctx_idx else 0.0,
        "unclear_a_pct": 100.0 * sum(x == "unclear" for x in new_la) / len(new_la) if new_la else 0.0,
        "unclear_b_pct": 100.0 * sum(x == "unclear" for x in new_lb) / len(new_lb) if new_lb else 0.0,
    }

    rt_comb_primary = cluster_bootstrap_rd(papers_by_study, arm_map_all, "primary", seed=7, n_boot=4000)
    rt_comb_lenient = cluster_bootstrap_rd(papers_by_study, arm_map_all, "lenient", seed=7, n_boot=4000)
    tot_comb_papers = sum(len(v) for v in papers_by_study.values())
    tot_comb_p = sum(a and b for v in papers_by_study.values() for a, b in v)
    tot_comb_l = sum(a or b for v in papers_by_study.values() for a, b in v)

    # Combined recall & recall-corrected rate (seed 20261213, 20,000 draws; scoped to clar_ids)
    ind16_r7_studies = {d["study_id"] for d in primary_summary["recall"]["indep_details"] if d["study_counted_r7"]}
    ind_m_set = (ind16_studies | eind_counted_studies) & clar_ids
    ind_k_set = (ind16_r7_studies | eind_counted_r7) & clar_ids
    ind_k_comb = len(ind_k_set)
    ind_m_comb = len(ind_m_set)
    x_comb = table8_adverse["combined_primary_r7"]["high"]["x"] + table8_adverse["combined_primary_r7"]["low"]["x"] + table8_adverse["combined_primary_r7"]["middle"]["x"]
    n_comb = len(comb_clar)
    rng_mc = random.Random(20261213)
    if ind_m_comb > 0 and ind_k_comb > 0:
        dx = sl.jeffreys_draws(x_comb, n_comb, 20000, rng_mc)
        dk = sl.jeffreys_draws(ind_k_comb, ind_m_comb, 20000, rng_mc)
        rats = [a / max(1e-6, b) for a, b in zip(dx, dk)]
        cr_comb = {"pt": 100.0 * (x_comb / n_comb) / (ind_k_comb / ind_m_comb), "lo": 100.0 * sl.quantile(rats, 0.025), "hi": 100.0 * min(1.0, sl.quantile(rats, 0.975))}
    else:
        cr_comb = {"pt": None, "lo": None, "hi": None}

    obs_min_comb = len(all_r7_plus_ind & clar_ids)

    # Unclarified-only newer works (in rubric both, excluded by AI-hardware clarification)
    unclar_new = [w for w in (w2425 + wnc) if w["in_rubric_both"] and not w["in_clar_both"]]
    unclar_ids = {w["id"] for w in unclar_new}
    unclar_cands = [c for c in exp_cands if c["study_id"] in unclar_ids]
    unclar_s2 = [c for c in unclar_cands if c["id"] in exp_api_a and c["id"] in exp_api_b]
    unclar_r7_both = sum(
        bool(rule_r3_primary(
            exp_rec_a[c["id"]]["verdict"] if (c["id"] in exp_recm and exp_recm[c["id"]].get("is_linked_notice") and c["id"] in exp_rec_a) else exp_api_a[c["id"]]["verdict"],
            exp_rec_b[c["id"]]["verdict"] if (c["id"] in exp_recm and exp_recm[c["id"]].get("is_linked_notice") and c["id"] in exp_rec_b) else exp_api_b[c["id"]]["verdict"],
        ))
        for c in unclar_s2
    )
    unclar_summary = {
        "studies_2024_25": sum(w["corpus"] == "2024_25" for w in unclar_new),
        "studies_ncomms": sum(w["corpus"] == "ncomms" for w in unclar_new),
        "candidates": len(unclar_cands),
        "stage2_judged": len(unclar_s2),
        "counting_records_r7_both": unclar_r7_both,
    }

    # 2016-2023 re-test agreement split by citation context presence (for Appendix H comparison)
    f16_in_ids = {w["id"] for w in w16 if w["in_rubric_both"]}
    la16_ctx, lb16_ctx, la16_no, lb16_no = [], [], [], []
    for r in rt16:
        sid, rid = r["study_id"], r["id"]
        if sid not in f16_in_ids or rid not in rt16_a or rid not in rt16_b:
            continue
        if (r.get("citation_contexts") or "").strip():
            la16_ctx.append(rt16_a[rid]["label"])
            lb16_ctx.append(rt16_b[rid]["label"])
        else:
            la16_no.append(rt16_a[rid]["label"])
            lb16_no.append(rt16_b[rid]["label"])
    rt16_ctx_split = {
        "with_ctx_n": len(la16_ctx),
        "with_ctx_agree_pct": 100.0 * sum(a == b for a, b in zip(la16_ctx, lb16_ctx)) / len(la16_ctx) if la16_ctx else 0.0,
        "without_ctx_n": len(la16_no),
        "without_ctx_agree_pct": 100.0 * sum(a == b for a, b in zip(la16_no, lb16_no)) / len(la16_no) if la16_no else 0.0,
    }

    # Exact Fisher power at combined low-arm adverse rate and arm sizes
    p0_comb = table8_adverse["combined_primary_r7"]["low"]["x"] / max(1, table8_adverse["combined_primary_r7"]["low"]["n"])
    nh_comb = table8_adverse["combined_primary_r7"]["high"]["n"]
    nl_comb = table8_adverse["combined_primary_r7"]["low"]["n"]
    power_comb = {
        "n_high": nh_comb, "n_low": nl_comb, "p0": p0_comb,
        "at_observed_p0": {str(o): sl.exact_fisher_power(nh_comb, nl_comb, p0_comb, o) for o in (2, 3, 5)},
        "at_pilot_136pct": {str(o): sl.exact_fisher_power(nh_comb, nl_comb, 0.0136, o) for o in (2, 3, 5)},
    }

    return {
        "available": True,
        "meta": exp_meta,
        "hardware_clarification": hw_summary,
        "unclarified_only_summary": unclar_summary,
        "kappas_newer": kappas_new,
        "calibration_anchors": exp_cal,
        "text_recovery": exp_rec_stats,
        "rw_all_hits": exp_rw,
        "table7": table7,
        "table8_adverse": table8_adverse,
        "table8_retests": {
            "total_studies_sampled": sum(1 for v in papers_by_study.values() if v),
            "total_papers": tot_comb_papers,
            "primary_total": tot_comb_p,
            "primary_ci": sl.wilson_ci(tot_comb_p, tot_comb_papers),
            "lenient_total": tot_comb_l,
            "primary_by_arm": rt_comb_primary,
            "lenient_by_arm": rt_comb_lenient,
        },
        "retests_newer": retest_new_stats,
        "retests_2016_23_ctx_split": rt16_ctx_split,
        "table9": table9,
        "independent_set_newer": {
            "raw_stats": eind_stats_file,
            "counted_records": len(eind_details),
            "counted_studies": len(eind_counted_studies),
            "found_by_check_studies": len(eind_found_studies),
            "counted_r7_studies": len(eind_counted_r7),
            "counted_r12_studies": len(eind_counted_r12),
            "details": eind_details,
        },
        "combined_recall": {
            "ind_k_r7": ind_k_comb, "ind_m": ind_m_comb,
            "ind_ci": sl.wilson_ci(ind_k_comb, ind_m_comb),
            "corrected_rate_pct": cr_comb,
            "observed_min_x": obs_min_comb, "observed_min_n": n_comb,
            "observed_min_cp_ci": sl.clopper_pearson_ci(obs_min_comb, n_comb),
        },
        "power_combined": power_comb,
        "mean_exposure_2016_23_clar": statistics.mean(w["exposure"] for w in s16_full_clar) if s16_full_clar else 0.0,
        "mean_exposure_2024_25_clar": statistics.mean(w["exposure"] for w in s_2425_clar) if s_2425_clar else 0.0,
        "mean_exposure_ncomms_clar": statistics.mean(w["exposure"] for w in s_nc_clar) if s_nc_clar else 0.0,
        "carrier_details": cnew_details,
        "cnew_changes_r7": cnew_changes_r7,
        "cnew_changes_r12": cnew_changes_r12,
    }
