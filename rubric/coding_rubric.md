# Design-Closure and Scope Coding Rubric

Coders see the title and abstract only and answer `"insufficient"` when these do not decide a code.

## Scope (systematic sample)

In only if:
1. the work is a primary research article (not a review, perspective, news item, editorial, comment, or correction);
2. a machine-learning or AI method is central to it; and
3. its headline claim concerns measurable quantities of a physical, chemical, biological, earth/space, or engineered system and is stated in terms of measurable quantities of that system.

Out if the headline claim concerns:
- patients' diagnosis, prognosis, or treatment (clinical medicine);
- human behaviour, cognition, language, society, or economics;
- the AI method itself, a benchmark, or a dataset with no claim about a physical system;
- pure mathematics or computation; or
- optimisation performance only.

Out if insufficient (when title and abstract do not establish all three inclusion criteria).

## Five Design Conditions (0/1/2 scale; `null` only when out of scope)

- **C1, representation of the physical system.**
  - `0`: generic inputs (images, raw signals, text, tabular descriptors) with no physical structure.
  - `1`: physical inputs and outputs, no explicit physical structure in the model.
  - `2`: explicit representation (atomistic structures, molecular graphs, governing equations, physical fields with physical priors, an embedded physics solver).

- **C2d, issuance of candidates for test.** *(Primary tested contrast: `2` = high, `0` = low, `1` = middle.)*
  - `0`: no candidates; the system predicts, classifies, emulates, forecasts, or analyses and is evaluated against existing or held-out data.
  - `1`: candidates (new materials, molecules, sequences, reactions, designs, settings, or newly identified objects) are issued but tested only computationally or against archival data.
  - `2`: candidates are issued and tested by new physical measurements reported in the paper, including closed loops in which the system chooses the next experiment on a physical apparatus.

- **C3a, acquisition of a physical readout.**
  - `0`: no physical measurement anywhere (simulation or theory only, including simulated training data).
  - `1`: existing measured data (archival or public measurements, observation-based reanalysis), no new measurement.
  - `2`: new physical measurements acquired for the study.

- **C3i, interpretation of the readout (descriptor).**
  - `0`: people interpret readouts.
  - `1`: readouts are scored by a fixed metric inside the workflow.
  - `2`: the system interprets raw readouts (for example automated spectral or diffraction analysis) to make decisions.

- **C4, enforcement of hard physical constraints.**
  - `0`: none.
  - `1`: soft (loss penalties, augmentation, post-hoc filtering, stability screens).
  - `2`: constraints hold exactly by construction (architecture, projection, or an embedded solver that guarantees them).
