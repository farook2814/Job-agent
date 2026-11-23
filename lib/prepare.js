'use strict';
// Auto-prepare: when a new TOP PICK job appears (fresh, 60%+ match, experience fits), Job Agent adds it to My Applications,
// writes the resume tailored to that job's description, the application email and the LinkedIn notes, and creates the PDF.
// It does NOT apply and never logs in anywhere: you open the job, upload the PDF, submit, and mark it Applied.
const fs = require('fs');
const path = require('path');
const { P } = require('./util');

const FILE = path.join(P.root, 'prepared.json'); // { ID: { at, day, pdf } }
const PER_DAY = [5, 10, 20];

function load() { try { return JSON.parse(fs.readFileSync(FILE, 'utf8')); } catch { return {}; } }
function save(d) { fs.writeFileSync(FILE, JSON.stringify(d, null, 2)); }
const dayKey = (d = new Date()) => d.toDateString(); // your local calendar day

const preparedToday = (store = load()) => Object.values(store).filter((x) => x && x.day === dayKey()).length;
const isPrepared = (id, store = load()) => !!store[id];

// Telegram caption (max ~1000 chars): the job, the link, what to do, and a recruiter note you can paste.
function caption(rec, brief, notes) {
  const bits = [rec.Location, brief && typeof brief.match === 'number' ? `${brief.match}% match` : '', brief && brief.experience && brief.experience !== 'Not stated' ? brief.experience : ''].filter(Boolean).join(' | ');
  const lines = [
    `APPLY NOW: ${rec['Job Title']} - ${rec.Company}`,
    bits,
    `Job: ${rec['Application Link']}`,
    '',
    'Your resume tailored to this job is attached. Open the job, upload this PDF, submit, then mark it Applied in Job Agent.',
  ];
  if (notes && notes.recruiterNote) lines.push('', 'LinkedIn note for the recruiter:', notes.recruiterNote);
  return lines.filter((l, i, a) => !(l === '' && a[i - 1] === '')).join('\n').slice(0, 1000);
}

// ids: top picks (best first). Returns what was prepared: [{ id, record, pdfFile, pdfName, caption }].
async function prepareTopPicks(briefs, perDay = 10) {
  const core = require('./core');
  const feed = require('./feed');
  const store = load();
  let left = Math.max(0, perDay - preparedToday(store));
  const out = [];
  for (const b of briefs) {
    if (left <= 0) break;
    const j = feed.findFeedJob(b.id);
    if (!j) continue;
    try {
      const input = feed.trackerInput(j);
      const pre = core.previewJob(input);
      if (pre.duplicate) continue; // already in My Applications
      if (['Excluded', 'Skipped'].includes(pre.analysis.status)) continue; // the app itself says don't bother
      const { record } = core.addJob(input);
      let pdfFile = null;
      try { pdfFile = await core.ensureResumePdf(record.ID); } catch (e) { console.error(`PDF for ${record.ID} failed: ${e.message}`); }
      store[record.ID] = { at: new Date().toISOString(), day: dayKey(), pdf: !!pdfFile };
      save(store);
      left--;
      let notes = null;
      try { notes = core.getJobDetails(record.ID).outreach.notes; } catch { /* caption works without it */ }
      out.push({ id: record.ID, record, pdfFile, pdfName: pdfFile ? core.resumePdfName(record.ID) : null, caption: caption(record, b, notes) });
    } catch (e) {
      console.error(`Auto-prepare skipped "${b.title}": ${e.message}`);
    }
  }
  return out;
}

module.exports = { prepareTopPicks, isPrepared, preparedToday, load, caption, PER_DAY };
