'use strict';
// After you apply: what the tailored resume puts first, short LinkedIn notes to reach a person (recruiter or a
// referral), and follow-up reminders 5-7 days later. Everything is built from your own profile; nothing is sent
// automatically. You copy a note and send it yourself.
const fs = require('fs');
const path = require('path');
const { P } = require('./util');

const FILE = path.join(P.root, 'followups.json');
const FOLLOW_UP_DAYS = 5; // remind from day 5 (follow up within 5-7 days)
const FOLLOW_UP_MAX_DAYS = 21; // after 3 weeks with no reply, stop reminding (move on to new applications)
const NOTE_MAX = 200; // LinkedIn connection notes: 200 characters is safe on free accounts (300 on paid)

const enc = encodeURIComponent;
const firstName = (name) => String(name || '').trim().split(/\s+/)[0] || '';
const joinList = (a) => (a.length <= 1 ? a.join('') : `${a.slice(0, -1).join(', ')} and ${a[a.length - 1]}`);
const fit = (s, max = NOTE_MAX) => (s.length <= max ? s : `${s.slice(0, max - 3).replace(/\s+\S*$/, '')}...`);

// What the tailored resume leads with for this job, and which job skills it does not claim.
// summary = core.summarize(scoreJob(...)).
function tailoring(summary) {
  if (!summary) return { first: [], notClaimed: [] };
  const seen = new Set();
  const first = [
    ...(summary.matched || []).filter((s) => !s.nice).map((s) => s.label),
    ...(summary.working || []).filter((s) => !s.nice).map((s) => s.label),
    ...(summary.keywordsMatched || []),
  ].filter((x) => { const k = String(x).toLowerCase().replace(/[^a-z0-9]/g, ''); if (!k || seen.has(k)) return false; seen.add(k); return true; }).slice(0, 8);
  const notClaimed = [...(summary.missingMust || []), ...(summary.missingOther || [])]
    .filter((s) => !s.covered).map((s) => s.label).slice(0, 8);
  return { first, notClaimed };
}

// Short notes you can paste into LinkedIn. Only skills you have (Strong/Working) are mentioned.
function notes(profile, rec, summary) {
  const company = rec.Company || 'your company';
  const title = rec['Job Title'] || 'this role';
  const me = profile.contact || {};
  // Your area of work, not a company's internal title: "Associate Quality Services – QA Automation" -> "QA Automation".
  const rawRole = profile.currentRole || (profile.targetRoles || [])[0] || '';
  const area = String(rawRole).split(/\s+[–—-]\s+/).pop().replace(/\b(senior|sr\.?|junior|jr\.?|associate|lead)\b/gi, '').replace(/\s+/g, ' ').trim();
  const years = profile.experienceText || (profile.experienceYears ? `${profile.experienceYears} years` : '');
  // Short skill names only (long labels like "Test plans, scenarios & test cases" don't fit a note).
  const allSkills = tailoring(summary).first.filter((s) => s.length <= 22 && !/[,&]/.test(s));
  const skills = allSkills.slice(0, 3);
  const name = firstName(me.name);
  const tidy = (s) => s.replace(/\s+/g, ' ').replace(/\s+([.,!)])/g, '$1').trim();
  // Longest version that fits, dropping detail step by step, so a note is never cut off mid-sentence.
  const best = (build) => {
    for (let n = Math.min(3, skills.length); n >= 0; n--) {
      for (const withYears of [true, false]) {
        const s = tidy(build(skills.slice(0, n), withYears));
        if (s.length <= NOTE_MAX) return s;
      }
    }
    return fit(tidy(build([], false)));
  };
  const intro = (sk, withYears) => {
    const exp = [withYears && years && `${years}`, area && `in ${area}`].filter(Boolean).join(' ');
    return [exp && `I have ${exp}`, sk.length && `${exp ? 'working with' : 'I work with'} ${joinList(sk)}`].filter(Boolean).join(', ');
  };
  const recruiterNote = best((sk, y) => { const i = intro(sk, y); return `Hi, I just applied for the ${title} role at ${company}.${i ? ` ${i}.` : ''} Happy to share more. Thanks! ${name}`; });
  const referralNote = best((sk, y) => { const i = intro(sk, y); return `Hi, I'm applying for the ${title} role at ${company}.${i ? ` ${i}.` : ''} Could you refer me, or point me to the hiring manager? Thanks! ${name}`; });
  const followUp = [
    `Subject: Following up: ${title} application`,
    '',
    'Hi,',
    '',
    `I applied for the ${title} role at ${company} on ${rec['Application Date'] || 'recently'} and wanted to check on the status. I'm still very interested${allSkills.length ? `, and my experience with ${joinList(allSkills.slice(0, 4))} fits what the role needs` : ''}.`,
    '',
    `${profile.noticePeriod ? `My notice period is ${profile.noticePeriod}. ` : ''}Happy to share anything else that helps.`,
    '',
    'Best regards,',
    me.name || '',
    [me.phone, me.email].filter(Boolean).join(' | '),
  ].join('\n').trim();

  // LinkedIn people search: recruiters at the company, and people doing your kind of job there (for a referral).
  const field = (title.match(/\b(qa|quality|test\w*|sdet|bi|data|developer|engineer|analyst)\b/i) || [])[0] || '';
  return {
    recruiterNote, referralNote, followUp, noteMax: NOTE_MAX,
    findRecruiter: `https://www.linkedin.com/search/results/people/?keywords=${enc(`${company} recruiter`)}`,
    findReferral: `https://www.linkedin.com/search/results/people/?keywords=${enc(`${company} ${field}`.trim())}`,
  };
}

// ---------------------------------------------------------------- follow-ups (followups.json: { ID: { doneAt } })
function load() { try { return JSON.parse(fs.readFileSync(FILE, 'utf8')); } catch { return {}; } }
function save(d) { fs.writeFileSync(FILE, JSON.stringify(d, null, 2)); }

const daysSince = (date, now = Date.now()) => {
  const t = Date.parse(String(date || '').slice(0, 10));
  return Number.isFinite(t) ? Math.floor((now - t) / 86400e3) : null;
};

// { due, days, doneAt }: due = still "Applied", applied 5+ days ago and not followed up yet.
function followUpState(rec, store = load(), now = Date.now()) {
  const done = store[rec.ID] && store[rec.ID].doneAt;
  const days = rec.Status === 'Applied' ? daysSince(rec['Application Date'], now) : null;
  return { due: !done && days !== null && days >= FOLLOW_UP_DAYS && days <= FOLLOW_UP_MAX_DAYS, days, doneAt: done || null };
}

function dueList(records, now = Date.now()) {
  const store = load();
  return records.map((r) => ({ r, s: followUpState(r, store, now) })).filter((x) => x.s.due)
    .sort((a, b) => b.s.days - a.s.days).map((x) => ({ id: x.r.ID, company: x.r.Company, title: x.r['Job Title'], days: x.s.days }));
}

function markFollowedUp(id, done = true) {
  const d = load();
  if (done) d[id] = { doneAt: new Date().toISOString() }; else delete d[id];
  save(d);
  return { id, doneAt: done ? d[id].doneAt : null };
}

module.exports = { tailoring, notes, followUpState, dueList, markFollowedUp, FOLLOW_UP_DAYS, NOTE_MAX, _test: { fit, daysSince } };
