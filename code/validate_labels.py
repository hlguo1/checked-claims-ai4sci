#!/usr/bin/env python3
"""Validate blind coder JSONL output files strictly against their input packets."""

import json
import os
import sys

VALID_SCOPE = {"in", "out"}
VALID_CODE = {0, 1, 2}
VALID_VERDICT = {"correction", "critique", "confirmation_full", "confirmation_partial", "neither"}
VALID_RETEST = {"retest_agree", "retest_disagree", "retest_mixed", "uses", "background", "unclear"}
VALID_SUBTYPE = {"new_data", "reanalysis", "not_retest", "unclear"}


def validate(task: str, packet_path: str, label_path: str) -> bool:
    if not os.path.exists(label_path):
        print(f"MISSING: {label_path}")
        return False
    in_rows = [json.loads(l) for l in open(packet_path) if l.strip()]
    in_by_id = {r["id"]: r for r in in_rows}
    expected_ids = list(in_by_id.keys())

    seen = {}
    errors = []
    with open(label_path) as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception as e:
                errors.append(f"line {lineno}: invalid JSON ({e})")
                continue
            rid = obj.get("id")
            if rid not in in_by_id:
                errors.append(f"line {lineno}: unexpected id {rid!r}")
                continue
            if rid in seen:
                errors.append(f"line {lineno}: duplicate id {rid!r}")
                continue
            if task == "design":
                sc = obj.get("scope")
                if sc not in VALID_SCOPE:
                    errors.append(f"line {lineno} ({rid}): bad scope {sc!r}")
                force = bool(in_by_id[rid].get("force_code_design"))
                for k in ("c1", "c2d", "c3a", "c3i", "c4"):
                    v = obj.get(k)
                    if sc == "in" or force:
                        if v not in VALID_CODE or isinstance(v, bool):
                            errors.append(f"line {lineno} ({rid}): {k}={v!r} must be 0/1/2")
                    else:
                        if v is not None:
                            errors.append(f"line {lineno} ({rid}): {k}={v!r} must be null when out")
            elif task == "stage1":
                if not isinstance(obj.get("pass_screen"), bool):
                    errors.append(f"line {lineno} ({rid}): pass_screen must be bool")
            elif task == "stage2":
                if obj.get("verdict") not in VALID_VERDICT:
                    errors.append(f"line {lineno} ({rid}): bad verdict {obj.get('verdict')!r}")
            elif task == "retest":
                if obj.get("label") not in VALID_RETEST:
                    errors.append(f"line {lineno} ({rid}): bad label {obj.get('label')!r}")
                if not isinstance(obj.get("author_overlap"), bool):
                    errors.append(f"line {lineno} ({rid}): author_overlap must be bool")
            elif task == "subtype":
                if obj.get("subtype") not in VALID_SUBTYPE:
                    errors.append(f"line {lineno} ({rid}): bad subtype {obj.get('subtype')!r}")
            elif task == "hardware":
                if not isinstance(obj.get("ai_hardware"), bool):
                    errors.append(f"line {lineno} ({rid}): ai_hardware must be bool")
            elif task == "citscreen":
                if not isinstance(obj.get("pass_screen"), bool):
                    errors.append(f"line {lineno} ({rid}): pass_screen must be bool")
            seen[rid] = obj

    missing = [rid for rid in expected_ids if rid not in seen]
    if missing:
        errors.append(f"missing {len(missing)} ids (first 5: {missing[:5]})")

    if errors:
        print(f"FAIL {os.path.basename(label_path)} ({len(seen)}/{len(expected_ids)}): " + "; ".join(errors[:8]))
        return False
    print(f"OK   {os.path.basename(label_path)}: {len(seen)}/{len(expected_ids)} valid")
    return True


if __name__ == "__main__":
    task, pkt, lbl = sys.argv[1], sys.argv[2], sys.argv[3]
    ok = validate(task, pkt, lbl)
    sys.exit(0 if ok else 1)
