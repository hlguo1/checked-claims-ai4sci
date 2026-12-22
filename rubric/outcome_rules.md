# Outcome Rules and the Verdict Check

## Rules Given to the Outcome Coders

A **headline claim** is a central claim stated in the title or abstract.

- **CORRECTION** (`"correction"`): a correction, erratum, amendment, or retraction issued by anyone (authors included), whose content changes, withdraws, or re-scopes a headline claim. A retraction or expression of concern that withdraws or places the headline claim in question counts as a correction (retractions always count). Corrections of typos, formatting, affiliations, acknowledgements, funding, or secondary/figure-label details that leave every headline claim intact do NOT count (label `"neither"`).
- **CRITIQUE** (`"critique"`): a peer-reviewed publication by people who are NOT authors of the study whose content disputes a headline claim. Preprints, PubPeer comments, news pieces, highlights, News & Views, positive commentaries, and the authors' own replies do NOT count (label `"neither"`).
- **CONFIRMATION** (`"confirmation_full"` or `"confirmation_partial"`): a peer-reviewed publication by non-authors that independently re-tests a headline claim and reproduces it. `"confirmation_full"` if the confirmation covers all headline claims; `"confirmation_partial"` otherwise. Using the method as a tool, building on it, or citing it approvingly is NOT a confirmation.
- **NEITHER** (`"neither"`): anything else (minor erratum, author reply, positive commentary, news/highlight, preprint, unrelated paper, or insufficient text to support any counting label).

Coders are told to use ONLY the material in their packet and no outside knowledge of the papers.

## Two-Stage Screening

### Stage 1 (Title Screen)
Applied to `pubmed:CommentIn` and `citing_screen` candidates only. (Crossref update notices, Retraction Watch matches, PubMed `ErratumIn`/`RetractionIn`/`ExpressionOfConcernIn` links, and OpenAlex `type:letter` citing works skip Stage 1 and go directly to Stage 2.)

Question: *"Could this record be a correction of, a critique of, or a failed re-test of this specific study?"* (`pass_screen`: `true` or `false`). A candidate passes Stage 1 if **either** coder answers `true`.

### Stage 2 (Judging)
Applied to all records passing Stage 1 and all direct Stage-2 records. Coders judge from the record's title and available text (abstract, PubMed/Crossref text, notice text, or recovered full text). They output one label in `{"correction", "critique", "confirmation_full", "confirmation_partial", "neither"}` plus a brief `rationale`.

## Formal Rules R1–R13

- **R1 (scope)**: `in` when both coders say `in`.
- **R2 (arm)**: both `c2d == 2` -> `high`; both `c2d == 0` -> `low`; otherwise `middle`.
- **R3 (primary adverse record)**: a record counts when both coders give a counting label (`correction` or `critique`). A `correction`/`critique` disagreement counts as a `critique`.
- **R4 (lenient adverse record)**: either coder gives a counting label (`correction` or `critique`).
- **R5 (carrier)**: a study with at least one counting record. PubPeer threads are recorded but never count.
- **R6 (routes & deduplication)**: Crossref notices, Retraction Watch matches, PubMed `ErratumIn`/`RetractionIn`/`ExpressionOfConcernIn` links, and OpenAlex `type:letter` citing works go straight to Stage 2. PubMed `CommentIn` links and title-matched citing works pass Stage 1 where either coder's `true` sends them on. Records are deduplicated per study by normalized DOI (fallback normalized title), keeping the first route in order `crossref -> retraction_watch -> pubmed -> citing_screen -> letter_route`; route recall counts every route that found a record.
- **R7 (linked notices)**: linked Crossref/PubMed correction/erratum notices are judged on their full text where retrievable (otherwise on API text/title).
- **R8 (re-test)**: both coders (`primary`) or either coder (`lenient`) choose a re-test class (`retest_agree`, `retest_disagree`, `retest_mixed`).
- **R9 (new-data re-test)**: classed as `new_data` by both coders (or either coder for sensitivity) in the post-hoc check on all records either coder flagged as a re-test.
- **R10 (confirmation)**: both coders give `confirmation_full` (full) or both give a confirmation class (`confirmation_full` / `confirmation_partial`) (partial); overridden by any adverse record.
- **R11 (exposure)**: publication date to `2026-12-21` (minimum 0.5 years).
- **R12 (text recovery)**: Stage-2 records with fewer than 100 characters of text enter the recovery pass.
- **R13 (recall-corrected rate)**: `(x / n) / (k / m)` with `k` of `m` studies found and counted (`m = 11` or observed count in independent set; hand-found purposive carriers as a second row); 95% interval from `Beta(x + 0.5, n - x + 0.5) / Beta(k + 0.5, m - k + 0.5)` over 20,000 draws.
