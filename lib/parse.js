'use strict';
// Parses a job file: "Key: value" header lines, a line of ---, then the full job description.

const HEADER_KEYS = {
  company: 'company', title: 'title', 'job title': 'title', role: 'title',
  location: 'location', experience: 'experience', salary: 'salary', ctc: 'salary',
  link: 'link', url: 'link', 'apply link': 'link', 'application link': 'link',
  source: 'source', portal: 'source', recruiter: 'recruiter', 'recruiter contact': 'recruiter',
  posted: 'posted', 'posted date': 'posted',
};

function parseJobFile(raw) {
  const text = raw.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
  const job = { company: '', title: '', location: '', experience: '', salary: '', link: '', source: '', recruiter: '', posted: '', description: '' };
  const sep = text.search(/^-{3,}\s*$/m);
  const head = sep >= 0 ? text.slice(0, sep) : '';
  const body = sep >= 0 ? text.slice(sep).replace(/^-{3,}\s*\n?/, '') : text;
  for (const line of head.split('\n')) {
    const m = line.match(/^\s*([A-Za-z ]+?)\s*:\s*(.*)$/);
    if (!m) continue;
    const key = HEADER_KEYS[m[1].toLowerCase()];
    if (key) job[key] = m[2].trim();
  }
  job.description = body.trim();
  return { job, errors: validateJob(job) };
}

const JOB_FIELDS = ['company', 'title', 'location', 'experience', 'salary', 'link', 'source', 'recruiter', 'posted', 'description'];

// Normalises a job object from any source (file or web form) and returns validation errors.
function cleanJob(input) {
  const job = {};
  for (const f of JOB_FIELDS) job[f] = String((input && input[f]) ?? '').trim().slice(0, f === 'description' ? 50000 : 500);
  return job;
}

function validateJob(job) {
  const errors = [];
  if (!job.company) errors.push('Company is required');
  if (!job.title) errors.push('Job title is required');
  if ((job.description || '').length < 80) errors.push('Job description is missing or too short - paste the full JD');
  if (job.link && !/^https?:\/\//i.test(job.link)) errors.push('Application link must start with http:// or https://');
  return errors;
}

// Splits a JD into sentence-like chunks. Handles JDs copied from web pages
// where sentences run together ("applications.Minimum 2 years").
function sentences(text) {
  return text
    .split(/\n|[•●▪;]|\.(?=\s|[A-Z])|:(?=[A-Z0-9])/)
    .map((s) => s.trim())
    .filter(Boolean);
}

// Returns { min, max, source } or null. When several ranges exist, the strictest
// (highest minimum) wins, because that is what the recruiter filters on.
function parseExperience(headerValue, description) {
  const re = /(\d+(?:\.\d+)?)\s*(?:\+\s*)?(?:(?:-|–|—|to)\s*(\d+(?:\.\d+)?)\s*\+?\s*)?(?:years?|yrs?)/gi;
  const scan = (txt) => {
    const found = [];
    let m;
    while ((m = re.exec(txt))) {
      const min = parseFloat(m[1]);
      const max = m[2] ? parseFloat(m[2]) : null;
      if (min <= 20 && (max === null || max <= 25)) found.push({ min, max, text: m[0] });
    }
    return found;
  };
  let found = headerValue ? scan(headerValue) : [];
  let source = 'header';
  if (!found.length) { found = scan(description); source = 'description'; }
  if (!found.length) return null;
  const strictest = found.reduce((a, b) => (b.min > a.min ? b : a));
  return { ...strictest, source };
}

// Returns { currency, min, max, unit, text } or null.
// INR is normalised to LPA (lakhs per annum). AED is kept as monthly when stated.
function parseSalary(headerValue, description) {
  let src = headerValue;
  if (!src) {
    src = sentences(description).find((s) => /(lpa|lakhs?|lacs?|₹|inr|aed|dirham|ctc)/i.test(s) && /\d/.test(s)) || '';
  }
  if (!src) return null;
  const t = src.replace(/,/g, '');
  const nums = (t.match(/\d+(?:\.\d+)?/g) || []).map(Number).filter((n) => n > 0);
  if (!nums.length) return null;
  const lo = Math.min(...nums.slice(0, 2));
  const hi = Math.max(...nums.slice(0, 2));
  if (/(aed|dhs?\b|dirham)/i.test(t)) {
    const yearly = /(year|annum|annual|p\.?a\.?\b)/i.test(t);
    return { currency: 'AED', min: yearly ? lo / 12 : lo, max: yearly ? hi / 12 : hi, unit: 'per month', text: src.trim() };
  }
  if (/(lpa|lakhs?|lacs?|\bl\b)/i.test(t)) return { currency: 'INR', min: lo, max: hi, unit: 'LPA', text: src.trim() };
  if (/(₹|inr|rs\.?)/i.test(t) || hi >= 100000) {
    const monthly = /(month|p\.?m\.?\b)/i.test(t);
    const f = monthly ? 12 / 100000 : 1 / 100000;
    return { currency: 'INR', min: +(lo * f).toFixed(1), max: +(hi * f).toFixed(1), unit: 'LPA', text: src.trim() };
  }
  return null;
}

module.exports = { parseJobFile, cleanJob, validateJob, JOB_FIELDS, sentences, parseExperience, parseSalary };
