#!/usr/bin/env python3
"""Unit tests for stats_lib.py and integration checks for Rules R1-R13 on released data."""

import gzip
import json
import math
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
BASE = os.path.dirname(CODE)
if CODE not in sys.path:
    sys.path.insert(0, CODE)

import stats_lib as sl


class TestStatsPrimitives(unittest.TestCase):
    def test_fisher_exact_known(self):
        # Identical proportions -> p = 1.0
        self.assertAlmostEqual(sl.fisher_exact_two_sided(2, 10, 2, 10), 1.0, places=6)
        # Lady tasting tea: (4,0; 0,4) -> two-sided 2/70
        self.assertAlmostEqual(sl.fisher_exact_two_sided(4, 4, 0, 4), 2.0 / 70.0, places=8)
        # Reference 2x2 contingency table: 5/16 vs 0/19
        p = sl.fisher_exact_two_sided(5, 16, 0, 19)
        self.assertAlmostEqual(p, 0.013, delta=0.002)

    def test_wilson_ci(self):
        p, lo, hi = sl.wilson_ci(6, 402)
        self.assertAlmostEqual(p, 6 / 402, places=6)
        self.assertTrue(0.006 < lo < 0.008)
        self.assertTrue(0.030 < hi < 0.034)
        # Boundary x = 0
        p0, l0, h0 = sl.wilson_ci(0, 100)
        self.assertEqual(p0, 0.0)
        self.assertEqual(l0, 0.0)
        self.assertTrue(0.03 < h0 < 0.04)

    def test_clopper_pearson_ci(self):
        p, lo, hi = sl.clopper_pearson_ci(10, 402)
        self.assertAlmostEqual(p, 10 / 402, places=6)
        self.assertTrue(0.011 < lo < 0.014)
        self.assertTrue(0.043 < hi < 0.047)
        _, l0, h0 = sl.clopper_pearson_ci(0, 20)
        self.assertEqual(l0, 0.0)
        self.assertAlmostEqual(h0, 1.0 - 0.025 ** (1 / 20), places=5)

    def test_newcombe_rd_ci(self):
        rd, lo, hi = sl.newcombe_rd_ci(1, 85, 4, 250)
        self.assertAlmostEqual(rd, 1 / 85 - 4 / 250, places=6)
        self.assertTrue(-0.04 < lo < -0.02)
        self.assertTrue(0.03 < hi < 0.06)

    def test_mantel_haenszel_or(self):
        # Four-stratum Mantel-Haenszel reference case: (0,7,2,12), (0,8,1,47), (1,32,0,48), (0,37,1,139)
        or_mh, lo, hi = sl.mantel_haenszel_or([(0, 7, 2, 12), (0, 8, 1, 47), (1, 32, 0, 48), (0, 37, 1, 139)])
        self.assertAlmostEqual(or_mh, 0.58, delta=0.05)
        self.assertTrue(0.03 < lo < 0.12)
        self.assertTrue(4.0 < hi < 8.0)

    def test_cohens_kappa(self):
        self.assertAlmostEqual(sl.cohens_kappa([0, 1, 0, 1], [0, 1, 0, 1]), 1.0, places=6)
        self.assertAlmostEqual(sl.cohens_kappa([0, 0, 1, 1], [1, 1, 0, 0]), -1.0, places=6)
        kw = sl.cohens_kappa([0, 1, 2, 0, 2], [0, 1, 2, 1, 2], weighted=True, categories=[0, 1, 2])
        self.assertTrue(0.7 < kw < 1.0)

    def test_irls_logistic(self):
        rng = random.Random(42)
        X, y = [], []
        for _ in range(300):
            x = rng.gauss(0, 1)
            p = 1.0 / (1.0 + math.exp(-(0.2 + 1.1 * x)))
            X.append([1.0, x])
            y.append(1 if rng.random() < p else 0)
        fit = sl.irls_logistic(X, y)
        self.assertTrue(fit["converged"])
        self.assertAlmostEqual(fit["beta"][1], 1.1, delta=0.4)

    def test_chapman(self):
        c = sl.chapman_capture_recapture(12, 13, 7)
        self.assertAlmostEqual(c["n_hat"], (13 * 14) / 8 - 1, places=6)
        self.assertEqual(c["observed"], 18)

    def test_exact_power(self):
        pwr = sl.exact_fisher_power(85, 250, 4 / 250, 2.0)
        self.assertAlmostEqual(pwr, 0.13, delta=0.04)


class TestDataIntegration(unittest.TestCase):
    def test_rules_match_summary(self):
        s_path = os.path.join(BASE, "data", "summary_results.json")
        if not os.path.exists(s_path):
            self.skipTest("summary_results.json not generated yet")
        def load_json(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)

        def load_jsonl(path):
            with open(path, encoding="utf-8") as f:
                return [json.loads(line) for line in f]

        summary = load_json(s_path)
        frame = load_jsonl(os.path.join(BASE, "data", "frame_works.jsonl"))
        la = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))}
        lb = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))}
        # Rule R1: both coders say in
        in_sample = [w["id"] for w in frame if w["split"] == "sample" and la[w["id"]]["scope"] == "in" and lb[w["id"]]["scope"] == "in"]
        self.assertEqual(len(in_sample), summary["design"]["sample_in_scope"])
        # Rule R2: arm counts sum to in-scope
        hi = sum(la[i]["c2d"] == 2 and lb[i]["c2d"] == 2 for i in in_sample)
        lo = sum(la[i]["c2d"] == 0 and lb[i]["c2d"] == 0 for i in in_sample)
        mid = len(in_sample) - hi - lo
        self.assertEqual(hi, summary["design"]["sample_arms"]["high"])
        self.assertEqual(lo, summary["design"]["sample_arms"]["low"])
        self.assertEqual(mid, summary["design"]["sample_arms"]["middle"])
        # Rules R3-R5, R7, R12: check carrier counts directly against raw API & recovery labels
        cands = load_jsonl(os.path.join(BASE, "data", "verdict_candidates.jsonl"))
        api_a = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "stage2_api_coder_a.jsonl"))}
        api_b = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "stage2_api_coder_b.jsonl"))}
        rec_a = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "stage2_rec_coder_a.jsonl"))}
        rec_b = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "stage2_rec_coder_b.jsonl"))}
        rec_meta = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "stage2_recovered.jsonl"))}
        in_sample_set = set(in_sample)
        CNT = ("correction", "critique")

        api_carriers = {
            c["study_id"] for c in cands
            if c["study_corpus"] == "frame" and c["study_id"] in in_sample_set
            and c["id"] in api_a and c["id"] in api_b
            and api_a[c["id"]]["verdict"] in CNT and api_b[c["id"]]["verdict"] in CNT
        }
        r7_carriers = {
            c["study_id"] for c in cands
            if c["study_corpus"] == "frame" and c["study_id"] in in_sample_set
            and c["id"] in api_a and c["id"] in api_b
            and (rec_a[c["id"]]["verdict"] if (c["id"] in rec_meta and rec_meta[c["id"]].get("is_linked_notice") and c["id"] in rec_a) else api_a[c["id"]]["verdict"]) in CNT
            and (rec_b[c["id"]]["verdict"] if (c["id"] in rec_meta and rec_meta[c["id"]].get("is_linked_notice") and c["id"] in rec_b) else api_b[c["id"]]["verdict"]) in CNT
        }
        r12_carriers = {
            c["study_id"] for c in cands
            if c["study_corpus"] == "frame" and c["study_id"] in in_sample_set
            and c["id"] in api_a and c["id"] in api_b
            and (rec_a[c["id"]]["verdict"] if c["id"] in rec_a else api_a[c["id"]]["verdict"]) in CNT
            and (rec_b[c["id"]]["verdict"] if c["id"] in rec_b else api_b[c["id"]]["verdict"]) in CNT
        }
        self.assertEqual(len(api_carriers), summary["verdict_flow"]["sample_carriers_api_primary"])
        self.assertEqual(len(r7_carriers), summary["verdict_flow"]["sample_carriers_r7_primary"])
        self.assertEqual(len(r12_carriers), summary["verdict_flow"]["sample_carriers_r12_primary"])

        # Purposive evidence coding (PE_01..PE_12)
        pe_rows = load_jsonl(os.path.join(BASE, "data", "purposive_evidence.jsonl"))
        pe_a = {r["id"]: r["verdict"] for r in load_jsonl(os.path.join(BASE, "data", "labels", "purposive_evidence_coder_a.jsonl"))}
        pe_b = {r["id"]: r["verdict"] for r in load_jsonl(os.path.join(BASE, "data", "labels", "purposive_evidence_coder_b.jsonl"))}
        self.assertEqual(len(pe_rows), 12)
        purp = load_jsonl(os.path.join(BASE, "data", "purposive_works.jsonl"))
        self.assertEqual(len(purp), 36)
        purp_arm = {p["study_key"]: p["hand_arm"] for p in purp}
        ev_adv_sk = {r["study_key"] for r in pe_rows if pe_a[r["id"]] in CNT and pe_b[r["id"]] in CNT}
        self.assertEqual(sum(purp_arm[s] == "high" for s in ev_adv_sk), summary["purposive"]["evidence_both_hand_arm"]["high"]["x"])
        self.assertEqual(sum(purp_arm[s] == "low" for s in ev_adv_sk), summary["purposive"]["evidence_both_hand_arm"]["low"]["x"])

        # Rules R8-R9: verify re-test counts directly from raw labels
        rt_samples = load_jsonl(os.path.join(BASE, "data", "retest_samples.jsonl"))
        rt_a = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "retest_coder_a.jsonl"))}
        rt_b = {r["id"]: r for r in load_jsonl(os.path.join(BASE, "data", "labels", "retest_coder_b.jsonl"))}
        in_full_set = {w["id"] for w in frame if la[w["id"]]["scope"] == "in" and lb[w["id"]]["scope"] == "in"}
        RT = {"retest_agree", "retest_disagree", "retest_mixed"}
        rt_pri = [r["id"] for r in rt_samples if r["study_id"] in in_full_set and rt_a[r["id"]]["label"] in RT and rt_b[r["id"]]["label"] in RT]
        rt_len = [r["id"] for r in rt_samples if r["study_id"] in in_full_set and (rt_a[r["id"]]["label"] in RT or rt_b[r["id"]]["label"] in RT)]
        self.assertEqual(len(rt_pri), summary["retests"]["primary_retests_full"])
        self.assertEqual(len(rt_len), summary["retests"]["lenient_retests_full"])
        sub_a_path = os.path.join(BASE, "data", "labels", "retest_subtype_coder_a.jsonl")
        sub_b_path = os.path.join(BASE, "data", "labels", "retest_subtype_coder_b.jsonl")
        if os.path.exists(sub_a_path) and os.path.exists(sub_b_path):
            sa_map = {r["id"]: r["subtype"] for r in load_jsonl(sub_a_path)}
            sb_map = {r["id"]: r["subtype"] for r in load_jsonl(sub_b_path)}
            nd_both = sum(1 for rid in rt_pri if sa_map.get(rid) == "new_data" and sb_map.get(rid) == "new_data")
            self.assertEqual(nd_both, summary["retests"]["subtype_counts"]["new_data_both"])

        # Rule R13: known-events critique counts match raw JSONL
        ke = load_jsonl(os.path.join(BASE, "data", "known_events.jsonl"))
        ke_a = {r["id"]: r["verdict"] for r in load_jsonl(os.path.join(BASE, "data", "labels", "known_coder_a.jsonl"))}
        ke_b = {r["id"]: r["verdict"] for r in load_jsonl(os.path.join(BASE, "data", "labels", "known_coder_b.jsonl"))}
        ke_crit = [r for r in ke if ke_a[r["id"]] == "critique" or ke_b[r["id"]] == "critique"]
        self.assertEqual(len(ke_crit), summary["recall"]["known_critiques_either"])
        self.assertEqual(sum(r["found_by_either_citation"] for r in ke_crit), summary["recall"]["either_citation_recall"]["k"])

        # Independent set size uncontaminated & Table 1 has 12 rows
        ind = load_jsonl(os.path.join(BASE, "data", "independent_set_raw.jsonl"))
        self.assertEqual(len(ind), 457)
        self.assertEqual(len(summary["recall"]["table1"]), 12)

        # Auxiliary golden-prose summary fields
        self.assertEqual(summary["design"]["sample_recovered_abstracts"], 117)
        self.assertEqual(summary["design"]["sample_coded_no_abstract"], 1)
        self.assertEqual(summary["design"]["comp_recovered_abstracts"], 68)
        self.assertEqual(summary["verdict_flow"]["sample_studies_with_cand"], 257)
        self.assertEqual(summary["verdict_flow"]["sample_studies_with_stage2"], 91)
        self.assertEqual(summary["verdict_flow"]["sample_letter_route_stage2"], 26)
        self.assertEqual(summary["verdict_flow"]["sample_letter_route_both_neither"], 26)
        self.assertEqual(summary["purposive"]["dois_count"], 34)
        self.assertEqual(summary["purposive"]["in_sample_block_count"], 11)
        self.assertEqual(summary["purposive"]["in_full_frame_count"], 15)
        self.assertEqual(summary["purposive"]["non_carriers_pipeline_r7_primary"], 0)
        self.assertEqual(summary["purposive"]["non_carriers_pipeline_r7_lenient"], 0)
        self.assertEqual(sum(summary["retests"]["primary_subtype_pairs"].values()), summary["retests"]["primary_retests_full"])

        # Frame uniqueness and split size
        self.assertEqual(len({w["id"] for w in frame}), len(frame))
        self.assertEqual(sum(w["split"] == "sample" for w in frame), 1279)

        # Compressed citation-context corpus integrity (GitHub-safe <30 MiB)
        ctx_gz = os.path.join(BASE, "data", "all_s2_contexts.jsonl.gz")
        self.assertTrue(os.path.exists(ctx_gz))
        first_line = last_line = None
        ctx_count = 0
        with gzip.open(ctx_gz, "rt", encoding="utf-8") as gf:
            for line in gf:
                if ctx_count == 0:
                    first_line = line
                last_line = line
                ctx_count += 1
        self.assertEqual(ctx_count, 56032)
        self.assertIn("study_id", json.loads(first_line))
        self.assertIn("study_id", json.loads(last_line))

    def test_expansion_integrity(self):
        import hashlib
        s_path = os.path.join(BASE, "data", "summary_results.json")
        if not os.path.exists(s_path):
            self.skipTest("summary_results.json not generated yet")
        with open(s_path, encoding="utf-8") as f:
            summary = json.load(f)
        if "expansion" not in summary or not summary["expansion"].get("available"):
            self.skipTest("expansion results not available")
        exp_s = summary["expansion"]

        # 1. Exact OpenAlex expansion ID lists & SHA-256 hashes
        for fn, expected_n, expected_sha in (
            ("expansion_ids_2024_25.txt", 1196, "bd277def00867270e3d7d554546866df16d78095a64bb7b75ff6cceef1310817"),
            ("expansion_ids_ncomms.txt", 3117, "3dbdcae217cddffffcebce9188064c5076af4a0b1badf3fce489029fd9bd8bbd"),
        ):
            with open(os.path.join(BASE, "data", fn), "rb") as f:
                raw_bytes = f.read()
            lines = [l for l in raw_bytes.decode("utf-8").splitlines() if l.strip()]
            self.assertEqual(len(lines), expected_n)
            self.assertEqual(len(set(lines)), expected_n)
            self.assertEqual(hashlib.sha256(raw_bytes).hexdigest(), expected_sha)

        # 2. Calibration anchors >= 18/20 across all 4 sets
        with open(os.path.join(BASE, "data", "exp_calibration_scores.json"), encoding="utf-8") as f:
            cal = json.load(f)
        for k in ("stage1_2024_25", "stage1_ncomms", "stage2_2024_25", "stage2_ncomms"):
            self.assertEqual(cal[k]["total"], 20)
            self.assertGreaterEqual(cal[k]["coder_a"], 18)
            self.assertGreaterEqual(cal[k]["coder_b"], 18)

        # 3. AI-hardware clarification rule recomputed directly from raw labels
        def _lm(rel, is_gz=False):
            p = os.path.join(BASE, "data", rel)
            op = gzip.open if is_gz else open
            with op(p, "rt", encoding="utf-8") as f:
                return {json.loads(l)["id"]: json.loads(l) for l in f if l.strip()}

        with open(os.path.join(BASE, "data", "frame_works.jsonl"), encoding="utf-8") as f:
            frame = [json.loads(l) for l in f if l.strip()]
        with open(os.path.join(BASE, "data", "expansion_works.jsonl"), encoding="utf-8") as f:
            exp_w = [json.loads(l) for l in f if l.strip()]
        da16, db16 = _lm("labels/design_labels_coder_a.jsonl"), _lm("labels/design_labels_coder_b.jsonl")
        ha16, hb16 = _lm("labels/hw_2016_23_coder_a.jsonl"), _lm("labels/hw_2016_23_coder_b.jsonl")

        clar_16_ids = {
            w["id"] for w in frame
            if da16[w["id"]]["scope"] == "in" and db16[w["id"]]["scope"] == "in"
            and not ha16.get(w["id"], {}).get("ai_hardware", False)
            and not hb16.get(w["id"], {}).get("ai_hardware", False)
        }
        self.assertEqual(len(clar_16_ids), exp_s["hardware_clarification"]["2016_23"]["clarified_in_both"])

        clar_new_ids = set()
        arm_map = {}
        for w in frame:
            if w["id"] in clar_16_ids:
                ca, cb = da16[w["id"]]["c2d"], db16[w["id"]]["c2d"]
                arm_map[w["id"]] = "high" if (ca == 2 and cb == 2) else ("low" if (ca == 0 and cb == 0) else "middle")
        for g in ("2024_25", "ncomms"):
            da, db = _lm(f"labels/exp_design_{g}_coder_a.jsonl"), _lm(f"labels/exp_design_{g}_coder_b.jsonl")
            ha, hb = _lm(f"labels/exp_hw_{g}_coder_a.jsonl"), _lm(f"labels/exp_hw_{g}_coder_b.jsonl")
            g_clar = set()
            for w in exp_w:
                if w["source_group"] != g:
                    continue
                wid = w["id"]
                if da[wid]["scope"] == "in" and db[wid]["scope"] == "in" and not ha.get(wid, {}).get("ai_hardware", False) and not hb.get(wid, {}).get("ai_hardware", False):
                    g_clar.add(wid)
                    clar_new_ids.add(wid)
                    ca, cb = da[wid]["c2d"], db[wid]["c2d"]
                    arm_map[wid] = "high" if (ca == 2 and cb == 2) else ("low" if (ca == 0 and cb == 0) else "middle")
            self.assertEqual(len(g_clar), exp_s["hardware_clarification"][g]["clarified_in_both"])

        # 4. Combined-frame R7 primary carrier counts directly from raw JSONL labels
        CNT = ("correction", "critique")
        carriers = set()
        for c_fn, aa_fn, ab_fn, ra_fn, rb_fn, rm_fn, is_frame in (
            ("verdict_candidates.jsonl", "labels/stage2_api_coder_a.jsonl", "labels/stage2_api_coder_b.jsonl", "labels/stage2_rec_coder_a.jsonl", "labels/stage2_rec_coder_b.jsonl", "stage2_recovered.jsonl", True),
            ("exp_verdict_candidates.jsonl", "labels/exp_stage2_api_coder_a.jsonl", "labels/exp_stage2_api_coder_b.jsonl", "labels/exp_stage2_rec_coder_a.jsonl", "labels/exp_stage2_rec_coder_b.jsonl", "exp_stage2_recovered.jsonl", False),
        ):
            aa, ab, ra, rb, rm = _lm(aa_fn), _lm(ab_fn), _lm(ra_fn), _lm(rb_fn), _lm(rm_fn)
            with open(os.path.join(BASE, "data", c_fn), encoding="utf-8") as f:
                for line in f:
                    c = json.loads(line)
                    if is_frame and c.get("study_corpus") != "frame":
                        continue
                    cid, sid = c["id"], c["study_id"]
                    if cid not in aa or cid not in ab:
                        continue
                    is_l = cid in rm and rm[cid].get("is_linked_notice")
                    va = ra[cid]["verdict"] if (is_l and cid in ra) else aa[cid]["verdict"]
                    vb = rb[cid]["verdict"] if (is_l and cid in rb) else ab[cid]["verdict"]
                    if va in CNT and vb in CNT:
                        carriers.add(sid)

        comb_ids = clar_16_ids | clar_new_ids
        c_p = exp_s["table8_adverse"]["combined_primary_r7"]
        self.assertEqual(len(comb_ids), c_p["n_total"])
        self.assertEqual(sum(1 for i in comb_ids if arm_map[i] == "high" and i in carriers), c_p["high"]["x"])
        self.assertEqual(sum(1 for i in comb_ids if arm_map[i] == "low" and i in carriers), c_p["low"]["x"])
        self.assertEqual(sum(1 for i in comb_ids if arm_map[i] == "middle" and i in carriers), c_p["middle"]["x"])
        self.assertEqual(len(exp_s["table9"]), 12)

        # 5. Compressed expansion file integrity & GitHub-safe size (<45 MiB)
        for rel in (
            "data/exp_retest_samples.jsonl.gz",
            "data/exp_s2_dispute_contexts.jsonl.gz",
            "data/labels/exp_retest_coder_a.jsonl.gz",
            "data/labels/exp_retest_coder_b.jsonl.gz",
        ):
            p = os.path.join(BASE, rel)
            self.assertTrue(os.path.exists(p), rel)
            self.assertLess(os.path.getsize(p), 45 * 1024 * 1024)
            with gzip.open(p, "rt", encoding="utf-8") as gf:
                n_lines = sum(1 for l in gf if json.loads(l))
            self.assertGreater(n_lines, 0)
        self.assertEqual(exp_s["retests_newer"]["coded_papers"], 1518)


if __name__ == "__main__":
    unittest.main()
