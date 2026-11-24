'use strict';
// Collects recently posted jobs (last 24 hours) from LinkedIn and Naukri (naukri.com for India,
// naukrigulf.com for the UAE), for the job titles and locations chosen in your profile.
// - LinkedIn: public, logged-out job search endpoints (no account used).
// - Naukri: search pages rendered in a hidden Chrome window (their APIs block plain requests).
//
// "Never miss a job" design:
// - A priority scheduler picks the searches that are the most overdue / most productive (fixed budget per board).
// - Busy LinkedIn searches go deeper (more pages) only while the pages still contain unseen jobs.
// - Failed or rate-limited searches go to a retry queue and run first next time.
// - LinkedIn: at most 18 requests per check / per 10 minutes and 36 per hour, spaced out; if it still limits, it backs off 30 min -> 4 h
//   (saved in feed.json, so restarting the app doesn't end the pause early).
// - Per-source health is tracked so a silently broken source is noticed.
// - Jobs that your filters remove are kept (with the reason) so you can review them; nothing is silently lost.
// These are unofficial page formats and may change.
const fs = require('fs');
const path = require('path');
const os = require('os');
const { execFile } = require('child_process');
const { P, loadProfile, slugify, normalizeLink } = require('./util');
const { parseExperience } = require('./parse');
const LOC = require('./locations');
const F = require('./fields');

const FEED_FILE = path.join(P.root, 'feed.json');
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36';
const MAX_AGE_HOURS = 24;
const KEEP_HOURS = 36; // "1 day ago" on some boards can mean up to ~36 h
const BUDGET = { linkedin: 8, naukri: 3, naukrigulf: 2 }; // searches per check (they rotate, so all run within a few checks)
const BOARD_NAME = { linkedin: 'LinkedIn', naukri: 'Naukri', naukrigulf: 'Naukri Gulf' };
const CHROME_PARALLEL = 3;
const MAX_DETAILS = 6; // LinkedIn job pages read per check (cached details are reused, so only new jobs cost one)
// LinkedIn's public pages limit how fast they can be read. Job Agent stays well under that: a fixed number of
// requests in any 60 minutes, spaced a few seconds apart. Searches come first, job details use what's left.
// (Seen in practice: LinkedIn refused after ~29 requests in 5 minutes, and job detail pages after ~15 in a minute.)
const LI_PER_HOUR = 36;
const LI_PER_10MIN = 18; // a manual Refresh right after a scheduled check can't burst past this
const LI_PER_CHECK = 18; // so two checks in the same hour each get a fair share
const LI_SEARCH_SHARE = 12; // extra result pages stop here, so job details (experience) still get requests
const GAP_SCALE = process.env.JOB_AGENT_TEST_FAST ? 0.001 : 1; // tests only
// (Nov 2026: LinkedIn refused 4 requests within 10 s, so requests are now spread out, with some random variation.)
const jitter = (ms) => Math.round(ms * (0.8 + Math.random() * 0.5));
const LI_GAP_MS = 9000 * GAP_SCALE; // between searches
const LI_PAGE_GAP_MS = 7000 * GAP_SCALE; // between result pages of one search
const LI_DETAIL_GAP_MS = 10000 * GAP_SCALE; // between job detail pages (LinkedIn is strictest here)
const LI_429_RETRIES = 2; // a random 429 is retried this many times before it counts as a real limit
const LI_429_WAIT_MS = 25000 * GAP_SCALE; // wait before each retry (tests showed 20 s is usually enough)
const LI_SHORT_PAUSE_MIN = 15; // pause when LinkedIn limited a check in which other searches still worked
const MAX_PAGES = 3; // LinkedIn result pages per search (only while a page still has unseen jobs)
const HIDDEN_CAP = 500; // jobs that may not fit your profile (shown in the list with the reason)
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const QA_RE = /\b(qa|q\.a|quality|test|tester|testing|sdet|qe|automation|tester[a-z]*|testautomat\w*|qualitätssicherung)\b/i;
const SENIOR_RE = /\b(senior|sr\.?|lead|principal|staff|manager|architect|architekt|head|director|vp|avp|svp|leiter|teamlead)\b/i;
const NOT_SOFTWARE_RE = /\b(plc|scada|electrical|mechanical|civil|hvac|clinical|lab technician|laboratory|sales|marketing|industrial automation|rpa developer|food|pharma|manufacturing|production|operative|welding|construction|qa\/qc|qc|quality control(ler)?|roads|infrastructure|automotive|piping|mep|hse|oil|gas|hospital|nursing|textile|garment|warehouse|inspector|werkstudent|praktikum|praktikant\w*|stagiaire|becario)\b/i;
// Titles that are clearly software testing on their own.
const SOFTWARE_TITLE_RE = /\b(sdet|software|tester|testing|test engineer|test analyst|test automation|automation test|qa automation|qa engineer|playwright|selenium|cypress|appium|api|testautomat\w*|softwaretest\w*)\b/i;
// For generic titles ("Quality Assurance Officer"): the description must mention software work.
const SOFTWARE_CONTEXT_RE = /\b(software|api|selenium|playwright|cypress|automation|web app|mobile app|application testing|jira|test cases?|agile|scrum|sql|devops|ci\/cd|saas|regression testing)\b/i;

// ---------------------------------------------------------------- helpers
const decodeHtml = (s) => String(s || '')
  .replace(/<br\s*\/?>/gi, '\n').replace(/<\/(p|li|div|h\d)>/gi, '\n').replace(/<li[^>]*>/gi, '- ')
  .replace(/<[^>]+>/g, ' ')
  .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;|&#x27;/g, "'").replace(/&nbsp;/g, ' ')
  .replace(/&#(\d+);/g, (m, n) => String.fromCharCode(Number(n)))
  .replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
const text1 = (html, re) => decodeHtml((String(html).match(re) || [])[1] || '');

async function get(url, timeoutMs = 20000) {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), timeoutMs);
  try {
    // The standard Accept header every browser sends. Since Nov 2026 LinkedIn answers 429 ("slow down") to requests
    // without it, even the first request of the hour, which looked like rate-limiting and paused LinkedIn for hours.
    const r = await fetch(url, {
      headers: { 'User-Agent': UA, Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8', 'Accept-Language': 'en-US,en;q=0.9' },
      signal: ac.signal,
    });
    if (r.status === 429) throw new Error('LinkedIn is rate-limiting, try again later');
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return await r.text();
  } finally { clearTimeout(t); }
}

// One quick retry for temporary problems (network blip, page load timeout). Rate limits and
// human checks are not retried: hammering a site that asked us to slow down makes it worse.
async function withRetry(fn, { retries = 1, delay = 3000, skip = /rate-limit|human check|captcha|did not finish loading/i } = {}) {
  let lastErr;
  for (let i = 0; i <= retries; i++) {
    try { return await fn(); } catch (e) {
      lastErr = e;
      if (skip.test(e.message) || i === retries) break;
      await sleep(delay);
    }
  }
  throw lastErr;
}

const MONTHS = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
// "6 hours ago", "1 day ago", "Just now", "Few Hours Ago", "5 mins ago", "Yesterday", "11 Nov" -> hours
function ageHours(label) {
  const t = String(label || '').toLowerCase().trim();
  if (!t) return null;
  if (/just (now|posted)|today|few (hours|mins?|minutes)|moments?|^new$/.test(t)) return 1;
  if (/yesterday/.test(t)) return 24;
  const m = t.match(/(\d+)\+?\s*(min|minute|hour|hr|day|week|month)/);
  if (m) {
    const n = Number(m[1]);
    return { min: n / 60, minute: n / 60, hour: n, hr: n, day: n * 24, week: n * 168, month: n * 720 }[m[2]];
  }
  const d = t.match(/^(\d{1,2})\s+([a-z]{3})/); // "11 Nov"
  if (d && MONTHS[d[2]] !== undefined) {
    const now = new Date();
    let dt = new Date(now.getFullYear(), MONTHS[d[2]], Number(d[1]), 12);
    if (dt > now) dt = new Date(now.getFullYear() - 1, MONTHS[d[2]], Number(d[1]), 12);
    return Math.max(1, (now - dt) / 3600e3);
  }
  return null;
}

function formatAge(iso) {
  if (!iso) return '';
  const h = (Date.now() - new Date(iso)) / 3600e3;
  if (h < 1) return 'Just now';
  if (h < 24) return `${Math.round(h)} hour${Math.round(h) === 1 ? '' : 's'} ago`;
  return '1 day ago';
}

function expLabel(exp) {
  if (!exp) return '';
  return exp.max !== null && exp.max !== undefined ? `${exp.min}-${exp.max} yrs` : `${exp.min}+ yrs`;
}

// ---------------------------------------------------------------- same job on several boards
const CITY_ALIAS = { bangalore: 'bengaluru', gurgaon: 'gurugram', bombay: 'mumbai', madras: 'chennai', calcutta: 'kolkata', cochin: 'kochi' };
// "Chennai, Tamil Nadu, India" / "Chennai" / "Hybrid work in Cambridge" / "10117 Berlin" -> a plain city word.
function cityOf(location) {
  let t = String(location || '').toLowerCase().replace(/\b(hybrid\w*|remote|homeoffice)\b.*?\bin\b/, ' ').replace(/\d{4,6}/g, ' ');
  t = t.split(/[,/(|-]/)[0].replace(/[^a-z\u00c0-\u024f ]/g, '').replace(/\s+/g, ' ').trim();
  return CITY_ALIAS[t] || t;
}
const plain = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9\u00c0-\u024f]/g, '');
// The same title at the same company in two different cities is two different jobs.
function dedupeKey(j) {
  const company = plain(j.company);
  return `${plain(j.title)}|${company || `id:${j.id}`}|${cityOf(j.location)}`;
}

// ---------------------------------------------------------------- LinkedIn
const LI_SENIORITY = { 'internship': '0 yrs', 'entry level': '0-2 yrs', 'associate': '1-4 yrs', 'mid-senior level': '4+ yrs', 'director': '10+ yrs', 'executive': '10+ yrs' };

// Reads up to maxPages result pages (newest first). It only goes to the next page while the current one
// still contained unseen jobs, so quiet searches cost one request and busy ones are read deeper.
// LinkedIn often answers a single request with 429 ("slow down") at random, and the same request works
// 20-30 seconds later. So a 429 is retried after a wait (up to LI_429_RETRIES times) before it counts as a
// real limit. Each retry uses the request budget (allowRetry), so retries never push past the hourly limits.
async function liGet(url, allowRetry = () => true) {
  for (let i = 0; ; i++) {
    try { return await get(url); } catch (e) {
      if (!/rate-limit/.test(e.message) || i >= LI_429_RETRIES || !allowRetry()) throw e;
      await sleep(jitter(LI_429_WAIT_MS));
    }
  }
}

async function linkedinSearch(keywords, loc, opts = {}) {
  if (typeof opts === 'number') opts = { maxPages: opts };
  const maxPages = opts.maxPages || 1;
  const isKnown = opts.isKnown || (() => false);
  const out = [];
  for (let p = 0; p < maxPages; p++) {
    const url = `https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=${encodeURIComponent(keywords)}&location=${encodeURIComponent(loc.li)}&f_TPR=r86400&f_E=1%2C2%2C3${loc.liRemote ? '&f_WT=2' : ''}&sortBy=DD&start=${p * 10}`;
    const html = await liGet(url, opts.allowRetry);
    const cards = html.split(/<li>/).slice(1);
    let unseen = 0;
    for (const c of cards) {
      const id = (c.match(/urn:li:jobPosting:(\d+)/) || [])[1];
      if (!id) continue;
      if (!isKnown(`li-${id}`)) unseen++;
      out.push({
        id: `li-${id}`, liId: id, source: 'LinkedIn', site: 'linkedin.com',
        title: text1(c, /base-search-card__title[^>]*>([\s\S]*?)<\/h3>/),
        company: text1(c, /base-search-card__subtitle[^>]*>([\s\S]*?)<\/h4>/),
        location: text1(c, /job-search-card__location[^>]*>([\s\S]*?)<\/span>/),
        posted: text1(c, /<time[^>]*>([\s\S]*?)<\/time>/),
        link: `https://www.linkedin.com/jobs/view/${id}/`,
        experience: '', description: '',
      });
    }
    if (cards.length < 10) break; // last page
    if (unseen < 3) break; // this page was already known, so older pages are too
    if (p + 1 >= maxPages) break;
    if (opts.allow && !opts.allow()) break; // this hour's LinkedIn requests are used up
    await sleep(jitter(LI_PAGE_GAP_MS));
  }
  return out;
}

async function linkedinDetail(job, allowRetry) {
  const html = await liGet(`https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/${job.liId}`, allowRetry);
  const desc = decodeHtml((html.match(/show-more-less-html__markup[^>]*>([\s\S]*?)<\/div>/) || [])[1] || '');
  const seniority = text1(html, /Seniority level\s*<\/h3>\s*<span[^>]*>([\s\S]*?)<\/span>/i).toLowerCase();
  const exp = parseExperience('', desc);
  job.description = desc.slice(0, 20000);
  job.experience = exp ? expLabel(exp) : (LI_SENIORITY[seniority] || 'Not stated');
  job.expMin = exp ? exp.min : (seniority === 'mid-senior level' ? 4 : null);
  job.seniority = seniority;
}

// ---------------------------------------------------------------- hidden Chrome (Naukri)
function findBrowser() {
  const c = [
    process.env.CHROME_PATH,
    path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Google\\Chrome\\Application\\chrome.exe'),
    path.join(process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Google\\Chrome\\Application\\chrome.exe'),
    path.join(process.env.LOCALAPPDATA || '', 'Google\\Chrome\\Application\\chrome.exe'),
    path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Microsoft\\Edge\\Application\\msedge.exe'),
    path.join(process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Microsoft\\Edge\\Application\\msedge.exe'),
  ].filter(Boolean);
  return c.find((p) => { try { return fs.existsSync(p); } catch { return false; } });
}

let active = 0;
const waiting = [];
async function withSlot(fn) {
  if (active >= CHROME_PARALLEL) await new Promise((r) => waiting.push(r));
  active++;
  try { return await fn(); } finally { active--; const next = waiting.shift(); if (next) next(); }
}

function renderPage(url, { waitMs = 15000 } = {}) {
  const chrome = findBrowser();
  if (!chrome) return Promise.reject(new Error('Chrome or Edge is needed to read Naukri'));
  return withSlot(() => new Promise((resolve, reject) => {
    // Separate throw-away profile so it never touches your normal Chrome session.
    const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ja-chrome-'));
    const args = ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', `--user-data-dir=${profileDir}`,
      `--user-agent=${UA}`, `--virtual-time-budget=${waitMs}`, '--dump-dom', url];
    execFile(chrome, args, { maxBuffer: 40 * 1024 * 1024, timeout: 70000, windowsHide: true }, (err, stdout) => {
      setTimeout(() => fs.rm(profileDir, { recursive: true, force: true }, () => {}), 2000);
      if (err && !stdout) return reject(new Error(`could not load the page (${err.message.split('\n')[0]})`));
      resolve(String(stdout || ''));
    });
  }));
}

// ---------------------------------------------------------------- Naukri (India)
async function naukriSearch(keywords, years, loc) {
  const city = loc.naukri ? `-in-${loc.naukri}` : '';
  const url = `https://www.naukri.com/${slugify(keywords)}-jobs${city}?experience=${Math.round(years)}&jobAge=1`;
  // A page whose job list hadn't appeared yet is read once more with more time before giving up.
  // Up to 3 tries: a page whose job list hadn't appeared gets more time; "Oops! Something went wrong" means Naukri is
  // briefly throttling pages loaded close together, so wait 45 s first. A real captcha or a result stops at once.
  let html = await renderPage(url);
  let kind = classifyNaukriPage(html);
  for (let attempt = 2; attempt <= 3 && (kind === 'loading' || kind === 'busy'); attempt++) {
    if (kind === 'busy') await sleep(45000 * GAP_SCALE);
    html = await renderPage(url, { waitMs: kind === 'loading' ? 30000 : 20000 });
    kind = classifyNaukriPage(html);
  }
  if (kind === 'challenge') throw new Error(NAUKRI_BLOCK);
  if (kind === 'busy') throw new Error(NAUKRI_BUSY);
  if (kind === 'loading') throw new Error('Naukri page did not finish loading (slow connection or the site is busy)');
  if (kind === 'empty') return [];
  return naukriFromHtml(html);
}

// What kind of page did Naukri give us? Every Naukri page has a hidden Google reCAPTCHA frame and captcha CSS,
// so those words alone mean nothing. Only a visible check counts (Job Agent never tries to get past one).
//   listings  job cards present         empty      a normal "0 jobs" results page
//   challenge a real human check / block page    loading    the job list hadn't rendered yet
const NAUKRI_BLOCK = 'Naukri asked for a captcha';
const NAUKRI_BUSY = 'Naukri was busy (it showed "Something went wrong"); this search runs again next check';
function classifyNaukriPage(html) {
  const h = String(html || '');
  if (/class="srp-jobtuple-wrapper/.test(h)) return 'listings';
  if (/Oops! Something went wrong|There was an error loading the page/i.test(h)) return 'busy';
  const body = h.replace(/<script[\s\S]*?<\/script>/gi, '').replace(/<style[\s\S]*?<\/style>/gi, '');
  const title = (h.match(/<title[^>]*>([^<]*)</i) || [])[1] || '';
  if (/access denied|captcha|verify|are you a robot|blocked|forbidden/i.test(title)
    || /class="[^"]*bot-guard-captcha(?!-portal)[^"]*"|verify you are (a )?human|unusual traffic/i.test(body)) return 'challenge';
  if (/no-result-container|\b- 0 [^<]*Job Vacancies/i.test(h)) return 'empty';
  return 'loading';
}

function naukriFromHtml(html) {
  const out = [];
  for (const block of html.split(/class="srp-jobtuple-wrapper/).slice(1)) {
    const a = block.match(/<a[^>]+class="title[^"]*"[^>]*title="([^"]*)"[^>]*href="([^"]+)"/) || block.match(/<a[^>]+class="title[^"]*"[^>]*href="([^"]+)"[^>]*>([^<]+)</);
    if (!a) continue;
    const [title, link] = a[0].includes('title="') ? [a[1], a[2]] : [a[2], a[1]];
    const jobId = (link.match(/-(\d{9,})(?:\?|$)/) || [])[1] || slugify(link, 80);
    const exp = text1(block, /class="expwdth"[^>]*>([^<]+)/);
    const tags = [...block.matchAll(/<li class="[^"]*tag-li[^"]*"[^>]*>([^<]+)<\/li>/g)].map((m) => decodeHtml(m[1]));
    const desc = text1(block, /class="\s*job-desc[^"]*"[^>]*>([\s\S]*?)<\/span>/);
    const em = exp.match(/(\d+)\s*-\s*(\d+)/);
    out.push({
      id: `nk-${jobId}`, source: 'Naukri', site: 'naukri.com',
      title: decodeHtml(title),
      company: text1(block, /class="\s*comp-name[^"]*"[^>]*title="([^"]+)"/) || text1(block, /class="\s*comp-name[^"]*"[^>]*>([^<]+)/),
      location: text1(block, /title="([^"]+)"\s+class="locWdth"/) || text1(block, /class="locWdth"[^>]*>([^<]+)/),
      posted: text1(block, /class="job-post-day[^"]*"[^>]*>([^<]+)/),
      link: decodeHtml(link).split('?')[0],
      experience: exp.replace(/Yrs?/i, 'yrs').trim() || 'Not stated',
      expMin: em ? Number(em[1]) : null,
      description: [desc, tags.length ? `Key skills: ${tags.join(', ')}` : ''].filter(Boolean).join('\n'),
    });
  }
  return out;
}

// ---------------------------------------------------------------- Naukrigulf (UAE) - Naukri's Gulf site
async function naukrigulfSearch(keywords, loc) {
  const url = `https://www.naukrigulf.com/${slugify(keywords)}-jobs-in-${loc.ng}?sort=date`;
  const html = await renderPage(url);
  const out = [];
  for (const block of html.split(/class="ng-box srp-tuple"/).slice(1)) {
    const href = (block.match(/<a[^>]+href="(https:\/\/www\.naukrigulf\.com\/[^"]+-jid-(\d+))"/) || []);
    if (!href[1]) continue;
    const exp = text1(block, /class="info-exp[^"]*"[^>]*>[\s\S]*?<span>([^<]+)<\/span>/);
    const em = exp.match(/(\d+)\s*-\s*(\d+)/);
    out.push({
      id: `ng-${href[2]}`, source: 'Naukri', site: 'naukrigulf.com',
      title: text1(block, /class="designation-title"[^>]*>([^<]+)</),
      company: text1(block, /class="info-org[^"]*"[^>]*title="([^"]+)"/),
      location: text1(block, /class="info-loc[^"]*"[^>]*>[\s\S]*?<span>([^<]+)<\/span>/).replace(/\s*-\s*/, ', '),
      posted: text1(block, /class="time"[^>]*>([^<]+)</),
      link: href[1],
      experience: em ? `${em[1]}-${em[2]} yrs` : (exp ? exp.replace(/Years?/i, 'yrs') : 'Not stated'),
      expMin: em ? Number(em[1]) : null,
      description: text1(block, /class="description"[^>]*>([\s\S]*?)<\/p>/),
    });
  }
  return out;
}

// ---------------------------------------------------------------- filtering (with reasons)
// Why a posting's title doesn't fit this person ('' = it fits). Based on target roles and career field.
function titleReason(job, profile) {
  const t = job.title || '';
  if (!t) return 'The posting has no title';
  if (!F.titleRelevant(t, profile)) return 'Title is not one of your target roles or career fields';
  const otherField = (profile.careerFields || []).some((k) => k !== 'qa' && F.fieldMatches(t, k));
  if (F.isQaProfile(profile) && QA_RE.test(t) && !otherField) {
    // A testing title: keep only software testing (not QA/QC in construction, food, labs...).
    if (NOT_SOFTWARE_RE.test(t)) return 'Looks like QA/QC in another industry, not software testing';
    if (!SOFTWARE_TITLE_RE.test(t) && !SOFTWARE_CONTEXT_RE.test(job.description || '')) return 'Generic quality title with no software work mentioned';
  }
  return '';
}
const titleFits = (job, profile) => !titleReason(job, profile);

// Full reason a job is hidden from your list ('' = shown): title fit, seniority, required experience.
function hiddenReason(job, years, profile) {
  const why = titleReason(job, profile);
  if (why) return why;
  const t = job.title || '';
  if (years < 5 && SENIOR_RE.test(t)) return `Senior-level title ("${(t.match(SENIOR_RE) || [''])[0]}") for ${years} years of experience`;
  if (job.expMin !== null && job.expMin !== undefined) {
    if (job.expMin >= 5) return `Asks for ${job.expMin}+ years of experience`;
    if (job.expMin > years + 1) return `Asks for ${job.expMin}+ years (you have ${years})`;
  }
  return '';
}
const relevant = (job, years, profile) => !hiddenReason(job, years, profile);

// ---------------------------------------------------------------- planning
// Every (board, title, location) search the profile asks for.
// Job titles that employers actually post, from your resume titles and your career fields.
// "Associate Quality Services – QA Automation" (a company's internal title) becomes "QA Automation";
// a title with no words from your field is only used when nothing else is left; overlapping titles are merged
// ("QA Automation" already finds "QA Automation Engineer").
const SEARCH_TITLES = 4;
function searchTitles(profile) {
  const fields = (profile.careerFields || []).filter((k) => F.BY_KEY[k]);
  const inField = (t) => !fields.length || fields.some((k) => F.fieldMatches(t, k));
  const clean = (t) => String(t || '').replace(/\(.*?\)/g, ' ').replace(/\b(senior|sr\.?|junior|jr\.?|lead|principal|i{1,3}|[1-3])\b/gi, ' ').replace(/\s+/g, ' ').trim();
  const good = [];
  const weak = [];
  for (const role of profile.targetRoles || []) {
    const parts = String(role).split(/\s+[–—-]\s+|\s*[|,/]\s*/).map(clean).filter((p) => p.length >= 2);
    const fit = parts.filter(inField);
    if (fit.length) good.push(...fit); else weak.push(...parts);
  }
  const fieldTitles = fields.flatMap((k) => F.BY_KEY[k].titles);
  const pool = [...good, ...fieldTitles, ...weak]; // no built-in defaults: titles come from your resume only
  const words = (t) => t.toLowerCase().split(/\s+/).filter(Boolean);
  const out = [];
  for (const t of pool) {
    const w = words(t);
    // Skip if an already chosen title's words are all in this one (that search already finds it), or a duplicate.
    if (out.some((o) => words(o).every((x) => w.includes(x)))) continue;
    out.push(t);
    if (out.length >= SEARCH_TITLES) break;
  }
  return out;
}

// ---------------------------------------------------------------- jobs belong to the current resume
// Every job found is stamped with the search it came from (the resume's job titles + career field). A new resume
// (or new titles / field) means a new search key: the old list is cleared and only jobs found for the current
// resume are ever shown. No resume uploaded = nothing is searched or shown.
const hasResume = (profile) => !!(profile && profile.resumeFile && (profile.targetRoles || []).length);
function searchKey(profile) {
  if (!hasResume(profile)) return '';
  return [searchTitles(profile).map((t) => t.toLowerCase()).sort().join('|'), [...(profile.careerFields || [])].sort().join(',')].join('#');
}
// Empty the stored list (called when a resume is uploaded, re-applied or undone).
function clearForNewResume() {
  const d = load();
  save({ jobs: [], hidden: [], updated: null, errors: [], health: d.health || {}, searchKey: null, seeded: [], taskStats: {}, retry: [], reviewed: [], pinned: [] });
  state.lastRun = null;
  state.lastAttempt = 0;
}

function searchPlan(profile) {
  const titles = searchTitles(profile);
  const locKeys = LOC.preferredLocations(profile);
  const locs = locKeys.map((k) => LOC.BY_KEY[k]);
  const tasks = { linkedin: [], naukri: [], naukrigulf: [] };
  for (let i = 0; i < titles.length; i++) {
    for (const loc of locs) {
      if (loc.li) tasks.linkedin.push({ board: 'linkedin', title: titles[i], loc: loc.key });
      if (i < 2 && loc.naukri !== undefined && loc.key !== 'remote') tasks.naukri.push({ board: 'naukri', title: titles[i], loc: loc.key });
      if (i < 2 && loc.ng) tasks.naukrigulf.push({ board: 'naukrigulf', title: titles[i], loc: loc.key });
    }
  }
  return { titles, locKeys, tasks, years: Number(profile.experienceYears) || 2 };
}

const taskKey = (t) => `${t.board}|${t.title}|${t.loc}`;

// Priority scheduler: retries first, then the searches that are the most overdue, weighted by how many
// new jobs they have been finding (busy searches are visited more often than quiet ones).
function pickTasks(list, budget, stats, retrySet, now = Date.now()) {
  if (list.length <= budget) return [...list];
  const scored = list.map((t) => {
    const k = taskKey(t);
    const s = stats[k];
    const hours = s ? Math.max(0, (now - s.lastRun) / 3600e3) : 1000; // never searched = most overdue
    return { t, p: (retrySet.has(k) ? 1e6 : 0) + hours * (1 + Math.min(3, (s && s.avgNew) || 0)) };
  });
  scored.sort((a, b) => b.p - a.p);
  return scored.slice(0, budget).map((x) => x.t);
}

// ---------------------------------------------------------------- storage
const state = { running: false, progress: '', startedAt: null };
const listeners = [];
function onUpdate(fn) { listeners.push(fn); }

function load() {
  let d;
  try { d = JSON.parse(fs.readFileSync(FEED_FILE, 'utf8')); } catch { return { jobs: [], hidden: [], updated: null, errors: [] }; }
  // A list saved by an older version has no read/unread state: everything already in it counts as read,
  // so updating the app doesn't suddenly mark every job as unread.
  if (!Array.isArray(d.reviewed) && ((d.jobs || []).length || (d.hidden || []).length)) {
    d.reviewed = [...(d.jobs || []), ...(d.hidden || [])].map((j) => j.id);
  }
  // Indeed is no longer collected: drop its saved jobs, status and search history.
  const notIndeed = (j) => j && j.source !== 'Indeed';
  if (Array.isArray(d.jobs)) d.jobs = d.jobs.filter(notIndeed);
  if (Array.isArray(d.hidden)) d.hidden = d.hidden.filter(notIndeed);
  if (d.health) delete d.health.indeed;
  if (d.plan && d.plan.boards) delete d.plan.boards.indeed;
  if (Array.isArray(d.retry)) d.retry = d.retry.filter((k) => !/^indeed\|/.test(k));
  if (d.taskStats) for (const k of Object.keys(d.taskStats)) if (/^indeed\|/.test(k)) delete d.taskStats[k];
  if (Array.isArray(d.seeded)) d.seeded = d.seeded.filter((k) => !/^Indeed\|/.test(k));
  if (Array.isArray(d.errors)) d.errors = d.errors.filter((e) => !/^Indeed/.test(e));
  return d;
}
function save(d) { fs.writeFileSync(FEED_FILE, JSON.stringify(d, null, 2)); }

// Older saved jobs (before locations existed) get a location key and posted time.
function upgrade(j) {
  if (!j.locKey) j.locKey = LOC.regionOfText(j.location, 'India') === 'UAE' ? 'uae' : 'india';
  if (!j.postedAt) j.postedAt = new Date(new Date(j.firstSeen || Date.now()) - (ageHours(j.posted) || 0) * 3600e3).toISOString();
  if (!j.region) j.region = LOC.regionOfText(j.location, LOC.BY_KEY[j.locKey] ? LOC.BY_KEY[j.locKey].group : 'India');
  if (!j.site) j.site = { LinkedIn: 'linkedin.com', Naukri: 'naukri.com' }[j.source] || '';
  return j;
}

// ---------------------------------------------------------------- health
const rel = (ms) => {
  const m = Math.max(0, Math.round(ms / 60000));
  if (m < 2) return 'just now';
  if (m < 90) return `${m} min ago`;
  const h = Math.round(m / 60);
  return h < 36 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
};

// Per-source status. A board that quietly returns nothing for 3 checks in a row is flagged as probably broken.
function computeHealth(d, intervalHours = 1) {
  const now = Date.now();
  const staleMs = Math.max(3 * intervalHours, 4) * 3600e3;
  const h = d.health || {};
  const boards = (d.plan && d.plan.boards) || {};
  const sources = [];
  for (const key of Object.keys(BOARD_NAME)) {
    if (!boards[key]) continue; // not part of your searches
    const s = h[key] || {};
    let status = 'ok';
    let text;
    const liPause = key === 'linkedin' ? Math.max(s.pausedUntil ? +new Date(s.pausedUntil) : 0, state.liPausedUntil || 0) : 0;
    if (key === 'naukri' && s.pausedUntil && now < +new Date(s.pausedUntil)) {
      status = 'warn';
      text = `Paused until ${new Date(s.pausedUntil).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} because Naukri showed a captcha. Job Agent never tries to get past it; Naukri Gulf and LinkedIn keep working, and the skipped searches run first afterwards.`;
    } else if (liPause && now < liPause) {
      status = 'warn';
      text = `Paused until ${new Date(liPause).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} because LinkedIn asked Job Agent to slow down. Naukri keeps working, and the skipped LinkedIn searches run first afterwards. Nothing for you to do.`;
    } else if (!s.lastRunAt) { status = 'idle'; text = 'Not searched yet'; }
    else if ((s.consecutiveErrors || 0) >= 2) { status = 'bad'; text = `Failing: ${s.lastError || 'unknown error'}`; }
    else if ((s.consecutiveEmpty || 0) >= 3) { status = 'bad'; text = 'No listings for 3 checks in a row. The site may have changed its page layout.'; }
    else if (!s.lastOkAt || now - new Date(s.lastOkAt) > staleMs) { status = 'warn'; text = `No successful search ${s.lastOkAt ? `since ${rel(now - new Date(s.lastOkAt))}` : 'yet'}${s.lastError ? `. Last problem: ${s.lastError}` : ''}`; }
    else {
      text = `OK. ${s.lastRaw} listing${s.lastRaw === 1 ? '' : 's'} read ${rel(now - new Date(s.lastOkAt))}`;
      if (key === 'linkedin' && s.detailPausedUntil && now < +new Date(s.detailPausedUntil)) {
        text += `. Job details (experience) paused until ${new Date(s.detailPausedUntil).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} because LinkedIn asked to slow down; new jobs still appear`;
      }
    }
    sources.push({ key, name: BOARD_NAME[key], status, text, lastOkAt: s.lastOkAt || null });
  }
  const goods = sources.map((s) => s.lastOkAt).filter(Boolean).map((x) => +new Date(x));
  const lastGood = goods.length ? Math.max(...goods) : (d.updated ? +new Date(d.updated) : null);
  const stalled = !!lastGood && now - lastGood > staleMs;
  return {
    sources,
    lastGoodAt: lastGood ? new Date(lastGood).toISOString() : null,
    stalled,
    text: stalled ? `No successful check for ${rel(now - lastGood).replace(' ago', '')}` : '',
  };
}
function getHealth(intervalHours = 1) { return computeHealth(load(), intervalHours); }
// For the screen: "no successful check for X hours" is only shown once a check has finished since this app
// started (after a PC was off for a day, the first check is still on its way, which is not an alarm).
function healthForScreen(d, intervalHours) {
  const h = computeHealth(d, intervalHours);
  if (!state.lastRun || state.running) { h.stalled = false; h.text = ''; }
  // Just woke up / offline: say what's happening instead of "no successful search for 8 h".
  const note = state.offline ? 'Waiting for the internet connection. Job Agent checks again automatically.'
    : state.catchingUp ? 'The PC was asleep. Checking again now...' : '';
  if (note) {
    h.stalled = false; h.text = '';
    for (const s of h.sources) if (s.status !== 'ok' && !/^Paused until/.test(s.text)) { s.status = 'idle'; s.text = note; }
  }
  return h;
}
// The last check finished since this app started (null until one has), and whether one is running now.
function getLastRun() { return state.lastRun || null; }
function isRunning() { return state.running; }

// ---------------------------------------------------------------- internet + sleep handling
const INTERRUPTED_MS = 15 * 60e3;
const PROBES = ['https://www.gstatic.com/generate_204', 'https://www.linkedin.com/robots.txt', 'https://www.naukri.com/robots.txt'];
async function online() {
  for (const u of PROBES) {
    const ac = new AbortController();
    const t = setTimeout(() => ac.abort(), 8000);
    try { const r = await fetch(u, { method: 'GET', signal: ac.signal, headers: { 'User-Agent': UA } }); if (r.status < 500) return true; } catch { /* try the next one */ } finally { clearTimeout(t); }
  }
  return false;
}
async function waitForNetwork(maxMs) {
  const end = Date.now() + maxMs;
  for (;;) {
    if (await online()) return true;
    if (Date.now() >= end) return false;
    await sleep(Math.min(10000, Math.max(1000, end - Date.now())));
  }
}
// Called when the PC wakes up: the status says "checking again" (not "no success for 8 h") until a fresh check is done.
function markWake() { state.catchingUp = true; }

// ---------------------------------------------------------------- refresh
async function refresh({ manual = false, queueIfBusy = false } = {}) {
  if (state.running) {
    if (queueIfBusy) state.rerun = true; // e.g. your preferences changed mid-check: search again afterwards
    return { started: false, running: true };
  }
  if (!hasResume(loadProfile())) return { started: false, needsResume: true }; // jobs are only searched for an uploaded resume
  state.running = true;
  state.lastAttempt = Date.now();
  state.startedAt = new Date().toISOString();
  state.progress = 'Starting...';
  (async () => {
    // No internet yet (just woke up, Wi-Fi or VPN reconnecting): wait for it instead of failing every search,
    // which would wrongly look like the sites blocking us and start long pauses.
    state.progress = 'Checking the internet connection...';
    if (!(await waitForNetwork(manual ? 15000 : 120000))) {
      state.offline = true;
      const d = load();
      d.errors = ['No internet connection. Job Agent checks again automatically when it is back.'];
      save(d);
      state.lastRun = { finishedAt: new Date().toISOString(), manual, firstRun: false, gapMinutes: 0, newIds: [], total: (d.jobs || []).length, errors: 1, offline: true };
      return;
    }
    state.offline = false;
    const profile = loadProfile();
    const plan = searchPlan(profile);
    const prev = load();
    // A different resume / titles / field than the stored list: start from nothing. No job from an earlier
    // resume is kept, and the first search for this resume is a quiet baseline (no alert flood).
    const key = searchKey(profile);
    if (prev.searchKey !== key) {
      Object.assign(prev, { jobs: [], hidden: [], updated: null, seeded: [], taskStats: {}, retry: [], reviewed: [], pinned: [] });
    }
    prev.jobs = (prev.jobs || []).filter((j) => j.searchKey === key).map(upgrade);
    prev.hidden = (prev.hidden || []).filter((j) => j.searchKey === key).map(upgrade);
    const prevById = new Map(prev.jobs.map((j) => [j.id, j]));
    const prevHiddenIds = new Set(prev.hidden.map((j) => j.id));
    const knownId = (id) => prevById.has(id) || prevHiddenIds.has(id);
    const seeded = new Set(prev.seeded || []); // board|location combos searched before
    const stats = { ...(prev.taskStats || {}) };
    const retrySet = new Set(prev.retry || []);
    const pinned = new Set(prev.pinned || []);
    const health = { ...(prev.health || {}) };
    const found = new Map();
    const errors = [];
    const ranThisTime = new Set();
    const now = Date.now();
    const gapMinutes = prev.updated ? Math.round((now - new Date(prev.updated)) / 60000) : 0;
    const taskNew = new Map(); // taskKey -> unseen jobs it found (feeds the scheduler)
    const okTasks = [];
    const failTasks = new Set();
    const hb = {};
    for (const b of Object.keys(BUDGET)) hb[b] = { ran: 0, raw: 0, errors: 0, lastError: '' };

    const add = (j, task) => {
      if (found.has(j.id)) return;
      const loc = LOC.BY_KEY[task.loc];
      j.locKey = task.loc;
      j.region = loc.group === 'Remote' ? 'Remote' : LOC.regionOfText(j.location, loc.group);
      const h = ageHours(j.posted);
      j.postedAt = new Date(now - (h === null ? 12 : h) * 3600e3).toISOString();
      j.searchKey = key; // this job belongs to the current resume's search
      found.set(j.id, j);
      if (!knownId(j.id)) taskNew.set(taskKey(task), (taskNew.get(taskKey(task)) || 0) + 1);
    };

    // This check's searches: retries first, then the most overdue / most productive.
    const run = {};
    for (const b of Object.keys(BUDGET)) run[b] = pickTasks(plan.tasks[b], BUDGET[b], stats, retrySet, now);
    const total = Object.values(run).reduce((n, l) => n + l.length, 0);
    let done = 0;
    const tick = (label) => { done++; state.progress = `Searching ${label} (${done}/${total})...`; };

    // Naukri pages render in hidden Chrome (3 at a time) while LinkedIn runs.
    // naukri.com: after a real captcha it pauses (30 min, then 1 h, 2 h, 4 h; saved) and its searches run first afterwards.
    // Its searches also run one at a time, a few seconds apart. Naukri Gulf is separate and keeps running.
    const nk = (health.naukri = { ...(health.naukri || {}) });
    const nkPaused = !!(nk.pausedUntil && now < +new Date(nk.pausedUntil));
    if (nkPaused && run.naukri.length) {
      errors.push(`Naukri paused until ${new Date(nk.pausedUntil).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} after it showed a captcha`);
      run.naukri.forEach((t) => { failTasks.add(taskKey(t)); tick('Naukri'); });
    }
    const chromeTasks = [...(nkPaused ? [] : run.naukri), ...run.naukrigulf];
    let nkChain = Promise.resolve();
    let nkBlocked = false;
    const runChrome = (t) => {
      const loc = LOC.BY_KEY[t.loc];
      if (t.board !== 'naukri') return naukrigulfSearch(t.title, loc);
      const p = nkChain.then(async () => {
        if (nkBlocked) throw new Error(`${NAUKRI_BLOCK} (skipped, runs first next time)`);
        try { return await naukriSearch(t.title, plan.years, loc); } finally { await sleep(20000 * GAP_SCALE); } // Naukri throttles pages loaded close together
      });
      nkChain = p.catch(() => {});
      return p;
    };
    const chromeRun = Promise.allSettled(chromeTasks.map((t) => withRetry(() => runChrome(t)).catch((e) => {
      if (t.board === 'naukri' && String(e.message).startsWith(NAUKRI_BLOCK)) nkBlocked = true;
      throw e;
    }).finally(() => tick('Naukri'))));



    state.progress = `Searching LinkedIn and Naukri (0/${total})...`;
    // LinkedIn: at most LI_PER_HOUR requests in any 60 minutes (searches first, job details with what's left),
    // spaced out. If it still limits requests, pause 30 min, then 1 h, 2 h, 4 h (saved, so a restart keeps it).
    // Naukri keeps running either way.
    const li = (health.linkedin = { ...(health.linkedin || {}) });
    li.requests = (li.requests || []).filter((ts) => now - ts < 3600e3);
    const liPausedUntil = Math.max(li.pausedUntil ? +new Date(li.pausedUntil) : 0, state.liPausedUntil || 0);
    let limited = now < liPausedUntil;
    let liUsed = 0;
    const liAllow = () => {
      const t = Date.now();
      if (limited || li.requests.length >= LI_PER_HOUR || liUsed >= LI_PER_CHECK
        || li.requests.filter((x) => t - x < 600e3).length >= LI_PER_10MIN) return false;
      li.requests.push(Date.now()); liUsed++;
      return true;
    };
    // Called only after the waits and retries in liGet also got 429. If other searches worked in this
    // check, LinkedIn is only briefly strict: pause 15 minutes. If nothing worked, back off 30 min, 1, 2, 4 h.
    const liLimited = () => {
      limited = true;
      if (liOk > 0) {
        li.backoffMinutes = 0;
        li.pausedUntil = new Date(Date.now() + LI_SHORT_PAUSE_MIN * 60e3).toISOString();
        return;
      }
      li.backoffMinutes = li.backoffMinutes ? Math.min(240, li.backoffMinutes * 2) : 30;
      li.pausedUntil = new Date(Date.now() + li.backoffMinutes * 60e3).toISOString();
    };
    if (limited) errors.push(`LinkedIn paused until ${new Date(liPausedUntil).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} after it limited requests`);
    const maxPages = prev.updated ? MAX_PAGES : 2;
    let liOk = 0;
    let liBudgetHit = false;
    for (const [ti, t] of run.linkedin.entries()) {
      const searchesLeft = run.linkedin.length - ti - 1; // each still needs its first page
      // Skipped (paused, or this hour's requests used up): runs first next time.
      if (limited || !liAllow()) { if (!limited) liBudgetHit = true; failTasks.add(taskKey(t)); tick('LinkedIn'); continue; }
      try {
        const r = await withRetry(() => linkedinSearch(t.title, LOC.BY_KEY[t.loc], { maxPages, allow: () => liUsed + searchesLeft < LI_SEARCH_SHARE && liAllow(), allowRetry: liAllow, isKnown: (id) => knownId(id) || found.has(id) }));
        hb.linkedin.ran++; hb.linkedin.raw += r.length; liOk++;
        r.forEach((j) => add(j, t));
        ranThisTime.add(`LinkedIn|${t.loc}`);
        okTasks.push(t);
      } catch (e) {
        hb.linkedin.ran++; hb.linkedin.errors++; hb.linkedin.lastError = e.message;
        errors.push(`LinkedIn "${t.title}" (${LOC.BY_KEY[t.loc].label}): ${e.message}`);
        failTasks.add(taskKey(t));
        if (/rate-limit/.test(e.message)) liLimited();
      }
      tick('LinkedIn');
      await sleep(jitter(LI_GAP_MS));
    }
    if (liBudgetHit) {
      errors.push('LinkedIn: request limit for now reached (Job Agent stays under LinkedIn\'s limits), the remaining searches run in about 10 minutes');
      // A new resume shouldn't wait for the next 30-minute check: search again once the 10-minute allowance frees up.
      if (!prev.updated && !state.followUpTimer) {
        state.followUpTimer = setTimeout(() => { state.followUpTimer = null; refresh({ queueIfBusy: true }); }, 11 * 60e3 * GAP_SCALE);
        if (state.followUpTimer.unref) state.followUpTimer.unref();
      }
    }

    for (const [i, r] of (await chromeRun).entries()) {
      const t = chromeTasks[i];
      const name = BOARD_NAME[t.board];
      hb[t.board].ran++;
      if (r.status === 'fulfilled') {
        hb[t.board].raw += r.value.length;
        r.value.forEach((j) => add(j, t));
        ranThisTime.add(`Naukri|${t.loc}`);
        okTasks.push(t);
      } else {
        hb[t.board].errors++; hb[t.board].lastError = r.reason.message;
        errors.push(`${name} "${t.title}" (${LOC.BY_KEY[t.loc].label}): ${r.reason.message}`);
        failTasks.add(taskKey(t));
      }
    }

    // naukri.com back-off: a real captcha pauses it; a check where it answered normally ends the back-off.
    if (nkBlocked) {
      nk.backoffMinutes = nk.backoffMinutes ? Math.min(240, nk.backoffMinutes * 2) : 30;
      nk.pausedUntil = new Date(Date.now() + nk.backoffMinutes * 60e3).toISOString();
    } else if (!nkPaused && hb.naukri.ran > hb.naukri.errors) { nk.backoffMinutes = 0; nk.pausedUntil = null; }

    // ---- Classify everything found: fits you (shown) or hidden (with the reason).
    const cands = [...found.values()];
    const years = plan.years;
    const isPinned = (j) => pinned.has(j.id);
    const preOk = cands.filter((j) => isPinned(j) || !hiddenReason(j, years, profile));

    // LinkedIn details (experience + description): only for jobs that pass so far, reuse cached details.
    let n = 0;
    let detailOk = 0;
    let detailsPaused = !!(li.detailPausedUntil && now < +new Date(li.detailPausedUntil));
    for (const j of preOk.filter((x) => x.source === 'LinkedIn')) {
      const cached = prevById.get(j.id);
      if (cached && cached.description) { Object.assign(j, { description: cached.description, experience: cached.experience, expMin: cached.expMin, seniority: cached.seniority }); continue; }
      if (n >= MAX_DETAILS || limited || detailsPaused || !liAllow()) { j.experience = j.experience || 'Not stated'; continue; }
      state.progress = `Reading LinkedIn job details (${++n})...`;
      try { await linkedinDetail(j, liAllow); detailOk++; } catch (e) {
        j.experience = j.experience || 'Not stated';
        // LinkedIn is stricter with job detail pages than with searches: pause only the details, stop at once.
        if (/rate-limit/.test(e.message)) {
          detailsPaused = true;
          // Some detail pages worked in this check: a short pause. None worked: 30 min, 1, 2, 4 h.
          li.detailBackoffMinutes = detailOk ? 0 : (li.detailBackoffMinutes ? Math.min(240, li.detailBackoffMinutes * 2) : 30);
          li.detailPausedUntil = new Date(Date.now() + (li.detailBackoffMinutes || LI_SHORT_PAUSE_MIN) * 60e3).toISOString();
          errors.push(`LinkedIn job details paused until ${new Date(li.detailPausedUntil).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} (LinkedIn asked to slow down). Searches continue; those jobs show "Not stated" experience for now.`);
        }
      }
      await sleep(jitter(LI_DETAIL_GAP_MS));
    }
    if (detailOk && !detailsPaused) { li.detailBackoffMinutes = 0; li.detailPausedUntil = null; }
    // Any search that worked ends the long back-off, so one strict moment can't keep LinkedIn at 4-hour pauses.
    if (liOk) li.backoffMinutes = 0;
    if (liOk && !limited) li.pausedUntil = null;
    state.liPausedUntil = 0;
    const fresh = preOk.filter((j) => isPinned(j) || !hiddenReason(j, years, profile));
    const freshIds = new Set(fresh.map((j) => j.id));

    // Earlier jobs that are still young enough and in your locations: keep fitting ones, move the others to hidden.
    const youngOk = (j) => plan.locKeys.includes(j.locKey) && (now - new Date(j.postedAt)) / 3600e3 <= KEEP_HOURS;
    const keepPrev = [];
    const demoted = [];
    for (const j of prev.jobs) {
      if (freshIds.has(j.id) || found.has(j.id) || !youngOk(j)) continue;
      (isPinned(j) || relevant(j, years, profile) ? keepPrev : demoted).push(j);
    }
    for (const j of fresh) {
      const p = prevById.get(j.id);
      if (p) { j.firstSeen = p.firstSeen; if ((ageHours(j.posted) ?? 99) >= (now - new Date(p.postedAt)) / 3600e3) j.postedAt = p.postedAt; }
    }

    // Same job on two boards counts once, but the same title at the same company in another city does not.
    // Jobs you already know come first, so the surviving copy stays stable between checks.
    let list = [...fresh, ...keepPrev].sort((a, b) => (prevById.has(b.id) ? 1 : 0) - (prevById.has(a.id) ? 1 : 0));
    const seenKeys = new Set();
    list = list.filter((j) => {
      const key = dedupeKey(j);
      if (seenKeys.has(key)) return false;
      seenKeys.add(key);
      return true;
    });
    for (const j of list) j.firstSeen = j.firstSeen || new Date().toISOString();
    list.sort((a, b) => new Date(b.postedAt) - new Date(a.postedAt));
    const jobs = list.slice(0, 500);
    const jobIds = new Set(jobs.map((j) => j.id));

    // Hidden jobs (kept 36 h, newest 200) with the reason they were hidden.
    const hiddenPool = new Map();
    const hide = (j) => {
      if (jobIds.has(j.id) || hiddenPool.has(j.id)) return;
      hiddenPool.set(j.id, { ...j, description: String(j.description || '').slice(0, 4000), hiddenReason: hiddenReason(j, years, profile) || 'Does not fit your profile' });
    };
    cands.filter((j) => !freshIds.has(j.id)).forEach(hide);
    demoted.forEach(hide);
    for (const j of prev.hidden) if (!found.has(j.id) && youngOk(j)) hide(j);
    const hidden = [...hiddenPool.values()].sort((a, b) => new Date(b.postedAt) - new Date(a.postedAt)).slice(0, HIDDEN_CAP);

    // "New" = not seen before, from a board+location that was already being searched
    // (a newly added location or board starts as a quiet baseline).
    const firstRun = !prev.updated;
    const newJobs = firstRun ? [] : jobs.filter((j) => !knownId(j.id) && seeded.has(`${j.source}|${j.locKey}`));
    const seededNext = [...new Set([...seeded, ...ranThisTime])];

    // ---- Learn from this run: scheduler stats, retry queue, per-source health.
    const planKeys = new Set(Object.values(plan.tasks).flat().map(taskKey));
    const okKeys = new Set(okTasks.map(taskKey));
    for (const t of okTasks) {
      const k = taskKey(t);
      const cnt = taskNew.get(k) || 0;
      stats[k] = { lastRun: now, avgNew: stats[k] ? Math.round((0.6 * stats[k].avgNew + 0.4 * cnt) * 100) / 100 : cnt };
    }
    for (const k of Object.keys(stats)) if (!planKeys.has(k)) delete stats[k];
    const retry = [...new Set([...[...retrySet].filter((k) => !okKeys.has(k) && planKeys.has(k)), ...failTasks])].slice(0, 30);

    // A check normally takes 1-3 minutes. One that took much longer was interrupted (the PC slept mid-check):
    // its failures (Chrome closed by sleep, network gone) say nothing about the sites, and its data is old.
    const interrupted = Date.now() - now > INTERRUPTED_MS;
    if (interrupted) errors.unshift('The PC went to sleep during this check, so a fresh check runs now.');
    for (const b of Object.keys(BUDGET)) {
      const x = hb[b];
      if (!x.ran) continue;
      const h = (health[b] = { ...(health[b] || {}) });
      h.lastRunAt = new Date(now).toISOString();
      h.lastRaw = x.raw;
      if (x.errors < x.ran) {
        h.lastOkAt = h.lastRunAt;
        h.consecutiveErrors = 0;
        h.consecutiveEmpty = x.raw === 0 ? (h.consecutiveEmpty || 0) + 1 : 0;
      } else if (!interrupted) {
        h.consecutiveErrors = (h.consecutiveErrors || 0) + 1;
        h.lastError = x.lastError;
      }
    }
    // After an interrupted check, run a fresh one straight away (it waits for the internet first).
    if (interrupted) state.rerun = true;
    else state.catchingUp = false;

    // ---- Read / pinned state. Jobs already in an older list count as read (so an update doesn't flood "unread").
    const live = new Set([...jobs.map((j) => j.id), ...hidden.map((j) => j.id)]);
    let reviewed = Array.isArray(prev.reviewed) ? prev.reviewed : [...prev.jobs, ...prev.hidden].map((j) => j.id);
    reviewed = reviewed.filter((id) => live.has(id));
    const pinnedNext = [...pinned].filter((id) => live.has(id));

    save({
      // An interrupted check's data is as old as its start, so it doesn't count as "just updated".
      jobs, hidden, updated: new Date(interrupted ? now : Date.now()).toISOString(), errors,
      plan: { titles: plan.titles, locKeys: plan.locKeys, searches: total, searchesTotal: Object.values(plan.tasks).reduce((s, l) => s + l.length, 0), boards: Object.fromEntries(Object.entries(plan.tasks).map(([b, l]) => [b, l.length])) },
      taskStats: stats, retry, seeded: seededNext, health, reviewed, pinned: pinnedNext, searchKey: key,
    });

    state.lastRun = { finishedAt: new Date().toISOString(), manual, firstRun, gapMinutes, newIds: newJobs.map((j) => j.id), total: jobs.length, errors: errors.length };
    for (const fn of listeners) {
      try { await fn({ jobs, newJobs, firstRun, manual, gapMinutes, profile }); } catch (e) { console.error('feed listener failed:', e.message); }
    }
  })().catch((e) => {
    const d = load();
    d.errors = [`Refresh failed: ${e.message}`];
    save(d);
    state.lastRun = { finishedAt: new Date().toISOString(), manual, firstRun: false, gapMinutes: 0, newIds: [], total: (d.jobs || []).length, errors: 1, failed: e.message };
  }).finally(() => {
    state.running = false;
    state.progress = '';
    if (state.rerun) { state.rerun = false; setTimeout(() => refresh(), 2000); }
  });
  return { started: true, running: true };
}

// ---------------------------------------------------------------- reading the list
// Shown jobs (fit your profile now, or you pinned them) and hidden jobs with the reason. Re-evaluated on every
// read, so changing your titles or resume immediately moves jobs between the two lists.
function getFeed({ intervalHours = 1 } = {}) {
  const d = load();
  const profile = loadProfile();
  const years = Number(profile.experienceYears) || 2;
  const pinned = new Set(d.pinned || []);
  const reviewed = new Set(d.reviewed || []);
  const pool = new Map();
  // Only jobs found for the current resume (nothing saved from an earlier resume is shown).
  const key = searchKey(profile);
  for (const j of [...(d.jobs || []), ...(d.hidden || [])]) if (key && j.searchKey === key && !pool.has(j.id)) pool.set(j.id, upgrade(j));
  const shown = [];
  const hidden = [];
  for (const j of pool.values()) {
    const reason = pinned.has(j.id) ? '' : hiddenReason(j, years, profile);
    const out = { ...j, posted: formatAge(j.postedAt) || j.posted, unread: !reviewed.has(j.id) };
    delete out.hiddenReason;
    if (reason) hidden.push({ ...out, hiddenReason: reason });
    else shown.push({ ...out, pinned: pinned.has(j.id) });
  }
  const byNewest = (a, b) => new Date(b.postedAt) - new Date(a.postedAt);
  shown.sort(byNewest);
  hidden.sort(byNewest);
  return {
    updated: key && d.searchKey === key ? d.updated || null : null, errors: d.errors || [], plan: d.plan || null,
    needsResume: !hasResume(profile), // no resume uploaded yet: nothing is searched
    searchingForResume: !!key && d.searchKey !== key, // a new resume: its first search hasn't finished yet
    jobs: shown, hidden: hidden.slice(0, HIDDEN_CAP), hiddenCount: hidden.length,
    health: healthForScreen(d, intervalHours),
    running: state.running, progress: state.progress, lastRun: state.lastRun || null,
  };
}

function findFeedJob(id) {
  const d = load();
  return [...(d.jobs || []), ...(d.hidden || [])].find((j) => j.id === id) || null;
}

// Mark jobs as read (Open / Apply / "Mark all as seen"). all=true marks every job currently in your list.
function markSeen({ ids = [], all = false } = {}) {
  const d = load();
  const set = new Set(d.reviewed || []);
  if (all) for (const j of d.jobs || []) set.add(j.id);
  for (const id of ids) if (typeof id === 'string' && id.length < 120) set.add(id);
  d.reviewed = [...set].slice(-3000);
  save(d);
  return { ok: true };
}

// "Show in my list": keeps a hidden job visible even though the filters would hide it.
function pinJob(id) {
  const d = load();
  if (!(d.hidden || []).some((j) => j.id === id) && !(d.jobs || []).some((j) => j.id === id)) return false;
  const set = new Set(d.pinned || []);
  set.add(id);
  d.pinned = [...set].slice(-500);
  // Move it into the main list so it also survives the next refresh like any shown job.
  const j = (d.hidden || []).find((x) => x.id === id);
  if (j) {
    const copy = { ...j };
    delete copy.hiddenReason;
    d.jobs = [copy, ...(d.jobs || [])];
    d.hidden = d.hidden.filter((x) => x.id !== id);
  }
  save(d);
  return true;
}

// Description used when a feed job is added to the tracker for applying.
function trackerInput(j) {
  const desc = [j.description || '', `Posted: ${formatAge(j.postedAt) || j.posted || 'recently'} on ${j.source} (${j.site || ''}).`, `Experience: ${j.experience || 'not stated'}.`].join('\n');
  return {
    company: j.company || 'Unknown company', title: j.title, location: j.location, experience: j.experience === 'Not stated' ? '' : j.experience,
    link: j.link, source: j.source, posted: (j.postedAt || '').slice(0, 10) || j.posted, description: desc.length >= 80 ? desc : `${desc}\nRole: ${j.title} at ${j.company} (${j.location}).`.padEnd(80, ' '),
  };
}

function isStale(hours = 3) {
  const profile = loadProfile();
  if (!hasResume(profile)) return false; // nothing to search for until a resume is uploaded
  const d = load();
  // The list was searched for another resume (or not yet for this one): search now.
  if (d.searchKey !== searchKey(profile) && !(state.lastAttempt && Date.now() - state.lastAttempt < 5 * 60e3)) return true;
  const limit = hours * 3600e3;
  // Never retry sooner than the interval, even if the last attempt failed.
  if (state.lastAttempt && Date.now() - state.lastAttempt < limit) return false;
  return !d.updated || Date.now() - new Date(d.updated) > limit;
}

// Does a stored job fit the profile (after the resume / titles changed)?
function fits(job, profile) {
  return relevant(job, Number(profile.experienceYears) || 2, profile);
}

module.exports = {
  // A job from a different career field than your resume (wrong title, QA in another industry, ...).
  offField: (job, profile) => !!titleReason(job, profile),
  clearForNewResume, hasResume, searchKey,
  fits, refresh, onUpdate, getFeed, getHealth, getLastRun, isRunning, markWake, isOffline: () => !!state.offline, markSeen, pinJob, findFeedJob, trackerInput, isStale, normalizeLink, ageHours,
  _test: {
    naukriSearch, naukrigulfSearch, linkedinSearch, linkedinDetail, relevant, hiddenReason, searchPlan,
    pickTasks, taskKey, dedupeKey, searchTitles, classifyNaukriPage, naukriFromHtml, cityOf, computeHealth, withRetry, ageHours, state,
  },
};
