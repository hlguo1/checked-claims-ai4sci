#!/usr/bin/env python3
"""Text recovery (Rule R12) and full-text linked-notice fetcher (Rule R7).

Priority order (zero live OpenAlex calls; no publisher anti-bot bypass):
  1. Cached OpenAlex DOI-batch abstracts (data/cache/openalex/rec_doi_*.json)
  2. PubMed esearch/efetch abstracts and PMCIDs (cached)
  3. NCBI PMC ID Converter batch API + PMC full-text XML (cached)
  4. Cached Semantic Scholar batch and individual paper files (abstract / TLDR)
  5. Cached Crossref abstracts (data/cache/crossref/*.json)
  6. Unpaywall API OA PDFs via pdftotext (skipping blocked publisher hosts; cached)
  7. Verified public web abstract/notice snippets (data/web_recovery_snippets.json)
  8. Optional (--with-s2): live individual Semantic Scholar paper endpoint
"""

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FT_CACHE = os.path.join(BASE, "data", "cache", "fulltext")
PM_CACHE = os.path.join(BASE, "data", "cache", "pubmed")
CR_CACHE = os.path.join(BASE, "data", "cache", "crossref")
S2_CACHE = os.path.join(BASE, "data", "cache", "s2")
OA_CACHE = os.path.join(BASE, "data", "cache", "openalex")
WEB_SNIPPETS_PATH = os.path.join(BASE, "data", "web_recovery_snippets.json")
HEADERS = {"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"}
UPW_EMAIL = "contact@example.org"

LINKED_KEYWORDS = (
    "correction",
    "erratum",
    "corrigendum",
    "addendum",
    "retraction",
    "expression of concern",
)
BLOCKED_PDF_HOSTS = (
    "nature.com",
    "pnas.org",
    "science.org",
    "cell.com",
    "sciencedirect.com",
    "linkinghub.elsevier.com",
    "academic.oup.com",
    "onlinelibrary.wiley.com",
)


def norm_doi(d: str | None) -> str | None:
    if not d:
        return None
    s = str(d).strip().lower()
    for pfx in ("https://doi.org/", "http://doi.org/", "doi:"):
        if s.startswith(pfx):
            s = s[len(pfx):]
    return s.strip() or None


def strip_html(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_linked_notice(r: dict) -> bool:
    rts = set(r.get("all_routes") or ([r.get("route")] if r.get("route") else []))
    if rts & {"crossref", "pubmed_erratum", "pubmed_retraction", "pubmed_eoc", "retraction_watch"}:
        return True
    if "pubmed" in rts:
        t = (r.get("candidate_title") or "").lower()
        ct = (r.get("candidate_type") or "").lower()
        if any(k in t or k in ct for k in LINKED_KEYWORDS):
            return True
    return False


def load_web_snippets() -> dict[str, dict]:
    """Load verified public web abstract/notice snippets keyed by normalized DOI."""
    if not os.path.exists(WEB_SNIPPETS_PATH):
        return {}
    try:
        with open(WEB_SNIPPETS_PATH, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for k, v in (raw or {}).items():
        d = norm_doi(k)
        if d and isinstance(v, dict) and (v.get("text") or "").strip():
            out[d] = {"text": v["text"].strip(), "source_url": v.get("source_url") or ""}
    return out


def load_cached_s2_papers() -> dict[str, dict]:
    """Read ALL cached Semantic Scholar batch and individual paper JSON files."""
    s2_map: dict[str, dict] = {}
    for pat in ("rec_batch_*.json", "paper_*.json"):
        for p in sorted(glob.glob(os.path.join(S2_CACHE, pat))):
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            items = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
            for item in items:
                if not item:
                    continue
                d = norm_doi((item.get("externalIds") or {}).get("DOI"))
                if d:
                    s2_map[d] = item
    return s2_map


COLLISION_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "were", "have", "has",
    "not", "but", "its", "our", "their", "into", "over", "more", "than", "using", "based",
    "study", "paper", "correction", "author", "publisher", "reply", "comment", "erratum",
    "addendum", "retraction", "letter", "response", "article", "version", "published", "online",
    "initially", "originally", "following", "notes", "note", "editors", "authors", "fig",
    "figs", "table", "data", "figure", "text", "error", "errors", "pnas", "nature", "science",
    "proc", "natl", "acad", "sci", "usa", "doi", "https", "org", "etal", "supporting",
    "information", "appendix", "original", "one", "two", "step", "time", "learning",
}


def has_lexical_overlap(candidate_title: str, study_title: str, text: str) -> bool:
    """Return True if candidate/study titles share >=1 non-trivial content word with text."""
    def _toks(s: str) -> set[str]:
        return {w for w in re.findall(r"[a-z]{4,}", (s or "").lower()) if w not in COLLISION_STOP}
    ref = _toks(f"{candidate_title} {study_title}")
    if len(ref) < 2:
        return True
    return len(ref & _toks(text)) >= 1


def load_cached_openalex() -> dict[str, dict]:
    """Read ONLY cached OpenAlex rec_doi_*.json files (zero live API calls)."""
    oa_map: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(OA_CACHE, "rec_doi_*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        for w in data.get("results") or []:
            d = norm_doi(w.get("doi"))
            inv = w.get("abstract_inverted_index") or {}
            pos = {p: word for word, ps in inv.items() if isinstance(ps, list) for p in ps}
            ab = re.sub(r"\s+", " ", " ".join(pos[k] for k in sorted(pos))).strip() if pos else ""
            pmcid = (w.get("ids") or {}).get("pmcid")
            has_title = bool((w.get("title") or "").strip())
            if d:
                prev = oa_map.get(d, {})
                best_ab = ab if len(ab) > len(prev.get("text") or "") else (prev.get("text") or "")
                best_pmc = pmcid or prev.get("pmcid")
                oa_map[d] = {"text": best_ab, "pmcid": best_pmc, "has_title": has_title or prev.get("has_title", False)}
    return oa_map


def fetch_pmc_idconv_batch(dois: list[str]) -> dict[str, str]:
    """Map DOIs -> PMCID via NCBI PMC ID Converter API (batched 100 DOIs/call, cached)."""
    os.makedirs(FT_CACHE, exist_ok=True)
    uniq = sorted(set(d for d in (norm_doi(x) for x in dois) if d))
    out: dict[str, str] = {}
    for i in range(0, len(uniq), 100):
        batch = uniq[i : i + 100]
        bh = hashlib.sha256(",".join(batch).encode()).hexdigest()[:16]
        cp = os.path.join(FT_CACHE, f"pmc_idconv_{bh}.json")
        if os.path.exists(cp):
            with open(cp, encoding="utf-8") as f:
                data = json.load(f)
        else:
            try:
                url = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/?" + urllib.parse.urlencode(
                    {"ids": ",".join(batch), "format": "json"}
                )
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=25) as r:
                    data = json.loads(r.read().decode("utf-8", errors="replace"))
                with open(cp, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                time.sleep(0.35)
            except Exception as e:
                print(f"  PMC idconv err: {e}")
                continue
        for rec in data.get("records") or []:
            d = norm_doi(rec.get("doi") or rec.get("requested-id"))
            pmcid = rec.get("pmcid")
            if d and pmcid:
                out[d] = str(pmcid).strip()
    return out


def fetch_pmc_text(pmcid: str) -> str:
    if not pmcid:
        return ""
    pmcid_num = re.sub(r"^PMC", "", str(pmcid).strip(), flags=re.I)
    if not pmcid_num.isdigit():
        return ""
    cpath = os.path.join(FT_CACHE, f"pmc_{pmcid_num}.xml")
    os.makedirs(FT_CACHE, exist_ok=True)
    if os.path.exists(cpath):
        with open(cpath, encoding="utf-8", errors="replace") as f:
            xml_txt = f.read()
    else:
        try:
            url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={pmcid_num}&retmode=xml"
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as r:
                xml_txt = r.read().decode("utf-8", errors="replace")
            with open(cpath, "w", encoding="utf-8") as f:
                f.write(xml_txt)
            time.sleep(0.35)
        except Exception:
            return ""
    try:
        root = ET.fromstring(xml_txt)
        parts = ["".join(a.itertext()) for a in root.findall(".//abstract")]
        body = root.find(".//body")
        if body is not None:
            parts.append("".join(body.itertext()))
        else:
            p_txt = " ".join("".join(p.itertext()) for p in root.findall(".//p"))
            if len(p_txt.strip()) > 100:
                parts.append(p_txt)
        txt = re.sub(r"\s+", " ", " ".join(parts)).strip()
        return txt[:3000]
    except Exception:
        return ""


def fetch_pubmed_batch_by_doi(dois: list[str], allow_live: bool = True) -> dict[str, dict]:
    """Map DOIs -> PubMed abstract/PMCID via esearch + efetch (cached)."""
    os.makedirs(PM_CACHE, exist_ok=True)
    out: dict[str, dict] = {}
    for d in sorted(set(x for x in (norm_doi(y) for y in dois) if x)):
        dh = hashlib.sha256(d.encode()).hexdigest()[:16]
        cp = os.path.join(PM_CACHE, f"doi_{dh}.json")
        if os.path.exists(cp):
            try:
                with open(cp, encoding="utf-8") as f:
                    rec = json.load(f)
                if rec:
                    out[d] = rec
            except Exception:
                pass
            continue
        if not allow_live:
            continue
        try:
            u = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode(
                {"db": "pubmed", "term": f"{d}[doi]", "retmode": "json"}
            )
            with urllib.request.urlopen(urllib.request.Request(u, headers=HEADERS), timeout=15) as r:
                es = json.loads(r.read().decode("utf-8", errors="replace"))
            ids = (es.get("esearchresult") or {}).get("idlist") or []
            time.sleep(0.35)
            if not ids:
                with open(cp, "w", encoding="utf-8") as f:
                    f.write("{}")
                continue
            pmid = ids[0]
            ef = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={pmid}&retmode=xml"
            with urllib.request.urlopen(urllib.request.Request(ef, headers=HEADERS), timeout=20) as r:
                xml_txt = r.read().decode("utf-8", errors="replace")
            time.sleep(0.35)
            root = ET.fromstring(xml_txt)
            parts = ["".join(ab.itertext()).strip() for ab in root.findall(".//Abstract/AbstractText")]
            pmcid = None
            for aid in root.findall(".//PubmedData/ArticleIdList/ArticleId"):
                if aid.attrib.get("IdType") == "pmc":
                    pmcid = (aid.text or "").strip()
            rec = {"pmid": pmid, "pmcid": pmcid, "text": re.sub(r"\s+", " ", " ".join(parts)).strip()}
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(rec, f)
            out[d] = rec
        except Exception:
            continue
    return out


def fetch_unpaywall_pdf_text(doi: str) -> str:
    """Query Unpaywall API (cached) and extract text from non-blocked OA PDF via pdftotext."""
    d = norm_doi(doi)
    if not d:
        return ""
    os.makedirs(FT_CACHE, exist_ok=True)
    dh = hashlib.sha256(d.encode()).hexdigest()[:16]
    cp = os.path.join(FT_CACHE, f"upw_{dh}.json")
    if os.path.exists(cp):
        try:
            with open(cp, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    else:
        try:
            url = f"https://api.unpaywall.org/v2/{urllib.parse.quote(d, safe='')}?email={UPW_EMAIL}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=15) as r:
                data = json.loads(r.read().decode("utf-8", errors="replace"))
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            time.sleep(0.2)
        except Exception:
            with open(cp, "w", encoding="utf-8") as f:
                f.write("{}")
            return ""
    locs = data.get("oa_locations") or []
    for loc in locs:
        pdf_url = loc.get("url_for_pdf")
        if not pdf_url:
            continue
        host = (urllib.parse.urlparse(pdf_url).netloc or "").lower()
        if any(bh in host for bh in BLOCKED_PDF_HOSTS):
            continue
        if "europepmc.org" in host or "ebi.ac.uk" in host:
            continue
        uh = hashlib.sha256(pdf_url.encode()).hexdigest()[:16]
        tpath = os.path.join(FT_CACHE, f"pdf_{uh}.txt")
        if os.path.exists(tpath):
            with open(tpath, encoding="utf-8", errors="replace") as f:
                cached = f.read().strip()
            if len(cached) >= 100:
                return cached[:2500]
            continue
        try:
            req = urllib.request.Request(pdf_url, headers={"User-Agent": "ai4sci-verdict-check/1.0 (mailto:contact@example.org)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read(5 * 1024 * 1024)
            if not raw.startswith(b"%PDF"):
                with open(tpath, "w", encoding="utf-8") as f:
                    f.write("")
                continue
            proc = subprocess.run(
                ["pdftotext", "-", "-"],
                input=raw,
                capture_output=True,
                timeout=20,
                check=False,
            )
            txt = re.sub(r"\s+", " ", proc.stdout.decode("utf-8", errors="replace")).strip()
            with open(tpath, "w", encoding="utf-8") as f:
                f.write(txt[:3000])
            if len(txt) >= 100:
                return txt[:2500]
        except Exception:
            with open(tpath, "w", encoding="utf-8") as f:
                f.write("")
            continue
    return ""


def fetch_s2_paper(doi: str, stats: dict) -> dict:
    """Fetch individual Semantic Scholar paper abstract + TLDR with pacing and 429 exponential backoff."""
    d = norm_doi(doi)
    if not d:
        return {}
    os.makedirs(S2_CACHE, exist_ok=True)
    dh = hashlib.sha256(d.encode()).hexdigest()[:16]
    cp = os.path.join(S2_CACHE, f"paper_{dh}.json")
    if os.path.exists(cp):
        try:
            with open(cp, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    stats["live_attempts"] += 1
    url = f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(d, safe='')}?fields=title,abstract,tldr,externalIds"
    backoffs = [5, 10, 20, 40]
    time.sleep(2.5)
    for attempt in range(len(backoffs) + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8", errors="replace"))
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            stats["live_ok"] += 1
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                with open(cp, "w", encoding="utf-8") as f:
                    f.write("{}")
                stats["live_404"] += 1
                return {}
            if e.code == 429 and attempt < len(backoffs):
                wait_s = backoffs[attempt]
                print(f"    S2 429 on {d}, backing off {wait_s}s (attempt {attempt + 1}/{len(backoffs)})", flush=True)
                time.sleep(wait_s)
                continue
            if e.code == 429:
                stats["live_429_exhausted"] += 1
                print(f"    S2 429 EXHAUSTED on {d}", flush=True)
                return {}
            stats["live_other_err"] += 1
            return {}
        except Exception:
            stats["live_other_err"] += 1
            return {}
    return {}


def recover_records(records: list[dict], with_s2: bool = False):
    """Recover richer text for short-text (<100 chars) and all linked correction/erratum notices."""
    need = []
    for r in records:
        orig_text = (r.get("candidate_text") or "").strip()
        linked = is_linked_notice(r)
        if len(orig_text) < 100 or linked:
            need.append((r, linked))
    print(f"Text recovery (R12/R7): checking {len(need)}/{len(records)} Stage-2 records ({sum(l for _, l in need)} linked notices)", flush=True)

    # 1. Cached OpenAlex DOI lookup (zero live calls)
    oa_map = load_cached_openalex()
    print(f"  Loaded {len(oa_map)} cached OpenAlex DOI records", flush=True)

    # 2. PubMed DOI -> abstract/PMCID (cached + live for missing)
    pm_dois = [r["candidate_doi"] for r, linked in need if r.get("candidate_doi") and (not r.get("candidate_pmcid") or len((r.get("candidate_text") or "").strip()) < 100 or linked)]
    pm_map = fetch_pubmed_batch_by_doi(pm_dois, allow_live=True)
    print(f"  PubMed DOI map: {len(pm_map)} records", flush=True)

    # 3. NCBI PMC ID Converter batch API for all DOIs in need
    all_need_dois = [r["candidate_doi"] for r, _ in need if r.get("candidate_doi")]
    pmc_id_map = fetch_pmc_idconv_batch(all_need_dois)
    print(f"  PMC idconv resolved PMCIDs for {len(pmc_id_map)}/{len(set(norm_doi(d) for d in all_need_dois))} DOIs", flush=True)

    # 4. Read ALL cached S2 batch and individual paper files
    s2_cache_map = load_cached_s2_papers()
    print(f"  Loaded {len(s2_cache_map)} cached Semantic Scholar DOI records", flush=True)

    # 5. Load verified public web abstract/notice snippets
    web_map = load_web_snippets()
    print(f"  Loaded {len(web_map)} verified public web snippets", flush=True)

    # First pass: OpenAlex cache, PubMed, PMC XML, cached S2, Crossref cache, Unpaywall OA PDF, web snippets
    prelim = []
    still_short_dois = []
    for r, linked in need:
        orig_text = (r.get("candidate_text") or "").strip()
        best_text = orig_text
        best_src = "original"
        doi = norm_doi(r.get("candidate_doi"))
        pmcid = r.get("candidate_pmcid")

        if doi and doi in oa_map:
            if not pmcid and oa_map[doi].get("pmcid"):
                pmcid = oa_map[doi]["pmcid"]
            ot = oa_map[doi].get("text") or ""
            if len(ot) > len(best_text):
                if oa_map[doi].get("has_title") or has_lexical_overlap(
                    r.get("candidate_title") or "", r.get("study_title") or "", ot
                ):
                    best_text, best_src = ot, "openalex"
                else:
                    print(f"    Skipping likely OpenAlex abstract collision on {r['id']} ({doi})", flush=True)

        if doi and doi in pm_map:
            if not pmcid and pm_map[doi].get("pmcid"):
                pmcid = pm_map[doi]["pmcid"]
            pt = pm_map[doi].get("text") or ""
            if len(pt) > len(best_text):
                best_text, best_src = pt, "pubmed"

        if doi and not pmcid and doi in pmc_id_map:
            pmcid = pmc_id_map[doi]

        if pmcid:
            pmc_txt = fetch_pmc_text(pmcid)
            if len(pmc_txt) > len(best_text) + 40:
                best_text, best_src = pmc_txt, "pmc_fulltext"

        if doi and doi in s2_cache_map:
            item = s2_cache_map[doi]
            st = re.sub(r"\s+", " ", (item.get("abstract") or "")).strip()
            tldr = re.sub(r"\s+", " ", ((item.get("tldr") or {}).get("text") or "")).strip()
            if len(st) >= 60 and len(st) > len(best_text):
                best_text, best_src = st, "semanticscholar_abstract"
            elif len(tldr) >= 40 and len(best_text) < 40:
                best_text = "[Semantic Scholar machine summary (TLDR)]: " + tldr
                best_src = "semanticscholar_tldr"

        if len(best_text) < 120 and doi:
            dh = hashlib.sha256(doi.encode()).hexdigest()[:16]
            cr_p = os.path.join(CR_CACHE, f"{dh}.json")
            if os.path.exists(cr_p):
                try:
                    with open(cr_p, encoding="utf-8") as f:
                        cr_abs = strip_html(((json.load(f) or {}).get("message") or {}).get("abstract") or "")
                    if len(cr_abs) > len(best_text):
                        best_text, best_src = cr_abs, "crossref"
                except Exception:
                    pass

        if doi and (len(best_text) < 100 or (linked and len(best_text) < 300)):
            upw_txt = fetch_unpaywall_pdf_text(doi)
            if len(upw_txt) > len(best_text) + 40:
                best_text, best_src = upw_txt, "unpaywall_pdf"

        if doi and doi in web_map and (len(best_text) < 150 or (linked and len(best_text) < 250)):
            ws_raw = web_map[doi]["text"]
            if len(ws_raw) > len(best_text) + 20:
                best_text = "[Public web abstract/notice snippet]: " + ws_raw
                best_src = "web_snippet"

        if doi and len(best_text) < 100:
            still_short_dois.append(doi)

        prelim.append((r, linked, orig_text, best_text, best_src, pmcid))

    uniq_short = sorted(set(still_short_dois))
    s2_stats = {"live_attempts": 0, "live_ok": 0, "live_404": 0, "live_429_exhausted": 0, "live_other_err": 0}
    s2_map: dict[str, dict] = {}
    if with_s2 and uniq_short:
        print(f"  After caches/PMC/Unpaywall/web snippets: {len(uniq_short)} unique DOIs still <100 chars -> querying S2 individual endpoint", flush=True)
        for idx, d in enumerate(uniq_short, 1):
            item = fetch_s2_paper(d, s2_stats)
            if item:
                s2_map[d] = item
            if idx % 15 == 0 or idx == len(uniq_short):
                print(f"    S2 progress {idx}/{len(uniq_short)}: {s2_stats}", flush=True)
    else:
        print(f"  After caches/PMC/Unpaywall/web snippets: {len(uniq_short)} unique DOIs still <100 chars (live S2 skipped; pass --with-s2 to enable)", flush=True)

    recovered = []
    by_src: dict[str, int] = {}
    for r, linked, orig_text, best_text, best_src, pmcid in prelim:
        doi = norm_doi(r.get("candidate_doi"))
        if len(best_text) < 100 and doi and doi in s2_map:
            item = s2_map[doi]
            ab = re.sub(r"\s+", " ", (item.get("abstract") or "")).strip()
            tldr = re.sub(r"\s+", " ", ((item.get("tldr") or {}).get("text") or "")).strip()
            if len(ab) >= 60 and len(ab) > len(best_text):
                best_text, best_src = ab, "semanticscholar_abstract"
            elif len(tldr) >= 40 and len(orig_text) < 40:
                best_text = "[Semantic Scholar machine summary (TLDR)]: " + tldr
                best_src = "semanticscholar_tldr"

        if best_src != "original" and (
            (len(best_text) > len(orig_text) + 30)
            or (best_src == "semanticscholar_tldr" and len(orig_text) < 40)
            or (best_src == "web_snippet" and len(best_text) > len(orig_text))
        ):
            r2 = dict(r)
            r2["candidate_text_orig"] = orig_text
            r2["candidate_text"] = best_text[:2500]
            r2["recovery_source"] = best_src
            r2["is_linked_notice"] = linked
            if pmcid:
                r2["candidate_pmcid"] = pmcid
            recovered.append(r2)
            by_src[best_src] = by_src.get(best_src, 0) + 1

    print(f"Recovered expanded/full text for {len(recovered)}/{len(need)} records; by_source={by_src}", flush=True)
    print(f"S2 stats: {s2_stats}", flush=True)
    return recovered, s2_stats, by_src


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-s2", action="store_true", help="Allow live Semantic Scholar paper lookups for remaining <100-char DOIs")
    args = ap.parse_args()
    stage2_in = os.path.join(BASE, "data", "stage2_records.jsonl")
    with open(stage2_in, encoding="utf-8") as f:
        recs = [json.loads(l) for l in f if l.strip()]
    recov, s2_stats, by_src = recover_records(recs, with_s2=args.with_s2)
    out = os.path.join(BASE, "data", "stage2_recovered.jsonl")
    with open(out, "w", encoding="utf-8") as f:
        for r in recov:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta_out = os.path.join(BASE, "data", "text_recovery_stats.json")
    with open(meta_out, "w", encoding="utf-8") as f:
        json.dump(
            {
                "checked_count": sum(1 for r in recs if len((r.get("candidate_text") or "").strip()) < 100 or is_linked_notice(r)),
                "linked_notices_total": sum(1 for r in recs if is_linked_notice(r)),
                "linked_notices_recovered": sum(1 for r in recov if r.get("is_linked_notice")),
                "recovered_count": len(recov),
                "by_source": by_src,
                "s2_stats": s2_stats,
            },
            f,
            indent=2,
        )
    print(f"Wrote {len(recov)} recovered records to {out}")
