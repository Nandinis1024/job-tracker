#!/usr/bin/env python3
"""
Job tracker: pulls openings ONLY from companies' official career systems
(Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Eightfold, Oracle HCM,
plus Amazon / Uber / Atlassian career APIs), keeps entry-level
Frontend / Full-stack / Backend roles in Bangalore or Remote, and writes:

  docs/index.html   - the dashboard (GitHub Pages)
  docs/jobs.json    - raw data
  docs/jobs.csv     - spreadsheet-friendly
  JOBS.md           - readable straight on GitHub
  state/seen.json   - remembers when each job was first seen (for NEW badges)

Standard library only (+ PyYAML for the config files).
"""
from __future__ import annotations

import csv
import html
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
NOW = datetime.now(timezone.utc)
TODAY = NOW.date().isoformat()

# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

class FetchError(Exception):
    pass


def _request(url, data=None, headers=None, method=None, timeout=25, retries=3, raw_text=False):
    hdrs = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    if headers:
        hdrs.update(headers)
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        hdrs.setdefault("Content-Type", "application/json")
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "replace")
                return raw if raw_text else json.loads(raw)
        except urllib.error.HTTPError as e:
            last = FetchError(f"HTTP {e.code} for {url}")
            if e.code in (400, 401, 403, 404, 405, 410, 422):
                break  # not worth retrying
            if e.code == 429:  # rate limited: wait properly
                try:
                    wait = min(int(e.headers.get("Retry-After") or 0), 30)
                except ValueError:
                    wait = 0
                time.sleep(max(wait, 6 * (attempt + 1)))
                continue
        except Exception as e:  # timeouts, bad JSON, DNS, ...
            last = FetchError(f"{type(e).__name__}: {e} for {url}")
            if isinstance(e, urllib.error.URLError) and "Name or service not known" in str(e):
                break  # domain doesn't exist: no point retrying
        time.sleep(1.5 * (attempt + 1))
    raise last


def get_json(url, headers=None, **kw):
    return _request(url, headers=headers, **kw)


def get_text(url, headers=None, **kw):
    return _request(url, headers={"Accept": "text/html", **(headers or {})}, raw_text=True, **kw)


def post_json(url, data, headers=None, **kw):
    return _request(url, data=data, headers=headers, method="POST", **kw)


TAG_RE = re.compile(r"<[^>]+>")


def strip_html(s):
    if not s:
        return ""
    s = html.unescape(s)          # Greenhouse double-escapes
    s = TAG_RE.sub(" ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def ms_to_date(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).date().isoformat()
    except Exception:
        return None


def s_to_date(sec):
    try:
        return datetime.fromtimestamp(int(sec), tz=timezone.utc).date().isoformat()
    except Exception:
        return None


def iso_to_date(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).date().isoformat()
    except Exception:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", str(s))
        return m.group(1) if m else None


def workday_posted(label):
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago'."""
    if not label:
        return None, None
    l = label.lower()
    if "today" in l:
        return TODAY, label
    if "yesterday" in l:
        return (NOW - timedelta(days=1)).date().isoformat(), label
    m = re.search(r"(\d+)\+?\s*day", l)
    if m:
        return (NOW - timedelta(days=int(m.group(1)))).date().isoformat(), label
    return None, label


def job(company, title, location, url, posted=None, description="", remote=False,
        jid=None, source="", posted_label=None):
    return {
        "id": f"{company}::{jid or url}",
        "company": company,
        "title": (title or "").strip(),
        "location": (location or "").strip(),
        "url": url,
        "posted": posted,
        "posted_label": posted_label,
        "description": description or "",
        "remote": bool(remote),
        "source": source,
        "_needs_detail": None,  # callable that fills description/location lazily
    }

# --------------------------------------------------------------------------- #
# Sources (one function per career-system type)
# --------------------------------------------------------------------------- #

def src_greenhouse(c):
    slug = c["slug"]
    d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", timeout=60)
    out = []
    for j in d.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        offices = ", ".join(o.get("name", "") for o in j.get("offices", []) or [])
        loc_full = loc if not offices or offices in loc else f"{loc} | {offices}"
        out.append(job(c["name"], j.get("title"), loc_full, j.get("absolute_url"),
                       posted=iso_to_date(j.get("first_published") or j.get("updated_at")),
                       description=strip_html(j.get("content")),
                       remote="remote" in loc_full.lower(), jid=j.get("id"), source="Greenhouse"))
    return out


def src_lever(c):
    slug = c["slug"]
    d = None
    for base in ("https://api.lever.co", "https://api.eu.lever.co"):
        try:
            d = get_json(f"{base}/v0/postings/{slug}?mode=json")
            if isinstance(d, list):
                break
        except FetchError:
            continue
    if not isinstance(d, list):
        raise FetchError(f"Lever board '{slug}' not found")
    out = []
    for j in d:
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location", "")]
        loc = " / ".join(x for x in locs if x)
        wt = (j.get("workplaceType") or "").lower()
        desc = " ".join([j.get("descriptionPlain") or "",
                         " ".join(strip_html(l.get("content")) + " " + (l.get("text") or "") for l in j.get("lists", []) or []),
                         j.get("additionalPlain") or ""])
        out.append(job(c["name"], j.get("text"), loc + (" (Remote)" if wt == "remote" else ""),
                       j.get("hostedUrl"), posted=ms_to_date(j.get("createdAt")),
                       description=desc, remote=wt == "remote" or "remote" in loc.lower(),
                       jid=j.get("id"), source="Lever"))
    return out


def src_ashby(c):
    slug = c["slug"]
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations", []) or []]
        addr = ((j.get("address") or {}).get("postalAddress") or {})
        locs.append(addr.get("addressCountry") or "")
        loc = " / ".join(dict.fromkeys(x for x in locs if x))
        remote = bool(j.get("isRemote")) or (j.get("workplaceType") or "").lower() == "remote"
        out.append(job(c["name"], j.get("title"), loc + (" (Remote)" if remote and "remote" not in loc.lower() else ""),
                       j.get("jobUrl"), posted=iso_to_date(j.get("publishedAt")),
                       description=j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
                       remote=remote, jid=j.get("id"), source="Ashby"))
    return out


def src_smartrecruiters(c):
    cid = c["slug"]
    out, offset = [], 0
    while offset < 1000:
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings?limit=100&offset={offset}&country=in")
        items = d.get("content", [])
        for j in items:
            L = j.get("location") or {}
            loc = L.get("fullLocation") or ", ".join(x for x in [L.get("city"), L.get("region"), L.get("country")] if x)
            remote = bool(L.get("remote"))
            pid = j.get("id")
            jb = job(c["name"], j.get("name"), loc + (" (Remote)" if remote else ""),
                     f"https://jobs.smartrecruiters.com/{cid}/{pid}",
                     posted=iso_to_date(j.get("releasedDate")), remote=remote, jid=pid, source="SmartRecruiters")

            def detail(jb=jb, pid=pid):
                dd = get_json(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings/{pid}")
                sec = ((dd.get("jobAd") or {}).get("sections") or {})
                jb["description"] = " ".join(strip_html((sec.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications"))
                if dd.get("applyUrl"):
                    jb["url"] = dd.get("postingUrl") or jb["url"]
            jb["_needs_detail"] = detail
            out.append(jb)
        if len(items) < 100:
            break
        offset += 100
    if not out and c.get("_auto"):
        raise FetchError("no postings")
    return out


WORKDAY_LOCK = threading.BoundedSemaphore(2)   # Workday's Cloudflare rate-limits bursts
EIGHTFOLD_LOCK = threading.BoundedSemaphore(1)


def src_workday(c):
    with WORKDAY_LOCK:
        return _src_workday(c)


def _src_workday(c):
    """c: hosts: [walmart.wd5, ...], tenant, site"""
    hosts = c["hosts"] if isinstance(c.get("hosts"), list) else [c["hosts"]]
    tenant, site = c["tenant"], c["site"]
    queries = c.get("queries") or ["Bengaluru", "India remote"]
    last_err = None
    for host in hosts:
        base = f"https://{host}.myworkdayjobs.com"
        api = f"{base}/wday/cxs/{tenant}/{site}/jobs"
        seen, out = set(), []
        try:
            for q in queries:
                offset = 0
                while offset < c.get("max_per_query", 200):
                    hdr = {"Origin": base, "Referer": f"{base}/en-US/{site}", "Accept-Language": "en-US"}
                    time.sleep(0.8)
                    d = post_json(api, {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": q}, headers=hdr)
                    posts = d.get("jobPostings", []) or []
                    for p in posts:
                        path = p.get("externalPath")
                        if not path or path in seen:
                            continue
                        seen.add(path)
                        posted, label = workday_posted(p.get("postedOn"))
                        jb = job(c["name"], p.get("title"), p.get("locationsText", ""),
                                 f"{base}/en-US/{site}{path}", posted=posted, posted_label=label,
                                 jid=path, source="Workday")

                        def detail(jb=jb, path=path, hdr=hdr):
                            with WORKDAY_LOCK:
                                time.sleep(0.5)
                                dd = get_json(f"{base}/wday/cxs/{tenant}/{site}{path}", headers=hdr)
                            info = dd.get("jobPostingInfo", {}) or {}
                            jb["description"] = strip_html(info.get("jobDescription"))
                            locs = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
                            if any(locs):
                                jb["location"] = " / ".join(x for x in locs if x)
                            rt = (info.get("remoteType") or "")
                            if "remote" in rt.lower():
                                jb["remote"] = True
                                jb["location"] += " (Remote)"
                            if info.get("startDate"):
                                jb["posted"] = iso_to_date(info["startDate"]) or jb["posted"]
                        jb["_needs_detail"] = detail
                        out.append(jb)
                    if len(posts) < 20:
                        break
                    offset += 20
            return out
        except FetchError as e:
            last_err = e
            continue
    raise last_err or FetchError("workday failed")


def src_eightfold(c):
    with EIGHTFOLD_LOCK:
        return _src_eightfold(c)


def _src_eightfold(c):
    """Eightfold-powered career sites (PayPal, Microsoft, Netflix, Qualcomm, AmEx ...)."""
    host, domain = c["host"], c["domain"]
    queries = c.get("queries") or ["software engineer", "frontend", "developer", "full stack"]
    locations = c.get("locations") or ["India"]
    paths = c.get("paths") or ["/api/pcsx/search?"]
    seen, out, errors = set(), [], []
    for loc in locations:
        for q in queries:
            for start in range(0, c.get("max_per_query", 100), 10):
                params = urllib.parse.urlencode({"domain": domain, "start": start, "num": 10,
                                                 "query": q, "location": loc, "sort_by": "timestamp"})
                positions = None
                for path in paths:
                    try:
                        time.sleep(1)
                        d = get_json(f"https://{host}{path}{params}")
                        positions = d.get("positions") or (d.get("data") or {}).get("positions")
                        if positions is not None:
                            break
                    except FetchError as e:
                        errors.append(str(e))
                if not positions:
                    break
                for p in positions:
                    pid = p.get("id")
                    if pid in seen:
                        continue
                    seen.add(pid)
                    locs = p.get("locations") or [p.get("location") or ""]
                    loc_s = " / ".join(x for x in locs if isinstance(x, str))
                    wlo = (p.get("work_location_option") or p.get("workLocationOption") or "").lower()
                    url = p.get("canonicalPositionUrl") or p.get("positionUrl") or f"https://{host}/careers/job/{pid}?domain={domain}"
                    if url.startswith("/"):
                        url = f"https://{host}{url}"
                    ts = p.get("t_create") or p.get("postedTs") or p.get("creationTs") or p.get("t_update")
                    out.append(job(c["name"], p.get("name"), loc_s + (" (Remote)" if wlo == "remote" else ""), url,
                                   posted=s_to_date(ts) if ts else None,
                                   description=strip_html(p.get("job_description") or ""),
                                   remote=wlo == "remote", jid=pid, source="Eightfold"))
                if len(positions) < 10:
                    break
    if not out and errors:
        raise FetchError(errors[-1])
    return out


def src_oracle_hcm(c):
    """Oracle Cloud recruiting (JPMorgan Chase, Oracle ...)."""
    host, site = c["host"], c["site"]
    out, seen = [], set()
    for kw in c.get("queries") or ["software engineer", "frontend", "developer"]:
        for offset in range(0, c.get("max_per_query", 500), 25):
            finder = (f"findReqs;siteNumber={site},facetsList=LOCATIONS,limit=25,offset={offset},"
                      f"keyword=\"{kw}\",sortBy=POSTING_DATES_DESC")
            url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
                   f"&expand=requisitionList.secondaryLocations&finder={urllib.parse.quote(finder, safe='=;,')}")
            d = get_json(url)
            items = (d.get("items") or [{}])[0].get("requisitionList", []) or []
            for r in items:
                rid = r.get("Id")
                if rid in seen:
                    continue
                seen.add(rid)
                locs = [r.get("PrimaryLocation") or ""] + [s.get("Name", "") for s in r.get("secondaryLocations", []) or []]
                loc = " / ".join(x for x in locs if x)
                remote = "remote" in (r.get("WorkplaceType") or "").lower()
                out.append(job(c["name"], r.get("Title"), loc + (" (Remote)" if remote else ""),
                               f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{rid}",
                               posted=iso_to_date(r.get("PostedDate")),
                               description=strip_html(r.get("ShortDescriptionStr")),
                               remote=remote, jid=rid, source="Oracle HCM"))
            if len(items) < 25:
                break
    return out


def src_amazon(c):
    out = []
    for offset in range(0, 600, 100):
        q = urllib.parse.urlencode([("normalized_country_code[]", "IND"), ("category[]", "software-development"),
                                    ("result_limit", 100), ("offset", offset), ("sort", "recent")])
        d = get_json(f"https://www.amazon.jobs/en/search.json?{q}")
        items = d.get("jobs", []) or []
        for j in items:
            posted = None
            try:
                posted = datetime.strptime(j.get("posted_date", ""), "%B %d, %Y").date().isoformat()
            except Exception:
                pass
            out.append(job("Amazon", j.get("title"), j.get("normalized_location") or j.get("location"),
                           "https://www.amazon.jobs" + (j.get("job_path") or ""), posted=posted,
                           description=strip_html((j.get("basic_qualifications") or "") + " " + (j.get("description") or "")),
                           jid=j.get("id_icims") or j.get("id"), source="amazon.jobs"))
        if len(items) < 100:
            break
    return out


def src_uber(c):
    out = []
    for page in range(0, 6):
        d = post_json("https://www.uber.com/api/loadSearchJobsResults?localeCode=en",
                      {"params": {"location": [{"country": "IND", "region": "Karnataka", "city": "Bangalore"}],
                                  "department": ["Engineering"]}, "limit": 50, "page": page},
                      headers={"x-csrf-token": "x", "Origin": "https://www.uber.com"})
        res = ((d.get("data") or {}).get("results")) or []
        for j in res:
            L = j.get("location") or {}
            out.append(job("Uber", j.get("title"), ", ".join(x for x in [L.get("city"), L.get("countryName") or L.get("country")] if x),
                           f"https://www.uber.com/global/en/careers/list/{j.get('id')}/",
                           posted=iso_to_date(j.get("creationDate")), description=strip_html(j.get("description")),
                           jid=j.get("id"), source="uber.com"))
        if len(res) < 50:
            break
    return out


def src_atlassian(c):
    d = get_json("https://www.atlassian.com/endpoint/careers/listings")
    items = d if isinstance(d, list) else d.get("listings", [])
    out = []
    for j in items:
        locs = j.get("locations") or []
        loc = " / ".join(x if isinstance(x, str) else str(x) for x in locs)
        desc = strip_html(" ".join(str(j.get(k) or "") for k in ("overview", "responsibilities", "qualifications")))
        out.append(job("Atlassian", j.get("title"), loc,
                       f"https://www.atlassian.com/company/careers/details/{j.get('id')}",
                       description=desc, remote="remote" in loc.lower(), jid=j.get("id"), source="atlassian.com"))
    return out


def src_google(c):
    """Best effort: Google Careers has no public API, so read its server-rendered results pages."""
    base = "https://www.google.com/about/careers/applications/"
    out, seen = [], set()
    searches = c.get("searches") or [
        {"q": "software engineer", "location": "Bengaluru India", "target_level": "EARLY"},
        {"q": "frontend", "location": "Bengaluru India"},
        {"q": "software engineer", "location": "Bengaluru India", "target_level": "EARLY", "employment_type": "FULL_TIME"},
    ]
    for params in searches:
        for page in range(1, 6):
            url = base + "jobs/results?" + urllib.parse.urlencode({**params, "page": page})
            page_html = get_text(url)
            ids = re.findall(r'jobs/results/(\d{6,})-([a-z0-9-]+)', page_html)
            titles = [strip_html(t) for t in re.findall(r"<h3[^>]*>(.*?)</h3>", page_html, re.S)]
            fresh = [(i, sl) for i, sl in dict.fromkeys(ids)]
            if not fresh:
                break
            for n, (jid, slug) in enumerate(fresh):
                if jid in seen:
                    continue
                seen.add(jid)
                title = titles[n] if len(titles) == len(fresh) else slug.replace("-", " ").title()
                out.append(job("Google", title, params["location"].replace(" India", ", India"),
                               f"{base}jobs/results/{jid}-{slug}", jid=jid, source="google.com/careers"))
            if len(fresh) < 20:
                break
    if not out:
        raise FetchError("Google Careers page format changed or blocked (use the manual link)")
    return out


def src_workable(c):
    slug = c["slug"]
    out, token = [], None
    for _ in range(10):
        body = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
        if token:
            body["token"] = token
        d = post_json(f"https://apply.workable.com/api/v3/accounts/{slug}/jobs", body)
        for j in d.get("results", []):
            L = j.get("location") or {}
            loc = ", ".join(x for x in [L.get("city"), L.get("region"), L.get("country")] if x)
            remote = bool(j.get("remote")) or (j.get("workplace") or "") == "remote"
            out.append(job(c["name"], j.get("title"), loc + (" (Remote)" if remote else ""),
                           f"https://apply.workable.com/{slug}/j/{j.get('shortcode')}/",
                           posted=iso_to_date(j.get("published")), remote=remote, jid=j.get("shortcode"), source="Workable"))
        token = d.get("nextPage")
        if not token:
            break
    if not out and c.get("_auto"):
        raise FetchError("no postings")
    return out


def src_bamboohr(c):
    slug = c["slug"]
    d = get_json(f"https://{slug}.bamboohr.com/careers/list")
    out = []
    for j in d.get("result", []) or []:
        L = j.get("location") or {}
        loc = ", ".join(x for x in [L.get("city"), L.get("state"), (j.get("atsLocation") or {}).get("country")] if x)
        remote = str(j.get("isRemote")).lower() in ("1", "true") or "remote" in loc.lower()
        out.append(job(c["name"], j.get("jobOpeningName"), loc + (" (Remote)" if remote else ""),
                       f"https://{slug}.bamboohr.com/careers/{j.get('id')}", remote=remote, jid=j.get("id"), source="BambooHR"))
    if not out and c.get("_auto"):
        raise FetchError("no postings")
    return out


def src_jibe(c):
    """Jibe-powered career sites (Booking.com ...): /api/jobs JSON."""
    base, out = c["base"], []
    for page in range(1, 11):
        q = urllib.parse.urlencode({"location": c.get("location", "Bengaluru"), "page": page, "internal": "false", "sortBy": "posted_date", "descending": "true"})
        d = get_json(f"{base}/api/jobs?{q}")
        items = d.get("jobs", []) or []
        for it in items:
            j = it.get("data", it)
            loc = j.get("full_location") or ", ".join(x for x in [j.get("city"), j.get("country")] if x)
            slug = j.get("slug") or j.get("req_id")
            out.append(job(c["name"], j.get("title"), loc, f"{base}/{c.get('site', 'booking')}/jobs/{slug}",
                           posted=iso_to_date(j.get("posted_date") or j.get("create_date")),
                           description=strip_html(j.get("description") or "") + " " + strip_html(j.get("qualifications") or ""),
                           remote="remote" in loc.lower(), jid=slug, source="jibe"))
        if len(items) < 10:
            break
    return out


def src_json_list(c):
    """Generic JSON job list (e.g. Juspay). Guesses field names; url_template uses {id}."""
    d = get_json(c["api"])
    def find_list(x):
        if isinstance(x, list) and x and isinstance(x[0], dict):
            return x
        if isinstance(x, dict):
            for v in x.values():
                r = find_list(v)
                if r:
                    return r
        return None
    items = find_list(d) or []
    pick = lambda o, keys: next((o[k] for k in keys if isinstance(o.get(k), (str, int)) and str(o.get(k)).strip()), "")
    out = []
    for o in items:
        title = pick(o, ["title", "jobTitle", "job_title", "name", "designation", "position", "role"])
        loc = o.get("location") or o.get("locations") or o.get("city") or o.get("jobLocation") or ""
        if isinstance(loc, list):
            loc = " / ".join(x if isinstance(x, str) else str(x.get("name") or x.get("city") or "") for x in loc)
        elif isinstance(loc, dict):
            loc = str(loc.get("name") or loc.get("city") or "")
        jid = pick(o, ["id", "_id", "jobId", "job_id", "slug", "uuid"])
        url = pick(o, ["url", "jobUrl", "applyUrl", "apply_url", "link"]) or c["url_template"].format(id=jid)
        desc = strip_html(str(pick(o, ["description", "jobDescription", "job_description", "details"])))
        out.append(job(c["name"], str(title), str(loc), url, posted=iso_to_date(pick(o, ["createdAt", "created_at", "postedAt", "posted_date", "updatedAt"])),
                       description=desc, remote="remote" in str(loc).lower(), jid=jid, source="career site JSON"))
    if not out:
        raise FetchError("no jobs in JSON (format changed?)")
    return out


SOURCES = {
    "greenhouse": src_greenhouse, "lever": src_lever, "ashby": src_ashby,
    "smartrecruiters": src_smartrecruiters, "workday": src_workday, "eightfold": src_eightfold,
    "oracle_hcm": src_oracle_hcm, "amazon": src_amazon, "uber": src_uber, "atlassian": src_atlassian, "google": src_google,
    "workable": src_workable, "bamboohr": src_bamboohr, "jibe": src_jibe, "json_list": src_json_list,
}
AUTO_ORDER = ["greenhouse", "lever", "ashby", "smartrecruiters", "workable", "bamboohr"]


def src_auto(c, discovered):
    """Try each slug on Greenhouse/Lever/Ashby/SmartRecruiters; remember what worked."""
    key = c["name"]
    if key in discovered:
        src, slug = discovered[key]
        try:
            return SOURCES[src]({**c, "slug": slug}), f"{src}:{slug}"
        except FetchError:
            discovered.pop(key, None)
    slugs = c.get("slugs") or [c.get("slug")]
    for slug in slugs:
        for src in AUTO_ORDER:
            try:
                jobs = SOURCES[src]({**c, "slug": slug, "_auto": True})
            except FetchError:
                continue
            if jobs:
                discovered[key] = [src, slug]
                return jobs, f"{src}:{slug}"
    raise FetchError(f"no board found for slugs {slugs}")

# --------------------------------------------------------------------------- #
# Filtering & classification
# --------------------------------------------------------------------------- #

def rx(words):
    return re.compile("|".join(words), re.I)


def build_filters(cfg):
    f = {}
    f["eng"] = rx(cfg["title_must_match"])
    f["exclude"] = rx(cfg["title_exclude"])
    f["senior"] = rx(cfg["seniority_exclude"])
    f["entry"] = rx(cfg["entry_level_hints"])
    f["loc_ok"] = rx(cfg["locations"]["keep"])
    f["remote_ok"] = rx(cfg["locations"]["remote_regions_ok"])
    f["remote_bad"] = rx(cfg["locations"]["remote_regions_exclude"])
    f["india"] = rx(["india", "\\bIND\\b", "hyderabad", "pune", "chennai", "mumbai", "gurgaon", "gurugram", "noida", "delhi", "kolkata", "ahmedabad"])
    f["cats"] = [(name, rx(words)) for name, words in cfg["categories"]]
    f["general_ok"] = rx(cfg.get("general_must_match") or ["."])
    f["level2"] = rx(cfg.get("level2_patterns") or ["(?!x)x"])
    f["level2_tiers"] = set(cfg.get("level2_ok_tiers") or [])
    return f


def location_ok(j, F, cfg):
    ok, kind = _location_ok(j, F, cfg)
    if ok:
        return ok, kind
    ab = cfg["locations"].get("abroad") or {}
    loc = j["location"]
    vague = re.fullmatch(r"\s*(\d+\s+locations?|n/?a|multiple locations?)\s*", loc, re.I)
    if ab.get("enabled") and loc.strip() and not vague and not F["india"].search(loc):
        cats = ab.get("categories") or []
        title = j["title"]
        if not cats or any(r.search(title) for n, r in F["cats"] if n in cats):
            remote = j["remote"] or "remote" in loc.lower()
            return True, "Abroad remote (check eligibility)" if remote else "Abroad (check visa)"
    return False, None


def _location_ok(j, F, cfg):
    loc = j["location"]
    text = loc.lower()
    if F["loc_ok"].search(loc):
        return True, "Bangalore" if re.search(r"bang|beng", text) else "India"
    is_remote = j["remote"] or "remote" in text or "anywhere" in text or "worldwide" in text
    if is_remote:
        if F["remote_ok"].search(loc):
            return True, "Remote (India OK)"
        if F["remote_bad"].search(loc):
            return False, None
        rest = re.sub(r"remote|fully|home[\s-]*based|work from home|wfh|anywhere|worldwide|global|[\W_]+", " ", text).strip()
        if not rest and cfg["locations"].get("keep_remote_unspecified", True):
            return True, "Remote (check region)"
    return False, None


YEARS_RE = re.compile(r"(\d{1,2})\s*(?:\+|plus)?\s*(?:-|–|—|to)?\s*(\d{1,2})?\s*\+?\s*(?:years|yrs|year)", re.I)


def min_years(desc):
    """Largest lower-bound of 'N years ... experience' phrases (None if not stated)."""
    best = None
    for m in YEARS_RE.finditer(desc or ""):
        lo = int(m.group(1))
        if lo > 15:
            continue
        window = desc[max(0, m.start() - 120): m.end() + 120].lower()
        if "experienc" not in window:
            continue
        best = lo if best is None else max(best, lo)
    return best


def classify(title, desc, F):
    for name, r in F["cats"]:
        if r.search(title):
            return name
    return "Software Engineer (general)"


def prefilter(j, F):
    t = j["title"]
    if not t or not F["eng"].search(t) or F["exclude"].search(t) or F["senior"].search(t):
        return False
    if F["level2"].search(t) and j.get("tier") not in F["level2_tiers"]:
        return False
    return True

# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #

def load_yaml(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_json(p, default):
    try:
        with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def save_json(p, obj):
    full = os.path.join(ROOT, p)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False)


def fetch_company(c, discovered):
    src = c["source"]
    if src == "auto":
        jobs, used = src_auto(c, discovered)
        return jobs, used
    return SOURCES[src](c), src


def run(fetcher=None):
    cfg = load_yaml("config.yaml")
    companies = load_yaml("companies.yaml")["companies"]
    F = build_filters(cfg)
    discovered = load_json("state/discovered.json", {})
    seen = load_json("state/seen.json", {})
    fetcher = fetcher or fetch_company

    health, all_jobs = [], []

    def work(c):
        t0 = time.time()
        try:
            raw, used = fetcher(c, discovered)
        except Exception as e:
            return c, None, str(e)[:200], time.time() - t0
        kept = []
        for j in raw:
            j["tier"] = c.get("tier", "")
            if not prefilter(j, F):
                continue
            ok, _ = location_ok(j, F, cfg)
            needs = j.get("_needs_detail")
            # Workday "3 Locations" style text: need the detail page to judge location
            if not ok and needs and re.search(r"\d+\s+locations", j["location"], re.I):
                ok = True
            if not ok:
                continue
            kept.append(j)
        # fetch descriptions only for the survivors (keeps request count low)
        for j in kept[: cfg.get("max_detail_fetch_per_company", 60)]:
            if j.get("_needs_detail"):
                try:
                    j["_needs_detail"]()
                except Exception:
                    pass
        return c, kept, used, time.time() - t0

    browser_cos = [c for c in companies if c["source"] == "browser"]
    api_cos = [c for c in companies if c["source"] != "browser"]
    browser_result = {}

    def run_browser():
        try:
            from browser_sources import fetch_browser_companies
            browser_result["v"] = fetch_browser_companies(
                browser_cos, job, lambda j: prefilter(j, F), log=lambda m: print(m, file=sys.stderr))
        except Exception as e:
            browser_result["v"] = ([], [{"company": c["name"], "ok": False, "info": f"browser error: {e}", "jobs": 0} for c in browser_cos])

    bt = None
    if browser_cos and fetcher is fetch_company:
        bt = threading.Thread(target=run_browser, daemon=True)
        bt.start()

    with ThreadPoolExecutor(max_workers=cfg.get("workers", 12)) as ex:
        futs = [ex.submit(work, c) for c in api_cos]
        for fu in as_completed(futs):
            c, kept, info, secs = fu.result()
            if kept is None:
                health.append({"company": c["name"], "ok": False, "info": info, "jobs": 0})
                print(f"  ✗ {c['name']:<28} {info}", file=sys.stderr)
            else:
                health.append({"company": c["name"], "ok": True, "info": info, "jobs": len(kept)})
                print(f"  ✓ {c['name']:<28} {len(kept):>3} candidates  ({info}, {secs:.1f}s)", file=sys.stderr)
                all_jobs.extend(kept)

    if bt:
        bt.join()
        bjobs, bhealth = browser_result.get("v", ([], []))
        all_jobs.extend(bjobs)
        health.extend(bhealth)

    # second pass: location (after details) + experience + category + age
    max_age = cfg.get("max_age_days", 60)
    cutoff = (NOW - timedelta(days=max_age)).date().isoformat()
    max_years = cfg.get("max_min_years_experience", 2)
    weights = {name: i for i, (name, _) in enumerate(cfg["categories"])}
    weights["Software Engineer (general)"] = cfg.get("general_swe_rank", 2.5)

    final, ids, rejected = [], set(), []
    rej = lambda j, why: rejected.append({"company": j["company"], "title": j["title"], "location": j["location"][:60], "why": why, "url": j["url"]})
    for j in all_jobs:
        j.pop("_needs_detail", None)
        ok, loc_kind = location_ok(j, F, cfg)
        if not ok:
            rej(j, "location"); continue
        if j["id"] in ids:
            continue
        yrs = min_years(j["description"])
        startup_tier = j.get("tier") in F["level2_tiers"]
        j_max = cfg.get("level2_max_years", max_years) if startup_tier else max_years
        stretch_max = cfg.get("level2_stretch_years" if startup_tier else "stretch_years", j_max)
        if yrs is not None and yrs > stretch_max:
            rej(j, f"asks {yrs}+ years"); continue
        if j["posted"] and j["posted"] < cutoff:
            rej(j, f"old ({j['posted']})"); continue
        ids.add(j["id"])
        first_seen = seen.get(j["id"], TODAY)
        seen[j["id"]] = first_seen
        cat = classify(j["title"], j["description"], F)
        if cat == "Software Engineer (general)" and not F["general_ok"].search(j["title"]):
            rej(j, "not a software title"); continue
        entry = bool(F["entry"].search(j["title"])) or (yrs is not None and yrs <= 1)
        j.update({
            "category": cat,
            "loc_kind": loc_kind,
            "min_years": yrs,
            "fit": ("SDE-2 · " if F["level2"].search(j["title"]) else "") + ("Entry-level match" if entry else ("Check experience" if yrs is None else f"{yrs}+ yrs" + (" (stretch)" if yrs > j_max else ""))),
            "entry": entry,
            "stretch": yrs is not None and yrs > j_max,
            "level2": bool(F["level2"].search(j["title"])),
            "founding": "founding" in j["title"].lower(),
            "first_seen": first_seen,
            "is_new": first_seen >= (NOW - timedelta(days=cfg.get("new_badge_days", 2))).date().isoformat(),
            "sort_date": j["posted"] or first_seen,
        })
        j.pop("description", None)
        final.append(j)

    final.sort(key=lambda j: (j["stretch"], weights.get(j["category"], 9), -int(j["sort_date"].replace("-", "")), not j["entry"], j["company"]))

    # forget jobs not seen for 30 days so state stays small
    live = {j["id"] for j in final}
    old_cut = (NOW - timedelta(days=30)).date().isoformat()
    seen = {k: v for k, v in seen.items() if k in live or v >= old_cut}

    save_json("docs/rejected.json", sorted(rejected, key=lambda r: (r["company"], r["why"])))
    save_json("state/seen.json", seen)
    save_json("state/discovered.json", discovered)
    health.sort(key=lambda h: (h["ok"], h["company"]))
    meta = {"updated": NOW.strftime("%Y-%m-%d %H:%M UTC"), "count": sum(not j["stretch"] for j in final),
            "stretch": sum(j["stretch"] for j in final),
            "new": sum(j["is_new"] for j in final),
            "sources_ok": sum(h["ok"] for h in health), "sources_failed": sum(not h["ok"] for h in health)}
    write_outputs(final, health, meta, cfg)
    notify(final, meta)
    print(f"\nDone: {meta['count']} jobs ({meta['new']} new). Sources ok {meta['sources_ok']}, failed {meta['sources_failed']}.", file=sys.stderr)
    return final, health, meta

# --------------------------------------------------------------------------- #
# Outputs
# --------------------------------------------------------------------------- #

def write_outputs(jobs, health, meta, cfg):
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    save_json("docs/jobs.json", {"meta": meta, "jobs": jobs, "health": health})

    cols = ["category", "company", "tier", "title", "location", "fit", "posted", "first_seen", "is_new", "url", "source"]
    with open(os.path.join(ROOT, "docs/jobs.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(jobs)

    # Markdown
    lines = [f"# Job tracker — {meta['count']} openings ({meta['new']} new)",
             f"_Updated {meta['updated']} · official career sites only · sorted Frontend → Full-stack → General SWE → Backend, newest first._", ""]
    current = None
    for j in [x for x in jobs if not x["stretch"]] + [x for x in jobs if x["stretch"]]:
        if j["stretch"] and current != "stretch":
            current = "stretch"
            lines += ["", "## Stretch roles (ask 3 years)", "", "| | Company | Role | Location | Fit | Posted |", "|---|---|---|---|---|---|"]
        if not j["stretch"] and j["category"] != current:
            current = j["category"]
            lines += ["", f"## {current}", "", "| | Company | Role | Location | Fit | Posted |", "|---|---|---|---|---|---|"]
        badge = "🆕" if j["is_new"] else ""
        posted = j["posted"] or f"seen {j['first_seen']}"
        title = j["title"].replace("|", "/")
        lines.append(f"| {badge} | {j['company']} | [{title}]({j['url']}) | {j['location'].replace('|', '/')[:60]} | {j['fit']} | {posted} |")
    bad = [h for h in health if not h["ok"]]
    if bad:
        lines += ["", "## Sources that failed this run", ""] + [f"- {h['company']}: {h['info']}" for h in bad]
    with open(os.path.join(ROOT, "JOBS.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    # HTML
    with open(os.path.join(ROOT, "template.html"), encoding="utf-8") as fh:
        tpl = fh.read()
    payload = json.dumps({"meta": meta, "jobs": jobs, "health": health,
                          "manual": cfg.get("manual_links", [])}, ensure_ascii=False).replace("</", "<\\/")
    with open(os.path.join(ROOT, "docs/index.html"), "w", encoding="utf-8") as fh:
        fh.write(tpl.replace("/*__DATA__*/null", payload))


def notify(jobs, meta):
    """Optional email of newly found jobs. Set repo secrets EMAIL_USER (a Gmail address),
    EMAIL_APP_PASSWORD (a Gmail app password) and optionally EMAIL_TO."""
    user, pwd = os.environ.get("EMAIL_USER"), os.environ.get("EMAIL_APP_PASSWORD")
    if not user or not pwd:
        return
    new = [j for j in jobs if j["first_seen"] == TODAY and j["is_new"]]
    if not new:
        return
    import smtplib
    from email.mime.text import MIMEText
    rows = "".join(
        f"<tr><td>{html.escape(j['category'].split()[0])}</td><td><b>{html.escape(j['company'])}</b></td>"
        f"<td><a href=\"{html.escape(j['url'])}\">{html.escape(j['title'])}</a></td>"
        f"<td>{html.escape(j['location'][:50])}</td><td>{html.escape(j['fit'])}</td></tr>" for j in new[:60])
    body = (f"<p><b>{len(new)} new openings</b> today ({meta['count']} tracked in total).</p>"
            f"<table cellpadding='6' style='border-collapse:collapse;font-family:sans-serif;font-size:13px'>{rows}</table>")
    msg = MIMEText(body, "html")
    msg["Subject"] = f"{len(new)} new job openings · Frontend first"
    msg["From"], msg["To"] = user, os.environ.get("EMAIL_TO") or user
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
            smtp.login(user, pwd)
            smtp.send_message(msg)
    except Exception as e:
        print(f"Email notify failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
