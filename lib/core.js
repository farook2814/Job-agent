'use strict';
// Shared application logic used by both the web app (server.js) and the CLI (agent.js).
const fs = require('fs');
const path = require('path');
const { P, ensureDirs, loadProfile, profilePlaceholders, slugify, today } = require('./util');
const { parseJobFile, cleanJob, validateJob } = require('./parse');
const { scoreJob } = require('./score');
const docs = require('./documents');
const { buildInterviewPrep } = require('./interview');
const tracker = require('./tracker');
const { buildSearchPage } = require('./search');
const outreach = require('./outreach');
const resumepdf = require('./resumepdf');

const AUTO_STATUSES = ['Ready', 'Skipped', 'Excluded'];
const APPLIED_OR_LATER = ['Applied', 'Shortlisted', 'Interview', 'Offer', 'Rejected', 'Withdrawn'];

class AppError extends Error {
  constructor(message, status = 400, extra = {}) { super(message); this.status = status; Object.assign(this, extra); }
}

const jobDir = (rec) => path.join(P.jobsOut, rec.Folder);

function requireJob(records, id) {
  const rec = id && tracker.find(records, id);
  if (!rec) throw new AppError(`Job "${id || ''}" not found`, 404);
  return rec;
}

function readJobJson(rec) {
  const jf = path.join(jobDir(rec), 'job.json');
  if (!fs.existsSync(jf)) throw new AppError(`Saved job data for ${rec.ID} is missing`, 404);
  return JSON.parse(fs.readFileSync(jf, 'utf8')).job;
}

function writeDocs(profile, job, analysis, id, folder) {
  const dir = path.join(P.jobsOut, folder);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'job.json'), JSON.stringify({ id, job }, null, 2));
  fs.writeFileSync(path.join(dir, 'analysis.md'), docs.buildAnalysis(profile, job, analysis, id));
  if (analysis.status !== 'Excluded') {
    const model = docs.buildResumeModel(profile, job, analysis);
    fs.writeFileSync(path.join(dir, 'resume.html'), docs.renderResumeHtml(model, job));
    fs.writeFileSync(path.join(dir, 'resume.txt'), docs.renderResumeText(model));
    fs.writeFileSync(path.join(dir, 'email.txt'), docs.buildEmail(profile, job, analysis));
  }
  return dir;
}

function recordFields(job, a) {
  const s = a.skills;
  return {
    Company: job.company,
    'Job Title': job.title,
    Location: job.location || 'Not stated',
    Region: a.region,
    'Experience Required': job.experience || (a.experience ? a.experience.text : 'Not stated'),
    'Salary Range': job.salary || (a.salary ? a.salary.text : 'Not disclosed'),
    'Required Skills': s.items.filter((i) => i.weight >= 1).map((i) => i.label).join('; '),
    'Missing Skills': [...s.missingMust.map((i) => `${i.label} (must)`), ...s.missingOther.filter((i) => !i.altCovered).map((i) => i.label)].join('; '),
    'Match Score': String(a.total),
    Verdict: a.verdict,
    'Application Link': job.link,
    Source: job.source,
    Posted: job.posted,
    'Recruiter Contact': job.recruiter,
    'Dedup Key': tracker.dedupKey(job),
  };
}

// Compact analysis for the UI.
function summarize(a) {
  const s = a.skills;
  const pick = (arr) => arr.map((i) => ({ label: i.label, must: i.weight >= 2, nice: i.weight < 1, covered: i.altCovered }));
  return {
    total: a.total, verdict: a.verdict, status: a.status, reasons: a.reasons, flags: a.flags, region: a.region,
    experience: a.experience ? a.experience.text : null, salary: a.salary ? a.salary.text : null,
    breakdown: a.breakdown,
    keywordsMatched: (a.keywords && a.keywords.matched) || [],
    keywordsTotal: (a.keywords && a.keywords.total) || 0,
    matched: pick(s.strong), working: pick(s.working), missingMust: pick(s.missingMust), missingOther: pick(s.missingOther),
  };
}

// Score a job without saving it ("Check match").
function previewJob(input) {
  const job = cleanJob(input);
  const errors = validateJob(job);
  if (errors.length) throw new AppError(errors.join('. '), 400, { errors });
  const records = tracker.load();
  const dup = tracker.findDuplicate(records, job);
  return { analysis: summarize(scoreJob(job, loadProfile())), duplicate: dup ? { id: dup.ID, status: dup.Status } : null };
}

// Validate, de-duplicate, score, generate documents and add to tracker.
function addJob(input, records = tracker.load(), { save = true } = {}) {
  const job = cleanJob(input);
  const errors = validateJob(job);
  if (errors.length) throw new AppError(errors.join('. '), 400, { errors });
  const dup = tracker.findDuplicate(records, job);
  if (dup) throw new AppError(`Duplicate: already tracked as ${dup.ID} (${dup.Company} - ${dup['Job Title']}, status ${dup.Status})`, 409, { duplicateId: dup.ID });

  const profile = loadProfile();
  const id = tracker.nextId(records);
  const a = scoreJob(job, profile);
  const folder = `${id}-${slugify(job.company, 25)}-${slugify(job.title, 35)}`;
  writeDocs(profile, job, a, id, folder);
  const record = {
    ID: id, ...recordFields(job, a), 'Application Date': '', Status: a.status,
    'Last Updated': today(), Notes: a.reasons.join('; '), Folder: folder,
  };
  records.push(record);
  if (save) tracker.save(records);
  return { record, analysis: summarize(a) };
}

// Process text files dropped into jobs/inbox (CLI workflow).
function processInbox() {
  const records = tracker.load();
  const results = [];
  for (const f of fs.readdirSync(P.inbox).filter((x) => x.toLowerCase().endsWith('.txt'))) {
    const full = path.join(P.inbox, f);
    const { job } = parseJobFile(fs.readFileSync(full, 'utf8'));
    try {
      const { record, analysis } = addJob(job, records, { save: false });
      fs.renameSync(full, path.join(P.processed, `${record.ID}-${f}`));
      results.push({ file: f, ok: true, record, analysis });
    } catch (e) {
      if (e.duplicateId) fs.renameSync(full, path.join(P.processed, `duplicate-of-${e.duplicateId}-${f}`));
      results.push({ file: f, ok: false, error: e.message, duplicate: !!e.duplicateId });
    }
  }
  tracker.save(records);
  return results;
}

// Re-score every tracked job and regenerate documents (after a profile change).
function rebuildAll() {
  const profile = loadProfile();
  const records = tracker.load();
  let count = 0;
  for (const rec of records) {
    let job;
    try { job = readJobJson(rec); } catch { continue; }
    const a = scoreJob(job, profile);
    writeDocs(profile, job, a, rec.ID, rec.Folder);
    Object.assign(rec, recordFields(job, a), { 'Last Updated': today() });
    if (AUTO_STATUSES.includes(rec.Status)) rec.Status = a.status;
    if (fs.existsSync(path.join(jobDir(rec), 'interview-prep.md'))) {
      fs.writeFileSync(path.join(jobDir(rec), 'interview-prep.md'), buildInterviewPrep(profile, job, a, rec.ID));
    }
    count++;
  }
  tracker.save(records);
  return count;
}

function generatePrep(id) {
  const records = tracker.load();
  const rec = requireJob(records, id);
  const job = readJobJson(rec);
  const profile = loadProfile();
  const md = buildInterviewPrep(profile, job, scoreJob(job, profile), rec.ID);
  const file = path.join(jobDir(rec), 'interview-prep.md');
  fs.writeFileSync(file, md);
  return { file, markdown: md };
}

function setStatus(id, statusArg, note) {
  const records = tracker.load();
  const rec = requireJob(records, id);
  const status = tracker.STATUSES.find((s) => s.toLowerCase() === String(statusArg || '').toLowerCase());
  if (!status) throw new AppError(`Unknown status "${statusArg}". Use one of: ${tracker.STATUSES.join(', ')}`);
  rec.Status = status;
  rec['Last Updated'] = today();
  if (APPLIED_OR_LATER.includes(status) && status !== 'Withdrawn' && !rec['Application Date']) rec['Application Date'] = today();
  if (note) rec.Notes = [rec.Notes, `${today()}: ${String(note).slice(0, 500)}`].filter(Boolean).join(' | ');
  tracker.save(records);
  const prep = ['Shortlisted', 'Interview'].includes(status) ? generatePrep(rec.ID) : null;
  return { record: rec, prep };
}

// Checks whether applying is allowed, then marks the job Applied.
function markApplied(id, force = false) {
  const records = tracker.load();
  const rec = requireJob(records, id);
  if (APPLIED_OR_LATER.includes(rec.Status) && !force) {
    throw new AppError(`Already ${rec.Status} (applied ${rec['Application Date'] || 'date unknown'}). Duplicate application prevented.`, 409, { canForce: true });
  }
  if (['Excluded', 'Skipped'].includes(rec.Status) && !force) {
    throw new AppError(`${rec.ID} is ${rec.Status}: ${rec.Verdict}${rec.Notes ? ` (${rec.Notes})` : ''}.`, 409, { canForce: true });
  }
  const ph = profilePlaceholders(loadProfile());
  if (ph.length && !force) {
    throw new AppError(`Your profile still has ${ph.length} placeholder(s) (${ph.slice(0, 4).join(', ')}). Fill them in on the Profile tab first so your resume has real contact details.`, 409, { canForce: true });
  }
  rec.Status = 'Applied';
  rec['Application Date'] = today();
  rec['Last Updated'] = today();
  tracker.save(records);
  let extra = {};
  try { const profile = loadProfile(); extra = { outreach: outreachFor(rec, summarize(scoreJob(readJobJson(rec), profile)), profile) }; } catch { /* job.json missing: dialog works without it */ }
  return { record: rec, email: readOptional(path.join(jobDir(rec), 'email.txt')), ...extra };
}

function deleteJob(id) {
  const records = tracker.load();
  const rec = requireJob(records, id);
  tracker.save(records.filter((r) => r !== rec));
  const dir = jobDir(rec);
  // Only ever remove a folder inside output/jobs.
  if (rec.Folder && path.dirname(dir) === P.jobsOut && fs.existsSync(dir)) fs.rmSync(dir, { recursive: true, force: true });
  return { id: rec.ID };
}

function readOptional(file) {
  return fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : '';
}

// Tailoring summary, LinkedIn notes and follow-up state for one tracked job.
function outreachFor(rec, summary, profile = loadProfile()) {
  return { tailoring: outreach.tailoring(summary), notes: outreach.notes(profile, rec, summary), followUp: outreach.followUpState(rec) };
}

function getJobDetails(id) {
  const records = tracker.load();
  const rec = requireJob(records, id);
  const job = readJobJson(rec);
  const dir = jobDir(rec);
  const profile = loadProfile();
  const analysis = summarize(scoreJob(job, profile));
  return {
    record: rec,
    job,
    analysis,
    outreach: outreachFor(rec, analysis, profile),
    analysisMd: readOptional(path.join(dir, 'analysis.md')),
    email: readOptional(path.join(dir, 'email.txt')),
    resumeText: readOptional(path.join(dir, 'resume.txt')),
    hasResume: fs.existsSync(path.join(dir, 'resume.html')),
    prep: readOptional(path.join(dir, 'interview-prep.md')),
  };
}

// The tailored resume as a PDF (saved as resume.pdf in the job's folder). Rebuilt when the resume changed since.
async function ensureResumePdf(id) {
  const rec = requireJob(tracker.load(), id);
  const dir = jobDir(rec);
  const html = path.join(dir, 'resume.html');
  if (!fs.existsSync(html)) throw new AppError('No resume was generated for this job', 404);
  const pdf = path.join(dir, 'resume.pdf');
  if (fs.existsSync(pdf) && fs.statSync(pdf).mtimeMs >= fs.statSync(html).mtimeMs && resumepdf.isPdf(pdf)) return pdf;
  try { return await resumepdf.render(html, pdf); } catch (e) { throw new AppError(e.message, 500); }
}

// "Name - Resume - Company.pdf" with characters that are safe in a file name.
function resumePdfName(id) {
  const rec = requireJob(tracker.load(), id);
  const name = (loadProfile().contact || {}).name || 'Resume';
  return `${name} - Resume - ${rec.Company}`.replace(/[^\w .()&-]+/g, '').replace(/\s+/g, ' ').trim().slice(0, 90) + '.pdf';
}

function resumeHtmlPath(id) {
  const rec = requireJob(tracker.load(), id);
  const file = path.join(jobDir(rec), 'resume.html');
  if (!fs.existsSync(file)) throw new AppError('No resume for this job (it was excluded)', 404);
  return file;
}

function writeSearchPage() {
  const out = path.join(P.output, 'search-links.html');
  fs.writeFileSync(out, buildSearchPage(loadProfile()));
  return out;
}

function saveProfile(profile) {
  if (!profile || typeof profile !== 'object' || !profile.contact || !profile.skills || !Array.isArray(profile.experience)) {
    throw new AppError('Invalid profile data');
  }
  // Tag every experience bullet with the skills it mentions, so bullets are ranked per job.
  const { detectSkills } = require('./resumeparse');
  for (const e of profile.experience) {
    e.bullets = (e.bullets || []).filter((b) => b && String(b.text || '').trim()).map((b) => ({
      text: String(b.text).trim(),
      tags: [...new Set([...(Array.isArray(b.tags) ? b.tags : []), ...detectSkills(b.text).map((s) => s.key)])],
    }));
  }
  fs.writeFileSync(P.profile, JSON.stringify(profile, null, 2) + '\n');
}

// Proposed profile values extracted from resume text (shown for review, never saved automatically).
function parseResumeForProfile(text) {
  if (String(text || '').trim().length < 50) throw new AppError('Add your resume text first (upload a DOCX/TXT or paste the text)');
  return require('./resumeparse').parseResume(text, loadProfile());
}

// ---------------------------------------------------------------- Your own resume file
const RESUME_TYPES = {
  '.pdf': { mime: 'application/pdf', magic: (b) => b.subarray(0, 5).toString('latin1') === '%PDF-' },
  '.docx': { mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', magic: (b) => b.length > 4 && b.readUInt32LE(0) === 0x04034b50 },
  '.txt': { mime: 'text/plain; charset=utf-8', magic: () => true },
};
const MAX_RESUME_BYTES = 5 * 1024 * 1024;

function saveResumeFile({ name, data } = {}) {
  const base = path.basename(String(name || '')).replace(/[^\w .()-]/g, '_').slice(0, 120);
  const ext = path.extname(base).toLowerCase();
  const type = RESUME_TYPES[ext];
  if (!type) throw new AppError('Upload a .pdf, .docx or .txt file (save .doc files as .docx first)');
  const buf = Buffer.from(String(data || ''), 'base64');
  if (!buf.length) throw new AppError('The file is empty');
  if (buf.length > MAX_RESUME_BYTES) throw new AppError('File is larger than 5 MB');
  if (!type.magic(buf)) throw new AppError(`This doesn't look like a real ${ext} file`);

  let text = '';
  let note = '';
  if (ext === '.docx') {
    try { text = require('./docx').extractDocxText(buf); } catch (e) { note = `Saved, but text could not be read (${e.message}). Paste it in manually.`; }
  } else if (ext === '.txt') text = buf.toString('utf8').replace(/^\uFEFF/, '');
  else {
    try { text = require('./pdf').extractPdfText(buf); } catch (e) { note = `PDF saved, but its text could not be read (${e.message}). Open it, press Ctrl+A then Ctrl+C, and paste the text below.`; }
  }

  fs.mkdirSync(P.resumeDir, { recursive: true });
  for (const f of fs.readdirSync(P.resumeDir)) if (/^original\./.test(f)) fs.rmSync(path.join(P.resumeDir, f));
  fs.writeFileSync(path.join(P.resumeDir, `original${ext}`), buf);

  const profile = loadProfile();
  profile.resumeFile = { name: base, file: `original${ext}`, size: buf.length, uploaded: today() };
  if (text) profile.resumeText = text.slice(0, 100000);
  saveProfile(profile);
  // A new resume replaces what the profile knows about you, so matching follows the resume you actually send.
  const applied = text ? applyResumeToProfile(text) : null;
  return { resumeFile: profile.resumeFile, text, note, applied };
}

// ---------------------------------------------------------------- resume -> profile (automatic)
const BACKUP = () => path.join(P.resumeDir, 'profile-before-resume.json');

function setPath(o, p, v) {
  const ks = p.split('.');
  let c = o;
  ks.slice(0, -1).forEach((k, i) => { if (c[k] == null) c[k] = /^\d+$/.test(ks[i + 1]) ? [] : {}; c = c[k]; });
  c[ks[ks.length - 1]] = v;
}
const getPath = (o, p) => p.split('.').reduce((v, k) => (v == null ? v : v[k]), o);

// Fills the profile from the resume. Only details found on the resume are changed;
// notice period, salary, job titles and locations are never touched. A backup allows Undo.
function applyResumeToProfile(text = loadProfile().resumeText) {
  if (String(text || '').trim().length < 50) throw new AppError('No resume text to read. Upload your resume first.');
  const { SKILLS } = require('./skills');
  const profile = loadProfile();
  const parsed = require('./resumeparse').parseResume(text, profile);
  const backupEdu = JSON.parse(JSON.stringify(profile.education || []));
  fs.mkdirSync(P.resumeDir, { recursive: true });
  fs.writeFileSync(BACKUP(), JSON.stringify(profile, null, 2));

  const changes = [];
  // A resume for a different person: contact details it doesn't contain must not be carried over
  // (otherwise applications would go out with someone else's email or phone).
  const newName = (parsed.fields.find((f) => f.path === 'contact.name') || {}).value;
  const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z]/g, '');
  // Also catches leftovers: an email / LinkedIn that shares nothing with the resume's name and isn't on the resume.
  const nameParts = String(newName || profile.contact.name || '').toLowerCase().split(/[^a-z]+/).filter((w) => w.length >= 3);
  const lowText = String(text).toLowerCase();
  const foreign = (v) => {
    const s = String(v || '').toLowerCase();
    if (!s || lowText.includes(s)) return false;
    const handle = s.replace(/^.*linkedin\.com\/in\//, '').split('@')[0];
    return nameParts.length > 0 && !nameParts.some((p) => handle.includes(p));
  };
  const otherPerson = (newName && profile.contact.name && norm(newName) !== norm(profile.contact.name))
    || foreign(profile.contact.email) || foreign(profile.contact.linkedin);
  if (otherPerson) {
    for (const [k, label] of [['email', 'Email'], ['phone', 'Phone'], ['linkedin', 'LinkedIn'], ['github', 'GitHub']]) {
      if (profile.contact[k] && !parsed.fields.some((f) => f.path === `contact.${k}`)) {
        changes.push({ label: `${label} (not readable on this resume, cleared: please type it in)`, from: profile.contact[k], to: '' });
        profile.contact[k] = '';
      }
    }
  }
  for (const f of parsed.fields) {
    const before = getPath(profile, f.path);
    const val = f.path === 'experienceYears' ? Number(f.value) : f.value;
    if (String(before ?? '').trim() === String(val).trim()) continue;
    setPath(profile, f.path, val);
    changes.push({ label: f.label, from: before ?? '', to: val });
  }
  // "Devices / products tested" and "Highlights line" are no longer used (everything comes from the resume).
  delete profile.domainsTested;
  delete profile.highlights;
  // The resume is the source of truth: everything it covers is replaced completely, so nothing from an
  // earlier resume (old college, certifications, achievements, company) stays behind. Undo restores the previous profile.
  const val = (p) => (parsed.fields.find((f) => f.path === p) || {}).value || '';
  // Another person's resume: the previous person's job details must not stay (role, company, experience length).
  if (otherPerson) {
    for (const [k, label, empty] of [['currentCompany', 'Current company', ''], ['currentRole', 'Current role', ''], ['experienceText', 'Experience (text)', ''], ['experienceYears', 'Experience (years)', 0]]) {
      if (!val(k) && profile[k]) { changes.push({ label: `${label} (not readable on this resume, cleared)`, from: profile[k], to: '' }); profile[k] = empty; }
    }
  }
  // Same person: a detail the resume doesn't show (often the graduation year) keeps what you typed.
  // Another person's resume: anything it doesn't show is cleared.
  const prevEdu = (!otherPerson && (backupEdu || [])[0]) || {};
  const edu = { degree: val('education.0.degree'), institution: val('education.0.institution'), year: val('education.0.year') || prevEdu.year || '' };
  if (edu.degree || edu.institution) profile.education = [edu];
  else if (otherPerson) profile.education = [];
  const replaceList = (key, label, list) => {
    const before = (profile[key] || []).join('\n');
    if (before === list.join('\n')) return;
    profile[key] = list;
    changes.push({ label, to: list.length ? `${list.length} from your resume` : 'none on this resume (cleared)' });
  };
  replaceList('achievements', 'Achievements', parsed.achievements);
  replaceList('certifications', 'Certifications', parsed.certifications);
  const e0 = profile.experience[0] || (profile.experience[0] = { bullets: [] });
  e0.company = profile.currentCompany;
  e0.role = profile.currentRole || e0.role;
  e0.location = profile.location || e0.location;
  e0.start = val('experience.0.start') || (otherPerson ? '' : e0.start);
  e0.end = 'Present';
  if (parsed.bullets.length) { e0.bullets = parsed.bullets; changes.push({ label: 'Experience', to: `${parsed.bullets.length} points from your resume` }); }
  else if (otherPerson) e0.bullets = [];
  profile.experience = [e0];

  // Skills follow the resume: on it = Strong (or keep Working if you set that), not on it = None.
  // Safety: only clear skills when the resume was read properly (enough text + a recognised
  // Experience or Skills heading). Otherwise skills are only added, never removed.
  // Skills always follow the resume. Only a resume that is almost unreadable (very little text, e.g. a scanned
  // image PDF) keeps the previous skills, so a failed read can't wipe them.
  const words = String(text).split(/\s+/).filter(Boolean).length;
  const confident = words >= 40;
  const notes = [...parsed.notes];
  if (!confident) notes.push('Very little text could be read from this resume (is it a scanned image?), so your skills were kept. Upload a text PDF or DOCX for best results.');
  const found = new Set(parsed.skills.map((s) => s.key));
  const coreSkills = new Set(parsed.skills.filter((s) => s.core).map((s) => s.key));

  // Career field + job titles to search come from the resume, so non-testing resumes get their own jobs.
  if (parsed.careerFields.length) {
    const before = (profile.careerFields || []).join(',');
    profile.careerFields = parsed.careerFields.map((f) => f.key);
    if (before !== profile.careerFields.join(',')) changes.push({ label: 'Career field', from: require('./fields').fieldLabels({ careerFields: before ? before.split(',') : [] }).join(', '), to: parsed.careerFields.map((f) => f.label).join(', ') });
  }
  if (parsed.suggestedTitles.length) {
    const before = (profile.targetRoles || []).slice(0, 5).join(', ');
    profile.targetRoles = parsed.suggestedTitles;
    if (before !== parsed.suggestedTitles.slice(0, 5).join(', ')) changes.push({ label: 'Job titles to search', from: before, to: parsed.suggestedTitles.join(', ') });
  }
  // The resume's city/country is added to your preferred locations (nothing is removed).
  const LOC = require('./locations');
  const resumeLoc = String(profile.location || '');
  const pref = LOC.preferredLocations(profile);
  const add = LOC.LOCATIONS.filter((l) => l.group !== 'Remote' && LOC.REGEX[l.key].test(resumeLoc) && (l.key === resumeLoc.split(',')[0].trim().toLowerCase() || /anywhere/.test(l.label)) && !pref.includes(l.key));
  if (add.length) {
    profile.preferredLocations = [...pref, ...add.map((l) => l.key)];
    profile.preferredRegions = LOC.regionsOf(profile.preferredLocations);
    changes.push({ label: 'Locations added', to: add.map((l) => l.label).join(', ') });
  }
  if (confident && !found.size && profile.careerFields && profile.careerFields.includes('qa')) notes.push('This resume mentions none of the QA / testing tools Job Agent recognises, so testing jobs will score low with it.');
  const added = [];
  const removed = [];
  for (const s of SKILLS) {
    const cur = profile.skills[s.key] || 'none';
    const next = found.has(s.key) ? (coreSkills.has(s.key) ? 'strong' : 'working') : (confident ? 'none' : cur);
    if (cur === next) continue;
    (next === 'none' ? removed : added).push(s.label);
    profile.skills[s.key] = next;
  }

  // Keywords: replace the ones from the previous resume, keep the ones you typed yourself.
  const oldResumeKw = new Set((profile.resumeKeywords || []).map((k) => k.toLowerCase()));
  // Skills you typed yourself are kept for the same person; a resume for someone else starts clean.
  const own = otherPerson ? [] : (profile.keywords || []).filter((k) => !oldResumeKw.has(String(k).toLowerCase()));
  const kw = [];
  for (const k of [...parsed.keywords, ...own]) if (!kw.some((x) => x.toLowerCase() === String(k).toLowerCase())) kw.push(k);
  profile.keywords = kw;
  profile.resumeKeywords = parsed.keywords;
  profile.resumeAppliedAt = new Date().toISOString();

  saveProfile(profile);
  const rebuilt = rebuildAll();
  return {
    changes, skillsAdded: added, skillsRemoved: removed,
    keywords: parsed.keywords.length, ownKeywords: own.length,
    notes, confident, sectionsFound: parsed.sectionsFound, rebuilt, canUndo: true,
  };
}

// Skill levels used for matching, worked out from your own words (there's no skill-level form to fill in):
// in your Skills list or experience points = Strong, only mentioned elsewhere on your resume = Working, else None.
function deriveSkillLevels(profile) {
  const { SKILLS } = require('./skills');
  const { detectSkills } = require('./resumeparse');
  const listed = [...(profile.keywords || []), ...((profile.experience || []).flatMap((e) => (e.bullets || []).map((b) => b.text)))].join('\n');
  const strong = new Set(detectSkills(listed).map((s) => s.key));
  const elsewhere = new Set(detectSkills(String(profile.resumeText || '')).map((s) => s.key));
  const out = {};
  for (const s of SKILLS) out[s.key] = strong.has(s.key) ? 'strong' : elsewhere.has(s.key) ? 'working' : 'none';
  return out;
}

function undoResumeApply() {
  if (!fs.existsSync(BACKUP())) throw new AppError('Nothing to undo', 404);
  const prev = JSON.parse(fs.readFileSync(BACKUP(), 'utf8'));
  const cur = loadProfile();
  // Keep the current resume file; restore everything else.
  prev.resumeFile = cur.resumeFile;
  prev.resumeText = cur.resumeText;
  saveProfile(prev);
  fs.rmSync(BACKUP());
  return { ok: true, rebuilt: rebuildAll() };
}

// Re-read text from the already-uploaded file and store it in the profile.
function extractStoredResume() {
  const f = resumeFileInfo();
  const buf = fs.readFileSync(f.path);
  const ext = path.extname(f.path).toLowerCase();
  let text;
  try {
    if (ext === '.pdf') text = require('./pdf').extractPdfText(buf);
    else if (ext === '.docx') text = require('./docx').extractDocxText(buf);
    else text = buf.toString('utf8').replace(/^\uFEFF/, '');
  } catch (e) {
    throw new AppError(`Could not read text from ${f.name} (${e.message}). Paste the text in manually.`, 422);
  }
  const profile = loadProfile();
  profile.resumeText = text.slice(0, 100000);
  saveProfile(profile);
  return { text: profile.resumeText };
}

function resumeFileInfo() {
  const rf = loadProfile().resumeFile;
  if (!rf || !rf.file) throw new AppError('No resume uploaded yet', 404);
  const full = path.join(P.resumeDir, path.basename(rf.file));
  if (!fs.existsSync(full)) throw new AppError('Resume file is missing - upload it again', 404);
  return { path: full, name: rf.name, mime: RESUME_TYPES[path.extname(full).toLowerCase()].mime };
}

function deleteResumeFile() {
  const profile = loadProfile();
  if (profile.resumeFile && profile.resumeFile.file) {
    const full = path.join(P.resumeDir, path.basename(profile.resumeFile.file));
    if (fs.existsSync(full)) fs.rmSync(full);
  }
  delete profile.resumeFile;
  delete profile.resumeText;
  saveProfile(profile);
  return { ok: true };
}

// Compares your actual resume text with your profile - honesty and consistency check.
function scanResumeText(text, profile = loadProfile()) {
  const { SKILLS } = require('./skills');
  const t = String(text || '').slice(0, 100000);
  const phone = [...t.matchAll(/\+?\d[\d\s().-]{8,16}\d/g)].map((m) => m[0].trim()).find((p) => p.replace(/\D/g, '').length >= 10) || '';
  const firstLine = t.split('\n').map((l) => l.trim()).find(Boolean) || '';
  const contact = {
    name: /^[A-Za-z][A-Za-z .'-]{2,40}$/.test(firstLine) ? firstLine : '',
    email: (t.match(/[\w.+-]+@[\w-]+\.[\w.-]+\w/) || [''])[0],
    phone,
    linkedin: (t.match(/linkedin\.com\/in\/[\w-]+/i) || [''])[0],
    github: (t.match(/github\.com\/[\w-]+/i) || [''])[0],
  };
  const found = SKILLS.filter((s) => s.patterns.some((p) => p.test(t)));
  const foundKeys = new Set(found.map((s) => s.key));
  const lvl = (k) => profile.skills[k] || 'none';
  return {
    contact,
    words: t.split(/\s+/).filter(Boolean).length,
    found: found.map((s) => ({ key: s.key, label: s.label, level: lvl(s.key) })),
    onResumeNotInProfile: found.filter((s) => lvl(s.key) === 'none').map((s) => ({ key: s.key, label: s.label })),
    inProfileNotOnResume: SKILLS.filter((s) => lvl(s.key) === 'strong' && !foundKeys.has(s.key)).map((s) => ({ key: s.key, label: s.label })),
  };
}

// A general (not job-specific) version of the generated resume.
function baseResumeHtml() {
  const { SKILLS } = require('./skills');
  const profile = loadProfile();
  const working = SKILLS.filter((s) => profile.skills[s.key] === 'working').map((s) => ({ key: s.key, label: s.label }));
  const analysis = { skills: { items: [], strong: [], working, missingMust: [], missingOther: [] } };
  const job = { title: 'General', company: 'General', general: true };
  return docs.renderResumeHtml(docs.buildResumeModel(profile, job, analysis), job);
}

module.exports = {
  applyResumeToProfile, undoResumeApply, deriveSkillLevels,
  saveResumeFile, resumeFileInfo, deleteResumeFile, extractStoredResume, scanResumeText, baseResumeHtml, parseResumeForProfile,
  AppError, ensureDirs, loadProfile, saveProfile, profilePlaceholders,
  previewJob, addJob, processInbox, rebuildAll, generatePrep, setStatus, markApplied, deleteJob,
  getJobDetails, resumeHtmlPath, ensureResumePdf, resumePdfName, writeSearchPage, listJobs: tracker.load, STATUSES: tracker.STATUSES,
  followUpsDue: () => outreach.dueList(tracker.load()), markFollowedUp: (id, done) => { requireJob(tracker.load(), id); return outreach.markFollowedUp(id, done); },
};
