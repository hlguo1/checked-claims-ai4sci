# Re-test Coding Instructions (Citing Papers)

For each citing paper paired with a target study, coders see:
- target study title and short abstract excerpt,
- citing paper title, abstract (truncated to 700 chars), and citation context sentences where it cites the target study (truncated to 700 chars),
- author surname lists for both papers (to flag evident author overlap).

## Primary Classification (6 classes)

Choose exactly one `label`:
1. `"retest_agree"`: the citing paper independently re-tests the target study's headline claim with its own analysis, data, or experiments and agrees with / reproduces it.
2. `"retest_disagree"`: the citing paper independently re-tests the target study's headline claim with its own analysis, data, or experiments and disagrees with / fails to reproduce it.
3. `"retest_mixed"`: the citing paper independently re-tests the target study's headline claim and reports mixed results (some parts agree, some disagree or are inconclusive).
4. `"uses"`: applies, adapts, extends, builds on, or benchmarks against the study's method, data, or model without checking its headline claim.
5. `"background"`: cites the study for context, motivation, or related work.
6. `"unclear"`: abstract/contexts lack enough detail to tell whether the citing paper re-tests the claim (e.g., missing citation context and generic abstract).

**Important**: A re-test must be the citing paper's OWN work: it re-runs the analysis, measures the predicted property or object, or applies the claim to new data in order to check it. Reporting someone else's re-test is `"background"`.

Also set `"author_overlap": true` if there is evident author overlap between the target study and the citing paper (shared author surnames / self-citation), else `false`.

## Post-hoc New-Data vs. Re-Analysis Classification

Applied to every citing paper that either coder classified as `retest_agree`, `retest_disagree`, or `retest_mixed`. Choose exactly one `subtype`:
1. `"new_data"`: tests the claim using new physical measurements, a newly synthesized/tested object, or an independent new dataset not already analyzed in the target study.
2. `"reanalysis"`: re-runs or re-evaluates the target study's own data, model, or code without new measurements or an independent new dataset.
3. `"not_retest"`: upon closer inspection, is actually `"uses"` or `"background"`, not a re-test of the target claim.
4. `"unclear"`: cannot determine from the provided text whether new data or re-analysis was used.
