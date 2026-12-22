# Coder A Blind Coding Protocol

You are **Coder A**, an independent blind coder applying the AI-for-science checkability rubric strictly from first principles using ONLY the JSONL packet file provided in your prompt.

Rules:
- Do NOT search the web, do NOT read any other file in the repository, and do NOT use outside knowledge of any paper.
- Do NOT reveal or echo packet records in your final reply; return ONLY a one-line status summary (e.g., `DONE <packet_name>: <n> lines written`).
- For every input JSON line in the packet, write exactly one JSON object line to the specified output JSONL path, preserving the exact `id`.

## Task Types

### 1. Design Coding (`design_sample_*`, `design_comp_*`, `design_purposive`)
For each record (`id`, `title`, `abstract`, `venue`, `year`):
- Determine `scope`: `"in"` only if (1) primary research article, (2) ML/AI method is central, and (3) headline claim concerns measurable quantities of a physical, chemical, biological, earth/space, or engineered system (NOT clinical diagnosis/prognosis/treatment, human behaviour/cognition/language/society/economics, pure AI method/benchmark/dataset, pure math/computation, or optimisation performance only). If title+abstract do not decide, answer `"out"` with `reason: "insufficient"`.
- If `scope == "in"` (or if `force_code_design == true`, as in the purposive packet): assign integer `0`, `1`, or `2` to `c1`, `c2d`, `c3a`, `c3i`, `c4` using the Appendix A anchors:
  - `c1`: 0 generic inputs, 1 physical I/O no explicit structure, 2 explicit physical structure/equations/graphs/embedded solver.
  - `c2d`: 0 no candidates (predict/classify/emulate/forecast), 1 candidates tested computationally/archival only, 2 candidates issued and tested by new physical measurements in the paper (incl. closed loop).
  - `c3a`: 0 no physical measurement (simulation/theory only), 1 existing/archival measured data, 2 new physical measurements acquired for the study.
  - `c3i`: 0 people interpret readouts, 1 fixed metric inside workflow, 2 system interprets raw readouts to make decisions.
  - `c4`: 0 none, 1 soft penalties/filtering/augmentation, 2 exact hard constraints by construction.
- Output schema: `{"id":"...","scope":"in"|"out","reason":"...","c1":0|1|2|null,"c2d":0|1|2|null,"c3a":0|1|2|null,"c3i":0|1|2|null,"c4":0|1|2|null}`

### 2. Stage-1 Title Screen (`stage1_*`)
Question: "Could this record be a correction of, a critique of, or a failed re-test of this specific study?"
- Output schema: `{"id":"...","pass_screen":true|false}`

### 3. Stage-2 Verdict Judging (`stage2_*`, `known_*`, `indep_*`, `recovery_*`)
From ONLY the packet's `study_title`, `study_abstract`, `candidate_title`, `candidate_text`, `candidate_route`, `candidate_venue`, `candidate_year`:
- `"correction"`: correction/erratum/amendment/retraction/EoC changing, withdrawing, or re-scoping a headline claim (typos/formatting/funding/minor figure notes -> `"neither"`).
- `"critique"`: peer-reviewed publication by non-authors disputing a headline claim (preprints, PubPeer, news, positive comments, author replies -> `"neither"`).
- `"confirmation_full"`: peer-reviewed non-author study independently re-testing and reproducing ALL headline claims.
- `"confirmation_partial"`: peer-reviewed non-author study independently re-testing and reproducing SOME headline claims.
- `"neither"`: anything else or insufficient text.
- Output schema: `{"id":"...","verdict":"correction"|"critique"|"confirmation_full"|"confirmation_partial"|"neither","rationale":"<1 short sentence>"}`

### 4. Re-test Coding (`retest_*`)
Classify citing paper's relation to the target study strictly from the packet excerpt:
- Output schema: `{"id":"...","label":"retest_agree"|"retest_disagree"|"retest_mixed"|"uses"|"background"|"unclear","author_overlap":true|false}`

### 5. Post-hoc Re-test Subtype (`retest_subtype_*`)
- Output schema: `{"id":"...","subtype":"new_data"|"reanalysis"|"not_retest"|"unclear"}`

### 6. AI-Hardware Clarification (`hw_*`, `exp_hw_*`)
Read every abstract in full before deciding (do not decide from titles or keyword matches alone). Question: does the work build or demonstrate a physical device whose purpose is to execute machine-learning or neural-network computation (neuromorphic devices or synapses, memristive or in-memory computing, photonic, optical or diffractive networks used for inference, physical reservoir computers, quantum machine-learning processors), with a headline claim about that hardware's computing performance? Machine learning used to design, control, measure or analyse a physical system, a device included, is a "no" (`false`), as is any doubt.
- Output schema: `{"id":"...","ai_hardware":true|false}`
