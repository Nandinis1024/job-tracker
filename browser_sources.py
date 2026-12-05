"""
Browser-based reading of official career pages that have no public job feed
(Apple, Meta, Intuit, Goldman Sachs, Cisco, Uber, JioStar, PhonePe, ...).

A real headless Chrome (Playwright) opens the company's own search page,
collects the links to individual job postings, then opens the promising ones
to read location and experience requirements. Only official URLs are used.

Configured in companies.yaml with `source: browser`:
  url:   search page (or list of pages) on the official careers site
  link:  regex a job-posting URL must match
  location_hint: used when the listing page shows no location (optional)
"""
from __future__ import annotations

import re
import sys
import time

MAX_DETAILS = 15          # job pages opened per company (keeps run time sane)
PAGE_TIMEOUT = 45000
LOC_RE = re.compile(r"bengaluru|bangalore|karnataka|remote", re.I)


def _collect_links(page, link_re):
    pairs = page.eval_on_selector_all(
        "a[href]",
        """els => els.map(a => [a.href,
             (a.innerText || a.getAttribute('aria-label') || a.title || '').trim()])""")
    seen, out = set(), []
    for href, text in pairs:
        href = href.split("#")[0] if "#!" not in href else href
        if not link_re.search(href) or href in seen:
            continue
        seen.add(href)
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        out.append((href, lines))
    return out


def _title_from(lines, href):
    for l in lines:
        if 6 <= len(l) <= 140 and not re.match(r"^(apply|view|learn more|save|share|new|posted)", l, re.I):
            return l, " | ".join(lines[1:4])
    slug = re.sub(r"[-_]+", " ", href.rstrip("/").split("/")[-1])
    slug = re.sub(r"\b\d+\b", "", slug).strip()
    return slug.title() or href, ""


def _scroll(page, times=4):
    for _ in range(times):
        page.mouse.wheel(0, 4000)
        page.wait_for_timeout(700)


def fetch_browser_companies(companies, make_job, prefilter, log=print):
    """Returns (jobs, health) for all `source: browser` companies, sequentially."""
    jobs, health = [], []
    if not companies:
        return jobs, health
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        for c in companies:
            health.append({"company": c["name"], "ok": False, "info": "playwright not installed", "jobs": 0})
        return jobs, health

    with sync_playwright() as p:
        args = ["--disable-blink-features=AutomationControlled"]
        try:   # GitHub's Ubuntu runners already have Google Chrome installed
            browser = p.chromium.launch(channel="chrome", args=args)
        except Exception:
            browser = p.chromium.launch(args=args)
        ctx = browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
            locale="en-IN", viewport={"width": 1366, "height": 900})
        for c in companies:
            t0 = time.time()
            try:
                found = _one_company(ctx, c, make_job, prefilter)
                jobs.extend(found)
                health.append({"company": c["name"], "ok": True, "info": "browser", "jobs": len(found)})
                log(f"  ✓ {c['name']:<28} {len(found):>3} candidates  (browser, {time.time()-t0:.1f}s)")
            except Exception as e:
                msg = f"{type(e).__name__}: {str(e)[:150]}"
                health.append({"company": c["name"], "ok": False, "info": msg, "jobs": 0})
                log(f"  ✗ {c['name']:<28} {msg}")
        browser.close()
    return jobs, health


def _one_company(ctx, c, make_job, prefilter):
    urls = c["url"] if isinstance(c["url"], list) else [c["url"]]
    link_re = re.compile(c["link"], re.I)
    page = ctx.new_page()
    links = []
    try:
        for u in urls:
            page.goto(u, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            found = []
            for _ in range(6):            # pages that load jobs late: keep checking ~15s
                _scroll(page, 2)
                found = _collect_links(page, link_re)
                if found:
                    break
                page.wait_for_timeout(2500)
            for item in found:
                if item[0] not in {l[0] for l in links}:
                    links.append(item)
        if not links:
            raise RuntimeError("no job links found on page (site layout may have changed)")

        candidates = []
        for href, lines in links:
            title, extra = _title_from(lines, href)
            cname = c["name"]
            if c.get("company_from_url"):
                m = re.search(r"/companies/([^/]+)/", href)
                if m:
                    cname = m.group(1).replace("-", " ").title() + " (YC)"
            j = make_job(cname, title, extra or c.get("location_hint", ""), href, jid=href, source="career page (browser)")
            j["tier"] = c.get("tier", "")
            if prefilter(j):
                candidates.append(j)

        out = []
        for j in candidates[:c.get("max_details", MAX_DETAILS)]:
            try:
                page.goto(j["url"], wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
                page.wait_for_timeout(1500)
                text = page.inner_text("body")[:25000]
            except Exception:
                text = ""
            j["description"] = text
            # location: trust listing text, else look in the posting itself
            if not LOC_RE.search(j["location"]):
                if re.search(r"bengaluru|bangalore", text, re.I):
                    j["location"] = "Bengaluru (from posting)"
                elif re.search(r"\bremote\b", text, re.I):
                    j["location"] = "Remote (from posting)"
                elif c.get("location_hint"):
                    j["location"] = c["location_hint"]
            if re.search(r"remote", j["location"], re.I) and re.search(r"india|anywhere|worldwide", text, re.I):
                j["location"] += " India"
            out.append(j)
        return out
    finally:
        page.close()
