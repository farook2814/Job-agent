'use strict';
// Career fields: work out what kind of jobs a resume is for, suggest job titles to search,
// and decide whether a posting's title belongs to your target roles.
// Terms include common Indonesian words so non-English resumes are understood too.

const FIELDS = [
  { key: 'qa', label: 'Software Testing / QA',
    terms: ['qa', 'quality assurance', 'software test', 'tester', 'testing', 'sdet', 'test automation', 'selenium', 'playwright', 'cypress', 'test cases', 'regression testing', 'manual testing',
      'test analyst', 'test engineer', 'test lead', 'qe', 'quality engineer', 'automation engineer', 'uat'],
    titles: ['QA Engineer', 'Software Test Engineer', 'QA Automation Engineer', 'Manual Tester', 'SDET'] },
  { key: 'dev', label: 'Software Development',
    terms: ['software developer', 'software engineer', 'developer', 'programmer', 'full stack', 'frontend', 'front-end', 'backend', 'back-end', 'react', 'node.js', 'angular', 'java developer', 'python developer', '.net', 'web developer', 'mobile developer', 'android developer', 'ios developer',
      'java', 'advanced java', 'spring boot', 'hibernate', 'servlets', 'jsp', 'web development', 'html', 'css', 'javascript', 'typescript', 'rest api development', 'microservices'],
    titles: ['Software Developer', 'Software Engineer', 'Full Stack Developer', 'Web Developer', 'Backend Developer'] },
  { key: 'data', label: 'Data & Analytics',
    terms: ['data analyst', 'data analysis', 'analisis data', 'data scientist', 'business analyst', 'power bi', 'tableau', 'excel dashboard', 'statistics', 'statistik', 'machine learning', 'reporting analyst', 'mis',
      'bi engineer', 'bi developer', 'business intelligence', 'dax', 'power query', 'data engineer', 'data engineering', 'etl', 'data warehouse', 'data warehousing', 'databricks', 'azure data factory', 'ssrs', 'semantic model', 'semantic modeling', 'analytics', 'data modeling', 'pyspark', 'looker', 'snowflake',
      'data conversion', 'data migration', 'data validation', 'data cleansing', 'data cleaning', 'data quality', 'data processing', 'data extraction', 'data reconciliation'],
    titles: ['Data Analyst', 'Power BI Developer', 'BI Engineer', 'Data Engineer', 'Business Analyst', 'MIS Executive'] },
  { key: 'admin', label: 'Administration & Office',
    terms: ['administrative', 'administration', 'administrasi', 'admin', 'office assistant', 'data entry', 'input data', 'clerk', 'receptionist', 'secretary', 'sekretaris', 'filing', 'invoice', 'back office', 'office administrator', 'administrator', 'administrative assistant', 'office manager', 'staf administrasi', 'rekap'],
    titles: ['Administrative Assistant', 'Admin Executive', 'Office Administrator', 'Data Entry Operator', 'Back Office Executive'] },
  { key: 'education', label: 'Teaching & Education',
    terms: ['teacher', 'tutor', 'teaching', 'lecturer', 'trainer', 'educator', 'guru', 'mengajar', 'pendidikan', 'les privat', 'curriculum', 'students', 'siswa', 'pengajar', 'instructor'],
    titles: ['Teacher', 'Tutor', 'Academic Coordinator', 'Trainer', 'Teaching Assistant'] },
  { key: 'comms', label: 'Communications, PR & Content',
    terms: ['communication', 'communications', 'komunikasi', 'public relations', 'hubungan masyarakat', 'humas', 'pr officer', 'journalist', 'jurnalis', 'content writer', 'copywriter', 'media relations', 'social media', 'media sosial', 'content creator', 'broadcast'],
    titles: ['Communications Officer', 'Public Relations Officer', 'Content Writer', 'Social Media Executive', 'Communications Executive'] },
  { key: 'marketing', label: 'Marketing',
    terms: ['marketing', 'pemasaran', 'digital marketing', 'seo', 'sem', 'brand', 'campaign', 'market research', 'growth', 'performance marketing'],
    titles: ['Marketing Executive', 'Digital Marketing Executive', 'Marketing Coordinator', 'Brand Executive', 'SEO Executive'] },
  { key: 'sales', label: 'Sales & Business Development',
    terms: ['sales', 'penjualan', 'business development', 'account manager', 'lead generation', 'inside sales', 'telesales', 'target', 'retail sales'],
    titles: ['Sales Executive', 'Business Development Executive', 'Inside Sales Representative', 'Account Executive', 'Sales Coordinator'] },
  { key: 'support', label: 'Customer Service & Support',
    terms: ['customer service', 'customer support', 'layanan pelanggan', 'pelayanan', 'call center', 'call centre', 'helpdesk', 'help desk', 'customer care', 'client service', 'technical support', 'pelayanan publik'],
    titles: ['Customer Service Representative', 'Customer Support Executive', 'Customer Care Executive', 'Helpdesk Executive', 'Client Service Executive'] },
  { key: 'hr', label: 'Human Resources',
    terms: ['human resources', 'hr ', 'recruiter', 'recruitment', 'talent acquisition', 'payroll', 'sumber daya manusia', 'sdm', 'rekrutmen', 'onboarding'],
    titles: ['HR Executive', 'Recruiter', 'Talent Acquisition Executive', 'HR Assistant', 'HR Coordinator'] },
  { key: 'finance', label: 'Finance & Accounting',
    terms: ['accountant', 'accounting', 'akuntansi', 'finance', 'keuangan', 'tax', 'pajak', 'financial audit', 'internal audit', 'statutory audit', 'audit assistant', 'bookkeeping', 'accounts payable', 'accounts receivable', 'tally', 'gst'],
    titles: ['Accountant', 'Accounts Executive', 'Finance Executive', 'Accounts Assistant', 'Audit Assistant'] },
  { key: 'design', label: 'Design',
    terms: ['graphic design', 'graphic designer', 'desain', 'ui/ux', 'ux designer', 'ui designer', 'figma', 'photoshop', 'illustrator', 'canva', 'video editing'],
    titles: ['Graphic Designer', 'UI/UX Designer', 'Visual Designer', 'Video Editor', 'Creative Designer'] },
  { key: 'research', label: 'Research & Field Work',
    terms: ['enumerator', 'survey', 'survei', 'surveyor', 'field officer', 'field data', 'pendataan', 'wawancara', 'research assistant', 'researcher', 'penelitian', 'data collection', 'responden'],
    titles: ['Field Officer', 'Research Assistant', 'Survey Enumerator', 'Field Executive', 'Data Collection Executive'] },
  { key: 'ops', label: 'Operations & Logistics',
    terms: ['operations', 'operasional', 'logistics', 'logistik', 'supply chain', 'procurement', 'inventory', 'warehouse', 'dispatch', 'coordinator'],
    titles: ['Operations Executive', 'Operations Coordinator', 'Logistics Coordinator', 'Procurement Executive', 'Supply Chain Executive'] },
];
const BY_KEY = Object.fromEntries(FIELDS.map((f) => [f.key, f]));

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const termRe = (t) => new RegExp(`(?<![a-z0-9])${esc(t.trim())}(?![a-z0-9])`, 'i');
const RE = Object.fromEntries(FIELDS.map((f) => [f.key, f.terms.map(termRe)]));

// Scores every field from the resume: job titles count 4x, everything else 1x (capped per term).
function detectFields(text, roles = []) {
  const t = String(text || '').toLowerCase();
  const titles = roles.join(' \n ').toLowerCase();
  const scores = FIELDS.map((f) => {
    let s = 0;
    for (const re of RE[f.key]) {
      if (re.test(titles)) s += 4;
      const n = (t.match(new RegExp(re.source, 'gi')) || []).length;
      s += Math.min(3, n);
    }
    return { key: f.key, label: f.label, score: s };
  }).filter((x) => x.score >= 3).sort((a, b) => b.score - a.score);
  // Keep fields at least 40% as strong as the top one (a resume can span 2-3 fields).
  return scores.filter((x) => x.score >= scores[0]?.score * 0.4).slice(0, 3);
}

// Job titles to search: your real resume titles first, then typical titles for your fields.
function suggestTitles(roles, fields, max = 6) {
  const out = [];
  const add = (t) => {
    // Search the role, not the seniority: "Senior BI Engineer" -> "BI Engineer"; project roles like "Data Lead" are skipped.
    let clean = String(t || '').replace(/\s*[–—-]\s*(regsosek|20\d\d|intern(ship)?\b).*$/i, '').replace(/\b(intern|trainee)\b/i, '')
      .replace(/^(senior|sr\.?|junior|jr\.?|principal|lead|staff)\s+/i, '').replace(/\s{2,}/g, ' ').trim();
    if (/\b(lead|head|manager|director)$/i.test(clean) && clean.split(/\s+/).length <= 2) clean = '';
    // "Administrative Intern" -> "Administrative" -> "Administrative Assistant" (an adjective alone isn't a job title).
    if (/^[A-Za-z]+(ive|al|ary)$/i.test(clean)) clean = `${clean} Assistant`;
    if (clean.length >= 3 && clean.length <= 60 && !out.some((x) => x.toLowerCase() === clean.toLowerCase())) out.push(clean);
  };
  roles.slice(0, 3).forEach(add);
  for (const f of fields) BY_KEY[f.key].titles.slice(0, f === fields[0] ? 3 : 2).forEach(add);
  return out.slice(0, max);
}

// ---------------------------------------------------------------- relevance of a posting to your target roles
const STOP = new Set(['and', 'or', 'the', 'of', 'for', 'in', 'a', 'an', 'to', 'with', 'at', '&', '-', 'i', 'ii', 'iii', 'senior', 'junior', 'sr', 'jr', 'lead', 'staff', 'executive', 'officer', 'specialist', 'associate', 'assistant', 'manager', 'coordinator', 'engineer', 'representative', 'remote', 'hybrid', 'm/w/d', 'm/f/d', 'f/m/d', 'w/m/d']);
const words = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9+#./ ]/g, ' ').split(/\s+/).filter((w) => w.length >= 2 && !STOP.has(w));

// True if the posting title shares a meaningful word with a target role or your fields' terms.
function titleRelevant(title, profile) {
  const tw = new Set(words(title));
  if (!tw.size) return false;
  const mine = (profile.careerFields || []).filter((k) => BY_KEY[k]);
  const hitsMine = mine.some((k) => fieldMatches(title, k));
  // A title clearly from another field ("QA Analyst" for a data profile) doesn't fit, unless it also matches yours.
  if (mine.length && !hitsMine && FIELDS.some((f) => !mine.includes(f.key) && fieldMatches(title, f.key))) return false;
  if (hitsMine) return true;
  // Share enough words with one of your titles: 2 words, or 1 if the title has a single meaningful word ("BI Engineer").
  const sharesWith = (t) => { const w = words(t); return w.length && w.filter((x) => tw.has(x)).length >= Math.min(2, w.length); };
  if ((profile.targetRoles || []).some(sharesWith)) return true;
  return mine.some((k) => BY_KEY[k].titles.some(sharesWith));
}

// Is QA one of this person's fields? (QA-specific filters, headline and interview questions only apply then.)
function fieldMatches(title, key) {
  return !!RE[key] && RE[key].some((re) => re.test(title));
}

function isQaProfile(profile) {
  const f = profile.careerFields;
  if (Array.isArray(f)) return f.includes('qa'); // the career field comes from the resume; no QA default
  return (profile.targetRoles || []).some((r) => /\b(qa|test|tester|testing|sdet|quality)\b/i.test(r));
}

function fieldLabels(profile) {
  return (profile.careerFields || []).map((k) => (BY_KEY[k] || {}).label).filter(Boolean);
}

module.exports = { FIELDS, BY_KEY, detectFields, suggestTitles, titleRelevant, fieldMatches, isQaProfile, fieldLabels };
