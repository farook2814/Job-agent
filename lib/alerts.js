'use strict';
// Job alert rules, portal profiles and an optional Windows daily reminder.
// The portals have no public API, so alerts are created by the user on each portal
// via pre-filtered search links; this module stores rules and tracks set-up and check-ins.
const fs = require('fs');
const path = require('path');
const { execFile } = require('child_process');
const { P, slugify, loadProfile } = require('./util');

const ALERTS_FILE = path.join(P.root, 'alerts.json');
const TASK_NAME = process.env.JOB_AGENT_TASK || 'JobAgent\\DailyJobCheck'; // env override is for testing only
const enc = encodeURIComponent;
const UAE_RE = /\b(uae|dubai|abu dhabi|sharjah|ajman|united arab emirates)\b/i;

class AlertError extends Error { constructor(m, status = 400) { super(m); this.status = status; } }

// ---------------------------------------------------------------- Portals
const PORTALS = {
  linkedin: {
    name: 'LinkedIn', regions: ['India', 'UAE'],
    search: (a, uae) => `https://www.linkedin.com/jobs/search/?keywords=${enc(a.keywords)}&location=${enc(locLabel(a.location, uae))}&f_TPR=r86400&sortBy=DD${expFilter(a)}`,
    setup: 'On the results page, switch on "Set alert" (top of the list). Pick Daily and turn on email + app notifications.',
    profileHint: 'linkedin.com/in/your-name',
  },
  naukri: {
    name: 'Naukri', regions: ['India'],
    search: (a) => `https://www.naukri.com/${slugify(a.keywords)}-jobs${a.location && !/^india$/i.test(a.location) ? `-in-${slugify(a.location)}` : ''}?experience=${Number(a.experience) || 0}&jobAge=1`,
    setup: 'On the results page, click "Create Job Alert" (or "Set alert"), name it and choose daily emails. Turn on notifications in the Naukri app.',
    profileHint: 'naukri.com/mnjuser/profile',
  },
  indeed: {
    name: 'Indeed', regions: ['India', 'UAE'],
    search: (a, uae) => `https://${uae ? 'ae' : 'in'}.indeed.com/jobs?q=${enc(a.keywords)}&l=${enc(a.location || '')}&fromage=1&sort=date`,
    setup: 'Use the "Get new jobs for this search by email" box on the results page.',
    profileHint: 'profile.indeed.com',
  },
  foundit: {
    name: 'Foundit', regions: ['India', 'UAE'],
    search: (a, uae) => `https://www.${uae ? 'founditgulf.com' : 'foundit.in'}/srp/results?query=${enc(a.keywords)}&locations=${enc(a.location || '')}&experienceRanges=${Math.max(0, (Number(a.experience) || 0) - 1)}~${(Number(a.experience) || 0) + 1}`,
    setup: 'On the results page, use "Create Job Alert" and pick daily.',
    profileHint: 'foundit.in/seeker/profile',
  },
  instahyre: {
    name: 'Instahyre', regions: ['India'],
    search: (a) => google('instahyre.com', a),
    setup: 'Instahyre matches you automatically. Complete your profile and turn on "Actively looking" so recruiters reach out.',
    profileHint: 'instahyre.com/candidate/profile',
  },
  wellfound: {
    name: 'Wellfound', regions: ['India', 'UAE'],
    search: (a) => google('wellfound.com/jobs', a),
    setup: 'Set your job preferences (role, locations, salary) in your Wellfound profile to get matching startup jobs by email.',
    profileHint: 'wellfound.com/u/your-name',
  },
  gulftalent: {
    name: 'GulfTalent', regions: ['UAE'],
    search: (a) => google('gulftalent.com', a),
    setup: 'In GulfTalent, create a job alert from your search and keep "Open to opportunities" on.',
    profileHint: 'gulftalent.com/candidate',
  },
  bayt: {
    name: 'Bayt', regions: ['UAE'],
    search: (a) => `https://www.bayt.com/en/uae/jobs/${slugify(a.keywords)}-jobs/`,
    setup: 'On the results page, click "Create job alert" and choose daily.',
    profileHint: 'bayt.com/en/myworkspace',
  },
};

function locLabel(loc, uae) {
  if (!loc) return uae ? 'United Arab Emirates' : 'India';
  if (/^(india|uae|united arab emirates)$/i.test(loc)) return loc;
  return `${loc}, ${uae ? 'United Arab Emirates' : 'India'}`;
}
function expFilter(a) {
  const y = Number(a.experience) || 0;
  return y <= 1 ? '&f_E=1%2C2' : y <= 4 ? '&f_E=2%2C3' : '&f_E=3%2C4';
}
function google(site, a) {
  return `https://www.google.com/search?q=${enc(`site:${site} "${a.keywords}" ${a.location || ''}`.trim())}&tbs=qdr:d`;
}

// Profile checklists: settings that make portals notify you and recruiters find you.
const CHECKLIST = {
  linkedin: [
    'Headline names your target role and top skills, e.g. "QA Engineer | Playwright | Python | API Testing"',
    'Open to Work is on (Recruiters only), with your target job titles and every city you would work in',
    'Skills section lists your real testing skills (e.g. Playwright, Selenium, Postman, API Testing, SQL, Jira)',
    'About section and Experience match your resume, with measurable achievements',
    'Job alerts are set to Daily, with email + push notifications on',
  ],
  naukri: [
    'Resume headline matches your target role and key skills',
    'Key skills list your real testing tools and skills',
    'Latest resume uploaded, notice period and expected CTC filled in',
    'Preferred locations include all the cities you would move to',
    'Profile refreshed every few days (any small edit), since recently updated profiles show higher in recruiter searches',
    'Naukri app notifications are on',
  ],
  gulf: [
    'GulfTalent and Bayt profiles completed, with notice period and willingness to relocate',
    'Resume uploaded on both, with UAE as a preferred location',
  ],
};

// ---------------------------------------------------------------- Storage
function load() {
  try {
    const d = JSON.parse(fs.readFileSync(ALERTS_FILE, 'utf8'));
    return { alerts: d.alerts || [], checklist: d.checklist || {}, schedule: d.schedule || null };
  } catch {
    return { alerts: [], checklist: {}, schedule: null };
  }
}
function save(d) {
  fs.writeFileSync(ALERTS_FILE, JSON.stringify(d, null, 2) + '\n');
}

function withLinks(a) {
  const uae = UAE_RE.test(a.location || '');
  const region = uae ? 'UAE' : 'India';
  const links = {};
  for (const k of a.portals) {
    const p = PORTALS[k];
    if (p && p.regions.includes(region)) links[k] = p.search(a, uae);
  }
  return { ...a, region, links };
}

function clean(input, existing = {}) {
  const s = (v, max) => String(v ?? '').trim().slice(0, max);
  const a = {
    id: existing.id || `A${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`,
    name: s(input.name, 80),
    keywords: s(input.keywords, 100),
    location: s(input.location, 60),
    experience: Math.min(30, Math.max(0, Number(input.experience) || 0)),
    portals: [...new Set((Array.isArray(input.portals) ? input.portals : []).filter((k) => PORTALS[k]))],
    frequency: input.frequency === 'weekly' ? 'weekly' : 'daily',
    time: /^([01]\d|2[0-3]):[0-5]\d$/.test(input.time || '') ? input.time : '09:00',
    active: input.active !== false,
    setUp: existing.setUp || {},
    lastChecked: existing.lastChecked || null,
    created: existing.created || new Date().toISOString(),
  };
  if (!a.keywords) throw new AlertError('Keywords are required (e.g. "QA Automation Engineer")');
  if (!a.portals.length) throw new AlertError('Choose at least one portal');
  if (!a.name) a.name = `${a.keywords}${a.location ? ` - ${a.location}` : ''}`;
  return a;
}

function getAll() {
  const d = load();
  const profile = loadProfile();
  return {
    alerts: d.alerts.map(withLinks),
    checklist: d.checklist,
    checklistItems: CHECKLIST,
    portals: Object.fromEntries(Object.entries(PORTALS).map(([k, p]) => [k, { name: p.name, regions: p.regions, setup: p.setup, profileHint: p.profileHint }])),
    profiles: { ...(profile.portals || {}), linkedin: profile.contact.linkedin || (profile.portals || {}).linkedin || '' },
    schedule: d.schedule,
  };
}

function createAlert(input) {
  const d = load();
  if (d.alerts.length >= 50) throw new AlertError('You already have 50 alerts. Delete some first.');
  const a = clean(input);
  const dup = d.alerts.find((x) => x.keywords.toLowerCase() === a.keywords.toLowerCase() && x.location.toLowerCase() === a.location.toLowerCase());
  if (dup) throw new AlertError(`You already have an alert for "${a.keywords}" in ${a.location || 'any location'}`, 409);
  d.alerts.push(a);
  save(d);
  return withLinks(a);
}

function updateAlert(id, input) {
  const d = load();
  const i = d.alerts.findIndex((x) => x.id === id);
  if (i < 0) throw new AlertError('Alert not found', 404);
  d.alerts[i] = clean({ ...d.alerts[i], ...input }, d.alerts[i]);
  save(d);
  return withLinks(d.alerts[i]);
}

function deleteAlert(id) {
  const d = load();
  const before = d.alerts.length;
  d.alerts = d.alerts.filter((x) => x.id !== id);
  if (d.alerts.length === before) throw new AlertError('Alert not found', 404);
  save(d);
  return { ok: true };
}

function markChecked(id) {
  const d = load();
  const a = d.alerts.find((x) => x.id === id);
  if (!a) throw new AlertError('Alert not found', 404);
  a.lastChecked = new Date().toISOString();
  save(d);
  return withLinks(a);
}

function markSetUp(id, portal, done) {
  const d = load();
  const a = d.alerts.find((x) => x.id === id);
  if (!a) throw new AlertError('Alert not found', 404);
  if (!PORTALS[portal]) throw new AlertError('Unknown portal');
  a.setUp = { ...(a.setUp || {}), [portal]: !!done };
  save(d);
  return withLinks(a);
}

// Recommended alerts built from the profile's target roles and preferred regions.
function createRecommended() {
  const profile = loadProfile();
  const exp = Math.round(profile.experienceYears || 2);
  const india = ['linkedin', 'naukri', 'indeed', 'foundit'];
  const uae = ['linkedin', 'indeed', 'gulftalent', 'bayt'];
  // Built from this user's own target roles and home city.
  const roles = (profile.targetRoles || []).filter(Boolean);
  // Titles come from your resume only (no built-in defaults).
  if (!roles.length) throw new AlertError('Upload your resume on the Profile tab first: recommended alerts use the job titles from it.');
  const kw = roles.slice(0, 4);
  const city = String(profile.location || '').split(',')[0].trim();
  const recs = kw.map((k, i) => ({ keywords: k, location: city && i % 2 === 0 ? city : 'India', portals: india }));
  recs.push({ keywords: kw[0], location: 'India', portals: ['linkedin', 'naukri', 'instahyre', 'wellfound'] });
  if ((profile.preferredRegions || []).includes('UAE')) recs.push({ keywords: 'QA Engineer', location: 'Dubai', portals: uae });
  const d = load();
  let added = 0;
  for (const r of recs) {
    if (d.alerts.some((x) => x.keywords.toLowerCase() === r.keywords.toLowerCase() && x.location.toLowerCase() === r.location.toLowerCase())) continue;
    d.alerts.push(clean({ ...r, experience: exp, frequency: 'daily', time: '09:00' }));
    added++;
  }
  save(d);
  return { added };
}

function setChecklist(key, done) {
  const valid = Object.entries(CHECKLIST).some(([g, items]) => items.some((_, i) => `${g}.${i}` === key));
  if (!valid) throw new AlertError('Unknown checklist item');
  const d = load();
  d.checklist[key] = !!done;
  save(d);
  return { ok: true };
}

function savePortalProfiles(input) {
  const { saveProfile } = require('./core');
  const profile = loadProfile();
  const portals = {};
  for (const k of Object.keys(PORTALS)) {
    const v = String((input || {})[k] || '').trim().slice(0, 300);
    if (v && !/^(https?:\/\/)?[\w.-]+\.[a-z]{2,}(\/\S*)?$/i.test(v)) throw new AlertError(`${PORTALS[k].name}: enter a valid profile link`);
    portals[k] = v;
  }
  profile.portals = portals;
  profile.contact.linkedin = portals.linkedin.replace(/^https?:\/\/(www\.)?/i, '');
  saveProfile(profile);
  return { ok: true };
}

// ---------------------------------------------------------------- Windows daily reminder (optional)
function run(cmd, args) {
  return new Promise((resolve) => execFile(cmd, args, { windowsHide: true }, (err, stdout, stderr) => resolve({ ok: !err, out: String(stdout || stderr || '') })));
}

async function scheduleReminder(time) {
  if (process.platform !== 'win32') throw new AlertError('Daily reminders are only supported on Windows');
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(time || '')) throw new AlertError('Time must be HH:MM, e.g. 09:00');
  const bat = path.join(P.root, 'Start Job Agent.bat');
  // Runs only for the current user, opens the app on the Alerts tab.
  const r = await run('schtasks', ['/Create', '/F', '/SC', 'DAILY', '/TN', TASK_NAME, '/TR', `"${bat}" --tab=alerts`, '/ST', time]);
  if (!r.ok) throw new AlertError(`Windows could not create the reminder: ${r.out.trim()}`, 500);
  const d = load();
  d.schedule = { time, created: new Date().toISOString() };
  save(d);
  return { schedule: d.schedule };
}

async function removeReminder() {
  if (process.platform === 'win32') await run('schtasks', ['/Delete', '/F', '/TN', TASK_NAME]);
  const d = load();
  d.schedule = null;
  save(d);
  return { ok: true };
}

async function reminderStatus() {
  if (process.platform !== 'win32') return { supported: false };
  const r = await run('schtasks', ['/Query', '/TN', TASK_NAME]);
  return { supported: true, installed: r.ok };
}

module.exports = {
  AlertError, getAll, createAlert, updateAlert, deleteAlert, markChecked, markSetUp, createRecommended,
  setChecklist, savePortalProfiles, scheduleReminder, removeReminder, reminderStatus, PORTALS,
};
