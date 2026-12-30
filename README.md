# Checked Claims Are Rare in AI for Science: Verdicts, Re-tests and a Check with Measured Recall

[**Haolin Guo**](https://hlguo1.github.io/) (Columbia University, [`hg2691@columbia.edu`](mailto:hg2691@columbia.edu) · [Google Scholar](https://scholar.google.com/citations?user=U6IoAjQAAAAJ&hl=en) · [ORCID](https://orcid.org/0000-0001-5704-3616)), **Zhiruo Zhao** (Barnard College), and **Shuyan Chen** (Barnard College)

![Python 3.10+ stdlib only](https://img.shields.io/badge/Python-3.10%2B%20stdlib%20only-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-green)
![Tests: 11/11 passing](https://img.shields.io/badge/Tests-11%2F11%20passing-brightgreen)

Official research supplement for *Checked Claims Are Rare in AI for Science: Verdicts, Re-tests and a Check with Measured Recall* — containing the complete Python analysis and collection code, coding rubrics, normalized bibliographic datasets, blind coding packets, raw dual-coder labels, archived web snippets, automated tests, and the compiled arXiv preprint ([`paper/arxiv/checked_claims_ai4sci_arxiv.pdf`](paper/arxiv/checked_claims_ai4sci_arxiv.pdf) and 3-file LaTeX source in [`paper/arxiv/`](paper/arxiv/)).

## Key Empirical Findings

| Analysis / Corpus | Metric | Result [95% CI] |
|---|---|---|
| **Systematic sample** (2016–2023, 5 journals, *n* = 437) | Adverse verdict rate, primary (R7) | **9 / 437 (2.1%)** [1.1%, 3.9%] |
| **Systematic sample** (*n* = 437) | Recall-corrected rate (indep. set 7/10) | **2.9%** [1.4%, 6.7%] |
| **Systematic sample** (*n* = 437) | Observed minimum (union w/ indep. set) | **10 / 437 (2.3%)** [1.1%, 4.2%] |
| **Systematic sample** (high vs. low C2d) | Adverse contrast, primary (R7) | **2 / 77 vs. 6 / 292** · MH OR **0.93** [0.16, 5.45] |
| **Full frame** (2016–2023, 5 journals, *n* = 659) | Adverse rate (R7 / R12) | **10 / 659 (1.5%)** / **11 / 659 (1.7%)** |
| **Full frame** (645 studies, 5,125 citing papers) | Re-tests (agreeing / total) | **26 / 5,125 (0.51%)** (16 / 26 agree) |
| **Purposive corpus** (*n* = 36, well-known studies) | Hand record / blind coders (high vs. low) | **5 / 16 vs. 1 / 19** / **3 / 16 vs. 0 / 19** |
| **Appendix H combined frame** (clarified, *n* = 2,348) | Adverse rate, primary (R7) | **15 / 2,348 (0.64%)** [0.39%, 1.05%] |
| **Appendix H combined frame** (9 strata) | Adverse contrast, high vs. low (R7) | **3 / 449 vs. 9 / 1,452** · MH OR **0.85** [0.21, 3.41] |
| **Appendix H calibration anchors** (4 sets) | Blinded Stage-1 & Stage-2 anchors (A, B) | **20 / 20** on every source and stage |
| **Appendix H re-tests** (pooled, 803 studies, 6,331 papers) | Primary re-tests (high vs. low) | **2 / 1,123 (0.18%) vs. 22 / 4,090 (0.54%)** · RD **−0.36 pp** [−0.69, −0.01] |

All numbers are recomputed directly from the raw JSONL datasets and coder label files in `data/` by `code/analyze.py` (output saved to `data/summary_results.json`) and verified by `code/tests/test_analysis.py`.

## Offline Reproduction Quickstart

Core statistical analyses and integration tests require **only the Python 3 standard library**. Generating `paper/figure1.pdf` additionally requires `matplotlib`; compiling the arXiv preprint requires TeX Live (`pdflatex`).

```bash
# 1. Run unit and integration tests (11/11 pass, 0 warnings)
python3 -W error -m unittest discover -s code/tests -v

# 2. Recompute all primary and Appendix H statistics from raw datasets and coder labels
python3 code/analyze.py

# 3. Regenerate Figure 1 (paper/figure1.pdf)
python3 code/make_figure.py
```

To recompile the standalone arXiv preprint from the 3-file source (`main.tex`, `main.bbl`, `figure1.pdf` — no `.bib` or custom `.sty` needed):

```bash
cd paper/arxiv && pdflatex main.tex && pdflatex main.tex && pdflatex main.tex
```

## Re-running Live Collectors (Optional)

Raw HTTP caches (`data/cache/`) are excluded from version control for size; all normalized datasets, archived web snippets, blind packets, canonical merged coder labels, and raw anchor-mixed expansion shards are committed so offline reproduction requires zero network access or API keys.

If you wish to re-query OpenAlex live using the expansion collectors (`code/fetch_expansion.py`, `code/run_expansion_verdict_check.py`), supply your own key via environment variable:

```bash
export OPENALEX_API_KEY="<your-key>"
python3 code/fetch_expansion.py
```

No API keys or credentials are stored anywhere in this repository. Live Semantic Scholar calls in `text_recovery.py`, `fetch_purposive_evidence.py`, and `enrich_independent_set.py` are opt-in (`--with-s2`).

## Reference Frame Checksums (SHA-256)

| File | Works | Scope | SHA-256 |
|---|---:|---|---|
| `data/frame_ids.txt` | 1,915 | 2016–2023, 5 frame journals | `4091cc2c20eaa7d781564957d040ba4cc4a4a7085760a7c8e361e3a862de2fc9` |
| `data/expansion_ids_2024_25.txt` | 1,196 | 2024–2025, 5 frame journals | `bd277def00867270e3d7d554546866df16d78095a64bb7b75ff6cceef1310817` |
| `data/expansion_ids_ncomms.txt` | 3,117 | 2016–2025, *Nature Communications* | `3dbdcae217cddffffcebce9188064c5076af4a0b1badf3fce489029fd9bd8bbd` |

## Repository Structure

```text
checked-claims-ai4sci/
├── .gitignore                         # Ignores data/cache/, __pycache__/, LaTeX aux, secrets
├── LICENSE                            # MIT License (Haolin Guo, Zhiruo Zhao & Shuyan Chen)
├── README.md
├── rubric/
│   ├── coding_rubric.md               # Scope and design-closure anchors (C1, C2d, C3a, C3i, C4)
│   ├── outcome_rules.md               # Adverse-verdict and confirmation definitions
│   ├── retest_instructions.md         # Citing-paper re-test coding rules (6 classes + subtype)
│   ├── coder_a_prompt.md              # Coder A direct first-principles protocol (+ Task 6 AI-hw)
│   └── coder_b_prompt.md              # Coder B exclusion-and-evidence checklist (+ Task 6 AI-hw)
├── code/
│   ├── stats_lib.py                   # Pure Python 3 stdlib statistical library
│   ├── analyze.py                     # End-to-end analysis (Rules R1–R13 + Appendix H call)
│   ├── analyze_expansion.py           # Pure Python 3 stdlib Appendix H combined-frame analysis
│   ├── make_figure.py                 # Generates paper/figure1.pdf (requires matplotlib)
│   ├── fetch_frame.py                 # OpenAlex 2016–2023 five-journal frame builder (1,915 works)
│   ├── fetch_purposive.py             # OpenAlex metadata fetcher for 36-study purposive corpus
│   ├── recover_abstracts.py           # Multi-source abstract recovery (PubMed, S2)
│   ├── run_verdict_check.py           # Six-source verdict checker (2016–2023)
│   ├── text_recovery.py               # Stage-2 text recovery with collision guard (R7/R12)
│   ├── fetch_purposive_evidence.py    # Verdict evidence texts for purposive corpus (PE_01–PE_12)
│   ├── fetch_known_events.py          # PubMed CommentsCorrections known-events collector
│   ├── enrich_known_events.py         # OpenAlex/Crossref enrichment for known events
│   ├── fetch_retests.py               # Semantic Scholar seeded citation & context sampler (2016–2023)
│   ├── fetch_independent_set.py       # Independent Crossref + S2 dispute-sentence builder (2016–2023)
│   ├── enrich_independent_set.py      # Enriches/cleans 17 Crossref & colliding PNAS indep. rows
│   ├── build_packets.py               # Design-coding JSONL packet builder (2016–2023)
│   ├── build_stage_packets.py         # Stage-1/2, known-event, indep., and re-test packet builder
│   ├── fetch_expansion.py             # OpenAlex 2024–25 & Nat. Commun. 2016–25 fetcher
│   ├── build_expansion_packets.py     # AI-hardware & newer-work design packet builder
│   ├── run_expansion_verdict_check.py # Six-source verdict check for expansion (env OPENALEX_API_KEY)
│   ├── build_expansion_stage_packets.py # Expansion Stage-1/2 (20+20 anchors) & audit packets
│   ├── exp_text_recovery.py           # Expansion Stage-2 text recovery (90 recs; 72/73 linked)
│   ├── fetch_exp_retests.py           # Seeded 200-study newer-work S2 re-test & context sampler
│   ├── fetch_exp_independent_set.py   # Expansion Crossref + S2 dispute-pattern indep. set builder
│   ├── validate_labels.py             # Schema and ID-coverage validator for coder JSONL outputs
│   └── tests/
│       └── test_analysis.py           # 11 unit & integration tests (incl. Appendix H integrity)
├── data/
│   ├── frame_ids.txt, frame_meta.json, frame_works.jsonl
│   ├── abstract_recovery_stats.json, web_recovery_snippets.json
│   ├── purposive_hand_record.json, purposive_works.jsonl, purposive_evidence.jsonl
│   ├── verdict_candidates.jsonl, verdict_check_summary.json, pubpeer_counts.json, rw_all_frame_hits.json
│   ├── stage2_records.jsonl, stage2_recovered.jsonl, text_recovery_stats.json
│   ├── known_events.jsonl, independent_set_raw.jsonl, indep_enrichment_stats.json
│   ├── retest_samples.jsonl, all_s2_contexts.jsonl.gz, retest_fetch_stats.json
│   ├── expansion_ids_2024_25.txt, expansion_ids_ncomms.txt, expansion_meta.json, expansion_works.jsonl
│   ├── exp_verdict_candidates.jsonl, exp_verdict_check_summary.json, exp_pubpeer_counts.json, exp_rw_all_hits.json
│   ├── exp_anchor_map.json, exp_calibration_scores.json
│   ├── exp_stage2_records.jsonl, exp_stage2_recovered.jsonl, exp_text_recovery_stats.json
│   ├── exp_retest_sampled_study_ids.txt, exp_retest_fetch_stats.json, exp_retest_samples.jsonl.gz, exp_s2_dispute_contexts.jsonl.gz
│   ├── exp_independent_set_raw.jsonl, exp_indep_stats.json
│   ├── summary_results.json           # Complete reproducible output of code/analyze.py
│   ├── packets/                       # Blind coding input packets (JSONL)
│   └── labels/                        # 40 canonical merged Coder A/B files + 28 anchor-mixed shards
└── paper/
    ├── arxiv/                         # Standard arXiv 3-file source + compiled preprint PDF
    │   ├── main.tex
    │   ├── main.bbl
    │   ├── figure1.pdf
    │   └── checked_claims_ai4sci_arxiv.pdf
    ├── main.tex                       # Conference-formatted manuscript source
    ├── references.bib                 # Verified BibTeX bibliography
    ├── figure1.pdf                    # Forest plot generated by code/make_figure.py
    └── Makefile
```

## Methodology and Disclosures

- **Primary vs. secondary analyses:** Sections 1–8 preserve the 2016–2023 five-journal frame (*Nature*, *Science*, *Cell*, *PNAS*, *Science Advances*; 1,915 works, without the AI-hardware clarification) as primary. Appendix H reports the secondary extension adding 2024–2025 (five journals, 1,196 works) and *Nature Communications* 2016–2025 (3,117 works) with the AI-hardware clarification and 20+20 blinded calibration anchors per source/stage (both coders scored 20/20 on every set).
- **Verdict rules:** `R7` (**primary**) judges linked correction and erratum notices on expanded/full text where retrievable (22/30 in 2016–2023; 72/73 in Appendix H); `R12` (**after content recovery**) additionally judges short (<100 char) non-linked Stage-2 records on recovered text.
- **Random seeds:** Frame shuffle `random.Random(20261114)`; re-test sampling `random.Random("retest|" + oa_id)`; recall Monte Carlo (20,000 draws) seeds `11`, `12`, `13`, `20261213`. Appendix H seeds: AI-hardware 2016–2023 `20261219`; newer design `20261220`–`20261221`; newer AI-hardware `20261222`–`20261223`; Stage-1 `20261224`–`20261225` (anchors `20261231`, IDs `20261234`–`20261235`); Stage-2 `20261226`–`20261227` (anchors `20261232`, IDs `20261236`–`20261237`); 200-study newer re-test sample `20261228`; independent set `20261230`.
- **Exposure cutoff:** 21 December 2026 (minimum 0.5 yr).
- **Dual blind coding:** Two independent blind coding passes (`Coder A`: direct first-principles rubric prompt; `Coder B`: structured exclusion-and-evidence checklist prompt) ran in fresh isolated sessions with no web access, no other files, and no visibility into design arms or the other pass's labels. Both passes used the **same underlying model family** (disclosed in Section 7 and the AI Use Statement).
- **Bibliographic API substitutions & throttling:** MEDLINE `CommentsCorrectionsList` links were retrieved from NCBI PubMed E-utilities (`eutils.ncbi.nlm.nih.gov`) because Europe PMC reset TLS connections. In Appendix H, Crossref's heavy `filter=updates:` listing was skipped in favor of each work's `updated-by` field; PubPeer was run as a separate pass honoring `Retry-After` (42/42 batches, 2,086 rubric-target DOIs); Crossref *Nature Communications* Author/Publisher Correction title queries were capped at 1,200 rows each; and due to Semantic Scholar HTTP 429 throttling on anonymous requests, newer-work re-test sampling and dispute-sentence screening covered a reproducible seeded random sample of 200 of the 1,729 clarified in-scope newer studies (0 failed requests), while all adverse-verdict checks remained a 100% census of all 4,313 expansion works.
- **Text recovery & collision guard:** An automatic lexical-overlap guard skipped 8 untitled-record OpenAlex abstract collisions in 2016–2023 Stage-2 recovery (0 in Appendix H) and cleared/re-coded 3 unrecoverable PNAS abstract collisions in the 2016–2023 independent set.

## Citation

```bibtex
@article{guo2026checked,
  title   = {Checked Claims Are Rare in {AI} for Science: Verdicts, Re-tests and a Check with Measured Recall},
  author  = {Guo, Haolin and Zhao, Zhiruo and Chen, Shuyan},
  journal = {arXiv preprint},
  year    = {2026},
  url     = {https://github.com/hlguo1/checked-claims-ai4sci}
}
```

## License

Released under the [MIT License](LICENSE) (`Copyright (c) 2026 Haolin Guo, Zhiruo Zhao, and Shuyan Chen`).
