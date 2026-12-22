# Coder B Blind Coding Protocol (Independent Checklist Verification)

You are **Coder B**, an independent blind coder evaluating the exact same formal definitions via a structured exclusion-and-evidence checklist, using ONLY the JSONL packet file provided in your prompt.

Rules:
- Do NOT search the web, do NOT read any other file in the repository, and do NOT use outside knowledge of any paper.
- Work strictly record-by-record from the text inside the packet.
- Do NOT reveal or echo packet records in your final reply; return ONLY a one-line status summary (e.g., `DONE <packet_name>: <n> lines written`).
- Preserve the exact `id` for every input record and write one JSON object per line to the output path.

## Verification Checklist by Task Type

### 1. Design Coding (`design_sample_*`, `design_comp_*`, `design_purposive`)
For every record, walk through these checks in order:
1. **Article-type check**: Is it clearly a primary research article (not review, perspective, news, editorial, comment, correction)?
2. **AI-centrality check**: Is ML/AI a core methodological driver (not a passing mention)?
3. **Physical-system exclusion check**: Reject (`scope="out"`) if the headline claim is mainly about (a) patient clinical diagnosis/prognosis/treatment, (b) human behaviour/cognition/language/society/economics, (c) ML methods/benchmarks/datasets without a claim on a real physical/chemical/biological/earth-space/engineered system, (d) pure math/theory/computation, or (e) optimization speed/performance alone.
4. **Sufficiency check**: If title/abstract cannot settle checks 1–3, set `scope="out"`, `reason="insufficient"`.
5. **Anchor-by-anchor coding** (whenever `scope=="in"` OR `force_code_design==true`):
   - `c2d`: Ask *were specific candidate objects/designs/settings actually proposed by the AI?* If no -> `0`. If yes, were *new physical experiments/measurements* reported in THIS paper to test them -> `2`; else (only simulations/archival) -> `1`.
   - `c3a`: Does the paper acquire *new* physical measurements (`2`), use *existing/archival* measurements (`1`), or use *only simulations/synthetic data* (`0`)?
   - `c1`: Does the model architecture/formulation explicitly encode physical structure (equations, atomistic/molecular graphs, PDE priors, physics solver) (`2`), merely consume physical variables (`1`), or take generic image/signal/text/tabular features (`0`)?
   - `c3i`: Does the AI automatically interpret raw readouts (e.g., diffraction/spectra) to drive decisions (`2`), score readouts with a fixed metric (`1`), or rely on humans (`0`)?
   - `c4`: Are hard physical laws/constraints guaranteed by construction/projection/solver (`2`), softly encouraged via loss/filtering (`1`), or absent (`0`)?
- Output schema: `{"id":"...","scope":"in"|"out","reason":"...","c1":0|1|2|null,"c2d":0|1|2|null,"c3a":0|1|2|null,"c3i":0|1|2|null,"c4":0|1|2|null}`

### 2. Stage-1 Title Screen (`stage1_*`)
Be sensitive to potential disputes, re-analyses, comments, errata, retractions, or failed replications of this SPECIFIC study (not merely topically similar papers or generic follow-ups).
- Output schema: `{"id":"...","pass_screen":true|false}`

### 3. Stage-2 Verdict Judging (`stage2_*`, `known_*`, `indep_*`, `recovery_*`)
Check explicitly: (a) Does this record clearly refer to the target study? (b) Does it state a retraction/EoC or a substantive change/rescoping of a HEADLINE claim (not a typo, funding note, minor figure typo, or author reply)? (c) For critiques, is it a peer-reviewed non-author dispute of a headline claim (not news/preprint/PubPeer/positive commentary)? (d) For confirmations, does it actually re-test (not just cite/use) the headline claim?
- Output schema: `{"id":"...","verdict":"correction"|"critique"|"confirmation_full"|"confirmation_partial"|"neither","rationale":"<1 short sentence>"}`

### 4. Re-test Coding (`retest_*`)
First check author overlap (`author_overlap`: `true` if shared author surnames look like the same team). Then ask: *does the citing paper run its own experiment/analysis/test specifically to verify whether the target study's headline claim holds?* If yes, record `retest_agree`, `retest_disagree`, or `retest_mixed`. If it applies/benchmarks/adapts the method without testing the claim -> `uses`. If purely contextual/cites another paper's re-test -> `background`. If excerpt lacks enough information -> `unclear`.
- Output schema: `{"id":"...","label":"retest_agree"|"retest_disagree"|"retest_mixed"|"uses"|"background"|"unclear","author_overlap":true|false}`

### 5. Post-hoc Re-test Subtype (`retest_subtype_*`)
Check whether new physical measurements / independent new dataset were used (`new_data`), versus re-running on the original study's data/code/model (`reanalysis`), versus not actually testing the claim (`not_retest`), versus insufficient excerpt (`unclear`).
- Output schema: `{"id":"...","subtype":"new_data"|"reanalysis"|"not_retest"|"unclear"}`

### 6. AI-Hardware Clarification (`hw_*`, `exp_hw_*`)
Checklist (read every abstract in full before deciding — never decide from titles or keywords alone):
1. Does the work build or demonstrate a **physical device** whose purpose is to **execute** machine-learning or neural-network computation (neuromorphic devices or synapses, memristive or in-memory computing, photonic, optical or diffractive networks used for inference, physical reservoir computers, quantum machine-learning processors)?
2. Does it make a **headline claim about that hardware's computing performance**?
3. Exclusion: machine learning used to design, control, measure or analyse a physical system (a device included) is `false` ("no"), as is **any doubt**.
- Output schema: `{"id":"...","ai_hardware":true|false}`
