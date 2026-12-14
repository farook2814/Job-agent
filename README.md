# Job Agent

A job search assistant for Windows that works from your own resume. Upload your resume and Job Agent fills in your profile, finds matching jobs posted in the last 24 hours on LinkedIn, Naukri and Naukri Gulf, scores each one against your resume, writes a tailored resume and application email, tracks your applications, and alerts you on your phone through Telegram.

It runs only on your own computer at http://127.0.0.1:4321. Your resume and profile stay on your PC. It never logs in to job sites and never applies for you: you press the final Submit on each job yourself.

## Download (Windows)
1. Go to the [latest release](../../releases/latest) and download **JobAgent.zip**. Python is included, so nothing needs installing.
2. Unzip it to a normal folder, for example `Documents\JobAgent` (don't run it from inside the zip).
3. Double-click **Start Job Agent.bat**. Job Agent opens in Chrome.
4. Click **Upload my resume** (PDF, DOCX or TXT). Your profile is filled in and the first job search starts.

If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**. Google Chrome or Microsoft Edge is needed for Naukri. `HOW TO USE.txt` inside the zip has the full steps, including phone alerts.

**Run from the source code instead:** install [Python](https://www.python.org/downloads/) 3.10 or newer, download this repository (Code > Download ZIP), unzip it and double-click **Start Job Agent.bat**. There are no pip packages to install.

## Start
Double-click **Start Job Agent.bat**. The app opens in **Google Chrome**, even if another browser is your Windows default. Clicking a Windows notification also opens Chrome, through a per-user `jobagent:` link registered under HKEY_CURRENT_USER. Without Chrome, the default browser is used. Keep the black window open while you use it, and close it to stop. Needs Python 3.10+ (or the bundled one in JobAgent.zip).

## Home: Recent Jobs
The home page lists jobs that match your resume, posted in the **last 24 hours** on **LinkedIn** and **Naukri**, newest first: job title, experience, source and application link.
- Searches use your profile: target roles, years of experience, and regions (India / UAE). Senior/lead roles, 5+ year roles and non-testing jobs are filtered out.
- The list collects on start and on the schedule set under the bell (default every hour) while the app is running. **Refresh** collects again now.
- **Apply** adds the job to My Applications, builds a resume and email tailored to the job from your profile, copies the email, and opens a dialog with the resume and application page. You submit on the portal. Applying twice to the same job is blocked.
- How it collects: LinkedIn's public, logged-out job search, and Naukri's search page rendered in a hidden Chrome window with a temporary profile. No account or password is used. These are unofficial page formats, so a source can stop working if the site changes. LinkedIn may also rate-limit frequent refreshes; earlier results are kept when that happens.

The **Profile** tab saves automatically as you type.

## Any career field, not only testing
- **The resume sets your career field.** It can be Software Testing / QA, Software Development, Data & Analytics, Administration, Teaching, Communications & PR, Marketing, Sales, Customer Service, HR, Finance, Design, Research & Field Work, or Operations. It's shown on Profile > Job preferences, where you can change it.
- **Job titles to search** come from the titles on your resume (with seniority words removed), plus typical titles for your field. **Suggest job titles for these fields** adds more.
- **Jobs come only from your current resume.** Job Agent searches LinkedIn and Naukri with the job titles and career field taken from your uploaded resume, and every job it finds is tied to that search. When you upload a different resume (or re-fill from it, undo, or remove it), the job list is cleared and searched again for the new resume only; no job from an earlier resume is kept or shown. With no resume uploaded, nothing is searched. There are no built-in job titles (no QA defaults). The first search for a new resume is a quiet baseline: it doesn't send "new job" alerts. Related jobs that may not fit (a senior title, more experience than you have) are listed with a "May not fit" line. Tick **Only jobs that fit my resume** to leave those out. My Applications (jobs you chose to apply to) is not affected.
- **Testing-specific rules only apply to QA profiles:** the QA/QC filter, the testing skill list, the testing interview questions and the "Manual & Automation Testing" headline. For other fields, matching, resume skills, emails and interview questions use your resume's own skills and keywords (English and common Indonesian skill words are recognised).
- **Indonesia** is available as a region (LinkedIn).
- **Contact details from someone else's resume are never kept:** if the new resume belongs to a different person and its email, phone or LinkedIn can't be read, those fields are cleared for you to type in.

## Your resume drives the matching
- **Uploading a resume fills your profile completely,** including the experience section for resumes without dates (for example "Acme Solutions – Data Analyst (1 Year 4 Months)": company, role and length of experience are read from that line). Name, contact details, current job and company, experience points, education, achievements, certifications, career field, job titles to search and **Skills** all come from the new resume. Nothing from an earlier resume is kept (old college, certifications, skills). For the same person, a detail the resume doesn't show (often the graduation year) keeps what you typed. Salary and your locations are never changed; the notice period is only filled when the resume states it (for example "Immediate joiner"). **Undo** restores the previous profile.
- **Skills come from your resume, with no levels to set.** The Profile page shows your skills as chips. Remove one with ×, or add more. Job matching, tailored resumes and emails use exactly this list; the skill levels used behind the scenes are worked out from it (in your Skills list or experience = strong, only mentioned elsewhere on the resume = working).
- **A summary shows every change,** with **Undo** (the previous profile is backed up first). **Fill profile from resume again** re-applies the uploaded file. **Review details one by one** is the manual option.
- **Safety:** if a resume can't be read properly (headings not recognised, very little text), skills are only added, never removed. English and common Indonesian headings and months are recognised.
- **Keywords (Profile tab):** taken from the resume's skills section (e.g. TestRail, UAT, JSON), and you can add your own. They count for 10% of the match score, and appear as "Other Skills" on tailored resumes, with the ones in the job description first.
- **Resume match (home page):** the % of the posting's skills and keywords that your profile covers, with the matching items listed under it. Results from short job cards are marked "~" as estimates, and fewer than 4 matching items pull the score towards 50%. Sort by **Best match first**.

## Job boards, regions and preferences
- **Boards:** LinkedIn (all regions) and Naukri: naukri.com for India and naukrigulf.com for the UAE. Naukri has no UK or European jobs.
- **Profile > Job preferences:**
  - **Preferred job titles:** up to 4 titles that employers actually post are searched. Your titles come first, cleaned up: seniority words are removed, and a company's internal title like "Associate Quality Services – QA Automation" becomes "QA Automation". Titles with no words from your career field are used last, and typical titles for your field fill the rest. The Profile page shows the titles being searched.
  - **Preferred locations:** grouped India, Remote, UAE, UK and Europe. Recent Jobs, the home page Location filter, notifications and match scores all follow these. Changing them starts a new search about 20 seconds after you stop editing.
- **How searches are spread out:** each check runs up to 8 LinkedIn, 3 Naukri and 2 Naukrigulf searches, and the searches rotate across checks. Searches that haven't run for longest, and searches that often find new jobs, go first. Jobs stay listed until they're about 24-36 hours old. To stay under LinkedIn's limits, Job Agent sends LinkedIn at most 18 requests per check (and per 10 minutes) and 36 per hour, 7-10 seconds apart with some random variation (LinkedIn refuses quick bursts), with the standard browser Accept header (without it LinkedIn refuses every request): one page for each search first, extra result pages next, and up to 6 job-detail pages last. If LinkedIn refuses a search, all of LinkedIn pauses for 30 minutes, then 1, 2 and 4 hours if it keeps happening, while Naukri continues. If it refuses only job-detail pages (it is stricter there), only those pause: new jobs still appear, with experience "Not stated" until the details can be read. Pauses are saved, so restarting the app doesn't end them early.
- **No burst of alerts:** the first search of a new location or board is recorded quietly, so adding a country doesn't flood you with "new job" notifications.
- **Match scores:** jobs in your preferred regions score fully. UK and Europe jobs get a visa / work-permit reminder.

## Auto-prepare: your application is ready when the job is posted
Job Agent does not apply for you. It never logs in to LinkedIn or Naukri and never submits anything, because those sites ban automated applying and each company's form needs your own answers. What it does automatically is everything before the final click:
1. A scheduled check finds a new **top pick**: posted in the last 12 hours, 60%+ resume match, experience close to yours.
2. Job Agent adds it to **My Applications** (status stays **Ready**, tagged **Prepared**) and writes:
   - **a resume tailored to that job's description**, as a PDF saved in the job's folder (`output/jobs/<ID>-.../resume.pdf`),
   - the application email, the LinkedIn recruiter and referral notes, and the follow-up message.
3. If Telegram is connected, it sends the **PDF to your phone** with the job link, the instructions and a recruiter note you can paste.
4. You open the job, upload the PDF, submit, and mark it **Applied** in Job Agent. The follow-up reminder starts then.

Settings: bell icon > Settings > **Auto-prepare top picks** (on by default, 5, 10 or 20 jobs a day). A manual **Refresh jobs** doesn't prepare anything, jobs the app would exclude are skipped, and a job already in My Applications is never prepared twice. WhatsApp alerts still list the jobs, but the PDF itself is only sent through Telegram.

**How each resume is tailored to the job description** (always from your own profile, nothing invented):
- A **Matched to This Role** skills line comes first: the skills and resume keywords this job asks for that you have.
- The summary names the role and the strengths it needs, and a **Target role** line mirrors the job title.
- Your experience bullets are ordered by how well they match the job's own wording, not only your tagged skills.
- A **Projects** section adds the projects from your uploaded resume that fit this job (up to 2, each with up to 4 points), best match first, in your own words. A project that has nothing to do with the job is left out, and a resume without a PROJECTS section is built as before.
- Skills that aren't on your resume are never added. They're listed as "not claimed" in the Apply dialog.
- **Download resume PDF** is in the Apply dialog and each job's Resume tab.

## Apply smarter
- **Apply early, to jobs that fit you.**
  - Jobs posted in the last 12 hours with a 60%+ resume match, asking for no more than 1 year above your experience, get an **APPLY NOW** tag.
  - A green line above the list counts them. The default sort, **Apply first**, puts them on top, and **Top picks only** shows just those.
  - Telegram alerts list top picks first, marked "APPLY NOW". Recruiters look hardest at the first applicants.
- **Tailored resume, honest skills.** After **Apply**, the dialog shows what your resume for this job leads with (the job's skills and keywords that you have). It also shows the job skills that are **not claimed** because they aren't on your resume, so you know what to say if you're asked about them. Those skills are never put on a resume.
- **Reach a person, not only the portal.**
  - The Apply dialog, and each job's **Email** tab in My Applications, have **Find the recruiter on LinkedIn** and **Find people who work there**. Both are LinkedIn people searches for that company.
  - Next to them are ready-to-paste notes: **Copy recruiter note** and **Copy referral request**. They're under 200 characters, LinkedIn's note limit on free accounts.
  - Job Agent never sends anything for you.
- **Follow up after 5-7 days.**
  - Applications still at "Applied" after 5 days get a **Follow up** tag in My Applications, and a count in the summary.
  - Each job's Email tab has a follow-up message to copy and **Mark as followed up**.
  - Once a day (9:00-20:00), Windows and your phone remind you which applications are due.
  - After 3 weeks with no reply, an application stops counting as due. Follow-up state is kept in `followups.json`.

## Never miss a new job
- **Job site status (home page):** a dot per site (LinkedIn, Naukri, Naukri Gulf). Green = working, amber = no successful search lately (with the last problem, for example "Naukri asked for a captcha"), red = failing twice in a row, or no listings for 3 checks (the site may have changed its layout). Problems are listed under the dots, and hovering a dot shows its details.
- **Naukri captcha checks:** every Naukri page contains a hidden Google reCAPTCHA frame, so Job Agent only reports "Naukri asked for a captcha" when a check is actually shown. A page whose job list hasn't appeared yet is read again with more time. A normal "0 jobs" page counts as no new jobs. If Naukri does show a captcha, naukri.com pauses for 30 minutes, then 1, 2 and 4 hours if it keeps happening, while Naukri Gulf and LinkedIn continue. Job Agent never tries to get past a captcha.
- **Indeed is not collected:** Indeed blocks automatic reading with human checks, so Job Agent doesn't search it. Use the **Find Jobs** tab to open Indeed searches yourself.
- **Stall warning:** if no site has worked for 3 check intervals (at least 4 hours), a red banner appears, and you get a Windows notification and phone alert once, plus a "searching again" message when it recovers. After the PC has been off, no alarm is raised until a fresh check has finished.
- **Catch-up after sleep:** when the PC wakes up, Job Agent always runs a fresh check (after 20 seconds), even if the list looks recently updated. A check cut off by sleep is detected, its failures (for example Chrome closed by sleep) don't count against the sites, and a fresh check follows straight away. While it catches up, the status says "The PC was asleep. Checking again now".
- **Waits for the internet:** before every check, Job Agent makes sure the internet works (Wi-Fi or VPN can take a minute after waking). Without internet it waits up to 2 minutes, shows "Waiting for the internet connection", and tries again. It doesn't treat a dead connection as the sites blocking you, so no pauses start.
- **Slower at night:** during quiet hours (default 22:00-08:00) background checks run at most every 2 hours instead of your usual interval, since alerts are held until morning anyway. Fewer night-time requests means LinkedIn and Naukri rarely ask Job Agent to slow down.
- **Naukri "Something went wrong":** Naukri sometimes shows this when pages are loaded close together. Job Agent waits 45 seconds and tries again (up to 3 tries), spaces its Naukri searches 20 seconds apart, and never treats this as a captcha.
- **Failed searches are retried:** a search that failed (network, captcha, rate limit) is retried a few times straight away, then queued first for the next check.
- **Deeper LinkedIn search:** when a results page is full of jobs you haven't seen, the next page is read too (up to 3 pages).
- **Fewer wrongly merged jobs:** the same title at the same company in different cities is kept as separate jobs.
- **Unread jobs:** new jobs have a **NEW** tag and a blue edge until you open or apply to them. Tick **Unread only** to see just those, and **Mark all as seen** clears them.
- **Only your field:** jobs outside your resume's career field are left out. Related jobs that may not fit (too senior, more experience than you have) are listed with a "May not fit" line that says why.
- **WhatsApp alerts (FetchJob), under the bell > Settings > Phone alerts:** FetchJob is your own free app on Meta's official WhatsApp Cloud API. Meta's free test number can message up to 5 numbers you add and verify. One-time setup, about 15 minutes:
  1. At developers.facebook.com > My Apps > **Create app**, choose the WhatsApp use case, name it **FetchJob**, and create or pick a business portfolio.
  2. In **WhatsApp > API Setup**, copy the **Phone number ID** and **WhatsApp Business Account ID** of the free test number.
  3. **Add your number:** on the same page, under **To**, click **Manage phone number list**, add your WhatsApp number with the country code (for example +91 98765 43210), and enter the code WhatsApp sends you.
  4. **Permanent token:** at business.facebook.com > Settings > Users > **System users**, add an Admin system user, assign the FetchJob app and your WhatsApp account with full control, then **Generate token** (never expires) with `whatsapp_business_messaging` and `whatsapp_business_management`. The temporary token on API Setup only lasts 24 hours.
  5. Paste your number, token and both IDs into Job Agent and click **Connect**. Job Agent creates the `fetchjob_alert` message template, and Meta reviews it (usually minutes). Until it's approved, **Send test message** sends Meta's "Hello World" sample, and **Check approval** refreshes the status.
  6. Save the test number in your phone's contacts as **FetchJob**.
  - Each alert lists up to 4 jobs (title, company, city, match %, link) plus "+N more". Stall and recovery alerts go to WhatsApp too. FetchJob only sends; replies aren't read. The token is kept in `notify.json` on this PC and never shown in the browser. **Change number or token** and **Disconnect** are in the same box.
- **Phone alerts (Telegram), under the bell > Settings:**
  1. In Telegram, open **@BotFather**, send `/newbot`, pick a name and a username ending in "bot". BotFather replies with a token.
  2. Paste the token into Job Agent and click **Connect**.
  3. Open your new bot in Telegram and press **Start**, then click **Connect** again.
  4. Choose the minimum resume match to send (any, 45%, 60% or 75%) and use **Send test message**.
  - Alerts contain each job's title, company, location, experience, match and link, sent through Telegram's servers. With Auto-prepare on, the tailored resume PDF for a top pick is also sent to your own bot. Your profile is never sent.
  - Each person creates their own bot, so alerts only go to them. The token is kept in `notify.json` on this PC and is never shown in the browser. **Disconnect** deletes it.
  - Manual refreshes and the first check of a new search don't message your phone. Job Agent must be running on the PC for alerts to arrive.

## New job notifications (bell icon, top right)
- Job Agent checks LinkedIn and Naukri on a schedule (every 30 minutes to 6 hours, default 1 hour). Jobs that weren't there last time and match your notification filters (job title, location, experience, source) trigger a **Windows notification**. Click it to open the home page.
- It works with Chrome closed, as long as Job Agent is running.
- **Background mode:** turn on **Start Job Agent when I log in to Windows** to have it start at login with no window. This adds `Job Agent.vbs` to your Windows Startup folder, and unticking the option removes it. To start it in the background right now, double-click **Start Job Agent (background).vbs**. To stop it, double-click **Stop Job Agent.bat**. Its output goes to `background.log`.
- Background checks and manual **Refresh jobs** work together. `Start Job Agent.bat` or http://127.0.0.1:4321 opens the running copy at any time.
- Options: sound, an extra browser pop-up while the tab is open, quiet hours (jobs found then are sent together afterwards), and **Send test notification**.
- **Refresh jobs** (home page) checks LinkedIn and Naukri right now and shows the result under the button ("3 new jobs found" / "No new jobs"). New jobs pop up in a panel under the bell (with Open and Apply), are highlighted on the home page, and are added to the bell's Recent list. A manual refresh doesn't send a Windows notification, since you're already at the page. Jobs found by a scheduled check while the page is open pop up the same way, on any tab.
- **Recent** lists past notifications with links and Apply buttons. Jobs new since your last visit get a **NEW** tag on the home page.
- The first check after you turn notifications on only records the current jobs. Anything posted after that counts as new.
- If no notification appears, check Windows **Settings > System > Notifications** and make sure Do not disturb / Focus is off.

## Tabs
- **Profile** (do this first): upload your resume, then check your name, email, phone, LinkedIn, job start date, education and skills. Changes save automatically and re-score every job.
  - **Resume section:**
    - Upload your current resume (PDF, DOCX or TXT). It's stored in `resume/`, and you can view, download or remove it.
    - Text is read from PDF, DOCX and TXT files automatically, except for scanned or image-only PDFs.
    - **Experience** is a single paragraph box. Each sentence or line becomes a point on your tailored resumes, with the most relevant points first for each job.
    - **Preview general resume** gives you a resume that isn't tailored to any one job.
- **Settings** (top menu, and the **Settings** button next to **Refresh jobs** on the home page): notifications, how often jobs are checked, quiet hours, phone alerts (Telegram / WhatsApp), auto-prepare top picks and start with Windows. It's the same as the bell icon > Settings.
- Jobs are added to My Applications from Recent Jobs with **Apply** (there's no manual "Add job" page).
- **Tracker**: ranked list of all jobs. Click a row to see:
  - Match: score breakdown, matched skills, gaps
  - Email: copy it, or open it in your mail app
  - Resume: preview, save as PDF, or copy plain text
  - Interview prep: generated automatically when the status is Shortlisted or Interview
  - Job description
  - At the bottom: Status and Note, Apply, Delete
- **Job Alerts**: LinkedIn, Naukri and other portals have no public API, so the app helps you set up their own alerts and reminds you to check:
  - **Alerts:** create rules (keywords, location, experience, portals, daily or weekly), or click **Add recommended alerts**. Each portal gets a pre-filtered "last 24 hours" link. Click **Open last 24h**, turn on the portal's own alert on the results page (the app shows how for each portal), then tick "Alert created".
  - **Today's job checks:** alerts that are due appear here. The tab shows a badge with the number due.
  - **Notifications:** desktop pop-ups while the app is open, and an optional **Daily Windows reminder** (a scheduled task for your user only) that opens the app on this tab. Turn it off from the same place.
  - **Portal profiles:** store your LinkedIn, Naukri, Indeed, Foundit, Instahyre, Wellfound, GulfTalent and Bayt links, with checklists for the settings that get you found. The LinkedIn link is also used on your resume.
- **Find Jobs**: search links for LinkedIn, Naukri, Indeed, Foundit, Instahyre, Wellfound, GulfTalent, Bayt and Google Jobs.

## Rules the app enforces
- Duplicate jobs (same link, or same company + title + location) are blocked.
- You can't apply twice to the same job, or apply with placeholder contact details, unless you confirm.
- Jobs outside your resume's career field are excluded automatically.
- Skills you don't have are listed as gaps and never written into your resume.

## Scoring
Skills 50%, experience 20%, role 10%, location 10%, salary 10%. Then -10 per missing must-have skill (up to -30) and -10 for immediate-joiner-only roles.
- 75+: strong match
- 60-74: good match
- 45-59: stretch
- below 45: skip

## Files
- `tracker.csv`: all applications. Opens in Excel. Close it before using the app.
- `output/jobs/<ID>-.../`: resume.html, resume.txt, email.txt, analysis.md, interview-prep.md for each job.
- `profile.json`: your profile (edited via the Profile tab).
- `feed.json`, `notify.json` (includes your Telegram/WhatsApp tokens), `prepared.json`, `followups.json`, `alerts.json`, `background.log`, `resume/`, `output/`: your own data. They are listed in `.gitignore` and left out of the share zip, so they are never published.

## Use it on your phone
1. On the PC, open **Settings > Login & phone** and set a password. From then on every device logs in once (and stays logged in for 30 days), this PC too.
2. Turn on **Phone access over Wi-Fi**. Job Agent shows the address to open, for example `http://192.168.1.5:4321`. If Windows asks whether Python may use networks, allow **Private networks**.
3. On your phone, connected to the same Wi-Fi, open that address in Chrome or Safari, log in, and choose **Add to Home screen**. Job Agent then opens from its own icon, with a phone layout.

The PC must be on with Job Agent running. Use phone access on your home Wi-Fi, not on public or office networks. The password, phone access and logged-in devices can only be changed on the PC. The password is stored only as a salted hash in `auth.json`, which is never shared. Forgot it? Run `py agent.py reset-password` on the PC.

## Share with someone
1. Run `py tools/make-share-package.py` (or ask Kiro to rebuild the package). The first build downloads the official embeddable Python from python.org (about 11 MB) and keeps it in `dist/.cache`.
2. Attach `dist/JobAgent.zip` (about 13 MB) to a GitHub release and share the release link, or send the zip by Google Drive, OneDrive or USB.
3. They unzip it, double-click **Start Job Agent.bat**, and follow the welcome screen. `HOW TO USE.txt` inside has the steps.

The package includes the app and its own Python, so nothing needs installing. It never includes your profile, resume, tracker, generated documents, alerts, notifications or job lists, and the build stops if your name, email, phone or LinkedIn is found in any file. Each person gets their own empty profile on first start. Rebuild the zip after changing the app, so they get the latest version.

## Command line (optional)
`py agent.py help` lists commands for the same features: analyze text files in `jobs/inbox`, list, apply, status, prep.
