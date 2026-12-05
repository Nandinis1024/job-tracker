"""For each browser site: page title, final URL, count of anchors, sample hrefs that look like jobs."""
import re, sys, yaml, json
from playwright.sync_api import sync_playwright
cos = [c for c in yaml.safe_load(open("companies.yaml"))["companies"] if c["source"] == "browser"]
extra = [
 {"name": "Zoho", "url": "https://www.zoho.com/careers/"},
 {"name": "Myntra", "url": "https://careers.myntra.com/"},
 {"name": "DE Shaw", "url": "https://www.deshawindia.com/careers/choose-your-path"},
 {"name": "BrowserStack", "url": "https://www.browserstack.com/careers"},
 {"name": "Sprinklr", "url": "https://www.sprinklr.com/careers/jobs/"},
 {"name": "Juspay", "url": "https://juspay.io/careers"},
 {"name": "Cashfree", "url": "https://www.cashfree.com/careers/"},
 {"name": "Zomato", "url": "https://www.zomato.com/careers"},
 {"name": "Jio", "url": "https://careers.jio.com/"},
]
only = sys.argv[1:]
JOBISH = re.compile(r"job|career|position|opening|role|req|apply|lever|greenhouse|ashby|workday|darwinbox|keka", re.I)
with sync_playwright() as p:
    try: b = p.chromium.launch(channel="chrome", args=["--disable-blink-features=AutomationControlled"])
    except Exception: b = p.chromium.launch()
    ctx = b.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", locale="en-IN", viewport={"width":1366,"height":900})
    for c in cos + extra:
        if only and c["name"] not in only: continue
        url = c["url"][0] if isinstance(c["url"], list) else c["url"]
        pg = ctx.new_page()
        reqs = []
        pg.on("response", lambda r: reqs.append((r.status, r.url)) if ("json" in (r.headers.get("content-type") or "")) else None)
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=45000)
            try: pg.wait_for_load_state("networkidle", timeout=15000)
            except Exception: pass
            for _ in range(4): pg.mouse.wheel(0, 4000); pg.wait_for_timeout(800)
            hrefs = pg.eval_on_selector_all("a[href]", "e=>e.map(a=>[a.href,(a.innerText||'').trim().slice(0,60)])")
            frames = [f.url for f in pg.frames][1:4]
            body = pg.inner_text("body")[:300].replace("\n", " ")
            jobish = [h for h in hrefs if JOBISH.search(h[0]) and h[0] != url][:12]
            print(f"\n=== {c['name']} | title={pg.title()[:60]!r} | final={pg.url[:100]} | anchors={len(hrefs)} | frames={frames}")
            print("  body:", body[:200])
            for h in jobish: print("  ", h[0][:140], "|", h[1].replace("\n"," ")[:50])
            for st, u in reqs[:8]: print("   json", st, u[:160])
        except Exception as e:
            print(f"\n=== {c['name']} ERR {type(e).__name__}: {str(e)[:150]}")
        pg.close()
    b.close()
