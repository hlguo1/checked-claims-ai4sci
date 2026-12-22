#!/usr/bin/env python3
"""Recall benchmark (d): independent set built WITHOUT using the verdict check's 6 routes.

Routes:
1. Crossref Science "Comment on" titles (issn:0036-8075, from-pub-date:2016-01-01) matched to in-scope Science studies.
2. Crossref PNAS Correction/Reply/Retraction titles (issn:0027-8424, from-pub-date:2016-01-01) matched to in-scope PNAS studies.
3. Crossref Nature Matters Arising / Author Correction / Retraction titles (issn:1476-4687, from-pub-date:2016-01-01) matched to in-scope Nature studies via reference DOI or title substring.
4. Semantic Scholar dispute-sentence screen over ALL fetched citation contexts in data/all_s2_contexts.jsonl.gz.
"""

import gzip
import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CR_CACHE = os.path.join(BASE, "data", "cache", "crossref_indep")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

DISPUTE_RE = re.compile(
    r"(?:\bdisput\w*|\brefut\w*|\brebut\w*|\bcontradict\w*|\bre-?analys\w*|"
    r"\bfail(?:s|ed|ure)?\s+to\s+reproduc\w*|\bdoes\s+not\s+reproduc\w*|\bcannot\s+reproduc\w*|"
    r"\bflaw(?:s|ed)?\b|\berroneous\b|\boverestimat\w*|\bincorrect\w*|"
    r"\bmatters\s+arising\b|\breinvestigat\w*|\brevisit\w*|\bspurious\b|\bart[ei]fact\w*|"
    r"\bchallenge[sd]?\s+(?:the|this|these|their)\b|\bcast(?:s|ing)?\s+doubt\b|"
    r"\bquestion(?:s|ed|ing)?\s+(?:the|this|these|their)\b|\bdo(?:es)?\s+not\s+support\b|"
    r"\binconsistent\s+with\b|\bcontrary\s+to\b|\bauthor\s+correction\b|\bcorrigend\w*|\bretract(?:ed|ion)\b)",
    flags=re.IGNORECASE,
)


def norm_doi(d):
    if not d:
        return None
    s = str(d).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(pfx):
            s = s[len(pfx):]
    return s.strip() or None


def norm_t(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def cr_query_all(tag: str, params: dict, max_rows: int = 1000) -> list[dict]:
    os.makedirs(CR_CACHE, exist_ok=True)
    cp = os.path.join(CR_CACHE, f"{tag}.json")
    if os.path.exists(cp):
        return json.load(open(cp))
    items = []
    offset = 0
    rows = 200
    while offset < max_rows:
        p = dict(params)
        p["rows"] = str(rows)
        p["offset"] = str(offset)
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode(p)
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode("utf-8"))
            batch = (d.get("message") or {}).get("items") or []
            tot = (d.get("message") or {}).get("total-results") or 0
            items.extend(batch)
            offset += len(batch)
            if not batch or offset >= tot or len(batch) < rows:
                break
            time.sleep(0.15)
        except Exception as e:
            print(f"  CR indep err {tag} offset={offset}: {e}")
            break
    with open(cp, "w") as f:
        json.dump(items, f)
    return items


def extract_year(it: dict):
    for k in ("published-print", "published-online", "issued", "created"):
        dp = (it.get(k) or {}).get("date-parts")
        if dp and dp[0]:
            return dp[0][0]
    return None


def main():
    frame = [json.loads(l) for l in open(os.path.join(BASE, "data", "frame_works.jsonl"))]
    la = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))}
    lb = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))}

    in_scope = [w for w in frame if la.get(w["id"], {}).get("scope") == "in" and lb.get(w["id"], {}).get("scope") == "in"]
    by_doi = {norm_doi(w["doi"]): w for w in in_scope if w.get("doi")}
    by_venue = {}
    for w in in_scope:
        by_venue.setdefault(w["venue"], []).append(w)

    title_index = {}
    for w in in_scope:
        nt = norm_t(w.get("title_clean") or w.get("title") or "")
        if len(nt) >= 20:
            title_index[w["id"]] = (nt, set(nt.split()) - {"the", "and", "for", "with", "from", "using", "via", "into", "that", "this", "based", "data", "model", "models"})

    found = {}  # (study_id, dedup_key) -> dict

    def add_hit(w: dict, cdoi, ctitle, ctext, cvenue, cyr, src_route):
        if cdoi and cdoi == norm_doi(w.get("doi")):
            return
        dk = f"doi:{cdoi}" if cdoi else f"title:{norm_t(ctitle)[:90]}"
        key = (w["id"], dk)
        if key not in found:
            found[key] = {
                "study_id": w["id"],
                "study_doi": w.get("doi"),
                "study_split": w["split"],
                "study_title": w.get("title_clean") or w.get("title") or "",
                "study_abstract": (w.get("abstract") or "")[:900],
                "candidate_doi": cdoi,
                "candidate_title": ctitle,
                "candidate_text": ctext,
                "candidate_venue": cvenue,
                "candidate_year": cyr,
                "indep_routes": [src_route],
            }
        else:
            if src_route not in found[key]["indep_routes"]:
                found[key]["indep_routes"].append(src_route)
            if len(ctext or "") > len(found[key]["candidate_text"] or ""):
                found[key]["candidate_text"] = ctext

    def match_cr_items(items: list[dict], venue_filter: str, route_tag: str):
        cands_v = by_venue.get(venue_filter, [])
        doi_set = {norm_doi(w["doi"]): w for w in cands_v if w.get("doi")}
        matched = 0
        for it in items:
            cdoi = norm_doi(it.get("DOI"))
            ctitle = ((it.get("title") or [""])[0] or "").strip()
            if not ctitle:
                continue
            ctext = strip_html(it.get("abstract") or "")
            cvenue = ((it.get("container-title") or [""])[0] or "").strip()
            cyr = extract_year(it)
            # Match by reference DOI (independent of updated-by!)
            hit_studies = set()
            for ref in it.get("reference") or []:
                rd = norm_doi(ref.get("DOI"))
                if rd and rd in doi_set:
                    hit_studies.add(doi_set[rd]["id"])
            # Match by quoted/embedded target title in comment/correction title
            nt_c = norm_t(ctitle)
            for w in cands_v:
                nt_w = norm_t(w.get("title_clean") or w.get("title") or "")
                if len(nt_w) >= 24 and nt_w[:40] in nt_c:
                    hit_studies.add(w["id"])
            for sid in hit_studies:
                w = next(x for x in cands_v if x["id"] == sid)
                add_hit(w, cdoi, ctitle, ctext, cvenue, cyr, route_tag)
                matched += 1
        print(f"  {route_tag}: scanned {len(items)} items -> {matched} matched study pairs")

    # 1. Science "Comment on" + "Correction"
    sci_comments = cr_query_all("science_comment_on", {"filter": "issn:0036-8075,from-pub-date:2016-01-01", "query.title": "Comment on", "select": "DOI,title,abstract,container-title,issued,reference"}, 600)
    match_cr_items(sci_comments, "Science", "indep_science_comment")
    sci_err = cr_query_all("science_erratum", {"filter": "issn:0036-8075,from-pub-date:2016-01-01", "query.title": "Erratum", "select": "DOI,title,abstract,container-title,issued,reference"}, 400)
    match_cr_items(sci_err, "Science", "indep_science_erratum")

    # 2. PNAS Correction / Reply / Retraction / Comment
    for qword in ("Correction", "Reply", "Retraction", "Letter"):
        pnas_items = cr_query_all(f"pnas_{qword.lower()}", {"filter": "issn:0027-8424,from-pub-date:2016-01-01", "query.title": qword, "select": "DOI,title,abstract,container-title,issued,reference"}, 800)
        match_cr_items(pnas_items, "PNAS", f"indep_pnas_{qword.lower()}")

    # 3. Nature Author Correction / Matters Arising / Retraction / Publisher Correction
    for qword in ("Author Correction", "Publisher Correction", "Matters Arising", "Retraction"):
        nat_items = cr_query_all(f"nature_{qword.lower().replace(' ', '_')}", {"filter": "issn:1476-4687,from-pub-date:2016-01-01", "query.title": qword, "select": "DOI,title,abstract,container-title,issued,reference"}, 800)
        match_cr_items(nat_items, "Nature", f"indep_nature_{qword.lower().replace(' ', '_')}")

    # 4. Semantic Scholar dispute-sentence screen across ALL fetched contexts
    ctx_gz = os.path.join(BASE, "data", "all_s2_contexts.jsonl.gz")
    ctx_plain = os.path.join(BASE, "data", "all_s2_contexts.jsonl")
    ctx_path = ctx_gz if os.path.exists(ctx_gz) else ctx_plain
    total_ctx_papers = 0
    matched_ctx_papers = 0
    if os.path.exists(ctx_path):
        w_by_id = {w["id"]: w for w in in_scope}
        opener = gzip.open if ctx_path.endswith(".gz") else open
        with opener(ctx_path, "rt", encoding="utf-8") as f:
            for line in f:
                total_ctx_papers += 1
                row = json.loads(line)
                ctxs = row.get("contexts") or []
                disp = [c for c in ctxs if DISPUTE_RE.search(c)]
                if not disp:
                    continue
                w = w_by_id.get(row["study_id"])
                if not w:
                    continue
                matched_ctx_papers += 1
                ctx_txt = " | ".join(disp)[:900]
                abs_txt = (row.get("citing_abstract") or "")[:500]
                combined = f"DISPUTE CONTEXTS: {ctx_txt}" + (f" || ABSTRACT: {abs_txt}" if abs_txt else "")
                add_hit(w, norm_doi(row.get("citing_doi")), row.get("citing_title") or "", combined, row.get("citing_venue") or "", row.get("citing_year"), "indep_s2_context")
    print(f"  indep_s2_context: scanned {total_ctx_papers} citing papers with contexts -> {matched_ctx_papers} dispute-pattern hits")

    # 5. Also add Retraction Note query for Cell & Science Advances
    for vname, issn in (("Cell", "0092-8674"), ("Science Advances", "2375-2548")):
        for qword in ("Correction", "Erratum", "Retraction"):
            items = cr_query_all(f"{vname.lower().replace(' ', '_')}_{qword.lower()}", {"filter": f"issn:{issn},from-pub-date:2016-01-01", "query.title": qword, "select": "DOI,title,abstract,container-title,issued,reference"}, 400)
            match_cr_items(items, vname, f"indep_{vname.lower().replace(' ', '_')}_{qword.lower()}")

    out = []
    for idx, rec in enumerate(found.values(), 1):
        rec["id"] = f"IND_{idx:04d}"
        out.append(rec)
    out_path = os.path.join(BASE, "data", "independent_set_raw.jsonl")
    with open(out_path, "w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    by_r = {}
    for r in out:
        for rt in r["indep_routes"]:
            by_r[rt] = by_r.get(rt, 0) + 1
    print(f"Wrote {len(out)} independent-set candidate pairs: {by_r}")


if __name__ == "__main__":
    main()
