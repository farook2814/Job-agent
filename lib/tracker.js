'use strict';
// Application tracker stored as tracker.csv (opens directly in Excel / Google Sheets).
const fs = require('fs');
const { P, normalizeLink } = require('./util');

const COLUMNS = [
  'ID', 'Company', 'Job Title', 'Location', 'Region', 'Experience Required', 'Salary Range',
  'Required Skills', 'Missing Skills', 'Match Score', 'Verdict', 'Application Link', 'Source',
  'Posted', 'Recruiter Contact', 'Application Date', 'Status', 'Last Updated', 'Notes', 'Folder', 'Dedup Key',
];

const STATUSES = ['Ready', 'Applied', 'Shortlisted', 'Interview', 'Offer', 'Rejected', 'Withdrawn', 'Skipped', 'Excluded'];

function csvEscape(v) {
  const s = String(v ?? '');
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function parseCsv(text) {
  const rows = [];
  let row = [], field = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') q = false;
      else field += c;
    } else if (c === '"') q = true;
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field); rows.push(row); row = []; field = '';
    } else field += c;
  }
  if (field || row.length) { row.push(field); rows.push(row); }
  return rows.filter((r) => r.some((x) => x !== ''));
}

function load() {
  if (!fs.existsSync(P.tracker)) return [];
  const rows = parseCsv(fs.readFileSync(P.tracker, 'utf8').replace(/^\uFEFF/, ''));
  if (!rows.length) return [];
  const head = rows[0];
  return rows.slice(1).map((r) => Object.fromEntries(COLUMNS.map((c) => [c, r[head.indexOf(c)] ?? ''])));
}

function save(records) {
  const text = '\uFEFF' + [COLUMNS.join(','), ...records.map((r) => COLUMNS.map((c) => csvEscape(r[c])).join(','))].join('\r\n') + '\r\n';
  try {
    fs.writeFileSync(P.tracker, text, 'utf8');
  } catch (e) {
    if (e.code === 'EBUSY' || e.code === 'EPERM') throw new Error('tracker.csv is locked. Close it in Excel and run the command again.');
    throw e;
  }
}

function dedupKey(job) {
  const link = normalizeLink(job.link);
  if (link) return link;
  const n = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  return `${n(job.company)}|${n(job.title)}|${n(job.location)}`;
}

// Same link, or same company + title + location, counts as a duplicate.
function findDuplicate(records, job) {
  const key = dedupKey(job);
  const n = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  const ctl = `${n(job.company)}|${n(job.title)}|${n(job.location)}`;
  return records.find((r) => r['Dedup Key'] === key || `${n(r.Company)}|${n(r['Job Title'])}|${n(r.Location)}` === ctl);
}

function nextId(records) {
  const max = records.reduce((m, r) => Math.max(m, parseInt(String(r.ID).replace(/\D/g, ''), 10) || 0), 0);
  return `J${String(max + 1).padStart(3, '0')}`;
}

function find(records, id) {
  return records.find((r) => r.ID.toLowerCase() === String(id).toLowerCase());
}

module.exports = { COLUMNS, STATUSES, load, save, dedupKey, findDuplicate, nextId, find };
