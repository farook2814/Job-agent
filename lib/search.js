'use strict';
// Builds a page of pre-filtered search links (recent postings, 1-3 yrs where the
// portal supports it) for every target role x location x portal.
const { escapeHtml, slugify } = require('./util');

const INDIA_LOCS = ['Chennai', 'Bengaluru', 'Hyderabad', 'Pune', 'India'];
const UAE_LOCS = ['Dubai', 'Abu Dhabi'];

const enc = encodeURIComponent;
const google = (site, role, loc) => `https://www.google.com/search?q=${enc(`site:${site} "${role}" ${loc}`)}&tbs=qdr:w`;

const PORTALS = [
  { name: 'LinkedIn', regions: ['India', 'UAE'], note: 'Past week, Entry + Associate level, newest first. Use "Easy Apply" filter for speed.',
    url: (r, l, reg) => `https://www.linkedin.com/jobs/search/?keywords=${enc(r)}&location=${enc(l === 'India' ? 'India' : `${l}, ${reg === 'UAE' ? 'United Arab Emirates' : 'India'}`)}&f_TPR=r604800&f_E=2%2C3&sortBy=DD` },
  { name: 'Naukri', regions: ['India'], note: 'Last 7 days, 2 years experience.',
    url: (r, l) => l === 'India' ? `https://www.naukri.com/${slugify(r)}-jobs?experience=2&jobAge=7` : `https://www.naukri.com/${slugify(r)}-jobs-in-${slugify(l)}?experience=2&jobAge=7` },
  { name: 'Indeed', regions: ['India', 'UAE'], note: 'Last 7 days, sorted by date.',
    url: (r, l, reg) => `https://${reg === 'UAE' ? 'ae' : 'in'}.indeed.com/jobs?q=${enc(r)}&l=${enc(l)}&fromage=7&sort=date` },
  { name: 'Foundit', regions: ['India', 'UAE'], note: 'Foundit India / Foundit Gulf, 1-3 years.',
    url: (r, l, reg) => reg === 'UAE'
      ? `https://www.founditgulf.com/srp/results?query=${enc(r)}&locations=${enc(l)}&experienceRanges=1~3`
      : `https://www.foundit.in/srp/results?query=${enc(r)}&locations=${enc(l)}&experienceRanges=1~3` },
  { name: 'Instahyre', regions: ['India'], note: 'Google search of Instahyre postings from the past week. Instahyre works best with a completed profile, since recruiters reach out to you.',
    url: (r, l) => google('instahyre.com', r, l) },
  { name: 'Wellfound', regions: ['India', 'UAE'], note: 'Startups. Google search of the past week. Many listings show salary up front.',
    url: (r, l) => google('wellfound.com/jobs', r, l) },
  { name: 'GulfTalent', regions: ['UAE'], note: 'Google search of GulfTalent postings from the past week.',
    url: (r, l) => google('gulftalent.com', r, l) },
  { name: 'Bayt', regions: ['UAE'], note: 'Bayt UAE role search.',
    url: (r) => `https://www.bayt.com/en/uae/jobs/${slugify(r)}-jobs/` },
  { name: 'Google Jobs', regions: ['India', 'UAE'], note: 'Aggregates many portals and company career pages.',
    url: (r, l) => `https://www.google.com/search?q=${enc(`${r} jobs ${l}`)}&ibp=htl;jobs` },
];

function buildSearchPage(profile) {
  const roles = profile.targetRoles;
  const e = escapeHtml;
  const sections = PORTALS.map((p) => {
    const locs = [...(p.regions.includes('India') ? INDIA_LOCS.map((l) => [l, 'India']) : []), ...(p.regions.includes('UAE') ? UAE_LOCS.map((l) => [l, 'UAE']) : [])];
    const rows = roles.map((r) => `<tr><th scope="row">${e(r)}</th>${locs.map(([l, reg]) => `<td><a href="${e(p.url(r, l, reg))}" target="_blank" rel="noopener">${e(l)}</a></td>`).join('')}</tr>`).join('\n');
    return `<section><h2>${e(p.name)}</h2><p class="note">${e(p.note)}</p>
<table><thead><tr><th scope="col">Role</th>${locs.map(([l]) => `<th scope="col">${e(l)}</th>`).join('')}</tr></thead><tbody>
${rows}
</tbody></table></section>`;
  }).join('\n');

  return `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Job search links</title>
<style>
  body { font-family: Segoe UI, Arial, sans-serif; margin: 24px; color: #1a1a1a; max-width: 1200px; }
  h1 { margin-bottom: 4px; } h2 { margin: 28px 0 4px; }
  .note { color: #444; margin: 0 0 8px; }
  table { border-collapse: collapse; width: 100%; }
  th, td { border: 1px solid #ccc; padding: 6px 8px; text-align: left; font-size: 14px; }
  thead th { background: #f0f3f7; }
  a { color: #0b57d0; } a:visited { color: #6a1b9a; }
  a:focus { outline: 2px solid #0b57d0; outline-offset: 2px; }
  .box { background: #eef6ee; border: 1px solid #9c9; padding: 12px 16px; border-radius: 6px; }
  .box li { margin: 4px 0; }
</style></head><body>
<h1>Job search links</h1>
<p>Generated for: ${e(roles.join(' | '))}. Visited links turn purple, so you can see where you have already checked.</p>
<div class="box"><strong>Daily routine (about 45 minutes)</strong><ol>
<li>Open LinkedIn and Naukri for your top 2 roles first. Most fresh postings show up there.</li>
<li>Skip anything asking 5+ years, Senior or Lead, or Java/Selenium-only stacks.</li>
<li>For each promising job, copy <code>jobs/TEMPLATE.txt</code> into <code>jobs/inbox/</code>, then paste the header fields and the full JD.</li>
<li>Run <code>node agent.js analyze</code>, then <code>node agent.js list</code>, and apply to the top-ranked jobs the same day. Early applicants get shortlisted more.</li>
<li>Target 5-8 quality applications a day, plus a LinkedIn note to the recruiter for each Strong match.</li>
</ol></div>
${sections}
</body></html>
`;
}

module.exports = { buildSearchPage, PORTALS };
