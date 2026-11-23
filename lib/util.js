'use strict';
const fs = require('fs');
const path = require('path');
const { spawn, execFileSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const P = {
  root: ROOT,
  profile: path.join(ROOT, 'profile.json'),
  inbox: path.join(ROOT, 'jobs', 'inbox'),
  processed: path.join(ROOT, 'jobs', 'processed'),
  output: path.join(ROOT, 'output'),
  jobsOut: path.join(ROOT, 'output', 'jobs'),
  tracker: path.join(ROOT, 'tracker.csv'),
  resumeDir: path.join(ROOT, 'resume'),
};

function ensureDirs() {
  for (const d of [P.inbox, P.processed, P.output, P.jobsOut, P.resumeDir]) fs.mkdirSync(d, { recursive: true });
}

// First run on a new computer: start from the blank template (each user has their own profile.json).
function ensureProfile() {
  if (fs.existsSync(P.profile)) return;
  const tpl = path.join(ROOT, 'profile.template.json');
  fs.copyFileSync(tpl, P.profile);
}

function loadProfile() {
  ensureProfile();
  return JSON.parse(fs.readFileSync(P.profile, 'utf8').replace(/^\uFEFF/, ''));
}

// Returns a list of profile fields that still contain placeholders or are required but empty.
function profilePlaceholders(profile) {
  const out = [];
  const c = profile.contact || {};
  for (const k of ['name', 'email', 'phone']) if (!String(c[k] || '').trim()) out.push(`contact.${k}`);
  const walk = (v, p) => {
    if (typeof v === 'string' && /FILL_ME/.test(v)) out.push(p);
    else if (Array.isArray(v)) v.forEach((x, i) => walk(x, `${p}[${i}]`));
    else if (v && typeof v === 'object') {
      for (const k of Object.keys(v)) if (!k.startsWith('_')) walk(v[k], p ? `${p}.${k}` : k);
    }
  };
  walk(profile, '');
  return out;
}

function slugify(s, max = 50) {
  return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, max) || 'job';
}

function today() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// Normalise a job URL for duplicate detection (drop tracking query/hash, trailing slash).
function normalizeLink(url) {
  if (!url) return '';
  try {
    const u = new URL(url.trim());
    return (u.hostname.replace(/^www\./, '') + u.pathname.replace(/\/+$/, '')).toLowerCase();
  } catch {
    return url.trim().toLowerCase();
  }
}

// Open a URL or file with the OS default handler. Arguments are passed without a shell.
function openTarget(target) {
  // Web pages and HTML files (the app, resumes, job links) always open in Chrome when it's installed.
  if (/^https?:\/\//i.test(target) || /\.html?$/i.test(target)) {
    if (require('./browser').openInChrome(target)) return true;
  }
  try {
    if (process.platform === 'win32') spawn('explorer.exe', [target], { detached: true, stdio: 'ignore' }).unref();
    else if (process.platform === 'darwin') spawn('open', [target], { detached: true, stdio: 'ignore' }).unref();
    else spawn('xdg-open', [target], { detached: true, stdio: 'ignore' }).unref();
    return true;
  } catch {
    return false;
  }
}

function copyToClipboard(text) {
  try {
    if (process.platform === 'win32') {
      // Text is passed via stdin, never interpolated into the command.
      execFileSync('powershell.exe', ['-NoProfile', '-Command', '$input | Out-String | Set-Clipboard'], { input: text });
    } else if (process.platform === 'darwin') execFileSync('pbcopy', [], { input: text });
    else execFileSync('xclip', ['-selection', 'clipboard'], { input: text });
    return true;
  } catch {
    return false;
  }
}

module.exports = { P, ensureDirs, loadProfile, profilePlaceholders, slugify, today, escapeHtml, normalizeLink, openTarget, copyToClipboard };
