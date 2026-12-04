"""Diagnostics for sources that look broken. Prints raw samples."""
import json, sys, time, re, urllib.request, urllib.parse, urllib.error
sys.path.insert(0, ".")
import tracker as T

def show(label, fn):
    print(f"\n===== {label} =====")
    try:
        fn()
    except Exception as e:
        print("ERR", type(e).__name__, str(e)[:300])

def raw(url, data=None, headers=None, method=None):
    h = {"User-Agent": T.UA, "Accept": "application/json"}
    h.update(headers or {})
    body = json.dumps(data).encode() if data is not None else None
    if body: h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")[:500]

def workday():
    base = "https://nvidia.wd5.myworkdayjobs.com"
    api = f"{base}/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs"
    variants = {
        "plain": {},
        "origin+ref": {"Origin": base, "Referer": f"{base}/NVIDIAExternalCareerSite"},
        "lang": {"Accept-Language": "en-US", "Origin": base},
    }
    for name, h in variants.items():
        st, hd, body = raw(api, {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "Bengaluru"}, h, "POST")
        print(name, st, {k: v for k, v in hd.items() if k.lower() in ("retry-after", "server", "x-ratelimit-remaining")}, body[:200].replace("\n", " "))
        time.sleep(3)
    st, hd, body = raw(f"{base}/NVIDIAExternalCareerSite")
    print("page GET", st, len(body))

def eightfold(host, domain):
    for path in ("/api/apply/v2/jobs?", "/api/pcsx/search?"):
        q = urllib.parse.urlencode({"domain": domain, "start": 0, "num": 10, "query": "software engineer", "location": "India"})
        st, hd, body = raw(f"https://{host}{path}{q}")
        print(path, st, body[:300].replace("\n", " "))
        try:
            d = json.loads(body)
            pos = d.get("positions") or (d.get("data") or {}).get("positions") or []
            print(" count", d.get("count") or (d.get("data") or {}).get("count"), "npos", len(pos))
            if pos: print(" keys", list(pos[0].keys())[:40]); print(" sample", {k: pos[0].get(k) for k in ("name","location","locations","t_create","postedTs","work_location_option")})
        except Exception as e:
            print(" json err", e)

def atlassian():
    st, hd, body = raw("https://www.atlassian.com/endpoint/careers/listings")
    print(st, len(body)); d = json.loads(body)
    items = d if isinstance(d, list) else d.get("listings", d)
    print(type(items), len(items))
    for it in items[:3]: print(json.dumps(it)[:700])
    blr = [i for i in items if "bengaluru" in json.dumps(i).lower() or "bangalore" in json.dumps(i).lower()]
    print("blr-ish", len(blr), [i.get("title") for i in blr[:30]])

def oracle(host, site):
    jobs = T.src_oracle_hcm({"name": "x", "host": host, "site": site, "queries": ["software engineer"], "max_per_query": 50})
    print(len(jobs)); [print(" ", j["title"], "|", j["location"]) for j in jobs[:25]]

def smart(cid):
    st, hd, body = raw(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings?limit=100&country=in")
    d = json.loads(body); print(st, "total", d.get("totalFound"))
    for j in d.get("content", [])[:15]: print(" ", j.get("name"), "|", (j.get("location") or {}).get("fullLocation"))
    st, hd, body = raw(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings?limit=5")
    print(" global total", json.loads(body).get("totalFound"))

def uber():
    for url in ["https://www.uber.com/api/loadSearchJobsResults?localeCode=en", "https://www.uber.com/global/en/careers/list/?location=IND-Karnataka-Bangalore&department=Engineering"]:
        st, hd, body = raw(url, {"params": {"location": [{"country": "IND", "city": "Bangalore"}]}, "limit": 10, "page": 0} if "api" in url else None, {"x-csrf-token": "x"}, "POST" if "api" in url else None)
        print(url, st, body[:300].replace("\n", " "))

CAREERS = {
 "Visa": "https://corporate.visa.com/en/jobs/", "ServiceNow": "https://careers.servicenow.com/jobs/",
 "Uber": "https://www.uber.com/us/en/careers/", "AmEx": "https://www.americanexpress.com/en-us/careers/",
 "Microsoft": "https://jobs.careers.microsoft.com/global/en/search", "Sprinklr2": "https://www.sprinklr.com/careers/jobs/",
 "BrowserStack2": "https://www.browserstack.com/careers/jobs",
 "Postman": "https://www.postman.com/company/careers/", "Rippling": "https://www.rippling.com/careers/open-roles",
 "Sprinklr": "https://www.sprinklr.com/careers/", "Nutanix": "https://www.nutanix.com/company/careers",
 "Confluent": "https://careers.confluent.io/", "PhonePe": "https://www.phonepe.com/careers/",
 "BrowserStack": "https://www.browserstack.com/careers", "Zepto": "https://www.zepto.com/careers",
 "Dream11": "https://www.dreamsports.group/careers", "ShareChat": "https://sharechat.com/careers",
 "Udaan": "https://udaan.com/careers", "Urban Company": "https://careers.urbancompany.com/",
 "Canva": "https://www.lifeatcanva.com/en/jobs/", "Shopify": "https://www.shopify.com/careers",
 "JioStar": "https://www.jiostar.com/careers", "Innovaccer": "https://innovaccer.com/careers",
 "Chargebee": "https://www.chargebee.com/careers/", "Darwinbox": "https://darwinbox.com/careers",
 "MoEngage": "https://www.moengage.com/careers/", "Acko": "https://www.acko.com/careers/",
 "Spinny": "https://www.spinny.com/careers/", "Licious": "https://www.licious.in/careers",
 "Rapido": "https://www.rapido.bike/Careers", "Smallcase": "https://www.smallcase.com/careers",
 "CleverTap": "https://clevertap.com/careers/", "Setu": "https://setu.co/careers",
 "Khatabook": "https://khatabook.com/careers", "Appsmith": "https://www.appsmith.com/careers",
 "Hasura": "https://hasura.io/careers", "Plum": "https://www.plumhq.com/careers",
 "Deel": "https://jobs.deel.com/", "Apna": "https://apna.co/careers", "LeadSquared": "https://www.leadsquared.com/careers/",
 "Uniphore": "https://www.uniphore.com/careers/", "WisdomAI": "https://wisdom.ai/careers", "CrewAI": "https://www.crewai.com/careers",
 "Writesonic": "https://writesonic.com/careers", "Jupiter": "https://jupiter.money/careers/", "Gojek": "https://www.gojek.io/careers",
 "Sourcegraph": "https://sourcegraph.com/jobs", "Automattic": "https://automattic.com/work-with-us/", "Doist": "https://doist.com/careers",
 "Cal.com": "https://cal.com/jobs", "Hashnode": "https://hashnode.com/careers", "Wells Fargo": "https://www.wellsfargojobs.com/",
 "Dell": "https://jobs.dell.com/", "Netflix": "https://explore.jobs.netflix.net/careers", "AmEx": "https://aexp.eightfold.ai/careers",
 "Juspay": "https://juspay.io/careers", "Cashfree": "https://www.cashfree.com/careers/", "Intuit": "https://jobs.intuit.com/",
 "Swiggy": "https://careers.swiggy.com/", "Flipkart": "https://www.flipkartcareers.com/", "Zomato": "https://www.zomato.com/careers",
 "Groww": "https://groww.in/careers", "Razorpay": "https://razorpay.com/jobs/", "Meesho": "https://www.meesho.io/jobs",
}
ATS = r"(greenhouse\.io/[\w-]+|lever\.co/[\w-]+|ashbyhq\.com/[\w.-]+|smartrecruiters\.com/[\w-]+|myworkdayjobs\.com/[\w/-]+|workable\.com/[\w-]+|recruitee\.com|[\w-]+\.keka\.com|darwinbox\.in|[\w-]+\.darwinbox\.in|rippling\.com/[\w-]+/jobs|ats\.rippling\.com/[\w-]+|freshteam\.com|zohorecruit\.[\w.]+|bamboohr\.com|eightfold\.ai|phenompeople|icims\.com|successfactors|oraclecloud\.com|jobvite\.com|taleo\.net|teamtailor\.com|breezy\.hr|personio\.[\w]+|pinpointhq\.com|hirist|instahyre\.com/[\w-]+|trakstar\.com|mynexthire\.com|turbohire\.co|superset\.com|careers-page\.com|jobs\.gem\.com/[\w-]+|dover\.com/[\w/-]+|wellfound\.com/company/[\w-]+)"
def careers():
    from concurrent.futures import ThreadPoolExecutor
    def one(item):
        name, url = item
        try:
            st, hd, body = raw(url, headers={"Accept": "text/html"})
        except Exception as e:
            return f"{name:14} ERR {e}"
        hits = sorted(set(m.group(0) for m in re.finditer(r"[\w.-]*" + ATS + r"[\w/.?=&-]*", body)))[:6]
        return f"{name:14} {st} len={len(body):>7} {hits}"
    with ThreadPoolExecutor(16) as ex:
        for line in ex.map(one, CAREERS.items()):
            print(line, flush=True)

which = sys.argv[1:] or ["workday", "eightfold", "atlassian", "oracle", "smart", "uber", "careers"]
if "workday" in which: show("workday nvidia", workday)
if "eightfold" in which:
    for h, d in [("apply.careers.microsoft.com", "microsoft.com"), ("paypal.eightfold.ai", "paypal.com"), ("aexp.eightfold.ai", "aexp.com"), ("explore.jobs.netflix.net", "netflix.com")]:
        show(f"eightfold {h}", lambda h=h, d=d: eightfold(h, d))
if "atlassian" in which: show("atlassian", atlassian)
if "oracle" in which:
    show("jpmc", lambda: oracle("jpmc.fa.oraclecloud.com", "CX_1001")); show("oracle", lambda: oracle("eeho.fa.us2.oraclecloud.com", "CX_45001"))
if "smart" in which:
    for c in ["Visa", "ServiceNow"]: show(f"smart {c}", lambda c=c: smart(c))
if "uber" in which: show("uber", uber)
if "careers" in which: show("careers pages", careers)
