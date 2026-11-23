'use strict';
const { SKILLS, BY_KEY } = require('./skills');
const { sentences, parseExperience, parseSalary } = require('./parse');

const REQUIRED_RE = /\b(must|required|mandatory|strong|proficien\w*|hands[- ]on|minimum|essential|solid|expert\w*|proven|in-depth)\b/i;
const OPTIONAL_RE = /(\bplus\b|advantage|preferred|nice[- ]to[- ]have|good[- ]to[- ]have|bonus|desirable|familiarity|exposure)/i;
const ALTERNATIVE_RE = /\b(or|such as|at least one|any (one )?of|one of|similar|equivalent|e\.g)\b/i;

const CREDIT = { strong: 1, working: 0.6, none: 0 };
const LOC = require('./locations');
const F = require('./fields');

const INDIA_RE = /\b(india|chennai|bangalore|bengaluru|hyderabad|pune|mumbai|navi mumbai|noida|gurgaon|gurugram|delhi|ncr|kolkata|coimbatore|kochi|cochin|trivandrum|thiruvananthapuram|ahmedabad|madurai|trichy|mysore|mysuru|jaipur|chandigarh|indore|vizag|visakhapatnam)\b/i;
const UAE_RE = /\b(uae|u\.a\.e|united arab emirates|dubai|abu dhabi|sharjah|ajman|ras al khaimah|fujairah|al ain)\b/i;
const REMOTE_RE = /\b(remote|work from home|wfh)\b/i;
// Testing-tool titles ("Playwright Automation Engineer") are testing roles too.
const QA_TITLE_RE = /\b(qa|q\.a|quality|test|tester|testing|sdet|qe|playwright|selenium|cypress|appium|testautomat\w*)\b/i;
const SENIOR_RE = /\b(senior|sr\.?|lead|principal|staff|manager|architect|head|director)\b/i;
const IMMEDIATE_RE = /(immediate (joiner|joining|start)|join immediately|immediate joiners?|notice period[^.]{0,30}\b(0|7|10|15) ?days|0\s*(-|to)\s*15 ?days|serving notice only)/i;

function levelOf(profile, key) {
  return profile.skills[key] || 'none';
}

// Which skills does the JD ask for, and how important is each?
function analyzeSkills(job, profile) {
  const found = {}; // key -> { weight, altCovered }
  const text = `${job.title}\n${job.description}`;
  for (const sent of sentences(text)) {
    const keys = SKILLS.filter((s) => s.patterns.some((p) => p.test(sent))).map((s) => s.key);
    if (!keys.length) continue;
    const req = REQUIRED_RE.test(sent);
    const opt = !req && OPTIONAL_RE.test(sent);
    const weight = req ? 2 : opt ? 0.5 : 1;

    // "Selenium, Playwright, or Cypress" -> knowing one tool in a family covers the others.
    const covered = new Set();
    if (ALTERNATIVE_RE.test(sent)) {
      const families = {};
      for (const k of keys) {
        const fam = BY_KEY[k].alt;
        if (fam) (families[fam] = families[fam] || []).push(k);
      }
      for (const ks of Object.values(families)) {
        if (ks.length > 1 && ks.some((k) => levelOf(profile, k) !== 'none')) ks.forEach((k) => covered.add(k));
      }
    }
    for (const k of keys) {
      const prev = found[k];
      if (!prev) found[k] = { weight, altCovered: covered.has(k) };
      else {
        // Keep the highest importance; only stay "covered" if every mention was an alternative.
        if (weight > prev.weight) prev.weight = weight;
        prev.altCovered = prev.altCovered && covered.has(k);
      }
    }
  }

  const items = Object.entries(found).map(([key, f]) => {
    const level = levelOf(profile, key);
    let credit = CREDIT[level] ?? 0;
    if (level === 'none' && f.altCovered) credit = 0.5;
    return { key, label: BY_KEY[key].label, group: BY_KEY[key].group, weight: f.weight, level, altCovered: f.altCovered, credit };
  });
  items.sort((a, b) => b.weight - a.weight || b.credit - a.credit);

  const totalW = items.reduce((s, i) => s + i.weight, 0);
  const gotW = items.reduce((s, i) => s + i.weight * i.credit, 0);
  const score = totalW ? Math.round((gotW / totalW) * 100) : 50;

  return {
    items,
    score,
    strong: items.filter((i) => i.level === 'strong'),
    working: items.filter((i) => i.level === 'working'),
    missingMust: items.filter((i) => i.level === 'none' && !i.altCovered && i.weight >= 2),
    missingOther: items.filter((i) => i.level === 'none' && (i.altCovered || i.weight < 2)),
  };
}

function scoreJob(job, profile) {
  const flags = [];
  const reasons = []; // hard exclusions
  const years = profile.experienceYears || 2;

  // ---- Role relevance
  // Based on YOUR target roles and career field (from your resume), not a fixed job type.
  let role = 100;
  const targets = (profile.targetRoles || []).slice(0, 6);
  const qa = F.isQaProfile(profile);
  if (F.titleRelevant(job.title, profile)) {
    // QA profiles: "automation" alone can be industrial/RPA automation rather than software testing.
    if (qa && !QA_TITLE_RE.test(job.title) && /automation/i.test(job.title) && !/\b(test|testing|qa|quality)\b/i.test(job.description)) {
      reasons.push('Not a software testing role (industrial/RPA automation)');
    }
  } else if (targets.some((r) => new RegExp(`\\b${r.split(/\s+/)[0].replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`, 'i').test(job.description.slice(0, 800)))) {
    role = 60;
    flags.push(`Title "${job.title}" isn't one of your target roles - check the duties match what you do`);
  } else {
    reasons.push(`Unrelated to your target roles (${targets.slice(0, 3).join(', ') || 'set them on the Profile tab'})`);
  }

  // ---- Seniority (only matters early in your career)
  if (years >= 5) { /* experienced: senior titles are fine */ } else if (SENIOR_RE.test(job.title)) {
    role -= 40;
    flags.push(`Seniority in title ("${job.title.match(SENIOR_RE)[0]}") - usually expects 4+ years`);
  } else if (SENIOR_RE.test(job.description.slice(0, 400))) {
    role -= 20;
    flags.push('JD intro mentions a senior/lead level');
  }

  // ---- Experience
  const exp = parseExperience(job.experience, job.description);
  let expScore = 70;
  if (exp) {
    if (exp.min >= 5) reasons.push(`Requires ${exp.text} (5+ years)`);
    else if (exp.min >= 4) { expScore = 30; flags.push(`Requires ${exp.text} - you have ~${years}. Stretch.`); }
    else if (exp.min > years + 0.5) { expScore = 70; flags.push(`Asks for ${exp.text} - slightly above your ~${years} years`); }
    else if (exp.max !== null && exp.max < 1) { expScore = 40; flags.push('Fresher-level role - likely below your salary target'); }
    else expScore = 100;
  } else flags.push('Experience requirement not stated');

  // ---- Location
  const locText = job.location || job.description.slice(0, 800);
  let region = LOC.regionOfText(locText, REMOTE_RE.test(locText) ? 'Remote' : '');
  if (!region) region = INDIA_RE.test(locText) ? 'India' : UAE_RE.test(locText) ? 'UAE' : job.location ? 'Other' : 'Unknown';
  // Regions you chose in your profile (India, UAE, UK, Europe, Remote) all score fully.
  const wanted = LOC.regionsOf(LOC.preferredLocations(profile));
  const loc = region === 'Unknown' ? 70 : wanted.includes(region) || (region === 'Remote' && wanted.length) ? 100 : 30;
  if (loc === 30) flags.push(`Location "${job.location}" is outside your preferred locations (${wanted.join(', ')})`);
  const homeCity = String(profile.location || '').split(',')[0].trim();
  if (homeCity && new RegExp(`\\b${homeCity.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').test(locText)) flags.push(`${homeCity} - no relocation needed`);
  if (region === 'UAE') flags.push('UAE role - check visa sponsorship and whether they hire from abroad');
  if (region === 'UK') flags.push('UK role - check the job offers Skilled Worker visa sponsorship if you need it');
  if (region === 'Europe') flags.push('Europe role - check visa / work permit sponsorship (e.g. EU Blue Card) and any local-language requirement');

  // ---- Salary
  const sal = parseSalary(job.salary, job.description);
  let salScore = 70;
  if (sal && sal.currency === 'INR') {
    const target = profile.expectedSalary.indiaMinLPA;
    if (sal.max >= target) salScore = 100;
    else { salScore = 30; flags.push(`Salary ${sal.min}-${sal.max} LPA is below your ${target} LPA target`); }
  } else if (sal && sal.currency === 'AED') {
    salScore = sal.max >= 7000 ? 100 : 50;
    if (sal.max < 7000) flags.push(`AED ${Math.round(sal.max)}/month is low for Dubai cost of living`);
  }

  // ---- Notice period
  let noticePenalty = 0;
  if (IMMEDIATE_RE.test(job.description)) {
    noticePenalty = 10;
    flags.push(`Prefers immediate joiners - your notice is ${profile.noticePeriod}. Mention you can try for early release.`);
  }

  // ---- Skills
  const skills = analyzeSkills(job, profile);
  const mustPenalty = Math.min(30, skills.missingMust.length * 10);

  // ---- Your keywords (from your resume + any you added)
  const keywords = analyzeKeywords(job, profile);
  // QA/tech profiles: skills 40% + keywords 10% (skills 50% without keywords).
  // Other fields: the built-in skill list is tech-focused, so your resume keywords carry the full 50%.
  const kwOnly = keywords.score !== null && (!qa || skills.items.length < 2);
  const skillPart = kwOnly ? keywords.score * 0.5
    : keywords.score === null ? skills.score * 0.5 : skills.score * 0.4 + keywords.score * 0.1;

  const total = Math.max(0, Math.min(100, Math.round(
    skillPart + expScore * 0.2 + Math.max(0, role) * 0.1 + loc * 0.1 + salScore * 0.1 - mustPenalty - noticePenalty
  )));

  let verdict, status;
  if (reasons.length) { verdict = 'Excluded'; status = 'Excluded'; }
  else if (total >= 75) { verdict = 'Strong match - apply now'; status = 'Ready'; }
  else if (total >= 60) { verdict = 'Good match - apply'; status = 'Ready'; }
  else if (total >= 45) { verdict = 'Stretch - apply only with tailored resume'; status = 'Ready'; }
  else { verdict = 'Low chance - skip'; status = 'Skipped'; }

  return {
    total: reasons.length ? 0 : total,
    verdict,
    status,
    reasons,
    flags,
    region,
    experience: exp,
    salary: sal,
    breakdown: { kwOnly, skills: skills.score, keywords: keywords.score, experience: expScore, role: Math.max(0, role), location: loc, salary: salScore, mustPenalty, noticePenalty },
    skills,
    keywords,
  };
}

// ---------------------------------------------------------------- keywords
const kwCache = new Map();
function keywordRegexes(kw) {
  if (kwCache.has(kw)) return kwCache.get(kw);
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+');
  // "Mobile Application Testing (Android)" also matches "Mobile Application Testing" and "Android".
  const forms = [kw, kw.replace(/\s*\(.*?\)\s*/g, ' ').trim(), ...(kw.match(/\(([^)]+)\)/g) || []).map((x) => x.slice(1, -1))]
    .map((s) => s.trim()).filter((s) => s.length >= 2);
  const res = [...new Set(forms)].map((f) => new RegExp(`(?<![A-Za-z0-9])${esc(f)}(?![A-Za-z0-9])`, 'i'));
  kwCache.set(kw, res);
  return res;
}

function analyzeKeywords(job, profile) {
  const list = [...new Set((profile.keywords || []).map((k) => String(k).trim()).filter(Boolean))];
  if (!list.length) return { matched: [], total: 0, score: null };
  const text = `${job.title || ''}\n${job.description || ''}`;
  const matched = list.filter((k) => keywordRegexes(k).some((re) => re.test(text)));
  // 6 matching keywords = full marks; a short JD can't mention everything on a resume.
  return { matched, total: list.length, score: Math.min(100, Math.round((matched.length / Math.min(6, list.length)) * 100)) };
}

// Quick "how well does my resume fit this posting" used on the home page (skills + keywords only).
function quickMatch(job, profile) {
  const desc = String(job.description || '');
  const skills = analyzeSkills(job, profile);
  const kw = analyzeKeywords(job, profile);
  if (!skills.items.length && !kw.matched.length) {
    // Nothing in common. For a long posting that's a real "low match"; for a short card we can't tell.
    return desc.length >= 300 && (profile.keywords || []).length ? { pct: 10, thin: false, have: [], keywords: [], missing: [] } : null;
  }
  const qa = F.isQaProfile(profile);
  const raw = kw.score !== null && (!qa || !skills.items.length) ? kw.score
    : kw.score === null ? skills.score : skills.score * 0.8 + kw.score * 0.2;
  // Little evidence (1-3 skills/keywords in the posting) = less certain: pull the % towards 50.
  const evidence = Math.min(1, (skills.items.length + kw.matched.length) / 4);
  const pct = Math.round(50 + (raw - 50) * evidence);
  return {
    pct,
    thin: desc.length < 300, // short card text (Indeed / Naukri): rough estimate
    // Non-QA profiles: explain the match with your own resume keywords (the built-in list is testing-focused).
    have: qa ? [...skills.strong, ...skills.working].map((s) => s.label).slice(0, 8) : kw.matched.slice(0, 8),
    keywords: qa ? kw.matched.slice(0, 8) : [],
    missing: skills.missingMust.map((s) => s.label).slice(0, 5),
  };
}

// "Apply now" pick: posted in the last 12 hours, resume match 60% or more, and experience close to yours
// (asks for at most 1 year more than you have, or doesn't say). Recruiters look hardest at the first applicants.
const TOP_PICK = { maxAgeHours: 12, minMatch: 60 };
function topPick(job, match, profile) {
  const pct = typeof match === 'number' ? match : match && typeof match.pct === 'number' ? match.pct : null;
  const ref = job.postedAt || job.firstSeen;
  const ageHours = ref ? Math.max(0, (Date.now() - Date.parse(ref)) / 3600e3) : null;
  const years = Number(profile && profile.experienceYears) || 2;
  const expFits = job.expMin === null || job.expMin === undefined || job.expMin <= years + 1;
  const fresh = ageHours !== null && ageHours <= TOP_PICK.maxAgeHours;
  return { ageHours: ageHours === null ? null : Math.round(ageHours * 10) / 10, expFits, topPick: fresh && pct !== null && pct >= TOP_PICK.minMatch && expFits };
}

module.exports = { scoreJob, analyzeSkills, analyzeKeywords, quickMatch, topPick, TOP_PICK };
