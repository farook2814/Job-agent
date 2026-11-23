'use strict';
// Builds the tailored resume, application email and match analysis for one job.
// Rule: content comes ONLY from profile.json. JD keywords the user lacks are
// reported as gaps, never inserted into the resume.
const { SKILLS, BY_KEY, GAP_ADVICE } = require('./skills');
const { escapeHtml } = require('./util');
const F = require('./fields');

const GROUP_ORDER = ['Automation', 'Programming', 'API', 'Testing', 'Domain', 'Process', 'Tools', 'DevOps', 'Certification'];
const GROUP_TITLE = {
  Automation: 'Test Automation', Programming: 'Programming', API: 'API Testing', Testing: 'Testing Types',
  Domain: 'Domain', Process: 'Process', Tools: 'Tools', DevOps: 'CI/CD', Certification: 'Certifications',
};

function jdWeightMap(analysis) {
  return Object.fromEntries(analysis.skills.items.map((i) => [i.key, i.weight]));
}

function skillLabel(key, level) {
  return level === 'working' ? `${BY_KEY[key].label} (working knowledge)` : BY_KEY[key].label;
}

// Skills the user actually has, ordered so JD-relevant ones come first.
function rankedOwnSkills(profile, analysis) {
  const w = jdWeightMap(analysis);
  return SKILLS
    .filter((s) => ['strong', 'working'].includes(profile.skills[s.key]))
    .map((s, idx) => ({ ...s, level: profile.skills[s.key], jd: w[s.key] || 0, idx }))
    .sort((a, b) => b.jd - a.jd || (a.level === 'strong' ? -1 : 1) - (b.level === 'strong' ? -1 : 1) || a.idx - b.idx);
}

// Your keywords, the ones this job mentions first (used when the built-in tech skill list doesn't fit your field).
function jdKeywordsFirst(profile, analysis) {
  const jd = new Set(((analysis.keywords && analysis.keywords.matched) || []).map((k) => k.toLowerCase()));
  return [...(profile.keywords || [])].sort((a, b) => jd.has(String(b).toLowerCase()) - jd.has(String(a).toLowerCase()));
}

// " in manual and automation testing" for QA, " in administration and teaching" etc. for other fields.
function area(profile) {
  if (F.isQaProfile(profile)) return ' in manual and automation testing';
  const labels = F.fieldLabels(profile).map((l) => l.replace(/\s*\/.*$/, '').trim().toLowerCase());
  return labels.length ? ` in ${joinList(labels.slice(0, 2))}` : '';
}
function headlineArea(profile) {
  if (F.isQaProfile(profile)) return 'Manual & Automation Testing';
  return F.fieldLabels(profile).slice(0, 2).join(' | ');
}

// "QA Automation Engineer (Playwright, TypeScript, and Postman) REQ_135" -> "QA Automation Engineer"
function cleanJobTitle(t) {
  return String(t || '').replace(/\(.*?\)|\[.*?\]/g, ' ').replace(/\b(req|job|id|ref)[\s_#:-]*\d+\b/gi, ' ')
    .replace(/\s[-–—|]\s.*$/, '').replace(/\s+/g, ' ').trim().slice(0, 70);
}

// Skills you have that this job asks for (JD-weighted, Strong before Working), then your resume keywords it mentions.
function matchedForJob(own, analysis) {
  const skills = own.filter((s) => s.jd > 0 && !['devices', 'web', 'manual'].includes(s.key)).slice(0, 10).map((s) => skillLabel(s.key, s.level));
  // A keyword is skipped when every word of it is already in a listed item ("Regression" in "Regression testing").
  const wordsOf = (x) => String(x).toLowerCase().match(/[a-z0-9+#]+/g) || [];
  const have = skills.map(wordsOf);
  const kws = [];
  for (const k of (analysis.keywords && analysis.keywords.matched) || []) {
    const w = wordsOf(k);
    if (!w.length || have.some((h) => w.every((x) => h.includes(x)))) continue;
    have.push(w); kws.push(k);
  }
  return [...skills, ...kws].slice(0, 14);
}

function buildSummary(profile, job, analysis, matched = [], target = '') {
  const own = rankedOwnSkills(profile, analysis).filter((s) => s.level === 'strong' && !['devices', 'manual', 'web'].includes(s.key));
  const top = own.slice(0, 5).map((s) => phrase(s.label));
  const working = analysis.skills.working.filter((s) => ['javascript', 'typescript'].includes(s.key)).map((s) => s.label);
  // Every part is optional, so a partly filled profile still reads naturally.
  const role = profile.currentRole || (profile.targetRoles || [])[0] || 'Professional';
  // Non-QA fields: the built-in skill list is testing-focused, so name your own resume skills instead.
  if (!F.isQaProfile(profile)) top.splice(0, top.length, ...jdKeywordsFirst(profile, analysis).slice(0, 5));
  else if (!top.length) top.push(...jdKeywordsFirst(profile, analysis).slice(0, 5));
  let txt = `${role}${profile.currentCompany ? ` at ${profile.currentCompany}` : ''}`;
  txt += profile.experienceText ? ` with ${profile.experienceText} of experience${area(profile)}` : ` experienced${area(profile)}`;
  txt += '. ';
  if (top.length) {
    txt += `Hands-on with ${joinList(top)}`;
    txt += working.length ? `, with working knowledge of ${joinList(working)}. ` : '. ';
  }
  // Names the job and the strengths it asks for (only ones you have), so the summary reads as written for this role.
  const asks = matched.filter((m) => !/\(working knowledge\)/.test(m)).slice(0, 4);
  if (target && asks.length) txt += `Seeking the ${target} role, where ${joinList(asks)} are central.`;
  else if (target) txt += `Seeking the ${target} role.`;
  return txt.trim();
}

// Lower-case generic labels when used mid-sentence ("bug reporting", but keep "Playwright", "SQL").
function phrase(label) {
  return label.replace(/^(Bug|Manual|Functional|Regression|Smoke|End|Test|Web|Mobile|Automation|Consumer|Cross|Performance|Security|Integration)\b/, (m) => m.toLowerCase());
}

function joinList(arr) {
  if (arr.length <= 1) return arr.join('');
  return `${arr.slice(0, -1).join(', ')} and ${arr[arr.length - 1]}`;
}

// Words the job description uses (title + description), for matching your bullets to what this employer wrote.
const JD_STOP = new Set('the and for with you your our are will this that from have has can who what their they them about into over under such not but all any more most other than then also etc per via using use used work working team teams role roles job jobs years year experience required requirements preferred responsibilities responsible ability able strong good excellent knowledge skills skill including include must should would could may might new well within across both each one two three least plus based part full time company candidate candidates looking join help ensure build make like great need needs' .split(/\s+/));
function jdTerms(job) {
  const text = `${job.title || ''} ${job.title || ''} ${job.description || ''}`.toLowerCase();
  const counts = new Map();
  for (const w of text.match(/[a-z][a-z0-9+#.]{2,}/g) || []) {
    const t = w.replace(/\.+$/, '');
    if (t.length < 3 || JD_STOP.has(t)) continue;
    counts.set(t, (counts.get(t) || 0) + 1);
  }
  return counts;
}
const bulletOverlap = (text, terms) => {
  if (!terms || !terms.size) return 0;
  const seen = new Set();
  for (const w of String(text).toLowerCase().match(/[a-z][a-z0-9+#.]{2,}/g) || []) { const t = w.replace(/\.+$/, ''); if (terms.has(t)) seen.add(t); }
  return seen.size;
};

function rankedBullets(exp, analysis, job) {
  const w = jdWeightMap(analysis);
  const terms = job ? jdTerms(job) : null;
  return exp.bullets
    .map((b, i) => ({ ...b, rel: (b.tags || []).reduce((s, t) => s + (w[t] || 0), 0) + 0.6 * Math.min(8, bulletOverlap(b.text, terms)), i }))
    .sort((a, b) => b.rel - a.rel || a.i - b.i)
    .map((b) => b.text);
}

function buildResumeModel(profile, job, analysis) {
  const own = rankedOwnSkills(profile, analysis);
  const groups = {};
  for (const s of own) (groups[s.group] = groups[s.group] || []).push(skillLabel(s.key, s.level));
  // Order groups by how much the JD cares about them.
  const groupWeight = (g) => own.filter((s) => s.group === g).reduce((t, s) => t + s.jd, 0);
  const skillGroups = Object.keys(groups)
    .sort((a, b) => groupWeight(b) - groupWeight(a) || GROUP_ORDER.indexOf(a) - GROUP_ORDER.indexOf(b))
    .map((g) => ({ title: GROUP_TITLE[g] || g, items: groups[g] }));

  // Non-QA fields: drop the testing-specific groups; your resume's own skills (keywords) lead instead.
  const qaProfile = F.isQaProfile(profile);
  if (!qaProfile) {
    const testing = ['Test Automation', 'API Testing', 'Testing Types', 'Process', 'Domain'];
    for (let i = skillGroups.length - 1; i >= 0; i--) if (testing.includes(skillGroups[i].title)) skillGroups.splice(i, 1);
  }
  // Your own keywords that aren't already listed above; ones this job mentions come first.
  const listed = skillGroups.flatMap((g) => g.items).join(' | ').toLowerCase();
  const jdKw = new Set(((analysis.keywords && analysis.keywords.matched) || []).map((k) => k.toLowerCase()));
  const extra = (profile.keywords || [])
    .filter((k) => k && !listed.includes(String(k).toLowerCase()))
    .sort((a, b) => jdKw.has(b.toLowerCase()) - jdKw.has(a.toLowerCase()))
    .slice(0, 20);
  if (extra.length) {
    if (qaProfile) skillGroups.push({ title: 'Other Skills', items: extra });
    else skillGroups.unshift({ title: 'Key Skills', items: extra });
  }

  // First group: what THIS job asks for that you have (your Strong/Working skills and resume keywords it mentions).
  // ATS and recruiters see the match straight away. Nothing is added that isn't already in your profile.
  const matched = matchedForJob(own, analysis);
  if (matched.length && !job.general) skillGroups.unshift({ title: 'Matched to This Role', items: matched });

  const c = profile.contact;
  const target = job.general ? '' : cleanJobTitle(job.title);
  return {
    name: c.name,
    headline: [profile.currentRole || (profile.targetRoles || [])[0], profile.experienceText, headlineArea(profile)].filter(Boolean).join(' | '),
    target: target ? `Target role: ${target}` : '',
    contact: [profile.location, c.phone, c.email, c.linkedin, c.github].filter(Boolean),
    summary: buildSummary(profile, job, analysis, matched, target),
    skillGroups,
    experience: profile.experience.map((e) => ({
      heading: [e.role, e.company].filter(Boolean).join(' - ') || 'Experience',
      sub: [e.location, e.start ? `${e.start} - ${e.end || 'Present'}` : ''].filter(Boolean).join(' | '),
      bullets: rankedBullets(e, analysis, job),
    })),
    achievements: profile.achievements || [],
    education: (profile.education || []).map((e) => [e.degree, e.institution, e.year].filter(Boolean).join(' - ')),
    certifications: profile.certifications || [],
    extra: [profile.noticePeriod && `Notice period: ${profile.noticePeriod}`, (profile.preferredRegions || []).length && `Open to: ${profile.preferredRegions.join(', ')}`].filter(Boolean).join(' | '),
  };
}

function renderResumeText(m) {
  const L = [];
  L.push(m.name.toUpperCase(), m.headline);
  if (m.target) L.push(m.target);
  L.push(m.contact.join(' | '), '');
  L.push('PROFESSIONAL SUMMARY', m.summary, '');
  L.push('SKILLS');
  for (const g of m.skillGroups) L.push(`${g.title}: ${g.items.join(', ')}`);
  L.push('', 'PROFESSIONAL EXPERIENCE');
  for (const e of m.experience) {
    L.push(e.heading, e.sub);
    for (const b of e.bullets) L.push(`- ${b}`);
    L.push('');
  }
  L.push('ACHIEVEMENTS');
  for (const a of m.achievements) L.push(`- ${a}`);
  if (m.education.length) { L.push('', 'EDUCATION'); m.education.forEach((e) => L.push(`- ${e}`)); }
  if (m.certifications.length) { L.push('', 'CERTIFICATIONS'); m.certifications.forEach((e) => L.push(`- ${e}`)); }
  L.push('', m.extra);
  return L.join('\n') + '\n';
}

// Single-column, no tables/icons/columns: parses cleanly in ATS systems. Print to PDF from the browser.
function renderResumeHtml(m, job) {
  const e = escapeHtml;
  const list = (arr) => `<ul>${arr.map((x) => `<li>${e(x)}</li>`).join('')}</ul>`;
  return `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>${e(m.name)} - Resume - ${e(job.company)}</title>
<style>
  body { font-family: Calibri, Arial, sans-serif; font-size: 11pt; line-height: 1.35; color: #111; max-width: 780px; margin: 24px auto; padding: 0 24px; }
  h1 { font-size: 20pt; margin: 0; }
  .headline { font-weight: 600; margin: 2px 0; }
  .headline.target { font-weight: 400; }
  .contact { margin: 2px 0 10px; }
  h2 { font-size: 12pt; text-transform: uppercase; border-bottom: 1px solid #333; margin: 14px 0 6px; padding-bottom: 2px; }
  h3 { font-size: 11pt; margin: 6px 0 0; }
  .sub { color: #333; margin: 0 0 4px; }
  ul { margin: 4px 0 6px 18px; padding: 0; }
  li { margin: 2px 0; }
  p { margin: 4px 0; }
  .tip { background: #fff7d6; border: 1px solid #e0c060; padding: 8px; font-family: Arial, sans-serif; font-size: 10pt; }
  @media print { .tip { display: none; } body { margin: 0 auto; } @page { margin: 14mm; } }
</style></head>
<body>
<p class="tip">${job.general ? '<strong>General resume</strong> (not tailored to a specific job)' : `Tailored for <strong>${e(job.title)}</strong> at <strong>${e(job.company)}</strong>`}. The PDF version (the one to upload) is made for you: use "Download resume PDF" in Job Agent. This box doesn't appear in the PDF. Review every line before sending.</p>
<h1>${e(m.name)}</h1>
<p class="headline">${e(m.headline)}</p>
${m.target ? `<p class="headline target">${e(m.target)}</p>` : ''}
<p class="contact">${m.contact.map(e).join(' | ')}</p>
<h2>Professional Summary</h2>
<p>${e(m.summary)}</p>
<h2>Skills</h2>
${m.skillGroups.map((g) => `<p><strong>${e(g.title)}:</strong> ${g.items.map(e).join(', ')}</p>`).join('\n')}
<h2>Professional Experience</h2>
${m.experience.map((x) => `<h3>${e(x.heading)}</h3><p class="sub">${e(x.sub)}</p>${list(x.bullets)}`).join('\n')}
<h2>Achievements</h2>
${list(m.achievements)}
${m.education.length ? `<h2>Education</h2>${list(m.education)}` : ''}
${m.certifications.length ? `<h2>Certifications</h2>${list(m.certifications)}` : ''}
<p>${e(m.extra)}</p>
</body></html>
`;
}

function recruiterGreeting(recruiter) {
  if (!recruiter) return 'Hiring Team';
  const name = recruiter.split(/[-<(|,]/)[0].trim();
  if (!name || name.includes('@') || /^\+?\d/.test(name)) return 'Hiring Team';
  return name;
}

function buildEmail(profile, job, analysis) {
  const c = profile.contact;
  const top = rankedOwnSkills(profile, analysis)
    .filter((s) => s.level === 'strong' && s.jd > 0 && !['devices', 'web', 'manual'].includes(s.key))
    .slice(0, 5)
    .map((s) => phrase(s.label));
  // Only skills the user marked Strong are claimed. No fallback list, so nothing is invented.
  // The 2 experience points from your resume that fit this job best.
  const bullets = rankedBullets(profile.experience[0] || { bullets: [] }, analysis, job).slice(0, 2);

  // Non-QA fields: use the resume keywords this job mentions (they're all from your own resume).
  if (!F.isQaProfile(profile)) top.splice(0, top.length, ...((analysis.keywords && analysis.keywords.matched) || []).slice(0, 5));
  else if (!top.length) top.push(...((analysis.keywords && analysis.keywords.matched) || []).slice(0, 5));
  const role = profile.currentRole || (profile.targetRoles || [])[0] || 'Professional';
  const at = profile.currentCompany ? ` at ${profile.currentCompany}` : '';
  const subjectBits = [`${role}${at}`, profile.experienceText, profile.noticePeriod && `${profile.noticePeriod} notice`].filter(Boolean);
  const subject = `Application for ${job.title} - ${subjectBits.join(', ')}`;
  const highlightLines = [
    top.length && `- Hands-on with ${joinList(top)}`,
    ...bullets.map((b) => `- ${b}`),
  ].filter(Boolean);
  const body = [
    `Dear ${recruiterGreeting(job.recruiter)},`,
    '',
    `I'm writing to apply for the ${job.title} role at ${job.company}${job.location ? ` (${job.location})` : ''}. I'm currently a ${role}${at}${profile.experienceText ? ` with ${profile.experienceText} of experience${area(profile)}` : ''}, and my skills match what this role needs.`,
    ...(highlightLines.length ? ['', 'Relevant highlights:', ...highlightLines] : []),
    '',
    `${profile.noticePeriod ? `My notice period is ${profile.noticePeriod}. ` : ''}My resume is attached, and I'd welcome a short call to discuss how I can contribute to your team.`,
    '',
    'Best regards,',
    c.name,
    [c.phone, c.email].filter(Boolean).join(' | '),
    [c.linkedin, c.github].filter(Boolean).join(' | '),
  ];
  return `Subject: ${subject}\n\n${body.join('\n')}\n`;
}

function buildAnalysis(profile, job, a, id) {
  const s = a.skills;
  const lab = (x) => `${x.label}${x.weight >= 2 ? ' (must-have)' : x.weight < 1 ? ' (nice-to-have)' : ''}`;
  const L = [];
  L.push(`# ${id} - ${job.title} at ${job.company}`, '');
  L.push(`Match score: ${a.total}/100 - ${a.verdict}`, '');
  if (a.reasons.length) L.push('Why excluded:', ...a.reasons.map((r) => `- ${r}`), '');
  L.push('| Factor | Score |', '|---|---|');
  if (a.breakdown.kwOnly) L.push(`| Your skills & keywords (50%) | ${a.breakdown.keywords} (${a.keywords.matched.length} of ${a.keywords.total} found) |`);
  else if (a.breakdown.keywords === null || a.breakdown.keywords === undefined) L.push(`| Skills match (50%) | ${a.breakdown.skills} |`);
  else {
    L.push(`| Skills match (40%) | ${a.breakdown.skills} |`);
    L.push(`| Your keywords (10%) | ${a.breakdown.keywords} (${a.keywords.matched.length} of ${a.keywords.total} found) |`);
  }
  L.push(`| Experience fit (20%) | ${a.breakdown.experience} |`);
  L.push(`| Role relevance (10%) | ${a.breakdown.role} |`);
  L.push(`| Location (10%) | ${a.breakdown.location} |`);
  L.push(`| Salary (10%) | ${a.breakdown.salary} |`);
  if (a.breakdown.mustPenalty) L.push(`| Missing must-haves | -${a.breakdown.mustPenalty} |`);
  if (a.breakdown.noticePenalty) L.push(`| Notice period | -${a.breakdown.noticePenalty} |`);
  L.push('');
  L.push(`Location: ${job.location || 'not stated'} (${a.region}) | Experience asked: ${a.experience ? a.experience.text : 'not stated'} | Salary: ${a.salary ? a.salary.text : 'not stated'}`, '');
  if (a.flags.length) L.push('## Flags', ...a.flags.map((f) => `- ${f}`), '');

  if (a.keywords && a.keywords.matched.length) L.push('## Your keywords found in this job', a.keywords.matched.join(', '), '');
  L.push('## Skills you match');
  L.push(s.strong.length ? s.strong.map((x) => `- ${lab(x)}`).join('\n') : '- none detected');
  L.push('');
  if (s.working.length) {
    L.push('## Working knowledge (be ready to explain your actual level)');
    L.push(...s.working.map((x) => `- ${lab(x)}`), '');
  }
  L.push('## Missing keywords / skill gaps (NOT added to your resume)');
  if (!s.missingMust.length && !s.missingOther.length) L.push('- No gaps detected.');
  for (const x of s.missingMust) L.push(`- MUST-HAVE: ${x.label} - ${GAP_ADVICE[x.key] || 'Learn the basics before claiming it.'}`);
  for (const x of s.missingOther) L.push(`- ${x.altCovered ? 'Covered by an alternative you know' : 'Nice-to-have'}: ${x.label}${x.altCovered ? '' : ` - ${GAP_ADVICE[x.key] || ''}`}`);
  L.push('');
  L.push('If any "missing" skill is actually something you have used, set it to "working" or "strong" in profile.json and run `node agent.js analyze --rebuild` to regenerate. Never add a skill you could not discuss in an interview.', '');

  L.push('## Recommended action');
  if (a.status === 'Excluded') L.push('- Skip. This role is outside your target criteria.');
  else if (a.status === 'Skipped') L.push('- Low shortlist chance. Spend your time on higher-ranked roles.');
  else {
    L.push('- Review resume.html, then save it as PDF.');
    L.push(`- Run \`node agent.js apply ${id}\`. This opens the apply page and copies your email to the clipboard.`);
    if (job.recruiter) L.push(`- Also message the recruiter directly: ${job.recruiter}`);
    else L.push('- Find the recruiter or hiring manager on LinkedIn and send a short note with the email text.');
    if (s.missingMust.length) L.push('- Expect questions on the must-have gaps. Answer honestly and say what you are doing to learn them (see interview prep).');
  }
  L.push('', `Link: ${job.link || 'not provided'}`);
  return L.join('\n') + '\n';
}

module.exports = { buildResumeModel, renderResumeText, renderResumeHtml, buildEmail, buildAnalysis, joinList };
