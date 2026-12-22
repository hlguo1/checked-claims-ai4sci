#!/usr/bin/env python3
"""Run the 6-source verdict-check pipeline on in-scope/disputed frame works + 36 purposive studies.

Sources (Rule R6 deduplication order):
1. crossref       - Crossref updated-by field and works?filter=updates:<DOI>
2. retraction_watch - Retraction Watch CSV (DOI, PMID, or first 60 norm chars of title)
3. pubmed         - NCBI PubMed CommentsCorrectionsList (ErratumIn, RetractionIn, ExpressionOfConcernIn, CommentIn)
4. pubpeer        - PubPeer v3 thread & comment counts (recorded only, NEVER counted)
5. citing_screen  - OpenAlex citing works matching Appendix B title regex (batched 50 IDs/query)
6. letter_route   - OpenAlex citing works of type:letter (batched 50 IDs/query)

Also records all_routes per candidate record for route-recall calculation.
"""

import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(BASE, "data", "cache")
OA_CACHE = os.path.join(CACHE, "openalex")
CR_CACHE = os.path.join(CACHE, "crossref")
PM_CACHE = os.path.join(CACHE, "pubmed")
PP_CACHE = os.path.join(CACHE, "pubpeer")
COST_LOG = os.path.join(CACHE, "openalex_cost.log")
RW_PATH = os.path.join(CACHE, "retraction_watch.csv")

HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}

# Appendix B title regex
TITLE_RE = re.compile(
    r"(?:\bcomment on\b|\breply to\b|\bresponse to\b|\bmatters arising\b|"
    r"\breinvestigat\w*|\bre-?analys\w*|\bperspective on the article\b|"
    r"\ba closer look\b|\brevisit\w*|\bcritique\b|\brebuttal\b|"
    r"\bdoes not\b|\bdo not\b|\bfail\w*|\boverstat\w*|\bcaveat\w*|"
    r"\breproduc\w*|\breplicat\w*)",
    flags=re.IGNORECASE,
)

# OpenAlex query string for batched title screen
OA_TITLE_Q = (
    '"comment on" OR "reply to" OR "response to" OR "matters arising" '
    'OR "reinvestigation" OR "re-analysis" OR "reanalysis" OR "perspective on the article" '
    'OR "a closer look" OR "revisit" OR "revisiting" OR "critique" OR "rebuttal" '
    'OR "does not" OR "do not" OR "fails" OR "failed" OR "failure" '
    'OR "overstated" OR "caveat" OR "caveats" OR "reproduce" OR "reproducibility" OR "replicate" OR "replication"'
)

ROUTE_PRIORITY = {"crossref": 0, "retraction_watch": 1, "pubmed": 2, "citing_screen": 3, "letter_route": 4}


def log_cost(tag: str, cost: float):
    with open(COST_LOG, "a") as f:
        f.write(json.dumps({"ts": time.time(), "tag": tag, "cost_usd": cost}) + "\n")


def norm_doi(d) -> str | None:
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


def cached_get(url: str, path: str, retries: int = 5, log_oa: str | None = None, sleep_s: float = 0.05) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        return open(path).read()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                txt = r.read().decode("utf-8", errors="replace")
            with open(path, "w") as f:
                f.write(txt)
            if log_oa:
                try:
                    c = float(json.loads(txt).get("meta", {}).get("cost_usd", 0.0) or 0.0)
                    log_cost(log_oa, c)
                except Exception:
                    pass
            if sleep_s > 0:
                time.sleep(sleep_s)
            return txt
        except urllib.error.HTTPError as e:
            if e.code == 404:
                with open(path, "w") as f:
                    f.write("{}")
                return "{}"
            last = e
            wait = (2.5 ** attempt) * 1.5 if e.code == 429 else 1.5 * (attempt + 1)
            ra = e.headers.get("Retry-After") if hasattr(e, "headers") and e.headers else None
            if ra and ra.isdigit():
                wait = max(wait, float(ra))
            time.sleep(min(wait, 25.0))
        except Exception as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    print(f"  WARN failed {url[:100]}: {last}", flush=True)
    return "{}"


def load_retraction_watch() -> tuple[dict, dict, dict, int]:
    if not os.path.exists(RW_PATH):
        os.makedirs(os.path.dirname(RW_PATH), exist_ok=True)
        url = "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv"
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
        with open(RW_PATH, "wb") as f:
            f.write(raw)
    by_doi, by_pmid, by_title60 = {}, {}, {}
    total = 0
    with open(RW_PATH, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f)
        for row in reader:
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


def check_crossref_for_study(doi: str) -> list[dict]:
    if not doi:
        return []
    dh = hashlib.sha256(doi.encode()).hexdigest()[:16]
    # 1. Work's updated-by field
    raw1 = cached_get(
        f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}",
        os.path.join(CR_CACHE, f"{dh}.json"),
        sleep_s=0.03,
    )
    msg = (json.loads(raw1) or {}).get("message") or {}
    updates = list(msg.get("updated-by") or [])

    # 2. works?filter=updates:<DOI>
    raw2 = cached_get(
        f"https://api.crossref.org/works?filter=updates:{urllib.parse.quote(doi, safe='')}&rows=50",
        os.path.join(CR_CACHE, f"upd_{dh}.json"),
        sleep_s=0.03,
    )
    items2 = ((json.loads(raw2) or {}).get("message") or {}).get("items") or []

    seen = {}
    for u in updates:
        udoi = norm_doi(u.get("DOI"))
        if not udoi:
            continue
        # Fetch notice metadata from Crossref
        uh = hashlib.sha256(udoi.encode()).hexdigest()[:16]
        nraw = cached_get(
            f"https://api.crossref.org/works/{urllib.parse.quote(udoi, safe='')}",
            os.path.join(CR_CACHE, f"{uh}.json"),
            sleep_s=0.03,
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
    for it in items2:
        udoi = norm_doi(it.get("DOI"))
        if not udoi or udoi in seen:
            continue
        yr = None
        for dk in ("published-print", "published-online", "issued", "created"):
            dp = (it.get(dk) or {}).get("date-parts")
            if dp and dp[0]:
                yr = dp[0][0]
                break
        seen[udoi] = {
            "candidate_doi": udoi,
            "candidate_title": ((it.get("title") or [""])[0] or "").strip(),
            "candidate_text": strip_html(it.get("abstract") or ""),
            "candidate_venue": ((it.get("container-title") or [""])[0] or "").strip(),
            "candidate_year": yr,
            "candidate_pubdate": None,
            "candidate_type": it.get("subtype") or it.get("type") or "update",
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
            xml_txt = open(cpath).read()
        else:
            data = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(batch), "retmode": "xml"}).encode()
            req = urllib.request.Request("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", data=data, headers=HEADERS, method="POST")
            for att in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=60) as r:
                        xml_txt = r.read().decode("utf-8", errors="replace")
                    with open(cpath, "w") as f:
                        f.write(xml_txt)
                    time.sleep(0.35)
                    break
                except Exception as e:
                    print(f"  PM retry {att+1}: {e}")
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
            print(f"  PM XML parse err {cpath}: {e}")
    return out


def extract_pm_article_meta(art: ET.Element) -> dict:
    title_el = art.find(".//ArticleTitle")
    title = re.sub(r"\s+", " ", "".join(title_el.itertext())).strip() if title_el is not None else ""
    abs_parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
    abs_text = re.sub(r"\s+", " ", " ".join(abs_parts)).strip()
    doi = None
    pmcid = None
    for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
        if aid.attrib.get("IdType") == "doi":
            doi = norm_doi(aid.text)
        elif aid.attrib.get("IdType") == "pmc":
            pmcid = (aid.text or "").strip()
    yr = art.findtext(".//Journal/JournalIssue/PubDate/Year")
    if not yr:
        md = art.findtext(".//Journal/JournalIssue/PubDate/MedlineDate") or ""
        m = re.search(r"(\d{4})", md)
        yr = m.group(1) if m else None
    venue = art.findtext(".//Journal/ISOAbbreviation") or art.findtext(".//Journal/Title") or ""
    ptypes = [pt.text or "" for pt in art.findall(".//PublicationTypeList/PublicationType")]
    return {
        "title": title,
        "text": abs_text,
        "doi": doi,
        "pmcid": pmcid,
        "year": int(yr) if yr and yr.isdigit() else None,
        "venue": venue,
        "ptypes": ptypes,
    }


def check_pubmed_links(studies: list[dict]) -> dict[str, list[dict]]:
    pmids = [s["pmid"] for s in studies if s.get("pmid")]
    art_map = fetch_pubmed_xml_batch(pmids, "verdict_orig")
    linked_pmids = set()
    study_links = {}
    WANT_TYPES = {"ErratumIn", "RetractionIn", "ExpressionOfConcernIn", "CommentIn"}
    for s in studies:
        pm = s.get("pmid")
        if not pm or pm not in art_map:
            continue
        links = []
        for cc in art_map[pm].findall(".//CommentsCorrectionsList/CommentsCorrections"):
            rt = cc.attrib.get("RefType")
            if rt not in WANT_TYPES:
                continue
            lpm = (cc.findtext("PMID") or "").strip()
            rsrc = (cc.findtext("RefSource") or "").strip()
            if lpm:
                linked_pmids.add(lpm)
            links.append((rt, lpm, rsrc))
        if links:
            study_links[s["id"]] = links
    print(f"PubMed CommentsCorrections: {sum(len(v) for v in study_links.values())} links across {len(study_links)} studies ({len(linked_pmids)} unique linked PMIDs)")
    linked_meta = fetch_pubmed_xml_batch(list(linked_pmids), "verdict_linked")
    out = {}
    for sid, links in study_links.items():
        recs = []
        for rt, lpm, rsrc in links:
            meta = extract_pm_article_meta(linked_meta[lpm]) if lpm in linked_meta else {}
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
    for i in range(0, len(uniq), 50):
        batch = uniq[i : i + 50]
        bh = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cpath = os.path.join(PP_CACHE, f"pp_{bh}.json")
        if os.path.exists(cpath):
            data = json.load(open(cpath))
        else:
            payload = json.dumps({"dois": batch}).encode("utf-8")
            req = urllib.request.Request(
                "https://pubpeer.com/v3/publications?devkey=PubMed",
                data=payload,
                headers={**HEADERS, "Content-Type": "application/json"},
                method="POST",
            )
            for att in range(4):
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    with open(cpath, "w") as f:
                        json.dump(data, f)
                    time.sleep(2.5)
                    break
                except Exception as e:
                    if att == 3:
                        print(f"  WARN PubPeer batch err: {e}", flush=True)
                        data = None
                    else:
                        time.sleep(3.0 * (att + 1))
            if data is None:
                continue
        for fb in data.get("feedbacks") or []:
            d = norm_doi(fb.get("id"))
            if d:
                out[d] = {
                    "total_comments": fb.get("total_comments", 0),
                    "url": fb.get("url", ""),
                }
    return out


def run_oa_batched_route(studies: list[dict], route_name: str, extra_filter: str) -> dict[str, list[dict]]:
    oa_studies = [s for s in studies if s["id"].startswith("W")]
    by_id = {s["id"]: s for s in oa_studies}
    out = {}
    for i in range(0, len(oa_studies), 50):
        batch = oa_studies[i : i + 50]
        bids = [s["id"] for s in batch]
        batch_set = set(bids)
        page = 1
        while True:
            flt = f"cites:{'|'.join(bids)},{extra_filter}"
            params = {
                "filter": flt,
                "per-page": "200",
                "page": str(page),
                "select": "id,doi,ids,title,publication_year,publication_date,type,primary_location,abstract_inverted_index,referenced_works",
            }
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
            tag = f"{route_name}_b{i//50:02d}_p{page}"
            raw = cached_get(url, os.path.join(OA_CACHE, f"{tag}.json"), log_oa=tag, sleep_s=0.15)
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
                matched_targets = refs & batch_set
                if not matched_targets:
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
                for tid in matched_targets:
                    out.setdefault(tid, []).append(dict(rec))
            total = meta.get("count") or 0
            if len(results) < 200 or page * 200 >= total or page >= 50:
                break
            page += 1
        print(f"  {route_name} batch {i//50+1}/{(len(oa_studies)+49)//50} done")
    return out


def dedup_key(rec: dict) -> str:
    if rec.get("candidate_doi"):
        return f"doi:{rec['candidate_doi']}"
    return f"title:{norm_title(rec.get('candidate_title') or '')[:100]}"


def main():
    # Load design labels to determine in-scope and scope-disputed works
    frame = [json.loads(l) for l in open(os.path.join(BASE, "data", "frame_works.jsonl"))]
    la = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "labels", "design_labels_coder_a.jsonl"))}
    lb = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(BASE, "data", "labels", "design_labels_coder_b.jsonl"))}
    purp = [json.loads(l) for l in open(os.path.join(BASE, "data", "purposive_works.jsonl"))]

    # Retraction Watch across ALL 1,915 frame works + 36 purposive works (for Appendix D reporting!)
    rw_doi, rw_pmid, rw_t60, rw_total = load_retraction_watch()
    print(f"Loaded Retraction Watch: {rw_total} rows")
    rw_all_frame_hits = []
    for w in frame:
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
            sc_a = la.get(w["id"], {}).get("scope", "auto_out")
            sc_b = lb.get(w["id"], {}).get("scope", "auto_out")
            rw_all_frame_hits.append({
                "id": w["id"], "doi": d, "title": w.get("title"), "split": w["split"],
                "scope_a": sc_a, "scope_b": sc_b,
                "notices": [{"RetractionDOI": norm_doi(h.get("RetractionDOI")), "RetractionNature": h.get("RetractionNature"), "RetractionDate": h.get("RetractionDate"), "Reason": h.get("Reason")} for h in hits],
            })
    with open(os.path.join(BASE, "data", "rw_all_frame_hits.json"), "w") as f:
        json.dump({"rw_rows": rw_total, "hits": rw_all_frame_hits}, f, indent=2)
    print(f"Retraction Watch hits across ALL {len(frame)} frame works: {len(rw_all_frame_hits)}")

    # Target studies for full 6-source check: in-scope OR scope-disputed frame works + all 36 purposive
    targets = []
    for w in frame:
        sa = la.get(w["id"], {}).get("scope")
        sb = lb.get(w["id"], {}).get("scope")
        if sa == "in" or sb == "in":
            w2 = dict(w)
            w2["corpus"] = "frame"
            w2["in_scope_both"] = (sa == "in" and sb == "in")
            targets.append(w2)
    for p in purp:
        p2 = dict(p)
        p2["corpus"] = "purposive"
        p2["id_orig"] = p["id"]
        p2["id_key"] = p["study_key"]
        p2["in_scope_both"] = True
        targets.append(p2)
    print(f"Running 6-source verdict check on {len(targets)} studies (frame in-scope+disputed + 36 purposive)")

    # 1. Crossref (8 threads, polite cache-first)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    cr_hits = {}
    def _do_cr(s):
        d = norm_doi(s.get("doi"))
        if not d:
            return s["id"], []
        return s["id"], check_crossref_for_study(d)
    done_cr = 0
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(_do_cr, s) for s in targets]
        for fut in as_completed(futs):
            sid, h = fut.result()
            if h:
                cr_hits[sid] = h
            done_cr += 1
            if done_cr % 150 == 0 or done_cr == len(targets):
                print(f"  Crossref {done_cr}/{len(targets)}", flush=True)
    print(f"Crossref hits: {sum(len(v) for v in cr_hits.values())} notices across {len(cr_hits)} studies", flush=True)

    # 2. Retraction Watch for targets
    rw_hits = {}
    for s in targets:
        d = norm_doi(s.get("doi"))
        pm = s.get("pmid")
        t60 = norm_title(s.get("title_clean") or s.get("title") or "")[:60]
        rows = []
        if d and d in rw_doi:
            rows = rw_doi[d]
        elif pm and pm in rw_pmid:
            rows = rw_pmid[pm]
        elif len(t60) >= 25 and t60 in rw_t60:
            rows = rw_t60[t60]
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

    # 4. PubPeer (record only)
    pp_map = check_pubpeer([s.get("doi") for s in targets if s.get("doi")])
    with open(os.path.join(BASE, "data", "pubpeer_counts.json"), "w") as f:
        json.dump(pp_map, f, indent=2)
    print(f"PubPeer threads found on {len(pp_map)} target DOIs")

    # 5. OpenAlex citing title screen (batched 50 IDs/query)
    cs_hits = run_oa_batched_route(targets, "citing_screen", f"title.search:{OA_TITLE_Q}")
    print(f"OpenAlex citing_screen hits: {sum(len(v) for v in cs_hits.values())} across {len(cs_hits)} studies")

    # 6. OpenAlex letter route (batched 50 IDs/query)
    lt_hits = run_oa_batched_route(targets, "letter_route", "type:letter")
    print(f"OpenAlex letter_route hits: {sum(len(v) for v in lt_hits.values())} across {len(lt_hits)} studies")

    # Deduplicate per study keeping first route in ROUTE_PRIORITY order and tracking all_routes
    all_cands = []
    cid = 0
    for s in targets:
        sid = s["id"]
        corpus = s["corpus"]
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
                    # Keep highest-priority route as primary
                    if ROUTE_PRIORITY[rec["route"]] < ROUTE_PRIORITY[ex["route"]]:
                        ex["route"] = rec["route"]
                    # OR direct_stage2
                    ex["direct_stage2"] = ex["direct_stage2"] or rec["direct_stage2"]
                    # Keep richer text / metadata
                    if len(rec.get("candidate_text") or "") > len(ex.get("candidate_text") or ""):
                        ex["candidate_text"] = rec["candidate_text"]
                    if not ex.get("candidate_pmid") and rec.get("candidate_pmid"):
                        ex["candidate_pmid"] = rec["candidate_pmid"]
                    if not ex.get("candidate_pmcid") and rec.get("candidate_pmcid"):
                        ex["candidate_pmcid"] = rec["candidate_pmcid"]
                    if not ex.get("candidate_year") and rec.get("candidate_year"):
                        ex["candidate_year"] = rec["candidate_year"]
        for k, rec in merged.items():
            cid += 1
            rec["id"] = f"VC_{cid:05d}"
            rec["study_id"] = s.get("study_key") if corpus == "purposive" else sid
            rec["study_oa_id"] = sid
            rec["study_doi"] = s.get("doi")
            rec["study_corpus"] = corpus
            rec["study_split"] = s.get("split", "purposive")
            rec["study_in_scope_both"] = bool(s.get("in_scope_both"))
            rec["study_title"] = s.get("title_clean") or s.get("title") or ""
            rec["study_abstract"] = (s.get("abstract") or "")[:900]
            all_cands.append(rec)

    out_path = os.path.join(BASE, "data", "verdict_candidates.jsonl")
    with open(out_path, "w") as f:
        for r in all_cands:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Summary stats
    by_route = {}
    stage1_n = 0
    direct_n = 0
    for r in all_cands:
        by_route[r["route"]] = by_route.get(r["route"], 0) + 1
        if r["direct_stage2"]:
            direct_n += 1
        else:
            stage1_n += 1
    summary = {
        "target_studies": len(targets),
        "total_dedup_candidates": len(all_cands),
        "by_primary_route": by_route,
        "to_stage1_screen": stage1_n,
        "direct_to_stage2": direct_n,
    }
    with open(os.path.join(BASE, "data", "verdict_check_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
