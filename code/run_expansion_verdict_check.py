#!/usr/bin/env python3
"""Run 6-source verdict check on Appendix H newer-works corpora (2024-2025 & Nature Communications).

Reads OPENALEX_API_KEY from environment only; never prints or logs the key.
Skips Crossref heavy filter=updates list query (uses work updated-by field, matching Appendix H).
"""

import csv
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(BASE, "data", "cache")
OA_CACHE = os.path.join(CACHE, "openalex_exp_vc")
CR_CACHE = os.path.join(CACHE, "crossref")
PM_CACHE = os.path.join(CACHE, "pubmed")
PP_CACHE = os.path.join(CACHE, "pubpeer")
RW_PATH = os.path.join(CACHE, "retraction_watch.csv")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

TITLE_RE = re.compile(
    r"(?:\bcomment on\b|\breply to\b|\bresponse to\b|\bmatters arising\b|"
    r"\breinvestigat\w*|\bre-?analys\w*|\bperspective on the article\b|"
    r"\ba closer look\b|\brevisit\w*|\bcritique\b|\brebuttal\b|"
    r"\bdoes not\b|\bdo not\b|\bfail\w*|\boverstat\w*|\bcaveat\w*|"
    r"\breproduc\w*|\breplicat\w*)",
    flags=re.IGNORECASE,
)

OA_TITLE_Q = (
    '"comment on" OR "reply to" OR "response to" OR "matters arising" '
    'OR "reinvestigation" OR "re-analysis" OR "reanalysis" OR "perspective on the article" '
    'OR "a closer look" OR "revisit" OR "revisiting" OR "critique" OR "rebuttal" '
    'OR "does not" OR "do not" OR "fails" OR "failed" OR "failure" '
    'OR "overstated" OR "caveat" OR "caveats" OR "reproduce" OR "reproducibility" OR "replicate" OR "replication"'
)

ROUTE_PRIORITY = {"crossref": 0, "retraction_watch": 1, "pubmed": 2, "citing_screen": 3, "letter_route": 4}


def norm_doi(d):
    if not d:
        return None
    s = str(d).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(pfx):
            s = s[len(pfx):]
    return s.strip() or None


def strip_retracted(t: str) -> str:
    return re.sub(
        r"^\s*(?:\[?\s*retracted(?:\s+article)?\s*\]?\s*[:\-–—]?\s*|retraction\s*[:\-–—]\s*)",
        "",
        t or "",
        flags=re.IGNORECASE,
    ).strip()


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_retracted(t).lower()).strip()


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def reconstruct_abstract(inv_idx) -> str:
    if not inv_idx or not isinstance(inv_idx, dict):
        return ""
    pos_map = {}
    for w, ps in inv_idx.items():
        if isinstance(ps, list):
            for p in ps:
                pos_map[p] = w
    if not pos_map:
        return ""
    return re.sub(r"\s+", " ", " ".join(pos_map[i] for i in sorted(pos_map))).strip()


def cached_get(url: str, path: str, retries: int = 5, sleep_s: float = 0.04) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        return open(path, encoding="utf-8").read()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=35) as r:
                txt = r.read().decode("utf-8", errors="replace")
            with open(path, "w", encoding="utf-8") as f:
                f.write(txt)
            if sleep_s > 0:
                time.sleep(sleep_s)
            return txt
        except urllib.error.HTTPError as e:
            if e.code == 404:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("{}")
                return "{}"
            last = f"HTTP {e.code}"
            wait = (2.2 ** attempt) * 1.5 if e.code == 429 else 1.5 * (attempt + 1)
            time.sleep(min(wait, 25.0))
        except Exception as e:
            last = type(e).__name__
            time.sleep(1.5 * (attempt + 1))
    print(f"  WARN failed {os.path.basename(path)}: {last}", flush=True)
    return "{}"


def load_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def load_map(path: str) -> dict[str, dict]:
    return {r["id"]: r for r in load_jsonl(path)}


def load_retraction_watch():
    by_doi, by_pmid, by_title60 = {}, {}, {}
    total = 0
    with open(RW_PATH, newline="", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            total += 1
            d = norm_doi(row.get("OriginalPaperDOI"))
            pm = (row.get("OriginalPaperPubMedID") or "").strip()
            t60 = norm_title(row.get("Title") or "")[:60]
            if d and d not in ("unavailable", "0"):
                by_doi.setdefault(d, []).append(row)
            if pm and pm.isdigit() and pm != "0":
                by_pmid.setdefault(pm, []).append(row)
            if len(t60) >= 25:
                by_title60.setdefault(t60, []).append(row)
    return by_doi, by_pmid, by_title60, total


def check_crossref_updated_by(doi: str) -> list[dict]:
    if not doi:
        return []
    dh = hashlib.sha256(doi.encode()).hexdigest()[:16]
    raw = cached_get(
        f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}",
        os.path.join(CR_CACHE, f"{dh}.json"),
        sleep_s=0.02,
    )
    msg = (json.loads(raw) or {}).get("message") or {}
    updates = list(msg.get("updated-by") or [])
    seen = {}
    for u in updates:
        udoi = norm_doi(u.get("DOI"))
        if not udoi or udoi in seen:
            continue
        uh = hashlib.sha256(udoi.encode()).hexdigest()[:16]
        nraw = cached_get(
            f"https://api.crossref.org/works/{urllib.parse.quote(udoi, safe='')}",
            os.path.join(CR_CACHE, f"{uh}.json"),
            sleep_s=0.02,
        )
        nmsg = (json.loads(nraw) or {}).get("message") or {}
        yr = None
        for dk in ("published-print", "published-online", "issued", "created"):
            dp = (nmsg.get(dk) or {}).get("date-parts")
            if dp and dp[0]:
                yr = dp[0][0]
                break
        seen[udoi] = {
            "candidate_doi": udoi,
            "candidate_title": ((nmsg.get("title") or [""])[0] or u.get("label") or u.get("type") or "").strip(),
            "candidate_text": strip_html(nmsg.get("abstract") or ""),
            "candidate_venue": ((nmsg.get("container-title") or [""])[0] or "").strip(),
            "candidate_year": yr or ((u.get("updated") or {}).get("date-parts") or [[None]])[0][0],
            "candidate_pubdate": None,
            "candidate_type": u.get("type") or u.get("label") or "update",
            "candidate_pmid": None,
            "candidate_pmcid": None,
            "route": "crossref",
            "direct_stage2": True,
        }
    return list(seen.values())


def fetch_pubmed_xml_batch(pmids: list[str], tag_prefix: str) -> dict[str, ET.Element]:
    os.makedirs(PM_CACHE, exist_ok=True)
    out = {}
    uniq = sorted(set(str(p) for p in pmids if p and str(p).isdigit()))
    for i in range(0, len(uniq), 200):
        batch = uniq[i : i + 200]
        bh = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(PM_CACHE, f"{tag_prefix}_{bh}.xml")
        if os.path.exists(cpath):
            xml_txt = open(cpath, encoding="utf-8").read()
        else:
            data = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(batch), "retmode": "xml"}).encode()
            req = urllib.request.Request(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
                data=data,
                headers=HEADERS,
                method="POST",
            )
            for att in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=60) as r:
                        xml_txt = r.read().decode("utf-8", errors="replace")
                    with open(cpath, "w", encoding="utf-8") as f:
                        f.write(xml_txt)
                    time.sleep(0.35)
                    break
                except Exception as e:
                    print(f"  PM retry {att+1}: {type(e).__name__}", flush=True)
                    time.sleep(2 * (att + 1))
            else:
                continue
        try:
            root = ET.fromstring(xml_txt)
            for art in root.findall(".//PubmedArticle"):
                pm = art.findtext(".//MedlineCitation/PMID")
                if pm:
                    out[pm] = art
        except Exception as e:
            print(f"  PM parse err {cpath}: {e}", flush=True)
    return out


def extract_pm_meta(art: ET.Element) -> dict:
    title_el = art.find(".//ArticleTitle")
    title = re.sub(r"\s+", " ", "".join(title_el.itertext())).strip() if title_el is not None else ""
    abs_parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
    abs_text = re.sub(r"\s+", " ", " ".join(abs_parts)).strip()
    doi = pmcid = None
    for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
        if aid.attrib.get("IdType") == "doi":
            doi = norm_doi(aid.text)
        elif aid.attrib.get("IdType") == "pmc":
            pmcid = (aid.text or "").strip()
    yr = art.findtext(".//Journal/JournalIssue/PubDate/Year")
    if not yr:
        m = re.search(r"(\d{4})", art.findtext(".//Journal/JournalIssue/PubDate/MedlineDate") or "")
        yr = m.group(1) if m else None
    venue = art.findtext(".//Journal/ISOAbbreviation") or art.findtext(".//Journal/Title") or ""
    return {"title": title, "text": abs_text, "doi": doi, "pmcid": pmcid, "year": int(yr) if yr and yr.isdigit() else None, "venue": venue}


def check_pubmed_links(studies: list[dict]) -> dict[str, list[dict]]:
    pmids = [s["pmid"] for s in studies if s.get("pmid")]
    art_map = fetch_pubmed_xml_batch(pmids, "exp_vc_orig")
    linked_pmids = set()
    study_links = {}
    WANT = {"ErratumIn", "RetractionIn", "ExpressionOfConcernIn", "CommentIn"}
    for s in studies:
        pm = s.get("pmid")
        if not pm or pm not in art_map:
            continue
        links = []
        for cc in art_map[pm].findall(".//CommentsCorrectionsList/CommentsCorrections"):
            rt = cc.attrib.get("RefType")
            if rt not in WANT:
                continue
            lpm = (cc.findtext("PMID") or "").strip()
            rsrc = (cc.findtext("RefSource") or "").strip()
            if lpm:
                linked_pmids.add(lpm)
            links.append((rt, lpm, rsrc))
        if links:
            study_links[s["id"]] = links
    print(f"PubMed CommentsCorrections: {sum(len(v) for v in study_links.values())} links across {len(study_links)} studies", flush=True)
    linked_meta = fetch_pubmed_xml_batch(list(linked_pmids), "exp_vc_linked")
    out = {}
    for sid, links in study_links.items():
        recs = []
        for rt, lpm, rsrc in links:
            meta = extract_pm_meta(linked_meta[lpm]) if lpm in linked_meta else {}
            doi_m = meta.get("doi")
            if not doi_m:
                m = re.search(r"doi:\s*(10\.\S+?)\.?$", rsrc, flags=re.IGNORECASE)
                if m:
                    doi_m = norm_doi(m.group(1).rstrip("."))
            recs.append({
                "candidate_doi": doi_m,
                "candidate_title": meta.get("title") or rsrc,
                "candidate_text": meta.get("text") or "",
                "candidate_venue": meta.get("venue") or "",
                "candidate_year": meta.get("year"),
                "candidate_pubdate": None,
                "candidate_type": f"pubmed:{rt}",
                "candidate_pmid": lpm or None,
                "candidate_pmcid": meta.get("pmcid"),
                "route": "pubmed",
                "direct_stage2": rt in {"ErratumIn", "RetractionIn", "ExpressionOfConcernIn"},
            })
        out[sid] = recs
    return out


def check_pubpeer(dois: list[str]) -> dict[str, dict]:
    os.makedirs(PP_CACHE, exist_ok=True)
    out = {}
    uniq = sorted(set(d for d in dois if d))
    consec_fail = 0
    for i in range(0, len(uniq), 50):
        batch = uniq[i : i + 50]
        bh = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(PP_CACHE, f"exp_pp_{bh}.json")
        if os.path.exists(cpath):
            data = json.load(open(cpath, encoding="utf-8"))
        else:
            if consec_fail >= 4:
                continue
            payload = json.dumps({"dois": batch}).encode("utf-8")
            req = urllib.request.Request(
                "https://pubpeer.com/v3/publications?devkey=PubMed",
                data=payload,
                headers={**HEADERS, "Content-Type": "application/json"},
                method="POST",
            )
            data = None
            for att in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    with open(cpath, "w", encoding="utf-8") as f:
                        json.dump(data, f)
                    consec_fail = 0
                    time.sleep(5.0)
                    break
                except urllib.error.HTTPError as e:
                    ra = e.headers.get("Retry-After") if e.headers else None
                    wait = float(ra) + 2.0 if (ra and ra.isdigit()) else 10.0 * (att + 1)
                    if att == 2:
                        print(f"  WARN PubPeer batch {i//50} HTTP {e.code} (skipping)", flush=True)
                        consec_fail += 1
                    else:
                        print(f"  PubPeer HTTP {e.code}, wait {wait:.0f}s", flush=True)
                        time.sleep(min(wait, 60.0))
                except Exception as e:
                    if att == 2:
                        print(f"  WARN PubPeer batch {i//50} err: {type(e).__name__}", flush=True)
                        consec_fail += 1
                    else:
                        time.sleep(5.0 * (att + 1))
            if data is None:
                continue
        for fb in data.get("feedbacks") or []:
            d = norm_doi(fb.get("id"))
            if d:
                out[d] = {"total_comments": fb.get("total_comments", 0), "url": fb.get("url", "")}
    return out


def run_oa_batched(studies: list[dict], route_name: str, extra_filter: str, api_key: str) -> dict[str, list[dict]]:
    oa_studies = [s for s in studies if s["id"].startswith("W")]
    out = {}
    nbatches = (len(oa_studies) + 49) // 50
    for i in range(0, len(oa_studies), 50):
        batch = oa_studies[i : i + 50]
        bids = [s["id"] for s in batch]
        batch_set = set(bids)
        cursor = "*"
        page = 1
        while cursor:
            flt = f"cites:{'|'.join(bids)},{extra_filter}"
            params = {
                "filter": flt,
                "per-page": "200",
                "cursor": cursor,
                "select": "id,doi,ids,title,publication_year,publication_date,type,primary_location,abstract_inverted_index,referenced_works",
            }
            if api_key:
                params["api_key"] = api_key
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
            tag = f"{route_name}_b{i // 50:02d}_p{page}"
            raw = cached_get(url, os.path.join(OA_CACHE, f"{tag}.json"), sleep_s=0.10)
            data = json.loads(raw) or {}
            meta = data.get("meta") or {}
            results = data.get("results") or []
            for w in results:
                if w.get("type") == "peer-review":
                    continue
                title = (w.get("title") or "").strip()
                if route_name == "citing_screen" and not TITLE_RE.search(title):
                    continue
                refs = {(r or "").split("/")[-1] for r in (w.get("referenced_works") or [])}
                matched = refs & batch_set
                if not matched:
                    continue
                pl = w.get("primary_location") or {}
                src = pl.get("source") or {}
                pm = (w.get("ids") or {}).get("pmid")
                pmid = re.search(r"(\d+)$", pm).group(1) if pm and re.search(r"(\d+)$", pm) else None
                rec = {
                    "candidate_oa_id": (w.get("id") or "").split("/")[-1],
                    "candidate_doi": norm_doi(w.get("doi")),
                    "candidate_title": title,
                    "candidate_text": reconstruct_abstract(w.get("abstract_inverted_index")),
                    "candidate_venue": src.get("display_name") or "",
                    "candidate_year": w.get("publication_year"),
                    "candidate_pubdate": w.get("publication_date"),
                    "candidate_type": w.get("type") or "",
                    "candidate_pmid": pmid,
                    "candidate_pmcid": (w.get("ids") or {}).get("pmcid"),
                    "route": route_name,
                    "direct_stage2": (route_name == "letter_route"),
                }
                for tid in matched:
                    out.setdefault(tid, []).append(dict(rec))
            nxt = meta.get("next_cursor")
            if not nxt or nxt == cursor or not results or page >= 50:
                break
            cursor = nxt
            page += 1
        print(f"  {route_name} batch {i // 50 + 1}/{nbatches} done", flush=True)
    return out


def dedup_key(rec: dict) -> str:
    if rec.get("candidate_doi"):
        return f"doi:{rec['candidate_doi']}"
    return f"title:{norm_title(rec.get('candidate_title') or '')[:100]}"


def main():
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("ERROR: OPENALEX_API_KEY environment variable is required.")

    exp = load_jsonl(os.path.join(BASE, "data", "expansion_works.jsonl"))
    da, db, ha, hb = {}, {}, {}, {}
    for g in ("2024_25", "ncomms"):
        da.update(load_map(os.path.join(BASE, "data", "labels", f"exp_design_{g}_coder_a.jsonl")))
        db.update(load_map(os.path.join(BASE, "data", "labels", f"exp_design_{g}_coder_b.jsonl")))
        ha.update(load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{g}_coder_a.jsonl")))
        hb.update(load_map(os.path.join(BASE, "data", "labels", f"exp_hw_{g}_coder_b.jsonl")))

    rw_doi, rw_pmid, rw_t60, rw_total = load_retraction_watch()
    print(f"Loaded Retraction Watch: {rw_total} rows", flush=True)

    # Check RW across ALL 4,313 expansion works
    rw_all_hits = []
    for w in exp:
        d = norm_doi(w.get("doi"))
        pm = w.get("pmid")
        t60 = norm_title(w.get("title_clean") or w.get("title") or "")[:60]
        hits = []
        if d and d in rw_doi:
            hits.extend(rw_doi[d])
        elif pm and pm in rw_pmid:
            hits.extend(rw_pmid[pm])
        elif len(t60) >= 25 and t60 in rw_t60:
            hits.extend(rw_t60[t60])
        if hits:
            wid = w["id"]
            rw_all_hits.append({
                "id": wid, "source_group": w["source_group"], "doi": d, "title": w.get("title"),
                "scope_a": da.get(wid, {}).get("scope"), "scope_b": db.get(wid, {}).get("scope"),
                "hw_a": ha.get(wid, {}).get("ai_hardware"), "hw_b": hb.get(wid, {}).get("ai_hardware"),
                "notices": [{"RetractionDOI": norm_doi(h.get("RetractionDOI")), "RetractionNature": h.get("RetractionNature"), "RetractionDate": h.get("RetractionDate"), "Reason": h.get("Reason")} for h in hits],
            })
    with open(os.path.join(BASE, "data", "exp_rw_all_hits.json"), "w", encoding="utf-8") as f:
        json.dump({"rw_rows": rw_total, "hits": rw_all_hits}, f, indent=2)
    print(f"RW hits across ALL {len(exp)} expansion works: {len(rw_all_hits)}", flush=True)

    # Targets: all newer works placed in scope by >=1 coder on rubric alone
    targets = []
    for w in exp:
        wid = w["id"]
        sa_r = da.get(wid, {}).get("scope") == "in"
        sb_r = db.get(wid, {}).get("scope") == "in"
        if not (sa_r or sb_r):
            continue
        hwa = bool(ha.get(wid, {}).get("ai_hardware"))
        hwb = bool(hb.get(wid, {}).get("ai_hardware"))
        sa_c = sa_r and not hwa
        sb_c = sb_r and not hwb
        w2 = dict(w)
        w2["in_scope_rubric_both"] = sa_r and sb_r
        w2["in_scope_clarified_both"] = sa_c and sb_c
        w2["in_scope_clarified_either"] = sa_c or sb_c
        w2["unclarified_only"] = (sa_r or sb_r) and not (sa_c or sb_c)
        targets.append(w2)
    print(f"Running 6-source check on {len(targets)} newer works (rubric in/disputed)", flush=True)

    # 1. Crossref updated-by (4 polite threads)
    cr_hits = {}
    done_cr = 0
    def _do_cr(s):
        d = norm_doi(s.get("doi"))
        return s["id"], (check_crossref_updated_by(d) if d else [])
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_do_cr, s) for s in targets]
        for fut in as_completed(futs):
            sid, h = fut.result()
            if h:
                cr_hits[sid] = h
            done_cr += 1
            if done_cr % 250 == 0 or done_cr == len(targets):
                print(f"  Crossref updated-by {done_cr}/{len(targets)}", flush=True)
    print(f"Crossref hits: {sum(len(v) for v in cr_hits.values())} across {len(cr_hits)} studies", flush=True)

    # 2. Retraction Watch
    rw_hits = {}
    for s in targets:
        d = norm_doi(s.get("doi"))
        pm = s.get("pmid")
        t60 = norm_title(s.get("title_clean") or s.get("title") or "")[:60]
        rows = rw_doi.get(d, []) if (d and d in rw_doi) else (rw_pmid.get(pm, []) if (pm and pm in rw_pmid) else (rw_t60.get(t60, []) if (len(t60) >= 25 and t60 in rw_t60) else []))
        if rows:
            recs = []
            for r in rows:
                rdoi = norm_doi(r.get("RetractionDOI"))
                rdate = r.get("RetractionDate") or ""
                yr_m = re.search(r"(\d{4})", rdate)
                recs.append({
                    "candidate_doi": rdoi if rdoi and rdoi not in ("unavailable", "0") else None,
                    "candidate_title": f"{r.get('RetractionNature') or 'Retraction'}: {r.get('Title') or ''}",
                    "candidate_text": f"Retraction Watch notice ({r.get('RetractionNature')}). Reason: {r.get('Reason')}. Notes: {r.get('Notes')}",
                    "candidate_venue": r.get("Journal") or "",
                    "candidate_year": int(yr_m.group(1)) if yr_m else None,
                    "candidate_pubdate": rdate,
                    "candidate_type": r.get("RetractionNature") or "Retraction",
                    "candidate_pmid": r.get("RetractionPubMedID") or None,
                    "candidate_pmcid": None,
                    "route": "retraction_watch",
                    "direct_stage2": True,
                })
            rw_hits[s["id"]] = recs

    # 3. PubMed links
    pm_hits = check_pubmed_links(targets)

    # 4. OpenAlex citing_screen
    cs_hits = run_oa_batched(targets, "citing_screen", f"title.search:{OA_TITLE_Q}", api_key)
    print(f"OA citing_screen: {sum(len(v) for v in cs_hits.values())} hits", flush=True)

    # 5. OpenAlex letter_route
    lt_hits = run_oa_batched(targets, "letter_route", "type:letter", api_key)
    print(f"OA letter_route: {sum(len(v) for v in lt_hits.values())} hits", flush=True)

    # 6. PubPeer (record only — run after OpenAlex so candidate generation never blocks)
    if "--skip-pubpeer" not in __import__("sys").argv:
        pp_map = check_pubpeer([s.get("doi") for s in targets if s.get("doi")])
        with open(os.path.join(BASE, "data", "exp_pubpeer_counts.json"), "w", encoding="utf-8") as f:
            json.dump(pp_map, f, indent=2)
        print(f"PubPeer threads on {len(pp_map)} newer DOIs", flush=True)

    # Dedup per study (Rule R6 order)
    all_cands = []
    cid = 0
    for s in targets:
        sid = s["id"]
        merged = {}
        for rmap in (cr_hits, rw_hits, pm_hits, cs_hits, lt_hits):
            for rec in rmap.get(sid, []):
                k = dedup_key(rec)
                if k not in merged:
                    rec2 = dict(rec)
                    rec2["all_routes"] = [rec["route"]]
                    merged[k] = rec2
                else:
                    ex = merged[k]
                    if rec["route"] not in ex["all_routes"]:
                        ex["all_routes"].append(rec["route"])
                    if ROUTE_PRIORITY[rec["route"]] < ROUTE_PRIORITY[ex["route"]]:
                        ex["route"] = rec["route"]
                    ex["direct_stage2"] = ex["direct_stage2"] or rec["direct_stage2"]
                    if len(rec.get("candidate_text") or "") > len(ex.get("candidate_text") or ""):
                        ex["candidate_text"] = rec["candidate_text"]
                    for fld in ("candidate_pmid", "candidate_pmcid", "candidate_year"):
                        if not ex.get(fld) and rec.get(fld):
                            ex[fld] = rec[fld]
        for rec in merged.values():
            cid += 1
            rec["id"] = f"EVC_{cid:05d}"
            rec["study_id"] = sid
            rec["source_group"] = s["source_group"]
            rec["study_doi"] = s.get("doi")
            rec["in_scope_rubric_both"] = s["in_scope_rubric_both"]
            rec["in_scope_clarified_both"] = s["in_scope_clarified_both"]
            rec["in_scope_clarified_either"] = s["in_scope_clarified_either"]
            rec["unclarified_only"] = s["unclarified_only"]
            rec["study_title"] = s.get("title_clean") or s.get("title") or ""
            rec["study_abstract"] = (s.get("abstract") or "")[:900]
            all_cands.append(rec)

    out_path = os.path.join(BASE, "data", "exp_verdict_candidates.jsonl")
    with open(out_path, "w", encoding="utf-8") as f:
        for r in all_cands:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    summary = {"target_studies": len(targets), "total_dedup_candidates": len(all_cands), "by_group": {}}
    for g in ("2024_25", "ncomms"):
        gs = [r for r in all_cands if r["source_group"] == g]
        summary["by_group"][g] = {
            "total": len(gs),
            "by_route": {rt: sum(r["route"] == rt for r in gs) for rt in sorted({r["route"] for r in gs})},
            "direct_stage2": sum(r["direct_stage2"] for r in gs),
            "to_stage1": sum(not r["direct_stage2"] for r in gs),
        }
    with open(os.path.join(BASE, "data", "exp_verdict_check_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
