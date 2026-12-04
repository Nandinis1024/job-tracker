# Job Tracker: Frontend, Full-stack and Backend SDE 1 (Bangalore + Remote)

This tracker updates itself every 12 hours and uses **no Claude tokens**. It runs free on GitHub Actions.

- **Official postings only.** Jobs are read straight from each company's own careers system: Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Eightfold (Microsoft, PayPal, Netflix, AmEx, Qualcomm), Oracle (JPMorgan, Oracle), plus the Amazon, Uber, Atlassian and Google careers sites. Every link opens the original posting.
- **Order:** Frontend first, then Full-stack, then general SWE, then Backend. Newest jobs come first inside each group.
- **Filters out:** senior, II/III and lead roles; anything asking for more than 2 years; mobile, QA, DevOps, ML and hardware roles; and anything that isn't in Bangalore or remote-from-India.
- **NEW badge:** shown on jobs found in the last 48 hours.
- **Companies without a public job feed** (Apple, Meta, Intuit, Goldman Sachs, Cisco, Uber, JioStar, PhonePe, Postman, Amex, Expedia, SAP, Wells Fargo, Dell, Lowe's, Booking.com, Swiggy, Flipkart, ...) are read with a real headless browser (Playwright) straight from their official careers pages. If a site changes its layout it shows up under failed sources, and the one-click links stay on the dashboard as a fallback.

## One-time setup (about 10 minutes)

1. **Create a GitHub repo.** Go to github.com, choose **New repository**, name it `job-tracker` and make it **Public**. Public repos get unlimited free Actions minutes and free GitHub Pages.
2. **Upload these files.** Use **Add file → Upload files** and drag in everything from this folder. Include the `.github` folder; it's hidden on Mac, so press `Cmd+Shift+.` to show it. If you use git instead:
   ```bash
   git init && git add . && git commit -m "job tracker"
   git branch -M main
   git remote add origin https://github.com/<you>/job-tracker.git
   git push -u origin main
   ```
3. **Let the workflow push.** Go to **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions** and save.
4. **Run it once.** Open the **Actions** tab, select **Update job list**, click **Run workflow** and wait 3–8 minutes.
5. **Turn on the dashboard.** Go to **Settings → Pages**. Set Source to *Deploy from a branch*, Branch to `main`, and folder to `/docs`, then save. Your list will be at `https://<you>.github.io/job-tracker/`. Bookmark it on your phone.
   - You can also read **JOBS.md** in the repo, or download `docs/jobs.csv` into Excel or Google Sheets.

After that, it refreshes by itself at about 06:47 and 18:47 IST.

## Optional: email alert for new jobs
1. Turn on 2-step verification on your Gmail account, then create an **App password** at myaccount.google.com → Security → App passwords.
2. In the repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `EMAIL_USER`: your Gmail address
   - `EMAIL_APP_PASSWORD`: the 16-character app password
   - `EMAIL_TO`: optional; where to send the alert (defaults to EMAIL_USER)

Without these secrets, nothing is emailed and the dashboard works as usual.

## Customising
- **Add a company:** edit `companies.yaml`. The comments at the top explain how to read the source type from a careers URL. If you're not sure of the source, use `source: auto` with a few slug guesses.
- **Change filters:** edit `config.yaml`. You can change the categories and their order, the max years of experience, the title exclusions, the locations, and the manual links.
- **Fix failing sources:** the bottom of the dashboard lists which sources failed in each run. Companies sometimes move to a different careers system, so open their careers page, check where "Apply" leads, and update `companies.yaml`.

## Notes
- GitHub may pause scheduled workflows in a repo with no activity for 60 days. If the list stops updating, open Actions and click **Enable workflow**, or push any small change.
- "Check exp." means the posting doesn't state years of experience. Open it and read it before applying.
- Run it locally with `pip install pyyaml && python tracker.py`. The offline tests run with `python tests/test_tracker.py`.
