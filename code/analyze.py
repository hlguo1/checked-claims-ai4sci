#!/usr/bin/env python3
"""Pure Python standard-library analysis implementing Rules R1-R13.

Separates three verdict regimes cleanly:
  - API text only (`api`): stage2_api_coder_{a,b}
  - Primary (`r7`): Rule R7 override from stage2_rec_coder_{a,b} ONLY on linked notices
  - After content recovery (`r12`): Rule R12 override from stage2_rec_coder_{a,b} on ALL recovered records

Generates data/summary_results.json.
"""

from collections import Counter
import datetime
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
CONFIRM_LABELS = {"confirmation_full", "confirmation_partial"}


def load_json(path: str, default=None):
    if not os.path.exists(path):
        return {} if default is None else default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_jsonl_map(path: str, key: str = "id") -> dict[str, dict]:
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
    return datetime.date(2020, 7, 1)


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


def rule_r2_arm(la: dict, lb: dict) -> str:
    ca, cb = la.get("c2d"), lb.get("c2d")
    if ca == 2 and cb == 2:
        return "high"
    if ca == 0 and cb == 0:
        return "low"
    return "middle"


def rule_r3_primary_label(va: str, vb: str) -> str | None:
    """R3: counts when both give counting label; correction/critique -> critique."""
    if va in COUNTING_LABELS and vb in COUNTING_LABELS:
        if va == "correction" and vb == "correction":
            return "correction"
        return "critique"
    return None


def rule_r4_lenient_label(va: str, vb: str) -> str | None:
    """R4: either coder gives counting label."""
    if va in COUNTING_LABELS or vb in COUNTING_LABELS:
        if va == "critique" or vb == "critique":
            return "critique"
        return "correction"
    return None


def wdict(x: int, n: int) -> dict:
    p, l, u = sl.wilson_ci(x, n)
    return {"x": x, "n": n, "pct": 100.0 * p, "lo_pct": 100.0 * l, "hi_pct": 100.0 * u}


def arm_row_stats(studies: list[dict], carriers_set: set[str], arm_key: str = "arm") -> dict:
    hi_s = [s for s in studies if s[arm_key] == "high"]
    lo_s = [s for s in studies if s[arm_key] == "low"]
    mid_s = [s for s in studies if s[arm_key] == "middle"]
    x_hi = sum(1 for s in hi_s if s["id"] in carriers_set)
    x_lo = sum(1 for s in lo_s if s["id"] in carriers_set)
    x_mid = sum(1 for s in mid_s if s["id"] in carriers_set)
    p_hi, l_hi, u_hi = sl.wilson_ci(x_hi, len(hi_s))
    p_lo, l_lo, u_lo = sl.wilson_ci(x_lo, len(lo_s))
    rd, rd_lo, rd_hi = sl.newcombe_rd_ci(x_hi, len(hi_s), x_lo, len(lo_s))
    fisher_p = sl.fisher_exact_two_sided(x_hi, len(hi_s), x_lo, len(lo_s))

    strata = []
    strata_dict = {}
    for era in ("2016-2019", "2020-2023"):
        for tier in ("NSC", "PSA"):
            sub_h = [s for s in hi_s if s["era"] == era and s["tier"] == tier]
            sub_l = [s for s in lo_s if s["era"] == era and s["tier"] == tier]
            a = sum(1 for s in sub_h if s["id"] in carriers_set)
            b = len(sub_h) - a
            c = sum(1 for s in sub_l if s["id"] in carriers_set)
            d = len(sub_l) - c
            strata.append((a, b, c, d))
            strata_dict[f"{era}_{tier}"] = [a, b, c, d]
    mh_or, mh_lo, mh_hi = sl.mantel_haenszel_or(strata)

    t_hi = sum(s["exposure"] for s in hi_s)
    t_lo = sum(s["exposure"] for s in lo_s)
    rr, rr_lo, rr_hi = sl.exact_rate_ratio_ci(x_hi, t_hi, x_lo, t_lo)

    return {
        "high": {
            "x": x_hi, "n": len(hi_s), "pct": 100 * p_hi, "lo_pct": 100 * l_hi, "hi_pct": 100 * u_hi,
            "exposure_yr": t_hi, "rate_100sy": 100 * x_hi / t_hi if t_hi > 0 else 0.0,
        },
        "low": {
            "x": x_lo, "n": len(lo_s), "pct": 100 * p_lo, "lo_pct": 100 * l_lo, "hi_pct": 100 * u_lo,
            "exposure_yr": t_lo, "rate_100sy": 100 * x_lo / t_lo if t_lo > 0 else 0.0,
        },
        "middle": {"x": x_mid, "n": len(mid_s)},
        "risk_diff_pct": {"pt": 100 * rd, "lo": 100 * rd_lo, "hi": 100 * rd_hi},
        "fisher_p": fisher_p,
        "mh_or": {"or": mh_or, "lo": mh_lo, "hi": mh_hi, "strata": strata_dict},
        "rate_ratio": {"rr": rr, "lo": rr_lo, "hi": rr_hi},
    }


def logistic_arm_model(studies: list[dict], carriers_set: set[str], arm_key: str = "arm") -> dict:
    sub = [s for s in studies if s[arm_key] in ("high", "low")]
    X, y = [], []
    for s in sub:
        arm_hi = 1.0 if s[arm_key] == "high" else 0.0
        yr_c = float((s["publication_year"] or 2020) - 2020)
        cpy = float(s.get("cited_by_count") or 0) / max(0.5, s["exposure"])
        lcpy = math.log(1.0 + cpy)
        tier_nsc = 1.0 if s["tier"] == "NSC" else 0.0
        X.append([1.0, arm_hi, yr_c, lcpy, tier_nsc])
        y.append(1 if s["id"] in carriers_set else 0)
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
        "beta": b,
        "se": se,
        "n": fit["n"],
        "events": fit["events"],
        "converged": fit["converged"],
    }


def load_verdict_labels() -> tuple[dict, dict, dict, dict]:
    api_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "stage2_api_coder_a.jsonl"))
    api_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "stage2_api_coder_b.jsonl"))
    rec_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "stage2_rec_coder_a.jsonl"))
    rec_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "stage2_rec_coder_b.jsonl"))
    return api_a, api_b, rec_a, rec_b


def main():
    frame = load_jsonl(os.path.join(BASE, "data", "frame_works.jsonl"))
    frame_meta = load_json(os.path.join(BASE, "data", "frame_meta.json"))
    abs_stats = load_json(os.path.join(BASE, "data", "abstract_recovery_stats.json"))
    rec_stats_file = load_json(os.path.join(BASE, "data", "text_recovery_stats.json"))
    ind_enr_stats = load_json(os.path.join(BASE, "data", "indep_enrichment_stats.json"))
    la = load_jsonl_map(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))
    lb = load_jsonl_map(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))

    purp_raw = load_jsonl(os.path.join(BASE, "data", "purposive_works.jsonl"))
    pla = load_jsonl_map(os.path.join(BASE, "data", "labels", "purposive_design_coder_a.jsonl"))
    plb = load_jsonl_map(os.path.join(BASE, "data", "labels", "purposive_design_coder_b.jsonl"))
    pe_rows = load_jsonl(os.path.join(BASE, "data", "purposive_evidence.jsonl"))
    pe_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "purposive_evidence_coder_a.jsonl"))
    pe_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "purposive_evidence_coder_b.jsonl"))

    cands = load_jsonl(os.path.join(BASE, "data", "verdict_candidates.jsonl"))
    s1a = load_jsonl_map(os.path.join(BASE, "data", "labels", "stage1_coder_a.jsonl"))
    s1b = load_jsonl_map(os.path.join(BASE, "data", "labels", "stage1_coder_b.jsonl"))
    api_a, api_b, rec_a, rec_b = load_verdict_labels()
    stage2_recs_file = load_jsonl_map(os.path.join(BASE, "data", "stage2_records.jsonl"))
    rec_meta = load_jsonl_map(os.path.join(BASE, "data", "stage2_recovered.jsonl"))

    # Enrich frame works
    for w in frame:
        wid = w["id"]
        a, b = la[wid], lb[wid]
        w["scope_a"] = a["scope"]
        w["scope_b"] = b["scope"]
        w["in_scope_both"] = (a["scope"] == "in" and b["scope"] == "in")
        w["in_scope_either"] = (a["scope"] == "in" or b["scope"] == "in")
        w["arm"] = rule_r2_arm(a, b) if w["in_scope_both"] else (
            "high" if (a.get("c2d") == 2 or b.get("c2d") == 2) else ("low" if (a.get("c2d") == 0 or b.get("c2d") == 0) else "middle")
        )
        w["arm_a"] = "high" if a.get("c2d") == 2 else ("low" if a.get("c2d") == 0 else "middle")
        w["arm_b"] = "high" if b.get("c2d") == 2 else ("low" if b.get("c2d") == 0 else "middle")
        w["era"] = "2016-2019" if (w["publication_year"] or 2020) <= 2019 else "2020-2023"
        w["tier"] = "NSC" if w["venue"] in ("Nature", "Science", "Cell") else "PSA"
        w["exposure"] = exposure_years(w.get("publication_date"), w.get("publication_year"))
        w["c3a_both"] = a.get("c3a") if (w["in_scope_both"] and a.get("c3a") == b.get("c3a")) else None
        w["c4_both"] = a.get("c4") if (w["in_scope_both"] and a.get("c4") == b.get("c4")) else None

    w_by_id = {w["id"]: w for w in frame}
    sample_coded = [w for w in frame if w["split"] == "sample" and not w.get("auto_out_no_abstract")]
    comp_coded = [w for w in frame if w["split"] == "completion" and not w.get("auto_out_no_abstract")]
    sample_in = [w for w in frame if w["split"] == "sample" and w["in_scope_both"]]
    comp_in = [w for w in frame if w["split"] == "completion" and w["in_scope_both"]]
    full_in = sample_in + comp_in
    sample_in_either = [w for w in frame if w["split"] == "sample" and w["in_scope_either"]]
    sample_in_no_abs_rec = [w for w in sample_in if w.get("abstract_source") == "openalex"]
    sample_in_a = [w for w in frame if w["split"] == "sample" and w["scope_a"] == "in"]
    sample_in_b = [w for w in frame if w["split"] == "sample" and w["scope_b"] == "in"]
    sample_in_ids = {w["id"] for w in sample_in}
    frame_in_ids = {w["id"] for w in full_in}

    # Missing OpenAlex abstract recovery breakdowns
    samp_no_oa = [w for w in frame if w["split"] == "sample" and (w.get("abstract_len_openalex") or 0) < 50]
    samp_rec_abs = [w for w in samp_no_oa if w.get("abstract_source") not in ("openalex", "none", None)]
    comp_no_oa = [w for w in frame if w["split"] == "completion" and (w.get("abstract_len_openalex") or 0) < 50]
    comp_rec_abs = [w for w in comp_no_oa if w.get("abstract_source") not in ("openalex", "none", None)]

    # Design agreement
    design_stats = {
        "frame_meta": frame_meta,
        "abstract_recovery": abs_stats,
        "sample_missing_oa_by_venue": dict(Counter(w["venue"] for w in samp_no_oa)),
        "sample_recovered_abstracts": len(samp_rec_abs),
        "sample_recovered_by_source": dict(Counter(w.get("abstract_source") for w in samp_rec_abs)),
        "sample_coded_no_abstract": sum(w.get("abstract_source") in ("none", None) and not w.get("auto_out_no_abstract") for w in samp_no_oa),
        "comp_recovered_abstracts": len(comp_rec_abs),
        "comp_recovered_by_source": dict(Counter(w.get("abstract_source") for w in comp_rec_abs)),
        "sample_coded": len(sample_coded),
        "sample_in_scope": len(sample_in),
        "sample_scope_disputed": sum(w["scope_a"] != w["scope_b"] for w in sample_coded),
        "sample_scope_kappa": sl.cohens_kappa([w["scope_a"] for w in sample_coded], [w["scope_b"] for w in sample_coded]),
        "sample_c2d_agree": sum(la[w["id"]]["c2d"] == lb[w["id"]]["c2d"] for w in sample_in),
        "sample_c2d_kappa": sl.cohens_kappa([la[w["id"]]["c2d"] for w in sample_in], [lb[w["id"]]["c2d"] for w in sample_in]),
        "sample_arms": {k: sum(w["arm"] == k for w in sample_in) for k in ("high", "low", "middle")},
        "sample_eras": {e: sum(w["era"] == e for w in sample_in) for e in ("2016-2019", "2020-2023")},
        "sample_venues": {v: sum(w["venue"] == v for w in sample_in) for v in sorted({w["venue"] for w in sample_in})},
        "sample_tier_arms": {
            t: {k: sum(w["tier"] == t and w["arm"] == k for w in sample_in) for k in ("high", "low", "middle")}
            for t in ("NSC", "PSA")
        },
        "comp_coded": len(comp_coded),
        "comp_in_scope": len(comp_in),
        "comp_scope_disputed": sum(w["scope_a"] != w["scope_b"] for w in comp_coded),
        "comp_scope_kappa": sl.cohens_kappa([w["scope_a"] for w in comp_coded], [w["scope_b"] for w in comp_coded]),
        "comp_c2d_agree": sum(la[w["id"]]["c2d"] == lb[w["id"]]["c2d"] for w in comp_in),
        "comp_c2d_kappa": sl.cohens_kappa([la[w["id"]]["c2d"] for w in comp_in], [lb[w["id"]]["c2d"] for w in comp_in]),
        "comp_arms": {k: sum(w["arm"] == k for w in comp_in) for k in ("high", "low", "middle")},
        "full_in_scope": len(full_in),
        "full_scope_kappa": sl.cohens_kappa([w["scope_a"] for w in sample_coded + comp_coded], [w["scope_b"] for w in sample_coded + comp_coded]),
        "full_c2d_kappa": sl.cohens_kappa([la[w["id"]]["c2d"] for w in full_in], [lb[w["id"]]["c2d"] for w in full_in]),
        "full_arms": {k: sum(w["arm"] == k for w in full_in) for k in ("high", "low", "middle")},
    }

    # Verdict flow across API, R7 (Primary: linked notices on recovered text), and R12 (All recovered text)
    rec_ids = set(rec_a.keys()) & set(rec_b.keys()) & set(rec_meta.keys())
    linked_fulltext_changes_r7 = 0
    recovery_changes_r12 = 0

    s1_pairs_a, s1_pairs_b = [], []
    s2_frame_in_api_a, s2_frame_in_api_b = [], []
    s2_frame_in_r7_a, s2_frame_in_r7_b = [], []

    carriers_api_primary, carriers_api_lenient = set(), set()
    carriers_r7_primary, carriers_r7_lenient = set(), set()
    carriers_r12_primary, carriers_r12_lenient = set(), set()
    carriers_corr_r7_primary, carriers_crit_r7_primary = set(), set()
    carriers_corr_r12_primary, carriers_crit_r12_primary = set(), set()
    carriers_corr_api_primary, carriers_crit_api_primary = set(), set()
    carriers_conf_full_r7, carriers_conf_part_r7 = set(), set()
    carriers_conf_full_r12, carriers_conf_part_r12 = set(), set()

    purp_carriers_api_p, purp_carriers_api_l = set(), set()
    purp_carriers_r7_p, purp_carriers_r7_l = set(), set()
    purp_carriers_r12_p, purp_carriers_r12_l = set(), set()

    carrier_details = []

    for c in cands:
        cid = c["id"]
        sid = c["study_id"]
        if not c["direct_stage2"] and cid in s1a and cid in s1b:
            if c["study_corpus"] == "frame" and sid in sample_in_ids:
                s1_pairs_a.append(s1a[cid]["pass_screen"])
                s1_pairs_b.append(s1b[cid]["pass_screen"])
        if cid not in api_a or cid not in api_b:
            continue

        is_linked = bool(cid in rec_meta and rec_meta[cid].get("is_linked_notice"))
        va_api, vb_api = api_a[cid]["verdict"], api_b[cid]["verdict"]
        va_r7 = rec_a[cid]["verdict"] if (cid in rec_ids and is_linked) else va_api
        vb_r7 = rec_b[cid]["verdict"] if (cid in rec_ids and is_linked) else vb_api
        va_r12 = rec_a[cid]["verdict"] if cid in rec_ids else va_api
        vb_r12 = rec_b[cid]["verdict"] if cid in rec_ids else vb_api

        p_api, l_api = rule_r3_primary_label(va_api, vb_api), rule_r4_lenient_label(va_api, vb_api)
        p_r7, l_r7 = rule_r3_primary_label(va_r7, vb_r7), rule_r4_lenient_label(va_r7, vb_r7)
        p_r12, l_r12 = rule_r3_primary_label(va_r12, vb_r12), rule_r4_lenient_label(va_r12, vb_r12)

        if cid in rec_ids and is_linked and (p_api != p_r7 or l_api != l_r7):
            linked_fulltext_changes_r7 += 1
        if cid in rec_ids and (p_api != p_r12 or l_api != l_r12):
            recovery_changes_r12 += 1

        if c["study_corpus"] == "frame" and sid in sample_in_ids:
            s2_frame_in_api_a.append(va_api in COUNTING_LABELS)
            s2_frame_in_api_b.append(vb_api in COUNTING_LABELS)
            s2_frame_in_r7_a.append(va_r7 in COUNTING_LABELS)
            s2_frame_in_r7_b.append(vb_r7 in COUNTING_LABELS)

        if c["study_corpus"] == "frame":
            if p_api:
                carriers_api_primary.add(sid)
                (carriers_corr_api_primary if p_api == "correction" else carriers_crit_api_primary).add(sid)
            if l_api:
                carriers_api_lenient.add(sid)
            if p_r7:
                carriers_r7_primary.add(sid)
                (carriers_corr_r7_primary if p_r7 == "correction" else carriers_crit_r7_primary).add(sid)
            if l_r7:
                carriers_r7_lenient.add(sid)
            if p_r12:
                carriers_r12_primary.add(sid)
                (carriers_corr_r12_primary if p_r12 == "correction" else carriers_crit_r12_primary).add(sid)
            if l_r12:
                carriers_r12_lenient.add(sid)

            if va_r7 == "confirmation_full" and vb_r7 == "confirmation_full":
                carriers_conf_full_r7.add(sid)
            elif va_r7 in CONFIRM_LABELS and vb_r7 in CONFIRM_LABELS:
                carriers_conf_part_r7.add(sid)
            if va_r12 == "confirmation_full" and vb_r12 == "confirmation_full":
                carriers_conf_full_r12.add(sid)
            elif va_r12 in CONFIRM_LABELS and vb_r12 in CONFIRM_LABELS:
                carriers_conf_part_r12.add(sid)

            if p_api or l_api or p_r7 or l_r7 or p_r12 or l_r12:
                w = w_by_id.get(sid, {})
                pd_study = parse_date(w.get("publication_date"), w.get("publication_year"))
                cd_cand = parse_date(c.get("candidate_pubdate"), c.get("candidate_year"))
                lag_yr = round((cd_cand - pd_study).days / 365.25, 3) if cd_cand >= pd_study else 0.0
                carrier_details.append({
                    "cand_id": cid, "study_id": sid, "split": c["study_split"],
                    "study_arm": w.get("arm"),
                    "in_scope_both": c["study_in_scope_both"],
                    "study_doi": c["study_doi"], "study_title": c["study_title"],
                    "study_pubdate": w.get("publication_date"), "study_year": w.get("publication_year"),
                    "candidate_doi": c["candidate_doi"], "candidate_title": c["candidate_title"],
                    "candidate_year": c["candidate_year"], "candidate_pubdate": c.get("candidate_pubdate"),
                    "candidate_venue": c["candidate_venue"], "lag_years": lag_yr,
                    "route": c["route"], "all_routes": c.get("all_routes", [c["route"]]),
                    "is_linked_notice": is_linked,
                    "recovery_source": rec_meta[cid].get("recovery_source") if cid in rec_meta else None,
                    "api_a": va_api, "api_b": vb_api,
                    "r7_a": va_r7, "r7_b": vb_r7,
                    "r12_a": va_r12, "r12_b": vb_r12,
                    "primary_api": p_api, "lenient_api": l_api,
                    "primary_r7": p_r7, "lenient_r7": l_r7,
                    "primary_r12": p_r12, "lenient_r12": l_r12,
                    "recovered": cid in rec_ids,
                })
        else:
            if p_api:
                purp_carriers_api_p.add(sid)
            if l_api:
                purp_carriers_api_l.add(sid)
            if p_r7:
                purp_carriers_r7_p.add(sid)
            if l_r7:
                purp_carriers_r7_l.add(sid)
            if p_r12:
                purp_carriers_r12_p.add(sid)
            if l_r12:
                purp_carriers_r12_l.add(sid)

    # Confirmations overridden by any primary adverse record (Rule R10)
    carriers_conf_full_r7 -= carriers_r7_primary
    carriers_conf_part_r7 -= carriers_r7_primary
    carriers_conf_full_r12 -= carriers_r12_primary
    carriers_conf_part_r12 -= carriers_r12_primary

    # Stage-2 text retrievability (>=100 chars) by arm in sample & full frame
    def stage2_retrievability(subset_ids: set[str]) -> dict:
        out = {}
        for arm in ("high", "low", "middle"):
            rows_arm = [
                r for r in stage2_recs_file.values()
                if r.get("study_corpus") == "frame" and r.get("study_id") in subset_ids and w_by_id[r["study_id"]]["arm"] == arm
            ]
            n_tot = len(rows_arm)
            api_ok = sum(len((r.get("candidate_text") or "").strip()) >= 100 for r in rows_arm)
            rec_ok = sum(len((rec_meta.get(r["id"], r).get("candidate_text") or "").strip()) >= 100 for r in rows_arm)
            out[arm] = {
                "n": n_tot,
                "api_ge100": api_ok, "api_pct": 100.0 * api_ok / n_tot if n_tot else 0.0,
                "rec_ge100": rec_ok, "rec_pct": 100.0 * rec_ok / n_tot if n_tot else 0.0,
            }
        return out

    retr_sample = stage2_retrievability(sample_in_ids)
    retr_full = stage2_retrievability(frame_in_ids)

    # PubPeer & Retraction Watch summary
    pp_map = load_json(os.path.join(BASE, "data", "pubpeer_counts.json"))
    rw_all = load_json(os.path.join(BASE, "data", "rw_all_frame_hits.json"), {"rw_rows": 0, "hits": []})
    pp_sample_in = sum(1 for w in sample_in if w.get("doi") and pp_map.get(norm_doi(w["doi"]), {}).get("total_comments", 0) > 0)
    pp_full_in = sum(1 for w in full_in if w.get("doi") and pp_map.get(norm_doi(w["doi"]), {}).get("total_comments", 0) > 0)

    # Exact lag from publication to earliest primary adverse record per study (R7 & R12)
    def compute_median_lag(regime_key: str, split_filter: str | None = "sample") -> tuple[float | None, dict[str, float]]:
        by_study: dict[str, float] = {}
        for d in carrier_details:
            if not d["in_scope_both"] or not d[regime_key]:
                continue
            if split_filter and d["split"] != split_filter:
                continue
            sid = d["study_id"]
            if sid not in by_study or d["lag_years"] < by_study[sid]:
                by_study[sid] = d["lag_years"]
        vals = sorted(by_study.values())
        return (statistics.median(vals) if vals else None), by_study

    median_lag_r7, lags_r7 = compute_median_lag("primary_r7", "sample")
    median_lag_r12, lags_r12 = compute_median_lag("primary_r12", "sample")
    median_lag_r12_full, _ = compute_median_lag("primary_r12", None)

    sample_cands = [c for c in cands if c["study_corpus"] == "frame" and c["study_id"] in sample_in_ids]
    s2_sample_in = [c for c in sample_cands if c["id"] in api_a and c["id"] in api_b]

    # Independent set (d)
    ind_raw = load_jsonl(os.path.join(BASE, "data", "independent_set_raw.jsonl"))
    ind_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "indep_coder_a.jsonl"))
    ind_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "indep_coder_b.jsonl"))
    chk_by_study: dict[str, list[dict]] = {}
    for c in cands:
        if c["study_corpus"] == "frame":
            chk_by_study.setdefault(c["study_id"], []).append(c)

    ind_counted_records = []
    ind_studies_counted = set()
    ind_studies_found_any = set()
    ind_studies_counted_api = set()
    ind_studies_counted_r7 = set()
    ind_studies_counted_r12 = set()
    for r in ind_raw:
        rid = r["id"]
        if rid not in ind_a or rid not in ind_b:
            continue
        p_lbl = rule_r3_primary_label(ind_a[rid]["verdict"], ind_b[rid]["verdict"])
        if not p_lbl:
            continue
        sid = r["study_id"]
        rdoi = norm_doi(r.get("candidate_doi"))
        matched_cands = []
        for c in chk_by_study.get(sid, []):
            cdoi = norm_doi(c.get("candidate_doi"))
            if (rdoi and cdoi and rdoi == cdoi) or (
                (r.get("candidate_title") or "").lower()[:35]
                and (r.get("candidate_title") or "").lower()[:35] == (c.get("candidate_title") or "").lower()[:35]
            ):
                matched_cands.append(c)
        study_found_in_check = bool(matched_cands) or (sid in carriers_r12_primary) or (sid in carriers_r12_lenient)
        ind_studies_counted.add(sid)
        if study_found_in_check:
            ind_studies_found_any.add(sid)
        if sid in carriers_api_primary:
            ind_studies_counted_api.add(sid)
        if sid in carriers_r7_primary:
            ind_studies_counted_r7.add(sid)
        if sid in carriers_r12_primary:
            ind_studies_counted_r12.add(sid)
        ind_counted_records.append({
            "id": rid, "study_id": sid, "split": w_by_id[sid]["split"], "arm": w_by_id[sid]["arm"],
            "candidate_doi": rdoi, "candidate_title": r.get("candidate_title"), "routes": r.get("indep_routes"),
            "label_a": ind_a[rid]["verdict"], "label_b": ind_b[rid]["verdict"], "primary": p_lbl,
            "enrichment_source": r.get("enrichment_source"),
            "exact_record_found": bool(matched_cands),
            "study_found_in_check": study_found_in_check,
            "study_counted_api": sid in carriers_api_primary,
            "study_counted_r7": sid in carriers_r7_primary,
            "study_counted_r12": sid in carriers_r12_primary,
        })

    ind_m = len(ind_studies_counted)
    ind_k_disc = len(ind_studies_found_any)
    ind_k_api = len(ind_studies_counted_api)
    ind_k_r7 = len(ind_studies_counted_r7)
    ind_k_r12 = len(ind_studies_counted_r12)
    ind_sample_studies = {sid for sid in ind_studies_counted if sid in sample_in_ids}
    ind_full_studies = {sid for sid in ind_studies_counted if sid in frame_in_ids}
    union_sample_r7 = (carriers_r7_primary & sample_in_ids) | ind_sample_studies
    union_sample_r12 = (carriers_r12_primary & sample_in_ids) | ind_sample_studies
    union_full_r7 = (carriers_r7_primary & frame_in_ids) | ind_full_studies
    union_full_r12 = (carriers_r12_primary & frame_in_ids) | ind_full_studies

    # Known events (a)
    ke_rows = load_jsonl(os.path.join(BASE, "data", "known_events.jsonl"))
    ke_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "known_coder_a.jsonl"))
    ke_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "known_coder_b.jsonl"))
    ke_crit_either = [r for r in ke_rows if r["id"] in ke_a and r["id"] in ke_b and (ke_a[r["id"]]["verdict"] == "critique" or ke_b[r["id"]]["verdict"] == "critique")]
    ke_crit_both = [r for r in ke_rows if r["id"] in ke_a and r["id"] in ke_b and ke_a[r["id"]]["verdict"] == "critique" and ke_b[r["id"]]["verdict"] == "critique"]
    ke_corr_either = [r for r in ke_rows if r["id"] in ke_a and r["id"] in ke_b and (ke_a[r["id"]]["verdict"] == "correction" or ke_b[r["id"]]["verdict"] == "correction")]
    ke_corr_both = [r for r in ke_rows if r["id"] in ke_a and r["id"] in ke_b and ke_a[r["id"]]["verdict"] == "correction" and ke_b[r["id"]]["verdict"] == "correction"]

    # Link-route recall over frame counting records found by citation routes
    def _link_rec(regime_field: str) -> tuple[int, int]:
        cit = [d for d in carrier_details if d["in_scope_both"] and d[regime_field] and ("citing_screen" in d["all_routes"] or "letter_route" in d["all_routes"])]
        lnk = [d for d in cit if any(rt in ("crossref", "pubmed", "retraction_watch") for rt in d["all_routes"])]
        return len(lnk), len(cit)

    link_k_len, link_m_len = _link_rec("lenient_r7")
    link_k_r7, link_m_r7 = _link_rec("primary_r7")
    link_k_r12, link_m_r12 = _link_rec("primary_r12")

    def _chap(recs):
        na = sum(1 for d in recs if any(rt in ("crossref", "pubmed", "retraction_watch") for rt in d["all_routes"]))
        nb = sum(1 for d in recs if any(rt in ("citing_screen", "letter_route") for rt in d["all_routes"]))
        nab = sum(
            1 for d in recs
            if any(rt in ("crossref", "pubmed", "retraction_watch") for rt in d["all_routes"])
            and any(rt in ("citing_screen", "letter_route") for rt in d["all_routes"])
        )
        return sl.chapman_capture_recapture(na, nb, nab)

    chapman_lenient = _chap([d for d in carrier_details if d["in_scope_both"] and d["lenient_r7"]])
    chapman_r7 = _chap([d for d in carrier_details if d["in_scope_both"] and d["primary_r7"]])
    chapman_r12 = _chap([d for d in carrier_details if d["in_scope_both"] and d["primary_r12"]])

    # Purposive evidence coding (Table 3 & Table 4)
    pe_by_study: dict[str, list[dict]] = {}
    for er in pe_rows:
        eid = er["id"]
        va = pe_a.get(eid, {}).get("verdict", "missing")
        vb = pe_b.get(eid, {}).get("verdict", "missing")
        pe_by_study.setdefault(er["study_key"], []).append({
            "id": eid,
            "candidate_doi": er["candidate_doi"],
            "candidate_title": er["candidate_title"],
            "recovery_source": er["recovery_source"],
            "text_len": len(er.get("candidate_text") or ""),
            "coder_a": va,
            "coder_b": vb,
            "primary": rule_r3_primary_label(va, vb),
        })

    def _ev_study_label(sk: str, side: str) -> str:
        items = pe_by_study.get(sk, [])
        if any(it[side] in COUNTING_LABELS for it in items):
            return "adv"
        if any(it[side] in CONFIRM_LABELS for it in items):
            return "part"
        return "none"

    purp_out = []
    purp_hand_adv = set()
    purp_hand_high = set()
    purp_hand_low = set()
    purp_rubric_high = set()
    purp_rubric_low = set()
    purp_ev_adv = set()
    for p in purp_raw:
        sk = p["study_key"]
        a, b = pla[sk], plb[sk]
        arm_r = rule_r2_arm(a, b)
        if p["hand_outcome"] == "adv":
            purp_hand_adv.add(sk)
        if p["hand_arm"] == "high":
            purp_hand_high.add(sk)
        elif p["hand_arm"] == "low":
            purp_hand_low.add(sk)
        if arm_r == "high":
            purp_rubric_high.add(sk)
        elif arm_r == "low":
            purp_rubric_low.add(sk)

        ev_items = pe_by_study.get(sk, [])
        ev_a = _ev_study_label(sk, "coder_a")
        ev_b = _ev_study_label(sk, "coder_b")
        ev_pri = "adv" if any(it["primary"] for it in ev_items) else (
            "part" if any(it["coder_a"] in CONFIRM_LABELS and it["coder_b"] in CONFIRM_LABELS for it in ev_items) else "none"
        )
        if ev_pri == "adv":
            purp_ev_adv.add(sk)

        found_dois = {norm_doi(c.get("candidate_doi")) for c in cands if c["study_corpus"] == "purposive" and c["study_id"] == sk}
        found_ev = [ed for ed in p["hand_evidence_dois"] if norm_doi(ed) in found_dois]
        exp_exact = exposure_years(p.get("publication_date"), p.get("publication_year"))
        exp_yr = max(0.5, float(2026 - int(p["publication_year"])))
        cpy = float(p.get("cited_by_count") or 0) / max(0.5, exp_exact)
        pp_hits = pp_map.get(norm_doi(p.get("doi")), {}).get("total_comments", 0) if p.get("doi") else 0

        purp_out.append({
            "study_key": sk, "citation_label": p["citation_label"], "doi": p["doi"],
            "venue": p["venue"], "tier": "NSC" if p["venue"] in ("Nature", "Science", "Cell") else "other",
            "year": p["publication_year"], "publication_date": p.get("publication_date"),
            "exposure_exact": exp_exact, "exposure_2026_minus_year": exp_yr,
            "cited_by_count": p.get("cited_by_count") or 0, "citations_per_year": cpy,
            "pubpeer_comments": pp_hits,
            "added_dagger": p["added_dagger"],
            "original_codes": p["original_codes"], "hand_arm": p["hand_arm"], "hand_outcome": p["hand_outcome"],
            "coder_a_c2d": a["c2d"], "coder_b_c2d": b["c2d"],
            "coder_a_c3a": a["c3a"], "coder_b_c3a": b["c3a"],
            "coder_a_c4": a["c4"], "coder_b_c4": b["c4"],
            "coder_a_codes": f"{a['c1']}{a['c2d']}{a['c3a']}{a['c3i']}{a['c4']}",
            "coder_b_codes": f"{b['c1']}{b['c2d']}{b['c3a']}{b['c3i']}{b['c4']}",
            "rubric_arm": arm_r,
            "ev_coder_a": ev_a, "ev_coder_b": ev_b, "ev_primary": ev_pri,
            "ev_items": ev_items,
            "pipeline_api_primary": "adv" if sk in purp_carriers_api_p else "none",
            "pipeline_r7_primary": "adv" if sk in purp_carriers_r7_p else "none",
            "pipeline_r12_primary": "adv" if sk in purp_carriers_r12_p else "none",
            "pipeline_r7_lenient": "adv" if sk in purp_carriers_r7_l else "none",
            "hand_evidence_dois": p["hand_evidence_dois"],
            "hand_evidence_found_dois": found_ev,
            "minor_evidence_dois": p["minor_evidence_dois"],
            "posthoc_audit_dois": p["posthoc_audit_dois"],
        })

    purp_hand_adv_found_any = sum(1 for pr in purp_out if pr["hand_outcome"] == "adv" and pr["hand_evidence_found_dois"])
    purp_hand_adv_tot = len(purp_hand_adv)
    purp_hand_adv_counted_api_p = len(purp_hand_adv & purp_carriers_api_p)
    purp_hand_adv_counted_r7_p = len(purp_hand_adv & purp_carriers_r7_p)
    purp_hand_adv_counted_r12_p = len(purp_hand_adv & purp_carriers_r12_p)
    purp_hand_adv_counted_r7_l = len(purp_hand_adv & purp_carriers_r7_l)
    purp_hand_art_tot = sum(len(pr["hand_evidence_dois"]) for pr in purp_out if pr["hand_outcome"] == "adv")
    purp_hand_art_found = sum(len(pr["hand_evidence_found_dois"]) for pr in purp_out if pr["hand_outcome"] == "adv")

    # Recall-corrected rates (Rule R13, Monte Carlo Jeffreys 20,000 draws; seeds 11, 12, 13)
    x_samp_api = len(carriers_api_primary & sample_in_ids)
    x_samp_r7 = len(carriers_r7_primary & sample_in_ids)
    x_samp_r12 = len(carriers_r12_primary & sample_in_ids)
    x_samp_len_r7 = len(carriers_r7_lenient & sample_in_ids)
    n_samp = len(sample_in)
    x_full_api = len(carriers_api_primary & frame_in_ids)
    x_full_r7 = len(carriers_r7_primary & frame_in_ids)
    x_full_r12 = len(carriers_r12_primary & frame_in_ids)
    n_full = len(full_in)

    cit_k = sum(1 for r in ke_crit_either if r["found_by_either_citation"])
    cit_m = len(ke_crit_either)
    ts_k = sum(1 for r in ke_crit_either if r["found_by_title_screen"])
    lt_k = sum(1 for r in ke_crit_either if r["found_by_letter_route"])
    cr_ke_k = sum(1 for r in ke_corr_either if r["found_by_crossref"])
    cr_ke_m = len(ke_corr_either)

    def _comb_ind(ck, cm, lk, lm, seed=11):
        rng = random.Random(seed)
        if cm > 0 and lm > 0:
            da = sl.jeffreys_draws(ck, cm, 20000, rng)
            db = sl.jeffreys_draws(lk, lm, 20000, rng)
            dr = [1.0 - (1.0 - pa) * (1.0 - pb) for pa, pb in zip(da, db)]
            pt = 1.0 - (1.0 - ck / cm) * (1.0 - lk / lm)
            return dr, (pt, sl.quantile(dr, 0.025), sl.quantile(dr, 0.975))
        dr = sl.jeffreys_draws(ck, max(1, cm), 20000, rng)
        pt = ck / cm if cm else 0.0
        return dr, (pt, sl.quantile(dr, 0.025), sl.quantile(dr, 0.975))

    comb_draws_r7, comb_ci_r7 = _comb_ind(cit_k, cit_m, link_k_r7, link_m_r7, seed=11)
    comb_draws_r12, comb_ci_r12 = _comb_ind(cit_k, cit_m, link_k_r12, link_m_r12, seed=11)
    comb_draws_len, comb_ci_len = _comb_ind(cit_k, cit_m, link_k_len, link_m_len, seed=11)

    def corr_rate(x: int, n: int, k: int, m: int, seed: int) -> dict:
        if m == 0 or k == 0:
            return {"pt": None, "lo": None, "hi": None}
        rng = random.Random(seed)
        pt = (x / n) / (k / m)
        dx = sl.jeffreys_draws(x, n, 20000, rng)
        dk = sl.jeffreys_draws(k, m, 20000, rng)
        rats = [a / max(1e-6, b) for a, b in zip(dx, dk)]
        return {"pt": 100 * pt, "lo": 100 * sl.quantile(rats, 0.025), "hi": 100 * min(1.0, sl.quantile(rats, 0.975))}

    def corr_rate_from_draws(x: int, n: int, rec_draws: list[float], rec_pt: float, seed: int = 11) -> dict:
        if rec_pt <= 0:
            return {"pt": None, "lo": None, "hi": None}
        rng = random.Random(seed)
        dx = sl.jeffreys_draws(x, n, 20000, rng)
        rats = [a / max(1e-6, b) for a, b in zip(dx, rec_draws)]
        return {"pt": 100 * ((x / n) / rec_pt), "lo": 100 * sl.quantile(rats, 0.025), "hi": 100 * min(1.0, sl.quantile(rats, 0.975))}

    cr_mixed_r7 = corr_rate_from_draws(x_samp_r7, n_samp, comb_draws_r7, comb_ci_r7[0], 11)
    cr_mixed_r7_len = corr_rate_from_draws(x_samp_len_r7, n_samp, comb_draws_r7, comb_ci_r7[0], 11)
    cr_mixed_r12 = corr_rate_from_draws(x_samp_r12, n_samp, comb_draws_r12, comb_ci_r12[0], 11)
    cr_mixed_len_denom = corr_rate_from_draws(x_samp_r7, n_samp, comb_draws_len, comb_ci_len[0], 11)
    cr_ind_r7 = corr_rate(x_samp_r7, n_samp, ind_k_r7, ind_m, 13)
    cr_ind_r12 = corr_rate(x_samp_r12, n_samp, ind_k_r12, ind_m, 13)
    cr_purp_r7 = corr_rate(x_samp_r7, n_samp, purp_hand_adv_counted_r7_p, purp_hand_adv_tot, 12)
    cr_purp_r12 = corr_rate(x_samp_r12, n_samp, purp_hand_adv_counted_r12_p, purp_hand_adv_tot, 12)
    cr_purp_r7_len = corr_rate(x_samp_len_r7, n_samp, purp_hand_adv_counted_r7_l, purp_hand_adv_tot, 12)

    table1_rows = [
        {"route": "Title screen", "reference": "known critiques (PubMed)", "k": ts_k, "m": cit_m, "recall_ci": sl.wilson_ci(ts_k, cit_m), "corr_rate": None},
        {"route": "Letter route", "reference": "known critiques (PubMed)", "k": lt_k, "m": cit_m, "recall_ci": sl.wilson_ci(lt_k, cit_m), "corr_rate": None},
        {"route": "Either citation route", "reference": "known critiques (PubMed)", "k": cit_k, "m": cit_m, "recall_ci": sl.wilson_ci(cit_k, cit_m), "corr_rate": None},
        {"route": "Link routes", "reference": "primary frame records by cit. routes", "k": link_k_r7, "m": link_m_r7, "recall_ci": sl.wilson_ci(link_k_r7, link_m_r7), "corr_rate": None},
        {"route": "Mixed-set model", "reference": "known critiques + link routes (R7)", "k": None, "m": None, "recall_ci": comb_ci_r7, "corr_rate": cr_mixed_r7, "corr_rate_len": cr_mixed_r7_len},
        {"route": "All routes, frame", "reference": f"capture--recapture ({chapman_r7['observed']} obs.)", "k": None, "m": None, "recall_ci": (chapman_r7["recall"], None, None), "chapman_n_hat": chapman_r7["n_hat"], "corr_rate": None},
        {"route": "Whole pipeline (discovery)", "reference": f"independent set ({ind_m} studies)", "k": ind_k_disc, "m": ind_m, "recall_ci": sl.wilson_ci(ind_k_disc, ind_m), "corr_rate": None},
        {"route": "Whole pipeline (primary, R7)", "reference": f"independent set, counted ({ind_m} studies)", "k": ind_k_r7, "m": ind_m, "recall_ci": sl.wilson_ci(ind_k_r7, ind_m), "corr_rate": cr_ind_r7},
        {"route": "Whole pipeline (after rec., R12)", "reference": f"independent set, counted ({ind_m} studies)", "k": ind_k_r12, "m": ind_m, "recall_ci": sl.wilson_ci(ind_k_r12, ind_m), "corr_rate": cr_ind_r12},
        {"route": "Whole pipeline (discovery)", "reference": f"hand-found carriers ({purp_hand_adv_tot} studies)", "k": purp_hand_adv_found_any, "m": purp_hand_adv_tot, "recall_ci": sl.wilson_ci(purp_hand_adv_found_any, purp_hand_adv_tot), "corr_rate": None},
        {"route": "Whole pipeline (primary, R7)", "reference": f"hand-found, counted ({purp_hand_adv_tot} studies)", "k": purp_hand_adv_counted_r7_p, "m": purp_hand_adv_tot, "recall_ci": sl.wilson_ci(purp_hand_adv_counted_r7_p, purp_hand_adv_tot), "corr_rate": cr_purp_r7, "corr_rate_len": cr_purp_r7_len},
        {"route": "Whole pipeline (after rec., R12)", "reference": f"hand-found, counted ({purp_hand_adv_tot} studies)", "k": purp_hand_adv_counted_r12_p, "m": purp_hand_adv_tot, "recall_ci": sl.wilson_ci(purp_hand_adv_counted_r12_p, purp_hand_adv_tot), "corr_rate": cr_purp_r12},
    ]

    recall_stats = {
        "known_events_total": len(ke_rows),
        "known_events_orig_pmids": len({r["orig_pmid"] for r in ke_rows}),
        "known_events_by_type": {k: sum(r["ref_type"] == k for r in ke_rows) for k in sorted({r["ref_type"] for r in ke_rows})},
        "known_critiques_either": cit_m,
        "known_critiques_both": len(ke_crit_both),
        "known_corrections_either": cr_ke_m,
        "known_corrections_both": len(ke_corr_both),
        "title_screen_recall": {"k": ts_k, "m": cit_m},
        "letter_route_recall": {"k": lt_k, "m": cit_m},
        "either_citation_recall": {"k": cit_k, "m": cit_m, "both_k": sum(1 for r in ke_crit_both if r["found_by_either_citation"]), "both_m": len(ke_crit_both)},
        "crossref_known_corr_recall": {"k": cr_ke_k, "m": cr_ke_m},
        "link_route_frame_recall_lenient": {"k": link_k_len, "m": link_m_len},
        "link_route_frame_recall_r7": {"k": link_k_r7, "m": link_m_r7},
        "link_route_frame_recall_r12": {"k": link_k_r12, "m": link_m_r12},
        "combined_independence_r7": {"pt": comb_ci_r7[0], "lo": comb_ci_r7[1], "hi": comb_ci_r7[2]},
        "combined_independence_r12": {"pt": comb_ci_r12[0], "lo": comb_ci_r12[1], "hi": comb_ci_r12[2]},
        "combined_independence_lenient": {"pt": comb_ci_len[0], "lo": comb_ci_len[1], "hi": comb_ci_len[2]},
        "chapman_r7": chapman_r7,
        "chapman_r12": chapman_r12,
        "chapman_lenient": chapman_lenient,
        "indep_set_raw_count": len(ind_raw),
        "indep_enrichment": ind_enr_stats,
        "indep_counted_records": len(ind_counted_records),
        "indep_counted_studies": ind_m,
        "indep_disc_k": ind_k_disc,
        "indep_api_counted_k": ind_k_api,
        "indep_r7_counted_k": ind_k_r7,
        "indep_r12_counted_k": ind_k_r12,
        "indep_sample_studies": len(ind_sample_studies),
        "indep_full_studies": len(ind_full_studies),
        "indep_sample_counted_r7_k": len(ind_sample_studies & carriers_r7_primary),
        "indep_sample_counted_r12_k": len(ind_sample_studies & carriers_r12_primary),
        "indep_details": ind_counted_records,
        "purposive_hand_adv_total": purp_hand_adv_tot,
        "purposive_hand_adv_found": purp_hand_adv_found_any,
        "purposive_hand_adv_counted_api_p": purp_hand_adv_counted_api_p,
        "purposive_hand_adv_counted_r7_p": purp_hand_adv_counted_r7_p,
        "purposive_hand_adv_counted_r12_p": purp_hand_adv_counted_r12_p,
        "purposive_hand_adv_counted_r7_l": purp_hand_adv_counted_r7_l,
        "purposive_hand_art_total": purp_hand_art_tot,
        "purposive_hand_art_found": purp_hand_art_found,
        "corrected_rates": {
            "mixed_set_r7_primary": cr_mixed_r7,
            "mixed_set_r7_lenient": cr_mixed_r7_len,
            "mixed_set_r7_using_lenient_link": cr_mixed_len_denom,
            "mixed_set_r12_primary": cr_mixed_r12,
            "indep_r7_primary": cr_ind_r7,
            "indep_r12_primary": cr_ind_r12,
            "purp_r7_primary": cr_purp_r7,
            "purp_r7_lenient": cr_purp_r7_len,
            "purp_r12_primary": cr_purp_r12,
        },
        "observed_min_sample": {"x": len(union_sample_r7), "n": n_samp, "ci": sl.clopper_pearson_ci(len(union_sample_r7), n_samp)},
        "observed_min_sample_r12": {"x": len(union_sample_r12), "n": n_samp, "ci": sl.clopper_pearson_ci(len(union_sample_r12), n_samp)},
        "observed_min_full": {"x": len(union_full_r7), "n": n_full, "ci": sl.clopper_pearson_ci(len(union_full_r7), n_full)},
        "observed_min_full_r12": {"x": len(union_full_r12), "n": n_full, "ci": sl.clopper_pearson_ci(len(union_full_r12), n_full)},
        "table1": table1_rows,
    }

    # Re-tests (Appendix E & Table 6)
    rt_samples = load_jsonl(os.path.join(BASE, "data", "retest_samples.jsonl"))
    rt_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "retest_coder_a.jsonl"))
    rt_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "retest_coder_b.jsonl"))
    rt_sub_a = load_jsonl_map(os.path.join(BASE, "data", "labels", "retest_subtype_coder_a.jsonl"))
    rt_sub_b = load_jsonl_map(os.path.join(BASE, "data", "labels", "retest_subtype_coder_b.jsonl"))
    rt_fetch_stats = load_json(os.path.join(BASE, "data", "retest_fetch_stats.json"))

    rt_coded = [r for r in rt_samples if r["id"] in rt_a and r["id"] in rt_b and r["study_id"] in frame_in_ids]
    rt_classes = ["retest_agree", "retest_disagree", "retest_mixed", "uses", "background", "unclear"]
    rt_la = [rt_a[r["id"]]["label"] for r in rt_coded]
    rt_lb = [rt_b[r["id"]]["label"] for r in rt_coded]
    rt_bin_a = [x in RETEST_LABELS for x in rt_la]
    rt_bin_b = [x in RETEST_LABELS for x in rt_lb]

    def rt_arm_breakdown(subset_papers: list[dict], subset_studies: list[dict], mode: str) -> dict:
        out = {}
        for arm in ("high", "low", "middle"):
            st_ids = {s["id"] for s in subset_studies if s["arm"] == arm}
            p_arm = [r for r in subset_papers if r["study_id"] in st_ids]
            hit_papers = []
            for r in p_arm:
                la_l, lb_l = rt_a[r["id"]]["label"], rt_b[r["id"]]["label"]
                is_self = rt_a[r["id"]]["author_overlap"] or rt_b[r["id"]]["author_overlap"]
                if mode == "primary":
                    ok = la_l in RETEST_LABELS and lb_l in RETEST_LABELS
                elif mode == "primary_no_self":
                    ok = la_l in RETEST_LABELS and lb_l in RETEST_LABELS and not is_self
                elif mode == "lenient":
                    ok = la_l in RETEST_LABELS or lb_l in RETEST_LABELS
                elif mode == "primary_new_data":
                    ok = (
                        la_l in RETEST_LABELS and lb_l in RETEST_LABELS
                        and rt_sub_a.get(r["id"], {}).get("subtype") == "new_data"
                        and rt_sub_b.get(r["id"], {}).get("subtype") == "new_data"
                    )
                else:
                    ok = False
                if ok:
                    hit_papers.append(r)
            hit_studies = {r["study_id"] for r in hit_papers}
            sampled_studies = {r["study_id"] for r in p_arm}
            out[arm] = {
                "hits": len(hit_papers), "papers": len(p_arm), "pct": 100 * len(hit_papers) / len(p_arm) if p_arm else 0.0,
                "hit_studies": len(hit_studies), "sampled_studies": len(sampled_studies),
            }
        X, y = [], []
        for s in subset_studies:
            if s["arm"] not in ("high", "low"):
                continue
            p_s = [r for r in subset_papers if r["study_id"] == s["id"]]
            if not p_s:
                continue
            any_hit = False
            for r in p_s:
                la_l, lb_l = rt_a[r["id"]]["label"], rt_b[r["id"]]["label"]
                if mode == "primary":
                    ok = la_l in RETEST_LABELS and lb_l in RETEST_LABELS
                elif mode == "lenient":
                    ok = la_l in RETEST_LABELS or lb_l in RETEST_LABELS
                elif mode == "primary_new_data":
                    ok = (
                        la_l in RETEST_LABELS and lb_l in RETEST_LABELS
                        and rt_sub_a.get(r["id"], {}).get("subtype") == "new_data"
                        and rt_sub_b.get(r["id"], {}).get("subtype") == "new_data"
                    )
                else:
                    ok = False
                if ok:
                    any_hit = True
            cpy = (s.get("cited_by_count") or 0) / max(0.5, s["exposure"])
            X.append([1.0, 1.0 if s["arm"] == "high" else 0.0, float((s["publication_year"] or 2020) - 2020), math.log(1.0 + cpy), 1.0 if s["tier"] == "NSC" else 0.0])
            y.append(1 if any_hit else 0)
        if mode in ("primary", "lenient", "primary_new_data") and sum(y) >= 2:
            ev_hi = sum(yi for xi, yi in zip(X, y) if xi[1] == 1.0)
            ev_lo = sum(yi for xi, yi in zip(X, y) if xi[1] == 0.0)
            if ev_hi == 0 or ev_lo == 0:
                out["adj_or"] = None
            else:
                fit = sl.irls_logistic(X, y)
                b, se = fit["beta"][1], fit["se"][1]
                if fit["converged"] and not math.isnan(se) and abs(b) < 10 and se < 10:
                    out["adj_or"] = {"or": math.exp(b), "lo": math.exp(b - sl.Z95 * se), "hi": math.exp(b + sl.Z95 * se)}
                else:
                    out["adj_or"] = None
        else:
            out["adj_or"] = None
        return out

    rt_sample_papers = [r for r in rt_coded if r["study_id"] in sample_in_ids]
    rt_primary_all = [r for r in rt_coded if rt_a[r["id"]]["label"] in RETEST_LABELS and rt_b[r["id"]]["label"] in RETEST_LABELS]
    rt_lenient_all = [r for r in rt_coded if rt_a[r["id"]]["label"] in RETEST_LABELS or rt_b[r["id"]]["label"] in RETEST_LABELS]
    rt_agree_n = sum(1 for r in rt_primary_all if rt_a[r["id"]]["label"] == "retest_agree" and rt_b[r["id"]]["label"] == "retest_agree")
    rt_dis_n = sum(1 for r in rt_primary_all if rt_a[r["id"]]["label"] == "retest_disagree" and rt_b[r["id"]]["label"] == "retest_disagree")
    rt_mix_n = len(rt_primary_all) - rt_agree_n - rt_dis_n

    retest_stats = {
        "fetch_stats": rt_fetch_stats,
        "coded_papers_full": len(rt_coded),
        "coded_papers_sample": len(rt_sample_papers),
        "coded_studies_full": len({r["study_id"] for r in rt_coded}),
        "primary_retests_full": len(rt_primary_all),
        "primary_retests_ci": sl.wilson_ci(len(rt_primary_all), len(rt_coded)),
        "lenient_retests_full": len(rt_lenient_all),
        "primary_studies_with_retest": len({r["study_id"] for r in rt_primary_all}),
        "retest_agree": rt_agree_n,
        "retest_disagree": rt_dis_n,
        "retest_mixed": rt_mix_n,
        "six_class_exact_agree": sum(a == b for a, b in zip(rt_la, rt_lb)),
        "six_class_kappa": sl.cohens_kappa(rt_la, rt_lb, categories=rt_classes),
        "binary_retest_kappa": sl.cohens_kappa(rt_bin_a, rt_bin_b),
        "unclear_a": sum(x == "unclear" for x in rt_la),
        "unclear_b": sum(x == "unclear" for x in rt_lb),
        "unclear_both": sum(x == "unclear" and y == "unclear" for x, y in zip(rt_la, rt_lb)),
        "subtype_counts": {
            "total_flagged": len(rt_sub_a),
            "new_data_both": sum(1 for r in rt_primary_all if rt_sub_a.get(r["id"], {}).get("subtype") == "new_data" and rt_sub_b.get(r["id"], {}).get("subtype") == "new_data"),
            "reanalysis_both": sum(1 for r in rt_primary_all if rt_sub_a.get(r["id"], {}).get("subtype") == "reanalysis" and rt_sub_b.get(r["id"], {}).get("subtype") == "reanalysis"),
        },
        "primary_subtype_pairs": dict(Counter(
            f"{rt_sub_a.get(r['id'], {}).get('subtype')}|{rt_sub_b.get(r['id'], {}).get('subtype')}"
            for r in rt_primary_all
        )),
        "table6": {
            "sample_primary": rt_arm_breakdown(rt_sample_papers, sample_in, "primary"),
            "sample_primary_no_self": rt_arm_breakdown(rt_sample_papers, sample_in, "primary_no_self"),
            "sample_lenient": rt_arm_breakdown(rt_sample_papers, sample_in, "lenient"),
            "full_primary": rt_arm_breakdown(rt_coded, full_in, "primary"),
            "full_lenient": rt_arm_breakdown(rt_coded, full_in, "lenient"),
            "sample_primary_new_data": rt_arm_breakdown(rt_sample_papers, sample_in, "primary_new_data"),
            "full_primary_new_data": rt_arm_breakdown(rt_coded, full_in, "primary_new_data"),
        },
    }

    # Table 2 & Table 5 sensitivities (Primary = R7; After content recovery = R12; API text = sensitivity)
    t2 = {
        "sample_primary": arm_row_stats(sample_in, carriers_r7_primary),
        "sample_lenient": arm_row_stats(sample_in, carriers_r7_lenient),
        "sample_after_recovery": arm_row_stats(sample_in, carriers_r12_primary),
        "sample_after_recovery_lenient": arm_row_stats(sample_in, carriers_r12_lenient),
        "sample_api_primary": arm_row_stats(sample_in, carriers_api_primary),
        "sample_api_lenient": arm_row_stats(sample_in, carriers_api_lenient),
        "sample_corr_r7": arm_row_stats(sample_in, carriers_corr_r7_primary),
        "sample_crit_r7": arm_row_stats(sample_in, carriers_crit_r7_primary),
        "sample_corr_r12": arm_row_stats(sample_in, carriers_corr_r12_primary),
        "sample_crit_r12": arm_row_stats(sample_in, carriers_crit_r12_primary),
        "sample_corr_api": arm_row_stats(sample_in, carriers_corr_api_primary),
        "sample_crit_api": arm_row_stats(sample_in, carriers_crit_api_primary),
        "sample_r7_plus_indep": arm_row_stats(sample_in, union_sample_r7),
        "sample_plus_indep": arm_row_stats(sample_in, union_sample_r12),
        "sample_no_retrieved_abs": arm_row_stats(sample_in_no_abs_rec, carriers_r7_primary),
        "sample_either_scope": arm_row_stats(sample_in_either, carriers_r7_primary),
        "sample_coder_a": arm_row_stats(sample_in_a, carriers_r7_primary, arm_key="arm_a"),
        "sample_coder_b": arm_row_stats(sample_in_b, carriers_r7_primary, arm_key="arm_b"),
        "comp_primary": arm_row_stats(comp_in, carriers_r7_primary),
        "comp_after_recovery": arm_row_stats(comp_in, carriers_r12_primary),
        "full_primary": arm_row_stats(full_in, carriers_r7_primary),
        "full_lenient": arm_row_stats(full_in, carriers_r7_lenient),
        "full_after_recovery": arm_row_stats(full_in, carriers_r12_primary),
        "full_after_recovery_lenient": arm_row_stats(full_in, carriers_r12_lenient),
        "logit_sample_primary": logistic_arm_model(sample_in, carriers_r7_primary),
        "logit_full_primary": logistic_arm_model(full_in, carriers_r7_primary),
        "logit_sample_r12": logistic_arm_model(sample_in, carriers_r12_primary),
        "logit_full_r12": logistic_arm_model(full_in, carriers_r12_primary),
    }

    # Power calculations (Section 5.3 & Appendix G) on R7 primary
    p0_samp = t2["sample_primary"]["low"]["x"] / max(1, t2["sample_primary"]["low"]["n"])
    p0_full = t2["full_primary"]["low"]["x"] / max(1, t2["full_primary"]["low"]["n"])
    p0_len = t2["sample_lenient"]["low"]["x"] / max(1, t2["sample_lenient"]["low"]["n"])
    power_stats = {
        "sample_n_high": t2["sample_primary"]["high"]["n"],
        "sample_n_low": t2["sample_primary"]["low"]["n"],
        "sample_p0": p0_samp,
        "sample_power": {str(o): sl.exact_fisher_power(t2["sample_primary"]["high"]["n"], t2["sample_primary"]["low"]["n"], p0_samp, o) for o in (2, 3, 5, 10)},
        "full_n_high": t2["full_primary"]["high"]["n"],
        "full_n_low": t2["full_primary"]["low"]["n"],
        "full_p0": p0_full,
        "full_power": {str(o): sl.exact_fisher_power(t2["full_primary"]["high"]["n"], t2["full_primary"]["low"]["n"], p0_full, o) for o in (2, 3, 5, 10)},
        "req_n_per_arm_or2_p0_samp": sl.equal_arm_sample_size_for_power(p0_samp, 2.0),
        "req_n_per_arm_or3_p0_samp": sl.equal_arm_sample_size_for_power(p0_samp, 3.0),
        "req_n_per_arm_or2_p0_len": sl.equal_arm_sample_size_for_power(p0_len, 2.0),
        "req_n_per_arm_or3_p0_len": sl.equal_arm_sample_size_for_power(p0_len, 3.0),
    }

    # Other design conditions (Section 5.5) on R7 primary + purposive counts
    c3a_counts = {str(v): {"n": sum(w["c3a_both"] == v for w in sample_in), "adv": sum(w["c3a_both"] == v and w["id"] in carriers_r7_primary for w in sample_in), "adv_r12": sum(w["c3a_both"] == v and w["id"] in carriers_r12_primary for w in sample_in)} for v in (0, 1, 2)}
    c4_counts = {str(v): {"n": sum(w["c4_both"] == v for w in sample_in), "adv": sum(w["c4_both"] == v and w["id"] in carriers_r7_primary for w in sample_in), "adv_r12": sum(w["c4_both"] == v and w["id"] in carriers_r12_primary for w in sample_in)} for v in (0, 1, 2)}
    purp_c3a0_orig = sum(pr["original_codes"][2] == "0" for pr in purp_out)
    purp_c42_orig = sum(pr["original_codes"][4] == "2" for pr in purp_out)
    purp_c3a0_rubric = sum(pr["coder_a_c3a"] == 0 and pr["coder_b_c3a"] == 0 for pr in purp_out)
    purp_c42_rubric = sum(pr["coder_a_c4"] == 2 and pr["coder_b_c4"] == 2 for pr in purp_out)

    # Purposive summary & Appendix C sub-analyses
    ph_x_hi, ph_n_hi = len(purp_hand_high & purp_hand_adv), len(purp_hand_high)
    ph_x_lo, ph_n_lo = len(purp_hand_low & purp_hand_adv), len(purp_hand_low)
    pe_x_hi = len(purp_hand_high & purp_ev_adv)
    pe_x_lo = len(purp_hand_low & purp_ev_adv)
    per_x_hi, per_n_hi = len(purp_rubric_high & purp_ev_adv), len(purp_rubric_high)
    per_x_lo, per_n_lo = len(purp_rubric_low & purp_ev_adv), len(purp_rubric_low)
    pp7_x_hi = len(purp_hand_high & purp_carriers_r7_p)
    pp7_x_lo = len(purp_hand_low & purp_carriers_r7_p)
    pr7_x_hi = len(purp_rubric_high & purp_carriers_r7_p)
    pr7_x_lo = len(purp_rubric_low & purp_carriers_r7_p)

    # Appendix C sub-analyses
    def _exp_summary(key: str):
        hi_e = [pr[key] for pr in purp_out if pr["hand_arm"] == "high"]
        lo_e = [pr[key] for pr in purp_out if pr["hand_arm"] == "low"]
        t_h, t_l = sum(hi_e), sum(lo_e)
        rr, rr_lo, rr_hi = sl.exact_rate_ratio_ci(ph_x_hi, t_h, ph_x_lo, t_l)
        return {
            "high": {"mean": statistics.mean(hi_e), "median": statistics.median(hi_e), "total_sy": t_h, "rate_100sy": 100 * ph_x_hi / t_h if t_h else 0.0},
            "low": {"mean": statistics.mean(lo_e), "median": statistics.median(lo_e), "total_sy": t_l, "rate_100sy": 100 * ph_x_lo / t_l if t_l else 0.0},
            "rate_ratio": {"rr": rr, "lo": rr_lo, "hi": rr_hi},
        }

    def _subgroup_fisher(items):
        h = [pr for pr in items if pr["hand_arm"] == "high"]
        l = [pr for pr in items if pr["hand_arm"] == "low"]
        xh = sum(pr["hand_outcome"] == "adv" for pr in h)
        xl = sum(pr["hand_outcome"] == "adv" for pr in l)
        return {"high": wdict(xh, len(h)), "low": wdict(xl, len(l)), "fisher_p": sl.fisher_exact_two_sided(xh, len(h), xl, len(l))}

    hl_purp = [pr for pr in purp_out if pr["hand_arm"] in ("high", "low")]
    med_cpy = statistics.median([pr["citations_per_year"] for pr in hl_purp])
    pp_purp = [
        {"study_key": pr["study_key"], "hand_arm": pr["hand_arm"], "hand_outcome": pr["hand_outcome"], "comments": pr["pubpeer_comments"]}
        for pr in purp_out if pr["pubpeer_comments"] > 0
    ]

    appendix_c = {
        "n_nsc": sum(pr["tier"] == "NSC" for pr in purp_out),
        "n_non_nsc": sum(pr["tier"] != "NSC" for pr in purp_out),
        "eras": {
            "2016-2019": sum(pr["year"] <= 2019 for pr in purp_out),
            "2020-2023": sum(2020 <= pr["year"] <= 2023 for pr in purp_out),
            "2024-2025": sum(pr["year"] >= 2024 for pr in purp_out),
        },
        "exposure_exact": _exp_summary("exposure_exact"),
        "exposure_2026_minus_year": _exp_summary("exposure_2026_minus_year"),
        "nsc_split": _subgroup_fisher([pr for pr in purp_out if pr["tier"] == "NSC"]),
        "non_nsc_split": _subgroup_fisher([pr for pr in purp_out if pr["tier"] != "NSC"]),
        "median_citations_per_year": med_cpy,
        "above_median_cpy": _subgroup_fisher([pr for pr in hl_purp if pr["citations_per_year"] > med_cpy]),
        "at_or_below_median_cpy": _subgroup_fisher([pr for pr in hl_purp if pr["citations_per_year"] <= med_cpy]),
        "pubpeer_threads": pp_purp,
        "c3a_0_original": purp_c3a0_orig,
        "c4_2_original": purp_c42_orig,
        "c3a_0_rubric": purp_c3a0_rubric,
        "c4_2_rubric": purp_c42_rubric,
    }

    sample_block_oa_ids = {w["id"].split("/")[-1] for w in frame if w["split"] == "sample"}
    full_frame_oa_ids = {w["id"].split("/")[-1] for w in frame}
    purp_non_adv = [pr for pr in purp_out if pr["hand_outcome"] != "adv"]
    purposive_stats = {
        "n": len(purp_out),
        "dois_count": sum(bool(p.get("doi")) for p in purp_raw),
        "in_sample_block_count": sum(p["id"].split("/")[-1] in sample_block_oa_ids for p in purp_raw),
        "in_full_frame_count": sum(p["id"].split("/")[-1] in full_frame_oa_ids for p in purp_raw),
        "non_carriers_pipeline_r7_primary": sum(pr["pipeline_r7_primary"] != "none" for pr in purp_non_adv),
        "non_carriers_pipeline_r7_lenient": sum(pr["pipeline_r7_lenient"] != "none" for pr in purp_non_adv),
        "sy_2026_by_arm": {a: round(sum(pr["exposure_2026_minus_year"] for pr in purp_out if pr["hand_arm"] == a), 1) for a in ("high", "low", "middle")},
        "sy_exact_by_arm": {a: round(sum(pr["exposure_exact"] for pr in purp_out if pr["hand_arm"] == a), 1) for a in ("high", "low", "middle")},
        "hand_arm_adv": {"high": wdict(ph_x_hi, ph_n_hi), "low": wdict(ph_x_lo, ph_n_lo), "fisher_p": sl.fisher_exact_two_sided(ph_x_hi, ph_n_hi, ph_x_lo, ph_n_lo)},
        "evidence_both_hand_arm": {"high": wdict(pe_x_hi, ph_n_hi), "low": wdict(pe_x_lo, ph_n_lo), "fisher_p": sl.fisher_exact_two_sided(pe_x_hi, ph_n_hi, pe_x_lo, ph_n_lo)},
        "evidence_both_rubric_arm": {"high": wdict(per_x_hi, per_n_hi), "low": wdict(per_x_lo, per_n_lo), "fisher_p": sl.fisher_exact_two_sided(per_x_hi, per_n_hi, per_x_lo, per_n_lo)},
        "evidence_agree_a_hand": sum((pr["hand_outcome"] == "adv") == (pr["ev_coder_a"] == "adv") for pr in purp_out),
        "evidence_agree_b_hand": sum((pr["hand_outcome"] == "adv") == (pr["ev_coder_b"] == "adv") for pr in purp_out),
        "pipeline_r7_hand_arm": {"high": wdict(pp7_x_hi, ph_n_hi), "low": wdict(pp7_x_lo, ph_n_lo), "fisher_p": sl.fisher_exact_two_sided(pp7_x_hi, ph_n_hi, pp7_x_lo, ph_n_lo)},
        "pipeline_r7_rubric_arm": {"high": wdict(pr7_x_hi, per_n_hi), "low": wdict(pr7_x_lo, per_n_lo), "fisher_p": sl.fisher_exact_two_sided(pr7_x_hi, per_n_hi, pr7_x_lo, per_n_lo)},
        "c2d_agree_a_hand": sum(pla[p["study_key"]]["c2d"] == int(p["original_codes"][1]) for p in purp_raw),
        "c2d_agree_b_hand": sum(plb[p["study_key"]]["c2d"] == int(p["original_codes"][1]) for p in purp_raw),
        "c2d_kappa_ab": sl.cohens_kappa([pla[p["study_key"]]["c2d"] for p in purp_raw], [plb[p["study_key"]]["c2d"] for p in purp_raw]),
        "c3a_kappa_ab": sl.cohens_kappa([pla[p["study_key"]]["c3a"] for p in purp_raw], [plb[p["study_key"]]["c3a"] for p in purp_raw]),
        "c4_kappa_ab": sl.cohens_kappa([pla[p["study_key"]]["c4"] for p in purp_raw], [plb[p["study_key"]]["c4"] for p in purp_raw]),
        "appendix_c": appendix_c,
        "rows": purp_out,
    }

    # Figure 1 rows top-to-bottom
    figure1_rows = [
        {"label": "Purposive, hand record", "high": wdict(ph_x_hi, ph_n_hi), "low": wdict(ph_x_lo, ph_n_lo)},
        {"label": "Purposive, both coders", "high": wdict(pe_x_hi, ph_n_hi), "low": wdict(pe_x_lo, ph_n_lo)},
        {"label": "Systematic, lenient", "high": t2["sample_lenient"]["high"], "low": t2["sample_lenient"]["low"]},
        {"label": "Systematic, primary", "high": t2["sample_primary"]["high"], "low": t2["sample_primary"]["low"]},
        {"label": "Full frame, primary", "high": t2["full_primary"]["high"], "low": t2["full_primary"]["low"]},
    ]

    sample_letter_s2 = [c for c in s2_sample_in if c["route"] == "letter_route"]
    comp_in_ids = {w["id"] for w in comp_in}
    comp_in_cands = [c for c in cands if c["study_corpus"] == "frame" and c["study_id"] in comp_in_ids]
    comp_all_cands = [c for c in cands if c["study_corpus"] == "frame" and c.get("study_split") == "completion"]
    purp_all_cands = [c for c in cands if c["study_corpus"] == "purposive"]

    summary = {
        "cutoff_date": CUTOFF_DATE.isoformat(),
        "design": design_stats,
        "verdict_flow": {
            "sample_candidates_total": len(sample_cands),
            "sample_studies_with_cand": len({c["study_id"] for c in sample_cands}),
            "sample_stage1_screened": len(s1_pairs_a),
            "sample_stage1_passed_either": sum(a or b for a, b in zip(s1_pairs_a, s1_pairs_b)),
            "sample_stage1_kappa": sl.cohens_kappa(s1_pairs_a, s1_pairs_b),
            "sample_stage2_judged": len(s2_sample_in),
            "sample_studies_with_stage2": len({c["study_id"] for c in s2_sample_in}),
            "sample_letter_route_stage2": len(sample_letter_s2),
            "sample_letter_route_both_neither": sum(api_a[c["id"]]["verdict"] == "neither" and api_b[c["id"]]["verdict"] == "neither" for c in sample_letter_s2),
            "comp_in_scope_cands": len(comp_in_cands),
            "comp_in_scope_stage2": sum(c["id"] in api_a and c["id"] in api_b for c in comp_in_cands),
            "comp_all_cands": len(comp_all_cands),
            "comp_all_stage2": sum(c["id"] in api_a and c["id"] in api_b for c in comp_all_cands),
            "purposive_cands": len(purp_all_cands),
            "purposive_stage2": sum(c["id"] in api_a and c["id"] in api_b for c in purp_all_cands),
            "purposive_letter_route": sum(c["route"] == "letter_route" for c in purp_all_cands),
            "sample_stage2_api_agree": sum(a == b for a, b in zip(s2_frame_in_api_a, s2_frame_in_api_b)),
            "sample_stage2_api_kappa": sl.cohens_kappa(s2_frame_in_api_a, s2_frame_in_api_b),
            "sample_stage2_r7_agree": sum(a == b for a, b in zip(s2_frame_in_r7_a, s2_frame_in_r7_b)),
            "sample_stage2_r7_kappa": sl.cohens_kappa(s2_frame_in_r7_a, s2_frame_in_r7_b),
            "text_recovery_stats": rec_stats_file,
            "linked_notices_total": rec_stats_file.get("linked_notices_total", 0),
            "linked_notices_recovered": rec_stats_file.get("linked_notices_recovered", 0),
            "linked_fulltext_changes_r7": linked_fulltext_changes_r7,
            "recovery_changes_r12": recovery_changes_r12,
            "stage2_retrievability_sample": retr_sample,
            "stage2_retrievability_full": retr_full,
            "sample_by_route": {rt: sum(c["route"] == rt for c in sample_cands) for rt in sorted({c["route"] for c in sample_cands})},
            "sample_carriers_api_primary": x_samp_api,
            "sample_carriers_api_primary_ci": sl.wilson_ci(x_samp_api, n_samp),
            "sample_carriers_api_lenient": len(carriers_api_lenient & sample_in_ids),
            "sample_carriers_r7_primary": x_samp_r7,
            "sample_carriers_r7_primary_ci": sl.wilson_ci(x_samp_r7, n_samp),
            "sample_carriers_r7_lenient": x_samp_len_r7,
            "sample_carriers_r7_lenient_ci": sl.wilson_ci(x_samp_len_r7, n_samp),
            "sample_carriers_r12_primary": x_samp_r12,
            "sample_carriers_r12_primary_ci": sl.wilson_ci(x_samp_r12, n_samp),
            "sample_carriers_r12_lenient": len(carriers_r12_lenient & sample_in_ids),
            "sample_corr_r7_primary": len(carriers_corr_r7_primary & sample_in_ids),
            "sample_crit_r7_primary": len(carriers_crit_r7_primary & sample_in_ids),
            "sample_corr_r12_primary": len(carriers_corr_r12_primary & sample_in_ids),
            "sample_crit_r12_primary": len(carriers_crit_r12_primary & sample_in_ids),
            "full_carriers_api_primary": x_full_api,
            "full_carriers_r7_primary": x_full_r7,
            "full_carriers_r7_primary_ci": sl.wilson_ci(x_full_r7, n_full),
            "full_carriers_r12_primary": x_full_r12,
            "full_carriers_r12_primary_ci": sl.wilson_ci(x_full_r12, n_full),
            "confirmations_full": len(carriers_conf_full_r7 & frame_in_ids),
            "confirmations_partial": len(carriers_conf_part_r7 & frame_in_ids),
            "confirmations_full_r12": len(carriers_conf_full_r12 & frame_in_ids),
            "confirmations_partial_r12": len(carriers_conf_part_r12 & frame_in_ids),
            "median_lag_years_r7": median_lag_r7,
            "median_lag_years_r12": median_lag_r12,
            "median_lag_years_r12_full": median_lag_r12_full,
            "lags_by_study_r7": lags_r7,
            "lags_by_study_r12": lags_r12,
            "pubpeer_sample_in": pp_sample_in,
            "pubpeer_full_in": pp_full_in,
            "rw_rows": rw_all["rw_rows"],
            "rw_all_frame_hits": len(rw_all["hits"]),
            "rw_hits_detail": rw_all["hits"],
            "carrier_details": carrier_details,
        },
        "table2": t2,
        "recall": recall_stats,
        "retests": retest_stats,
        "power": power_stats,
        "other_conditions": {
            "c3a": c3a_counts,
            "c4": c4_counts,
            "purposive_c3a_0_original": purp_c3a0_orig,
            "purposive_c4_2_original": purp_c42_orig,
            "purposive_c3a_0_rubric": purp_c3a0_rubric,
            "purposive_c4_2_rubric": purp_c42_rubric,
        },
        "purposive": purposive_stats,
        "figure1_rows": figure1_rows,
    }

    try:
        import analyze_expansion
        exp_res = analyze_expansion.compute_expansion(summary)
        if exp_res.get("available"):
            summary["expansion"] = exp_res
    except ImportError:
        pass

    out_json = os.path.join(BASE, "data", "summary_results.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"Wrote {out_json}")
    print(f"Sample ({n_samp}): API {x_samp_api}, R7 primary {x_samp_r7} ({100*x_samp_r7/n_samp:.2f}%), R12 {x_samp_r12} ({100*x_samp_r12/n_samp:.2f}%), R7 lenient {x_samp_len_r7} ({100*x_samp_len_r7/n_samp:.2f}%)")
    print(f"Full ({n_full}): API {x_full_api}, R7 primary {x_full_r7} ({100*x_full_r7/n_full:.2f}%), R12 {x_full_r12} ({100*x_full_r12/n_full:.2f}%)")
    print(f"Lag (sample median): R7={median_lag_r7}, R12={median_lag_r12}")
    print(f"Purposive ev (hand arm): H={pe_x_hi}/{ph_n_hi}, L={pe_x_lo}/{ph_n_lo}, agree A={purposive_stats['evidence_agree_a_hand']}/36, B={purposive_stats['evidence_agree_b_hand']}/36")
    print(f"Recall: title={ts_k}/{cit_m}, letter={lt_k}/{cit_m}, either={cit_k}/{cit_m}, link_r7={link_k_r7}/{link_m_r7}, indep(r7/r12)={ind_k_r7}/{ind_k_r12} of {ind_m}, purp(r7/r12)={purp_hand_adv_counted_r7_p}/{purp_hand_adv_counted_r12_p} of {purp_hand_adv_tot}")


if __name__ == "__main__":
    main()
