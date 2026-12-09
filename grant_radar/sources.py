"""Fetchers for each funding source. Each returns a list of opportunity dicts.

Opportunity shape (all strings unless noted; missing values are ""):
  id, source, agency, agency_code, number, title, url, status,
  open_date, close_date (ISO yyyy-mm-dd), close_note, description,
  award_ceiling, award_floor, estimated_funding (ints or None),
  eligibility, instruments
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

USER_AGENT = "grant-radar/0.1 (+https://github.com)"
GRANTS_SEARCH = "https://api.grants.gov/v1/api/search2"
GRANTS_DETAIL = "https://api.grants.gov/v1/api/fetchOpportunity"
SAM_SEARCH = "https://api.sam.gov/opportunities/v2/search"
DESC_LIMIT = 2500


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def http(url: str, payload: dict | None = None, retries: int = 3) -> bytes:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if data:
        headers["Content-Type"] = "application/json"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == retries - 1:
                raise
            log(f"  retry {attempt + 1} after error: {exc}")
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def strip_html(text: str | None, limit: int = DESC_LIMIT) -> str:
    if not text:
        return ""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + " …"
    return text


def iso_date(value: str | None) -> str:
    """Normalise the date formats the sources use to yyyy-mm-dd."""
    value = (value or "").strip()
    if not value or value.lower() == "none":
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    if m:
        return m.group(0)
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = re.match(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", value)  # "Dec 01, 2026 12:00:00 AM EST"
    if m:
        return datetime.strptime(m.group(0), "%b %d, %Y").date().isoformat()
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        return ""


def to_int(value) -> int | None:
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Grants.gov
# --------------------------------------------------------------------------

def _grants_search(keyword: str = "", max_rows: int = 5000) -> list[dict]:
    hits, start, page = [], 0, 250
    while start < max_rows:
        body = {
            "keyword": keyword,
            "oppStatuses": "forecasted|posted",
            "rows": page,
            "startRecordNum": start,
        }
        data = json.loads(http(GRANTS_SEARCH, body))["data"]
        batch = data.get("oppHits", [])
        hits.extend(batch)
        start += page
        if not batch or start >= data.get("hitCount", 0):
            break
    return hits


def _grants_detail(opp_id: str) -> dict:
    try:
        return json.loads(http(GRANTS_DETAIL, {"opportunityId": int(opp_id)})).get("data", {})
    except Exception as exc:  # one bad record must not sink the run
        log(f"  detail {opp_id} failed: {exc}")
        return {}


def fetch_grants_gov(cfg: dict) -> list[dict]:
    prefixes = tuple(cfg.get("agency_prefixes", []))
    everything = _grants_search()
    log(f"grants.gov: {len(everything)} open or forecasted opportunities in total")
    keep = {h["id"]: h for h in everything if h.get("agencyCode", "").startswith(prefixes)}
    log(f"grants.gov: {len(keep)} from watched agencies")
    for term in cfg.get("search_terms", []):
        found = _grants_search(f'"{term}"' if " " in term else term, max_rows=500)
        new = [h for h in found if h["id"] not in keep]
        for h in new:
            keep[h["id"]] = h
        log(f'grants.gov: search "{term}" -> {len(found)} hits, {len(new)} new')

    with ThreadPoolExecutor(max_workers=4) as pool:
        details = dict(zip(keep, pool.map(_grants_detail, keep)))

    out = []
    for opp_id, hit in keep.items():
        detail = details.get(opp_id) or {}
        syn = detail.get("synopsis") or detail.get("forecast") or {}
        forecast = hit.get("oppStatus") == "forecasted"
        close = iso_date(hit.get("closeDate")) or iso_date(
            syn.get("estApplicationResponseDateStr") or syn.get("estApplicationResponseDate")
        )
        note = syn.get("responseDateDesc") or ""
        if close and close > (date.today() + timedelta(days=3650)).isoformat():
            close, note = "", note or "Proposals accepted anytime"
        applicants = syn.get("applicantTypes") or []
        out.append({
            "id": f"grants.gov:{opp_id}",
            "source": "grants.gov",
            "agency": hit.get("agency", ""),
            "agency_code": hit.get("agencyCode", ""),
            "number": hit.get("number", ""),
            "title": html.unescape(hit.get("title", "")).strip(),
            "url": f"https://www.grants.gov/search-results-detail/{opp_id}",
            "more_info_url": syn.get("fundingDescLinkUrl") or "",
            "status": "forecasted" if forecast else "posted",
            "open_date": iso_date(hit.get("openDate")),
            "close_date": close,
            "close_note": strip_html(note, 200),
            "description": strip_html(syn.get("synopsisDesc") or syn.get("forecastDesc")),
            "award_ceiling": to_int(syn.get("awardCeiling")),
            "award_floor": to_int(syn.get("awardFloor")),
            "estimated_funding": to_int(syn.get("estimatedFunding")),
            "eligibility": "; ".join(a.get("description", "") for a in applicants if isinstance(a, dict))[:400],
            "instruments": ", ".join(
                i.get("description", "") for i in (syn.get("fundingInstruments") or []) if isinstance(i, dict)
            ),
        })
    return out


# --------------------------------------------------------------------------
# RSS feeds (NSF, DARPA)
# --------------------------------------------------------------------------

def _rss_items(url: str) -> list[dict]:
    root = ET.fromstring(http(url))
    items = []
    for item in root.iter("item"):
        get = lambda tag: (item.findtext(tag) or "").strip()
        items.append({
            "title": html.unescape(get("title")),
            "link": get("link"),
            "description": get("description"),
            "pubDate": get("pubDate"),
            "guid": get("guid"),
        })
    return items


def _blank(**fields) -> dict:
    base = {
        "more_info_url": "", "status": "posted", "open_date": "", "close_date": "",
        "close_note": "", "description": "", "award_ceiling": None, "award_floor": None,
        "estimated_funding": None, "eligibility": "", "instruments": "", "number": "",
    }
    base.update(fields)
    return base


def fetch_nsf_rss(cfg: dict) -> list[dict]:
    out = []
    for it in _rss_items(cfg["url"]):
        m = re.search(r"Document Number:\s*(NSF\s*[\d-]+)", it["description"])
        number = m.group(1).replace("NSF ", "").strip() if m else ""
        out.append(_blank(
            id=f"nsf:{number or it['guid']}",
            source="nsf.gov",
            agency="U.S. National Science Foundation",
            agency_code="NSF",
            number=number,
            title=it["title"],
            url=it["link"],
            open_date=iso_date(it["pubDate"]),
        ))
    log(f"nsf rss: {len(out)} items")
    return out


def fetch_darpa_rss(cfg: dict) -> list[dict]:
    out = []
    for it in _rss_items(cfg["url"]):
        link = re.search(r'href="([^"]+)"', it["description"])
        guid = it["guid"].split(" ")[0]
        out.append(_blank(
            id=f"darpa:{guid}",
            source="darpa.mil",
            agency="Defense Advanced Research Projects Agency",
            agency_code="DOD-DARPA",
            title=it["title"],
            url=(link.group(1) if link else it["link"]),
            open_date=iso_date(it["pubDate"]),
            description=strip_html(it["description"]),
            close_note="See DARPA page for deadlines",
        ))
    log(f"darpa rss: {len(out)} items")
    return out


# --------------------------------------------------------------------------
# SAM.gov (optional, needs SAM_API_KEY)
# --------------------------------------------------------------------------

def fetch_sam_gov(cfg: dict) -> list[dict] | None:
    key = os.environ.get("SAM_API_KEY")
    if not key:
        log("sam.gov: skipped (SAM_API_KEY not set)")
        return None
    today = date.today()
    since = today - timedelta(days=int(cfg.get("posted_within_days", 120)))
    out, seen = [], set()
    for org in cfg.get("organizations", []):
        offset = 0
        while True:
            query = urllib.parse.urlencode({
                "api_key": key,
                "postedFrom": since.strftime("%m/%d/%Y"),
                "postedTo": today.strftime("%m/%d/%Y"),
                "organizationName": org,
                "ptype": cfg.get("notice_types", "o,p,k,s"),
                "limit": 1000,
                "offset": offset,
            })
            data = json.loads(http(f"{SAM_SEARCH}?{query}"))
            rows = data.get("opportunitiesData", [])
            for r in rows:
                if r.get("active") == "No" or r["noticeId"] in seen:
                    continue
                seen.add(r["noticeId"])
                out.append(_blank(
                    id=f"sam.gov:{r['noticeId']}",
                    source="sam.gov",
                    agency=(r.get("fullParentPathName") or org).split(".")[-1].title(),
                    agency_code=org,
                    number=r.get("solicitationNumber") or "",
                    title=(r.get("title") or "").strip(),
                    url=r.get("uiLink") or f"https://sam.gov/opp/{r['noticeId']}/view",
                    open_date=iso_date(r.get("postedDate")),
                    close_date=iso_date(r.get("responseDeadLine")),
                    instruments=r.get("type") or "",
                ))
            offset += len(rows)
            if not rows or offset >= data.get("totalRecords", 0):
                break
        log(f"sam.gov: {org} -> {len(out)} cumulative")
    return out


FETCHERS = {
    "grants_gov": fetch_grants_gov,
    "nsf_rss": fetch_nsf_rss,
    "darpa_rss": fetch_darpa_rss,
    "sam_gov": fetch_sam_gov,
}
