"""Offline test: fakes every career API with realistic responses and checks
parsing, filtering, ordering and output. Run: python3 tests/test_tracker.py"""
import json, os, shutil, sys, tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(HERE)
tmp = tempfile.mkdtemp()
for f in ("tracker.py", "config.yaml", "template.html"):
    shutil.copy(os.path.join(SRC, f), tmp)
sys.path.insert(0, tmp)
import tracker  # noqa: E402

d = lambda n: (datetime.now(timezone.utc) - timedelta(days=n)).date().isoformat()
ms = lambda n: int((datetime.now(timezone.utc) - timedelta(days=n)).timestamp() * 1000)

with open(os.path.join(tmp, "companies.yaml"), "w") as fh:
    fh.write("""companies:
  - {name: GH Co, tier: mnc, source: greenhouse, slug: ghco}
  - {name: Lever Co, tier: startup, source: lever, slug: leverco}
  - {name: Ashby Co, tier: remote_global, source: ashby, slug: ashbyco}
  - {name: WD Co, tier: mnc, source: workday, hosts: [wdco.wd5], tenant: wdco, site: Ext, queries: [Bengaluru]}
  - {name: Auto Co, tier: india_big, source: auto, slugs: [nope, autoco]}
  - {name: Broken Co, tier: mnc, source: greenhouse, slug: broken}
  - {name: Amazon, tier: mnc, source: amazon}
""")

def fake_get(url, headers=None, **kw):
    if "greenhouse.io/v1/boards/ghco" in url:
        return {"jobs": [
            {"id": 1, "title": "Frontend Engineer I", "location": {"name": "Bengaluru, India"}, "absolute_url": "https://gh/1",
             "first_published": d(1) + "T10:00:00Z", "content": "&lt;p&gt;0-2 years of experience with React&lt;/p&gt;"},
            {"id": 2, "title": "Senior Frontend Engineer", "location": {"name": "Bengaluru"}, "absolute_url": "https://gh/2", "updated_at": d(1), "content": ""},
            {"id": 3, "title": "Backend Engineer", "location": {"name": "Bengaluru"}, "absolute_url": "https://gh/3",
             "updated_at": d(0), "content": "5+ years of experience building APIs"},
            {"id": 4, "title": "Software Engineer", "location": {"name": "Remote - US"}, "absolute_url": "https://gh/4", "updated_at": d(0), "content": ""},
            {"id": 5, "title": "Full Stack Engineer", "location": {"name": "Remote, India"}, "absolute_url": "https://gh/5", "updated_at": d(3), "content": "1+ years experience"},
            {"id": 6, "title": "Software Engineer, Android", "location": {"name": "Bengaluru"}, "absolute_url": "https://gh/6", "updated_at": d(0), "content": ""},
            {"id": 7, "title": "Frontend Engineer", "location": {"name": "Hyderabad"}, "absolute_url": "https://gh/7", "updated_at": d(0), "content": ""},
            {"id": 8, "title": "Software Engineer II, Frontend", "location": {"name": "Bengaluru"}, "absolute_url": "https://gh/8", "updated_at": d(0), "content": ""},
            {"id": 9, "title": "Frontend Engineer", "location": {"name": "Bengaluru"}, "absolute_url": "https://gh/9", "updated_at": d(200), "content": ""},
        ]}
    if "greenhouse.io/v1/boards/broken" in url:
        raise tracker.FetchError("HTTP 404")
    if "api.lever.co/v0/postings/leverco" in url:
        return [{"id": "L1", "text": "SDE 1 - Web", "categories": {"location": "Bangalore"}, "hostedUrl": "https://lever/L1",
                 "createdAt": ms(0), "descriptionPlain": "Build React apps", "lists": [{"text": "Req", "content": "<li>1-3 years experience</li>"}]},
                {"id": "L2", "text": "Founding Engineer", "categories": {"location": "Remote"}, "workplaceType": "remote",
                 "hostedUrl": "https://lever/L2", "createdAt": ms(5), "descriptionPlain": ""}]
    if "ashbyhq.com/posting-api/job-board/ashbyco" in url:
        return {"jobs": [{"id": "A1", "title": "Web Engineer (JS, TS)", "location": "Remote", "secondaryLocations": [{"location": "India"}],
                          "isRemote": True, "jobUrl": "https://ashby/A1", "publishedAt": d(2) + "T00:00:00Z", "descriptionPlain": "Graduates welcome"},
                         {"id": "A2", "title": "Backend Engineer", "location": "Remote (Europe)", "isRemote": True, "jobUrl": "https://ashby/A2",
                          "publishedAt": d(2), "descriptionPlain": ""}]}
    if "/wday/cxs/wdco/Ext/job/" in url:
        return {"jobPostingInfo": {"jobDescription": "<p>Bachelor's. 0+ years experience.</p>", "location": "Bangalore, India",
                                   "additionalLocations": ["Hyderabad, India"], "startDate": d(4)}}
    if "/nope" in url or "boards/nope" in url or "job-board/nope" in url or "companies/nope" in url:
        raise tracker.FetchError("404")
    if "boards/autoco" in url:
        raise tracker.FetchError("404")
    if "postings/autoco" in url and "lever" in url:
        return [{"id": "X1", "text": "Software Engineer - Backend", "categories": {"location": "Bengaluru"}, "hostedUrl": "https://lever/X1", "createdAt": ms(1), "descriptionPlain": "Java"}]
    if "amazon.jobs" in url:
        return {"jobs": [{"id_icims": "999", "title": "Software Development Engineer I", "normalized_location": "Bengaluru, KA, IND",
                          "job_path": "/en/jobs/999/sde", "posted_date": datetime.now().strftime("%B %d, %Y"),
                          "basic_qualifications": "- 1+ years of non-internship professional software development experience"}]}
    raise tracker.FetchError("unexpected " + url)

def fake_post(url, data, headers=None, **kw):
    if "wdco.wd5.myworkdayjobs.com/wday/cxs/wdco/Ext/jobs" in url:
        if data["offset"] > 0:
            return {"jobPostings": []}
        return {"jobPostings": [
            {"title": "Associate Software Engineer", "externalPath": "/job/Bangalore/ASE_R1", "locationsText": "2 Locations", "postedOn": "Posted 4 Days Ago"},
            {"title": "Principal Engineer", "externalPath": "/job/Bangalore/PE_R2", "locationsText": "Bangalore", "postedOn": "Posted Today"}]}
    raise tracker.FetchError("unexpected POST " + url)

tracker.get_json, tracker.post_json = fake_get, fake_post
tracker.ROOT = tmp
jobs, health, meta = tracker.run()

titles = [(j["category"], j["company"], j["title"]) for j in jobs]
print("\n".join(map(str, titles)))
got = {j["title"] for j in jobs}
must = {"Frontend Engineer I", "Full Stack Engineer", "SDE 1 - Web", "Founding Engineer", "Web Engineer (JS, TS)",
        "Associate Software Engineer", "Software Engineer - Backend", "Software Development Engineer I"}
must_not = {"Senior Frontend Engineer", "Backend Engineer", "Software Engineer", "Software Engineer, Android",
            "Software Engineer II, Frontend", "Principal Engineer"}
assert must <= got, must - got
assert not (got & must_not), got & must_not
assert sum(1 for j in jobs if j["title"] == "Frontend Engineer") == 0, "Hyderabad / stale ones must be dropped"
cats = [j["category"] for j in jobs]
order = ["Frontend", "Full-stack", "Software Engineer (general)", "Backend"]
assert cats == sorted(cats, key=order.index), cats
fe = [j for j in jobs if j["category"] == "Frontend"]
assert [j["sort_date"] for j in fe] == sorted([j["sort_date"] for j in fe], reverse=True)
assert any(not h["ok"] and h["company"] == "Broken Co" for h in health)
assert json.load(open(os.path.join(tmp, "state/discovered.json")))["Auto Co"] == ["lever", "autoco"]
assert all(j["is_new"] for j in jobs)
html_out = open(os.path.join(tmp, "docs/index.html")).read()
assert "/*__DATA__*/null" not in html_out and "Frontend Engineer I" in html_out
assert os.path.exists(os.path.join(tmp, "JOBS.md")) and os.path.exists(os.path.join(tmp, "docs/jobs.csv"))
print("\nALL TESTS PASSED  ->", tmp)
