'use strict';
// New-job notifications. After each feed refresh, jobs that were not in the previous list
// are matched against your notification filters and announced with a Windows notification.
// Works while Job Agent is running (optionally started at Windows login), even with Chrome closed.
const fs = require('fs');
const path = require('path');
const { execFile } = require('child_process');
const { P } = require('./util');
const LOC = require('./locations');
const telegram = require('./telegram');
const whatsapp = require('./whatsapp');
const { quickMatch, topPick } = require('./score');

const FILE = path.join(P.root, 'notify.json');
const PORT = Number(process.env.JOB_AGENT_PORT) || 4321;
const STARTUP_DIR = path.join(process.env.APPDATA || '', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup');
const STARTUP_FILE = path.join(STARTUP_DIR, 'Job Agent.vbs');
const OLD_STARTUP_FILE = path.join(STARTUP_DIR, 'Job Agent.cmd'); // older versions: minimized window
const INTERVALS = [30, 60, 120, 180, 360];

class NotifyError extends Error { constructor(m, status = 400) { super(m); this.status = status; } }

const DEFAULTS = {
  enabled: true,
  windows: true, // Windows notification (works with the browser closed)
  sound: true,
  browser: false, // extra pop-up from the open Chrome tab
  intervalMinutes: 60,
  sources: ['LinkedIn', 'Naukri'],
  title: '', // comma-separated alternatives, e.g. "automation, sdet, api"
  locations: [], // [] = all your preferred locations; else 'region:UK', 'region:Europe', 'region:UAE', ... or location keys
  experience: '', // '' or years, e.g. "2"
  includeNoExp: true,
  quiet: { enabled: true, start: '22:00', end: '08:00' },
  // Phone alerts (Telegram). minMatch: only jobs with at least this resume match % (jobs with no % always pass).
  phone: { enabled: true, minMatch: 0 },
  // Auto-prepare: a new top pick is added to My Applications with its tailored resume (PDF), email and notes. Never applies.
  autoPrepare: { enabled: true, perDay: 10 },
};
const MIN_MATCHES = [0, 45, 60, 75];
const PREPARE_PER_DAY = [5, 10, 20];

// ---------------------------------------------------------------- storage
function load() {
  let d = {};
  try { d = JSON.parse(fs.readFileSync(FILE, 'utf8')); } catch { /* first run */ }
  const s = {
    ...DEFAULTS, ...(d.settings || {}),
    quiet: { ...DEFAULTS.quiet, ...((d.settings || {}).quiet || {}) },
    phone: { ...DEFAULTS.phone, ...((d.settings || {}).phone || {}) },
    autoPrepare: { ...DEFAULTS.autoPrepare, ...((d.settings || {}).autoPrepare || {}) },
  };
  // Older settings: a single "location" string, and only LinkedIn + Naukri.
  if (!Array.isArray(s.locations)) s.locations = [];
  if (s.location !== undefined) {
    const old = String(s.location || '');
    const key = old.startsWith('region:') ? old : (LOC.LOCATIONS.find((l) => l.label === old) || {}).key;
    if (key && !s.locations.includes(key)) s.locations.push(key);
    delete s.location;
  }
  // Indeed is no longer collected, so it can't be a notification source.
  s.sources = (Array.isArray(s.sources) ? s.sources : []).filter((x) => x === 'LinkedIn' || x === 'Naukri');
  if (!s.sources.length) s.sources = ['LinkedIn', 'Naukri'];
  delete s.sourcesV2;
  return {
    settings: s,
    history: Array.isArray(d.history) ? d.history : [],
    pending: Array.isArray(d.pending) ? d.pending : [],
    lastReadAt: d.lastReadAt || null,
    telegram: d.telegram && typeof d.telegram === 'object' ? d.telegram : null, // { token, chatId, botName, chatName }
    // WhatsApp (FetchJob): { token, phoneNumberId, wabaId, to, fromNumber, fromName, template: { status, reason, checkedAt } }
    whatsapp: d.whatsapp && typeof d.whatsapp === 'object' ? d.whatsapp : null,
    alerts: d.alerts && typeof d.alerts === 'object' ? d.alerts : {}, // system alerts already sent: { key: { at, active } }
  };
}
function save(d) { fs.writeFileSync(FILE, JSON.stringify(d, null, 2) + '\n'); }

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
function cleanSettings(input, cur) {
  const s = { ...cur };
  const b = (v, d) => (typeof v === 'boolean' ? v : d);
  s.enabled = b(input.enabled, cur.enabled);
  s.windows = b(input.windows, cur.windows);
  s.sound = b(input.sound, cur.sound);
  s.browser = b(input.browser, cur.browser);
  s.includeNoExp = b(input.includeNoExp, cur.includeNoExp);
  if (input.intervalMinutes !== undefined) {
    const n = Number(input.intervalMinutes);
    if (!INTERVALS.includes(n)) throw new NotifyError(`Check interval must be one of ${INTERVALS.join(', ')} minutes`);
    s.intervalMinutes = n;
  }
  if (input.sources !== undefined) {
    const src = (Array.isArray(input.sources) ? input.sources : []).filter((x) => ['LinkedIn', 'Naukri'].includes(x));
    if (!src.length) throw new NotifyError('Choose at least one source');
    s.sources = [...new Set(src)];
  }
  if (input.title !== undefined) s.title = String(input.title).slice(0, 200);
  if (input.locations !== undefined) {
    const ok = (k) => (k.startsWith('region:') ? LOC.GROUPS.includes(k.slice(7)) : !!LOC.BY_KEY[k]);
    s.locations = [...new Set((Array.isArray(input.locations) ? input.locations : []).map(String).filter(ok))].slice(0, 40);
  }
  if (input.experience !== undefined) {
    const e = String(input.experience);
    if (e !== '' && !/^\d{1,2}$/.test(e)) throw new NotifyError('Experience must be a number of years');
    s.experience = e;
  }
  if (input.phone) {
    const p = { ...cur.phone };
    p.enabled = b(input.phone.enabled, p.enabled);
    if (input.phone.minMatch !== undefined) {
      const n = Number(input.phone.minMatch);
      if (!MIN_MATCHES.includes(n)) throw new NotifyError(`Minimum match must be one of ${MIN_MATCHES.join(', ')}`);
      p.minMatch = n;
    }
    s.phone = p;
  }
  if (input.autoPrepare) {
    const a = { ...cur.autoPrepare };
    a.enabled = b(input.autoPrepare.enabled, a.enabled);
    if (input.autoPrepare.perDay !== undefined) {
      const n = Number(input.autoPrepare.perDay);
      if (!PREPARE_PER_DAY.includes(n)) throw new NotifyError(`Daily limit must be one of ${PREPARE_PER_DAY.join(', ')}`);
      a.perDay = n;
    }
    s.autoPrepare = a;
  }
  if (input.quiet) {
    const q = { ...cur.quiet };
    q.enabled = b(input.quiet.enabled, q.enabled);
    if (input.quiet.start !== undefined) { if (!HHMM.test(input.quiet.start)) throw new NotifyError('Quiet hours start must be HH:MM'); q.start = input.quiet.start; }
    if (input.quiet.end !== undefined) { if (!HHMM.test(input.quiet.end)) throw new NotifyError('Quiet hours end must be HH:MM'); q.end = input.quiet.end; }
    s.quiet = q;
  }
  return s;
}

// ---------------------------------------------------------------- matching (same rules as the home page filters)
// A job matches a location choice by its region ("region:UK"), the location it was searched in,
// or its location text ("London" in "London, England, United Kingdom").
function locationMatches(job, choice) {
  if (choice.startsWith('region:')) return (job.region || LOC.regionOfText(job.location)) === choice.slice(7);
  return job.locKey === choice || (LOC.REGEX[choice] ? LOC.REGEX[choice].test(job.location || '') : false);
}

function expRange(s) {
  const t = String(s || '');
  let m = t.match(/(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)/);
  if (m) return [Number(m[1]), Number(m[2])];
  m = t.match(/(\d+(?:\.\d+)?)\s*\+/);
  if (m) return [Number(m[1]), 99];
  m = t.match(/(\d+(?:\.\d+)?)/);
  return m ? [Number(m[1]), Number(m[1])] : null;
}

function matches(job, s) {
  if (!s.sources.includes(job.source)) return false;
  const terms = s.title.toLowerCase().split(',').map((t) => t.trim().split(/\s+/).filter(Boolean)).filter((w) => w.length);
  if (terms.length && !terms.some((words) => words.every((w) => (job.title || '').toLowerCase().includes(w)))) return false;
  if ((s.locations || []).length && !s.locations.some((c) => locationMatches(job, c))) return false;
  const r = expRange(job.experience);
  if (!r) return s.includeNoExp;
  if (s.experience !== '') { const n = Number(s.experience); if (n < r[0] || n > r[1]) return false; }
  return true;
}

function inQuietHours(q, now = new Date()) {
  if (!q.enabled) return false;
  const mins = now.getHours() * 60 + now.getMinutes();
  const [sh, sm] = q.start.split(':').map(Number);
  const [eh, em] = q.end.split(':').map(Number);
  const a = sh * 60 + sm;
  const b = eh * 60 + em;
  return a <= b ? mins >= a && mins < b : mins >= a || mins < b; // handles overnight ranges
}

// ---------------------------------------------------------------- Windows notification
const xmlEsc = (s) => String(s ?? '').replace(/[<>&"']/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' }[c]));
// Content is passed through an environment variable, never interpolated into the script.
const TOAST_PS = `
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($env:JA_TOAST_XML)
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($doc))
'shown'`;

async function showToast({ title, lines, url: webUrl, sound }) {
  if (process.platform !== 'win32') return false;
  // Clicking the notification opens Job Agent in Chrome (via the per-user "jobagent:" link).
  const browser = require('./browser');
  const url = (await browser.registerChromeProtocol(webUrl)) ? `${browser.PROTOCOL}:open` : webUrl;
  const xml = `<toast activationType="protocol" launch="${xmlEsc(url)}" scenario="default">`
    + `<visual><binding template="ToastGeneric"><text>${xmlEsc(title)}</text>${lines.slice(0, 2).map((l) => `<text>${xmlEsc(l)}</text>`).join('')}</binding></visual>`
    + `<actions><action content="Open Job Agent" activationType="protocol" arguments="${xmlEsc(url)}"/></actions>`
    + (sound ? '<audio src="ms-winsoundevent:Notification.Default"/>' : '<audio silent="true"/>')
    + '</toast>';
  const enc = Buffer.from(TOAST_PS, 'utf16le').toString('base64');
  return await new Promise((resolve) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc],
      { env: { ...process.env, JA_TOAST_XML: xml }, windowsHide: true, timeout: 30000 },
      (err, out) => resolve(!err && /shown/.test(String(out))));
  });
}

// After the app was off, asleep or offline for this long, new jobs are announced as "while you were away".
const AWAY_MINUTES = 180;

function describe(jobs, gapMinutes = 0) {
  const away = gapMinutes >= AWAY_MINUTES;
  let title = `${jobs.length} new job${jobs.length > 1 ? 's' : ''} matching your resume`;
  if (away) {
    const since = new Date(Date.now() - gapMinutes * 60000);
    const sameDay = since.toDateString() === new Date().toDateString();
    const when = since.toLocaleString([], sameDay ? { hour: '2-digit', minute: '2-digit' } : { weekday: 'short', hour: '2-digit', minute: '2-digit' });
    title = `${jobs.length} new job${jobs.length > 1 ? 's' : ''} since ${when} (while you were away)`;
  }
  const first = jobs.slice(0, 2).map((j) => `${j.title}${j.company ? ` - ${j.company}` : ''}${j.experience && j.experience !== 'Not stated' ? ` (${j.experience})` : ''}`);
  const more = jobs.length > 2 ? ` +${jobs.length - 2} more` : '';
  const sources = [...new Set(jobs.map((j) => j.source))].join(' & ');
  return { title, lines: [first.join(' | ') + more, `From ${sources} · click to open Job Agent`], away };
}

// ---------------------------------------------------------------- phone (Telegram)
let lastPhoneError = '';

let lastWaError = '';
const tgReady = (d) => !!(d.telegram && d.telegram.token && d.telegram.chatId);
const waReady = (d) => !!(d.whatsapp && d.whatsapp.token && d.whatsapp.to);

// Refreshes the FetchJob template status from Meta (at most every 5 minutes unless forced). Saves it in d.
async function refreshTemplate(d, force = false) {
  const w = d.whatsapp;
  if (!w) return null;
  const t = w.template || {};
  if (t.status === 'APPROVED' && !force) return t;
  if (!force && t.checkedAt && Date.now() - new Date(t.checkedAt) < 5 * 60e3) return t;
  try {
    const cur = await whatsapp.templateStatus(w.token, w.wabaId) || await whatsapp.ensureTemplate(w.token, w.wabaId);
    w.template = { ...cur, checkedAt: new Date().toISOString() };
  } catch (e) {
    w.template = { ...t, checkedAt: new Date().toISOString() };
    if (e instanceof whatsapp.WhatsAppError) lastWaError = e.message; else throw e;
  }
  save(d);
  return w.template;
}

// Sends one alert to every connected phone channel that's switched on. Never throws.
// msg = { text } for Telegram, { headline, details } for WhatsApp (single-line template values).
// Returns true if any channel got it, false if all tried failed, null if no channel was tried.
async function phoneSend(d, msg) {
  if (!d.settings.phone.enabled) return null;
  let tried = false;
  let ok = false;
  if (tgReady(d)) {
    tried = true;
    try {
      await telegram.send(d.telegram.token, d.telegram.chatId, msg.text);
      lastPhoneError = '';
      ok = true;
    } catch (e) { lastPhoneError = e.message; } // fixed, token-free sentences from telegram.js
  }
  if (waReady(d)) {
    tried = true;
    try {
      const t = await refreshTemplate(d);
      if (!t || t.status !== 'APPROVED') {
        lastWaError = t && t.status === 'REJECTED'
          ? `Meta rejected the FetchJob message${t.reason ? ` (${t.reason})` : ''}. Disconnect and connect again to resubmit it.`
          : 'Waiting for Meta to approve the FetchJob message. Alerts start as soon as it is approved.';
      } else {
        await whatsapp.sendAlert(d.whatsapp, msg.headline, msg.details);
        lastWaError = '';
        ok = true;
      }
    } catch (e) { lastWaError = e instanceof whatsapp.WhatsAppError ? e.message : 'Could not send the WhatsApp message.'; }
  }
  return tried ? ok : null;
}

// Sends each prepared resume to your Telegram chat as a PDF file with the job link and a recruiter note.
// (WhatsApp can't carry these files without a paid business template, so they come through Telegram and the app.)
async function sendPreparedToPhone(d, prepared) {
  if (!tgReady(d) || !d.settings.phone.enabled) return;
  for (const p of prepared) {
    if (!p.pdfFile) continue;
    try {
      await telegram.sendDocument(d.telegram.token, d.telegram.chatId, fs.readFileSync(p.pdfFile), p.pdfName || `${p.id}.pdf`, p.caption);
      lastPhoneError = '';
    } catch (e) { lastPhoneError = e.message; }
  }
}

// ---------------------------------------------------------------- called after every feed refresh
const brief = (j, profile) => {
  let match = null;
  try { const q = profile ? quickMatch(j, profile) : null; if (q) match = q.pct; } catch { /* no match info */ }
  const pick = topPick(j, match, profile).topPick;
  return { id: j.id, title: j.title, company: j.company, location: j.location, experience: j.experience, source: j.source, region: j.region, link: j.link, match, topPick: pick };
};

async function onFeedUpdate({ newJobs, firstRun, manual, gapMinutes = 0, profile }) {
  await resolvePhoneChat();
  const d = load();
  const s = d.settings;
  if (firstRun) return; // the first collection is a baseline, not "new"

  // You pressed Refresh: you're looking at the page, so every new job goes to the bell list
  // (shown as an in-page pop-up), without a Windows notification or phone message or quiet-hours delay.
  if (manual) {
    if (!newJobs.length) return;
    d.history.unshift({ at: new Date().toISOString(), count: newJobs.length, shown: false, manual: true, jobs: newJobs.slice(0, 20).map((j) => brief(j, profile)) });
    d.history = d.history.slice(0, 50);
    save(d);
    return;
  }

  if (!s.enabled) return;
  const fresh = newJobs.filter((j) => matches(j, s)).map((j) => brief(j, profile));
  if (!fresh.length && !d.pending.length) return;

  if (inQuietHours(s.quiet)) {
    // Hold them and announce together after quiet hours end.
    const ids = new Set(d.pending.map((j) => j.id));
    d.pending.push(...fresh.filter((j) => !ids.has(j.id)));
    save(d);
    return;
  }
  const jobs = [...d.pending, ...fresh.filter((j) => !d.pending.some((p) => p.id === j.id))];
  d.pending = [];
  if (!jobs.length) { save(d); return; }
  const { title, lines, away } = describe(jobs, gapMinutes);
  const shown = s.windows ? await showToast({ title, lines, url: `http://127.0.0.1:${PORT}/?tab=jobs`, sound: s.sound }) : false;
  // Phone: only jobs at or above your minimum match (a job with no match % always passes), best first.
  // Top picks (fresh, 60%+ match, experience fits) come first and are marked "APPLY NOW".
  const forPhone = jobs.filter((j) => typeof j.match !== 'number' || j.match >= s.phone.minMatch)
    .sort((a, b) => (b.topPick ? 1 : 0) - (a.topPick ? 1 : 0) || (b.match ?? -1) - (a.match ?? -1));
  // Auto-prepare: top picks get a tracker entry, a resume tailored to their job description (PDF), an email and notes.
  // It never applies for you. Needs no phone: the files are in My Applications either way.
  let prepared = [];
  if (s.autoPrepare.enabled) {
    const picks = jobs.filter((j) => j.topPick).sort((a, b) => (b.match ?? -1) - (a.match ?? -1));
    if (picks.length) {
      try { prepared = await require('./prepare').prepareTopPicks(picks, s.autoPrepare.perDay); } catch (e) { console.error(`Auto-prepare failed: ${e.message}`); }
    }
  }
  let phone = null;
  if ((tgReady(d) || waReady(d)) && s.phone.enabled && forPhone.length) {
    const picks = forPhone.filter((j) => j.topPick).length;
    const base = away ? title : `${forPhone.length} new job${forPhone.length > 1 ? 's' : ''} matching your resume`;
    const ptitle = picks ? `${base} (${picks} to apply now)` : base;
    const footer = prepared.length
      ? `${prepared.length} tailored resume${prepared.length > 1 ? 's are' : ' is'} ready (sent as PDF below, and saved in My Applications). Open the job, upload the PDF, submit, then mark it Applied.`
      : (picks ? 'APPLY NOW = posted in the last 12 hours, 60%+ match, experience fits. Apply to these first.' : 'Open Job Agent on your PC to apply.');
    phone = await phoneSend(d, {
      text: telegram.formatJobs(ptitle, forPhone, footer),
      headline: ptitle, details: whatsapp.formatJobs(forPhone),
    });
  }
  if (prepared.length) await sendPreparedToPhone(d, prepared);
  d.history.unshift({ at: new Date().toISOString(), count: jobs.length, shown, phone, catchUp: away, prepared: prepared.map((p) => p.id), jobs: jobs.slice(0, 20) });
  d.history = d.history.slice(0, 50);
  save(d);
}

// ---------------------------------------------------------------- system alerts (Job Agent itself has a problem)
// One alert per problem (re-sent after cooldownHours while it lasts). clearSystemAlert sends a short "all good" note.
async function sendSystemAlert(key, title, lines, cooldownHours = 12) {
  const d = load();
  if (!d.settings.enabled) return false;
  const last = d.alerts[key];
  if (last && last.active && Date.now() - new Date(last.at) < cooldownHours * 3600e3) return false;
  d.alerts[key] = { at: new Date().toISOString(), active: true };
  save(d); // mark first, so two checks can never send it twice
  const toast = d.settings.windows ? await showToast({ title, lines, url: `http://127.0.0.1:${PORT}/?tab=jobs`, sound: d.settings.sound }) : false;
  const phone = await phoneSend(d, { text: [title, ...lines].join('\n'), headline: title, details: lines.join(' ') });
  return toast || !!phone;
}

async function clearSystemAlert(key, title, lines = []) {
  const d = load();
  const a = d.alerts[key];
  if (!a || !a.active) return false;
  d.alerts[key] = { at: a.at, active: false };
  save(d);
  if (!title || !d.settings.enabled) return true;
  if (d.settings.windows) await showToast({ title, lines, url: `http://127.0.0.1:${PORT}/?tab=jobs`, sound: false });
  await phoneSend(d, { text: [title, ...lines].join('\n'), headline: title, details: lines.join(' ') || 'All good.' });
  return true;
}

// ---------------------------------------------------------------- phone setup (Telegram)
async function connectPhone(token) {
  const d = load();
  const useToken = String(token || '').trim() || (d.telegram && d.telegram.token) || '';
  let r;
  try { r = await telegram.connect(useToken); } catch (e) {
    if (e instanceof telegram.TelegramError) throw new NotifyError(e.message, 400); // friendly, token-free message
    throw e;
  }
  d.telegram = { token: r.token, chatId: r.chatId, botName: r.botName, chatName: r.chatName };
  save(d);
  lastPhoneError = '';
  return getState();
}

// Token saved but no chat linked yet (you hadn't pressed Start when you clicked Connect): look again.
// Called before sending and every few minutes, so pressing Start in Telegram is enough.
async function resolvePhoneChat() {
  const d = load();
  const t = d.telegram;
  if (!t || !t.token || t.chatId) return false;
  try {
    const r = await telegram.connect(t.token);
    if (!r.chatId) return false;
    d.telegram = { token: r.token, chatId: r.chatId, botName: r.botName, chatName: r.chatName };
    save(d);
    lastPhoneError = '';
    await telegram.send(r.token, r.chatId, 'Job Agent is connected. New jobs matching your resume will be sent to this chat.').catch(() => {});
    return true;
  } catch { return false; }
}

async function sendPhoneTest() {
  const d = load();
  if (!d.telegram || !d.telegram.chatId) throw new NotifyError('Connect Telegram first.');
  try {
    await telegram.send(d.telegram.token, d.telegram.chatId, 'Job Agent is connected. New jobs matching your resume will be sent to this chat.');
    lastPhoneError = '';
    return { ok: true };
  } catch (e) {
    lastPhoneError = e.message;
    throw new NotifyError(e.message, 502);
  }
}

function disconnectPhone() {
  const d = load();
  d.telegram = null;
  save(d);
  lastPhoneError = '';
  return getState();
}

// ---------------------------------------------------------------- WhatsApp setup (FetchJob)
// Empty fields reuse what's saved, so "Check approval" only needs a click.
async function connectWhatsApp(input = {}) {
  const d = load();
  const w = d.whatsapp || {};
  const pick = (k) => String(input[k] || '').trim() || w[k] || '';
  let r;
  try {
    r = await whatsapp.connect({ token: pick('token'), phoneNumberId: pick('phoneNumberId'), wabaId: pick('wabaId'), to: String(input.to || '').trim() || (w.to ? `+${w.to}` : '') });
  } catch (e) {
    if (e instanceof whatsapp.WhatsAppError) throw new NotifyError(e.message, 400); // friendly, token-free message
    throw e;
  }
  d.whatsapp = r;
  save(d);
  lastWaError = '';
  return getState();
}

async function sendWhatsAppTest() {
  const d = load();
  if (!waReady(d)) throw new NotifyError('Connect WhatsApp first.');
  try {
    const t = await refreshTemplate(d, true);
    if (t && t.status === 'APPROVED') {
      await whatsapp.sendAlert(d.whatsapp, 'Job Agent is connected', 'New jobs matching your resume will be sent to this chat.');
      lastWaError = '';
      return { ok: true, hello: false, templateStatus: t.status };
    }
    // Still in review: Meta's built-in sample proves the token, IDs and your number work.
    await whatsapp.sendHello(d.whatsapp);
    return { ok: true, hello: true, templateStatus: t ? t.status : 'PENDING' };
  } catch (e) {
    if (!(e instanceof whatsapp.WhatsAppError)) throw e;
    lastWaError = e.message;
    throw new NotifyError(e.message, 502);
  }
}

function disconnectWhatsApp() {
  const d = load();
  d.whatsapp = null;
  save(d);
  lastWaError = '';
  return getState();
}

async function sendTest() {
  const s = load().settings;
  const ok = await showToast({
    title: 'Job Agent notifications are on',
    lines: ['You will be notified here when new jobs matching your filters are posted.', 'Click to open Job Agent'],
    url: `http://127.0.0.1:${PORT}/?tab=jobs`, sound: s.sound,
  });
  if (!ok) throw new NotifyError('Windows could not show the notification. Check Settings > System > Notifications is on, and Focus assist / Do not disturb is off.', 500);
  return { ok: true };
}

// ---------------------------------------------------------------- start with Windows (Startup folder)
function startupInstalled() {
  try { return fs.existsSync(STARTUP_FILE) || fs.existsSync(OLD_STARTUP_FILE); } catch { return false; }
}
// A VBScript that starts the server with no window at all (runs in the background, your Windows user only).
function backgroundLauncher() {
  const q = (s) => s.replace(/"/g, '""');
  return [
    "' Starts Job Agent in the background (no window). Stop it with \"Stop Job Agent.bat\".",
    'Set sh = CreateObject("WScript.Shell")',
    `sh.CurrentDirectory = "${q(P.root)}"`,
    // Output goes to background.log (there is no window to show errors).
    `sh.Run "cmd /c """"${q(process.execPath)}"" server.js --no-open >> background.log 2>&1""", 0, False`,
    '',
  ].join('\r\n');
}
function setStartup(enabled) {
  if (process.platform !== 'win32') throw new NotifyError('Only supported on Windows');
  if (fs.existsSync(OLD_STARTUP_FILE)) fs.rmSync(OLD_STARTUP_FILE);
  if (!enabled) { if (fs.existsSync(STARTUP_FILE)) fs.rmSync(STARTUP_FILE); return { startup: false }; }
  if (!fs.existsSync(STARTUP_DIR)) throw new NotifyError('Windows Startup folder not found', 500);
  fs.writeFileSync(STARTUP_FILE, backgroundLauncher());
  return { startup: true };
}

// ---------------------------------------------------------------- API helpers
function getState() {
  const d = load();
  const unread = d.history.filter((h) => !d.lastReadAt || h.at > d.lastReadAt).reduce((n, h) => n + h.count, 0);
  // Location choices = your preferred regions, then your preferred locations within them.
  const pref = LOC.preferredLocations(require('./util').loadProfile());
  const options = [
    ...LOC.regionsOf(pref).map((g) => ({ value: `region:${g}`, label: `${g} - all`, group: g })),
    ...pref.map((k) => ({ value: k, label: LOC.BY_KEY[k].label, group: LOC.BY_KEY[k].group })),
  ];
  // The bot token is never sent to the browser.
  const t = d.telegram;
  const phone = { tokenSaved: !!(t && t.token), connected: !!(t && t.chatId), botName: t ? t.botName : '', chatName: t ? t.chatName : '', error: lastPhoneError, minMatches: MIN_MATCHES };
  // WhatsApp: the access token is never sent to the browser. The IDs and your own number are not secret.
  const w = d.whatsapp;
  const wa = w ? {
    connected: waReady(d), to: w.to ? `+${w.to}` : '', fromNumber: w.fromNumber || '', fromName: w.fromName || '',
    phoneNumberId: w.phoneNumberId || '', wabaId: w.wabaId || '',
    templateStatus: (w.template && w.template.status) || 'PENDING', templateReason: (w.template && w.template.reason) || '', error: lastWaError,
  } : { connected: false, error: lastWaError };
  return { settings: d.settings, history: d.history.slice(0, 30), pending: d.pending.length, unread, quietNow: inQuietHours(d.settings.quiet), startup: startupInstalled(), intervals: INTERVALS, locationOptions: options, phone, whatsapp: wa };
}
function updateSettings(input) {
  const d = load();
  d.settings = cleanSettings(input || {}, d.settings);
  save(d);
  return getState();
}
function markRead() {
  const d = load();
  d.lastReadAt = new Date().toISOString();
  save(d);
  return { ok: true };
}
function intervalMinutes() { return load().settings.intervalMinutes; }
// During quiet hours alerts are held until morning anyway, so background checks slow to every 2 hours.
// Fewer requests at night means LinkedIn and Naukri are far less likely to ask Job Agent to slow down.
function scheduleMinutes() {
  const s = load().settings;
  return s.quiet && s.quiet.enabled && inQuietHours(s.quiet) ? Math.max(120, s.intervalMinutes) : s.intervalMinutes;
}

module.exports = {
  onFeedUpdate, sendTest, setStartup, getState, updateSettings, markRead, intervalMinutes, scheduleMinutes, NotifyError,
  sendSystemAlert, clearSystemAlert, connectPhone, sendPhoneTest, disconnectPhone,
  connectWhatsApp, sendWhatsAppTest, disconnectWhatsApp, resolvePhoneChat,
  _test: { matches, inQuietHours, describe, brief },
};
