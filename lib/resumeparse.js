'use strict';
// Heuristic resume parser: turns plain resume text into proposed profile values.
// It never invents data - a field is only proposed when it is found in the text.
const { SKILLS } = require('./skills');

// English + Indonesian month names (Mei, Agustus, Oktober, Desember).
const MON = '(?:jan|feb|mar|apr|may|mei|jun|jul|aug|agu|sep|sept|oct|okt|nov|dec|des)[a-z]*\\.?';
const DATE = `(?:${MON}\\s*['’]?\\s*\\d{2,4}|\\d{1,2}\\s*[/.-]\\s*\\d{4}|(?:19|20)\\d{2})`;
// Some PDF fonts turn the dash into a stray letter ("Jan 2023 t Aug 2026"), so a lone t/v between dates also counts.
const RANGE_RE = new RegExp(`(${DATE})\\s*(?:-|–|—|to|till|until|sampai|hingga|s\\/d|\\s[tv](?=\\s))\\s*(present|current|currently|till date|to date|now|ongoing|saat ini|sekarang|${DATE})`, 'i');
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
const MONTH_LABEL = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const BULLET_RE = /^\s*(?:[-•●▪◦‣∙*–—>➢✓✔→]|\d{1,2}[.)])\s+/;
const ROLE_RE = /\b(engineer|tester|analyst|qa|q\.a|sdet|developer|intern|associate|specialist|consultant|lead|executive|trainee|automation|quality|tutor|teacher|assistant|officer|coordinator|administrator|enumerator|manager|designer|staff|accountant|auditor|recruiter|representative|agent|advisor|adviser|architect|scientist|programmer|administrator|operator|technician|supervisor|clerk|receptionist|secretary|nurse|pharmacist|doctor|lecturer|professor|instructor|trainer|counsellor|counselor|writer|editor|journalist|marketer|salesperson|cashier|driver|chef|mechanic|electrician|planner|buyer|merchandiser|controller|head|director|partner|owner|founder|freelancer|volunteer|apprentice|fellow|researcher|surveyor|enumerator|banker|underwriter|actuary|economist|statistician|strategist|copywriter|photographer|animator|artist)\b/i;
const DEGREE_RE = /\b(b\.?\s?e\b|b\.?\s?tech|m\.?\s?tech|m\.?\s?e\b|b\.?\s?sc|m\.?\s?sc|bca|mca|mba|bba|b\.?\s?com|m\.?\s?com|bachelor|master|diploma|ph\.?\s?d|b\.?\s?s\b|m\.?\s?s\b|hsc|sslc|12th|10th)/i;
const INST_RE = /\b(college|university|institute|institution|school|academy|iit|nit|iiit|polytechnic|vidyalaya)\b/i;
const CITY_RE = /\b(chennai|bangalore|bengaluru|hyderabad|pune|mumbai|noida|gurgaon|gurugram|delhi|new delhi|kolkata|coimbatore|kochi|trivandrum|madurai|trichy|tiruchirappalli|salem|vellore|mysore|ahmedabad|jaipur|dubai|abu dhabi|sharjah|jakarta|surabaya|bandung|medan|palembang|yogyakarta|semarang|makassar|london|manchester)\b/i;
const UAE_CITY_RE = /\b(dubai|abu dhabi|sharjah)\b/i;
const ID_CITY_RE = /\b(jakarta|surabaya|bandung|medan|palembang|yogyakarta|semarang|makassar)\b/i;
const UK_CITY_RE = /\b(london|manchester)\b/i;

// Heading keyword -> section. Order matters ("skills summary" must hit skills first).
const HEADINGS = [
  // English headings, plus common Indonesian ones (Pengalaman Kerja, Pendidikan, Keahlian, ...).
  ['projects', /^((academic |personal |key |major |professional )?projects?( undertaken)?|proyek|projek)$/i],
  ['skills', /^((technical|core|key|professional|it|software) )?(skills|skill ?set|competencies|expertise|skills summary|skills ?(&|and) ?tools|tools ?(&|and) ?technologies|technologies|technical proficiency|tools)$|^(keahlian|keterampilan|kemampuan|kompetensi)( teknis| inti)?$/i],
  ['experience', /^((work|professional|relevant|industry) )?(experience|employment( history)?|work history|career history|experience details)$|^pengalaman( kerja| profesional| organisasi)?$/i],
  ['education', /^(education(al)?( background| qualifications?| details)?|academic( qualifications?| background| details)?|qualifications?|pendidikan( formal)?|riwayat pendidikan)$/i],
  ['certifications', /^(certifications?|certificates?|certifications? ?(&|and) ?(training|courses)|courses|trainings?|licenses?( ?(&|and) ?certifications)?|sertifikasi|sertifikat|pelatihan)$/i],
  ['achievements', /^(achievements?|key achievements|awards?( ?(&|and) ?(recognition|achievements))?|accomplishments|honou?rs( ?(&|and) ?awards)?|recognitions?|prestasi|penghargaan)$/i],
  ['summary', /^((professional|career|profile|executive) )?(summary|profile|objective|about( me)?|overview)$|^(profil( singkat| diri)?|ringkasan|tentang saya)$/i],
  ['other', /^(personal (details|information|profile)|declaration|languages?( known)?|hobbies|interests|references|strengths|extra[- ]curricular( activities)?|bahasa|data diri|organisasi)$/i],
];

function headingOf(line) {
  const l = line.replace(/^[^A-Za-z]+/, '').replace(/[\s:–—-]+$/, '').trim();
  if (!l || l.length > 45) return null;
  for (const [key, re] of HEADINGS) if (re.test(l)) return key;
  return null;
}

function splitSections(text) {
  const sections = { header: [] };
  let cur = 'header';
  for (const raw of text.split('\n')) {
    // Some DOCX exports glue field codes onto lines: "12345678901JOHN SMITH", "12345-6789ACME LTD".
    const line = raw.replace(/\t/g, ' ').replace(/\s{2,}/g, ' ').trim().replace(/^[\d-]{5,}(?=[A-Z])/, '');
    if (!line) continue;
    const h = headingOf(line);
    if (h) { cur = h; sections[cur] = sections[cur] || []; continue; }
    (sections[cur] = sections[cur] || []).push(line);
  }
  return sections;
}

const stripBullet = (l) => l.replace(BULLET_RE, '').trim();

// "(1 Year 4 Months)", "2 yrs", "18 months", "1.5 years" -> a job length instead of dates.
const DURATION_RE = /\(?\s*\b(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b(?:\s*(?:and\s*)?(\d+)\s*(?:months?|mos?)\b)?\s*\)?|\(?\s*\b(\d+)\s*(?:months?|mos?)\b\s*\)?/i;
function durationMonths(l) {
  const m = String(l).match(DURATION_RE);
  if (!m) return null;
  if (m[3]) return Number(m[3]);
  return Math.round(Number(m[1]) * 12 + Number(m[2] || 0));
}
// "Company – Role", "Role | Company", "Role at Company": a job heading line (not a bullet, not a sentence).
function isJobHeading(l) {
  const s = String(l || '').trim();
  if (!s || BULLET_RE.test(s) || s.length > 120 || /[.;:]$/.test(s)) return false;
  const sides = s.replace(DURATION_RE, ' ').split(/\s+[–—-]\s+|\s*\|\s*|\s+(?:at|@)\s+/).map((x) => x.trim()).filter(Boolean);
  return sides.length >= 2 && sides.length <= 4 && sides.some((x) => ROLE_RE.test(x)) && sides.every((x) => x.split(/\s+/).length <= 8);
}

function parseDate(s) {
  if (!s) return null;
  const t = s.toLowerCase();
  if (/present|current|till|to date|now|ongoing|saat ini|sekarang/.test(t)) return { date: new Date(), present: true };
  const ID_MONTHS = { mei: 4, agu: 7, okt: 9, des: 11 }; // Indonesian spellings
  let mi = MONTHS.findIndex((m) => t.includes(m));
  if (mi < 0) { const k = Object.keys(ID_MONTHS).find((m) => t.includes(m)); if (k) mi = ID_MONTHS[k]; }
  let year = (t.match(/(19|20)\d{2}/) || [])[0];
  if (!year) { const y2 = t.match(/['’]?\s*(\d{2})\b/); if (y2) year = `20${y2[1]}`; }
  if (!year) return null;
  let month = mi;
  const num = t.match(/^(\d{1,2})\s*[/.-]/);
  if (mi < 0 && num) month = Math.min(11, Math.max(0, Number(num[1]) - 1));
  return { date: new Date(Number(year), month < 0 ? 0 : month, 1), hasMonth: month >= 0, present: false };
}

function formatStart(p) {
  return p.hasMonth ? `${MONTH_LABEL[p.date.getMonth()]} ${p.date.getFullYear()}` : String(p.date.getFullYear());
}

function detectSkills(text) {
  return SKILLS.filter((s) => s.patterns.some((p) => p.test(text)));
}

function parseContact(text, headerLines) {
  const top = headerLines.slice(0, 8);
  const email = (text.match(/[\w.+-]+@[\w-]+\.[\w.-]+\w/) || [''])[0];
  const phone = [...text.matchAll(/\+?\d[\d\s().-]{8,16}\d/g)].map((m) => m[0].trim()).find((p) => p.replace(/\D/g, '').length >= 10 && p.replace(/\D/g, '').length <= 13) || '';
  const linkedin = (text.match(/(?:https?:\/\/)?(?:www\.)?linkedin\.com\/in\/[\w%-]+/i) || [''])[0].replace(/^https?:\/\/(www\.)?/i, '');
  const github = (text.match(/(?:https?:\/\/)?(?:www\.)?github\.com\/[\w-]+/i) || [''])[0].replace(/^https?:\/\/(www\.)?/i, '');
  const nameLine = top.find((l) => /^[A-Za-z][A-Za-z.'-]*(\s+[A-Za-z][A-Za-z.'-]*){0,3}$/.test(l) && l.length <= 40 && !headingOf(l) && !ROLE_RE.test(l));
  const name = nameLine ? nameLine.replace(/\b([a-z])([a-z]*)/gi, (m, a, b) => (m === m.toUpperCase() && m.length > 1 ? a + b.toLowerCase() : m)) : '';
  let location = '';
  for (const l of [...top, ...text.split('\n').slice(0, 15)]) {
    const m = l.match(CITY_RE);
    if (m) {
      const city = m[1].replace(/\b\w/g, (c) => c.toUpperCase());
      location = `${city}, ${UAE_CITY_RE.test(city) ? 'UAE' : ID_CITY_RE.test(city) ? 'Indonesia' : UK_CITY_RE.test(city) ? 'UK' : 'India'}`;
      break;
    }
  }
  return { name, email, phone, linkedin, github, location };
}

// Current job = the first dated block in the experience section.
function parseExperience(lines) {
  const out = { role: '', company: '', start: null, end: null, months: null, bullets: [] };
  if (!lines || !lines.length) return out;
  let dateIdx = lines.findIndex((l) => RANGE_RE.test(l));
  if (dateIdx >= 0) {
    const m = lines[dateIdx].match(RANGE_RE);
    out.start = parseDate(m[1]);
    out.end = parseDate(m[2]);
  }
  // Resumes without dates give a length instead: "Acme Solutions – Data Analyst (1 Year 4 Months)".
  const durIdx = dateIdx >= 0 ? -1 : lines.slice(0, 6).findIndex((l) => !BULLET_RE.test(l) && DURATION_RE.test(l));
  const jobHead = dateIdx >= 0 ? -1 : durIdx >= 0 ? durIdx : lines.slice(0, 3).findIndex(isJobHeading);
  if (durIdx >= 0) out.months = durationMonths(lines[durIdx]);

  // Title/company usually sit within 2 lines of the date line (or at the top of the section).
  const anchor = dateIdx >= 0 ? dateIdx : Math.max(0, jobHead);
  // Header lines are short (title, company, location) or carry the date; long sentences are bullets.
  const isHeaderLine = (l) => !BULLET_RE.test(l) && (RANGE_RE.test(l) || l.length < 45 || (jobHead >= 0 && l === lines[jobHead]));
  const headerLines = lines.slice(Math.max(0, anchor - 2), anchor + 2).filter(isHeaderLine);
  const candidates = headerLines.map((l) => l.replace(RANGE_RE, '').replace(DURATION_RE, ' ').replace(/[()]/g, ' ').trim());
  const keep = (p) => p && /[A-Za-z]/.test(p) && !CITY_RE.test(p) && !/^(india|uae|remote|hybrid|onsite)$/i.test(p) && !new RegExp(`^${DATE}$`, 'i').test(p);
  // Company: a line that looks like an organisation wins ("BrightPeople Consulting, Pune"); otherwise a non-title
  // piece from another line than the title; only then a piece of the title's own line ("HR Executive - Talent Acquisition"
  // is a title with a specialisation, not a company).
  const ORG_RE = /\b(pvt|private|ltd|limited|llp|inc|corp|corporation|company|co\.|group|technologies|technology|solutions|services|systems|consulting|consultancy|labs?|software|analytics|bank|university|college|school|hospital|foundation|agency|enterprises?|industries|global|india)\b/i;
  const companyCands = [];
  let roleLine = -1;
  candidates.forEach((c, li) => {
    // Split on strong separators first ("Role at Company", "Role | Company, City").
    const parts = c.split(/\s+(?:at|@)\s+|\s*[|,•·]\s*|\s+v\s+(?=[A-Z])/).map((p) => p.trim()).filter(keep);
    for (const part of parts) {
      // A dash can be inside a title ("Associate – QA Automation") or between title and company.
      const sides = part.split(/\s+[–—-]\s+/).map((x) => x.trim()).filter(keep);
      const pieces = sides.length > 1 && sides.every((x) => ROLE_RE.test(x)) ? [part] : sides;
      for (const raw of pieces) {
        const p = raw.replace(/\s{2,}/g, ' ').trim();
        if (!out.role && ROLE_RE.test(p) && p.length <= 70) { out.role = p; roleLine = li; }
        else if (!ROLE_RE.test(p) && p.length <= 50) companyCands.push({ p, li, org: ORG_RE.test(p) });
      }
    }
  });
  const pick = companyCands.find((x) => x.org) || companyCands.find((x) => x.li !== roleLine) || companyCands[0];
  if (pick) out.company = pick.p;

  // Bullets: explicit bullet markers, or long sentences (Word lists lose their markers when extracted).
  const usedHeader = new Set(headerLines);
  let started = false;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (RANGE_RE.test(l) && i > anchor && started) break; // next (older) job starts
    if (dateIdx < 0 && i > anchor && started && !BULLET_RE.test(l) && (DURATION_RE.test(l) || isJobHeading(l))) break; // next job (no dates)
    if (usedHeader.has(l)) continue;
    const prev = out.bullets[out.bullets.length - 1];
    // A line without a bullet marker that starts lower-case (or follows an unfinished sentence) continues the previous bullet.
    const continues = prev && !BULLET_RE.test(l) && !RANGE_RE.test(l) && (/^[a-z(&]/.test(l) || /[,;:&\-–(]$|\b(and|or|of|to|the|with|for|in|by|a|an)$/i.test(prev));
    if (continues) {
      out.bullets[out.bullets.length - 1] = `${prev} ${l}`;
    } else if (BULLET_RE.test(l) || (l.length >= 45 && !RANGE_RE.test(l))) {
      out.bullets.push(stripBullet(l));
      started = true;
    }
    if (out.bullets.length >= 12) break;
  }
  out.bullets = out.bullets.map((b) => b.replace(/\s+/g, ' ').replace(/^(.)/, (c) => c.toUpperCase())).filter((b) => b.length >= 20);
  return out;
}

function parseEducation(lines) {
  if (!lines || !lines.length) return null;
  let degree = '';
  let institution = '';
  for (const l of lines.slice(0, 8)) {
    const parts = l.replace(RANGE_RE, '').split(/\s*[|,–—]\s*|\s+-\s+|\s+from\s+/i).map(stripBullet).filter(Boolean);
    const noYear = (p) => p.replace(/\s*\(?(19|20)\d{2}\)?\s*$/, '').trim();
    for (let k = 0; k < parts.length; k++) {
      const p = parts[k];
      if (!degree && DEGREE_RE.test(p) && !/^(hsc|sslc|12th|10th)/i.test(p)) {
        degree = noYear(p);
        const next = parts[k + 1];
        const plain = next && !CITY_RE.test(next) && !/(19|20)\d{2}|cgpa|gpa|%/i.test(next) && next.length <= 60;
        // A bare degree ("Bachelor of Engineering", "B.Sc") is followed by its specialisation ("Information Technology").
        // A degree that already names it ("MBA Human Resource Management") is followed by the institution ("Symbiosis").
        const bare = /^(b\.?\s?e|b\.?\s?tech|m\.?\s?e|m\.?\s?tech|b\.?\s?sc|m\.?\s?sc|b\.?\s?com|m\.?\s?com|b\.?\s?a|m\.?\s?a|bca|mca|bba|mba|bachelor of (engineering|technology|science|arts|commerce)|master of (engineering|technology|science|arts|commerce|business administration))\.?$/i.test(degree);
        if (plain && !INST_RE.test(next) && bare) { degree += `, ${next}`; k++; }
        else if (plain && !institution && /^[A-Z]/.test(next)) { institution = noYear(next); k++; }
      } else if (!institution && INST_RE.test(p)) institution = noYear(p);
    }
    if (degree && institution) break;
  }
  // Graduation year: the latest year mentioned near the degree.
  const years = (lines.slice(0, 6).join(' ').match(/(19|20)\d{2}/g) || []).map(Number);
  const year = years.length ? String(Math.max(...years)) : '';
  if (!degree && !institution) return null;
  // "College (2018–2022)" leaves "()" once the years are taken out.
  const tidy = (x) => String(x || '').replace(/\(\s*[–—-]?\s*\)/g, '').replace(/\s{2,}/g, ' ').replace(/[\s,–—-]+$/, '').trim();
  return { degree: tidy(degree), institution: tidy(institution), year };
}

function listItems(lines, max = 10) {
  if (!lines) return [];
  const items = [];
  for (const l of lines) {
    const t = stripBullet(l);
    if (!BULLET_RE.test(l) && items.length && /^[a-z(]/.test(t)) items[items.length - 1] += ` ${t}`;
    else if (t.length >= 3 && t.length <= 200) items.push(t);
    if (items.length >= max) break;
  }
  return items;
}

function yearsBetween(start, end) {
  const months = (end.getFullYear() - start.getFullYear()) * 12 + (end.getMonth() - start.getMonth());
  return Math.max(0, months);
}

// Keywords = every item listed in the resume's skills section ("TestRail", "UAT", "JSON", ...).
// Category labels like "API Testing:" or "Tools and Methodologies:" are dropped.
function extractKeywords(lines) {
  const out = [];
  const seen = new Set();
  for (const raw of lines) {
    let line = stripBullet(raw).trim();
    if (!line || /:$/.test(line)) continue; // a label on its own line
    const m = line.match(/^([A-Za-z][A-Za-z &/-]{1,40}):\s*(.+)$/);
    if (m && m[1].split(/\s+/).length <= 5) line = m[2];
    for (let part of line.split(/\s*[,|;•·]\s*/)) {
      part = part.replace(/^(and|or)\s+/i, '').replace(/[.\s]+$/, '')
        .replace(/\b([A-Za-z]{3,}) ([a-z]{1,2})\b(?![A-Za-z])/g, '$1$2') // PDF splits: "Modelin g" -> "Modeling"
        .trim();
      if (part.length < 2 || part.length > 40 || part.split(/\s+/).length > 5 || !/[A-Za-z]/.test(part)) continue;
      const k = part.toLowerCase();
      if (seen.has(k)) continue;
      seen.add(k);
      out.push(part);
      if (out.length >= 60) return out;
    }
  }
  return out;
}

// Every job title on the resume (newest first): the short line just above each date range.
function parseAllRoles(lines) {
  const roles = [];
  (lines || []).forEach((l, i) => {
    if (!RANGE_RE.test(l)) return;
    const near = [l.replace(RANGE_RE, ''), lines[i - 1], lines[i - 2]].filter((x) => x && !BULLET_RE.test(x) && x.length <= 80);
    for (const cand of near) {
      const piece = cand.replace(new RegExp(RANGE_RE.source, 'gi'), ' ').split(/\s+(?:at|@)\s+|\s*[|,•·]\s*|\s+[–—-]\s+|\s+v\s+(?=[A-Z])/).map((p) => p.replace(/[()]/g, ' ').replace(/\s{2,}/g, ' ').trim()).find((p) => ROLE_RE.test(p) && p.length <= 60);
      if (piece) { if (!roles.some((r) => r.toLowerCase() === piece.toLowerCase())) roles.push(piece); break; }
    }
  });
  return roles.slice(0, 6);
}

// General (non-technical) skills found anywhere in the resume, named in English because postings are.
const GENERAL_SKILLS = [
  ['Microsoft Excel', /\b(ms |microsoft )?excel\b/i], ['Microsoft Word', /\b(ms |microsoft )word\b/i], ['PowerPoint', /\bpower ?point\b/i],
  ['Google Sheets', /google sheets?/i], ['Data entry', /data entry|input data|entri data/i], ['Report writing', /report writing|penyusunan laporan|menyusun laporan/i],
  ['Documentation', /documentation|pengelolaan dokumen|dokumentasi/i], ['Administration', /\badministration\b|\badministrasi\b/i],
  ['Interpersonal communication', /interpersonal|komunikasi interpersonal/i], ['Communication', /\bcommunication skills?\b|\bkomunikasi\b/i],
  ['Public relations', /public relations|hubungan masyarakat|\bhumas\b/i], ['Public service', /public service|pelayanan publik/i],
  ['Customer service', /customer service|layanan pelanggan|pelayanan pelanggan/i], ['Coordination', /\bcoordination\b|\bkoordinasi\b/i],
  ['Teaching', /\bteaching\b|\bmengajar\b/i], ['Tutoring', /\btutor(ing)?\b|les privat/i], ['Lesson planning', /lesson plan|materi pembelajaran|menyusun materi/i],
  ['Interviewing', /\binterview(ing)? (respondents|candidates)|wawancara/i], ['Data collection', /data collection|pendataan|pengumpulan data/i],
  ['Information management', /information management|pengelolaan informasi/i], ['Scheduling', /\bscheduling\b|penjadwalan/i],
  ['Teamwork', /\bteamwork\b|kerja sama tim|kerjasama tim/i], ['Leadership', /\bleadership\b|kepemimpinan/i], ['Time management', /time management|manajemen waktu/i],
  ['Problem solving', /problem[- ]solving|pemecahan masalah/i], ['Public speaking', /public speaking|berbicara di depan umum/i],
  ['Presentation', /\bpresentation(s)?\b|presentasi/i], ['Negotiation', /\bnegotiation\b|negosiasi/i], ['Social media', /social media|media sosial/i],
  ['Content writing', /content writing|copywriting|penulisan konten/i], ['Canva', /\bcanva\b/i], ['Photoshop', /photoshop/i], ['Figma', /\bfigma\b/i],
  ['Tally', /\btally\b/i], ['SAP', /\bsap\b/i], ['Bookkeeping', /bookkeeping|pembukuan/i], ['Invoicing', /\binvoic(e|es|ing)\b/i],
  ['Recruitment', /\brecruit(ment|ing)\b|rekrutmen/i], ['Sales', /\bsales\b|penjualan/i], ['Marketing', /\bmarketing\b|pemasaran/i],
  ['SEO', /\bseo\b/i], ['Power BI', /power ?bi/i], ['Tableau', /\btableau\b/i], ['Statistics', /\bstatistic(s|al)\b|\bstatistik\b/i],
];
function generalSkills(text) {
  return GENERAL_SKILLS.filter(([, re]) => re.test(text)).map(([name]) => name);
}

function parseResume(text, profile) {
  // Remove DOCX field-code numbers glued to line starts everywhere (they were read as phone numbers).
  const t = String(text || '').replace(/\r\n?/g, '\n').slice(0, 100000)
    .split('\n').map((l) => l.replace(/^(\s*)[\d-]{5,}(?=[A-Z])/, '$1')).join('\n');
  const s = splitSections(t);
  const contact = parseContact(t, s.header || []);
  const exp = parseExperience(s.experience);
  const edu = parseEducation(s.education);
  const notes = [];

  // Experience length: prefer an explicit "2+ years of experience" statement, else compute from dates.
  let expYears = null;
  let expText = '';
  // "3 years of experience", also in words ("over one year of professional experience").
  const WORDS = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10 };
  const summaryText = (s.summary || s.header || []).join(' ').replace(/\b(one|two|three|four|five|six|seven|eight|nine|ten)\b(?=\s*\+?\s*(?:years?|yrs?)\b)/gi, (w) => String(WORDS[w.toLowerCase()]));
  const stated = summaryText.match(/(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)(?:\s+of)?\s+(?:\w+\s+){0,3}experience/i);
  const yrsText = (n) => (n === 1 ? '1 year' : `${n} years`);
  const lenText = (months) => {
    const y = Math.floor(months / 12); const mo = months % 12;
    return [y && yrsText(y), mo && `${mo} month${mo === 1 ? '' : 's'}`].filter(Boolean).join(' ') || '0 months';
  };
  if (exp.months) {
    // The job's own length ("(1 Year 4 Months)") is more exact than a rounded summary line.
    expYears = Math.round((exp.months / 12) * 10) / 10;
    expText = lenText(exp.months);
  } else if (stated) { expYears = Number(stated[1]); expText = yrsText(Number(stated[1])); }
  else if (exp.start) {
    const months = yearsBetween(exp.start.date, (exp.end && exp.end.date) || new Date());
    expYears = Math.round((months / 12) * 2) / 2;
    expText = months < 12 ? `${months} months` : `${expYears} years`;
    notes.push(`Experience calculated from your dates (${months} months at the current job). Adjust if you have earlier experience.`);
  }

  const fields = [];
  const add = (path, label, value) => { if (value !== undefined && value !== null && String(value).trim() !== '') fields.push({ path, label, value: String(value).trim() }); };
  add('contact.name', 'Full name', contact.name);
  add('contact.email', 'Email', contact.email);
  add('contact.phone', 'Phone', contact.phone);
  add('contact.linkedin', 'LinkedIn', contact.linkedin);
  add('contact.github', 'GitHub', contact.github);
  add('location', 'Location', contact.location);
  add('currentCompany', 'Current company', exp.company);
  add('currentRole', 'Current role', exp.role);
  if (exp.start) add('experience.0.start', 'Start date (current job)', formatStart(exp.start));
  add('experienceText', 'Experience (text)', expText);
  // Notice period, only when the resume states it ("Notice period: 30 days", "Immediate joiner").
  const np = t.match(/notice period\s*[:\-–]?\s*(\d{1,3}\s*(?:days?|weeks?|months?))/i);
  if (np) add('noticePeriod', 'Notice period', np[1].replace(/\s+/g, ' '));
  else if (/\bimmediate(?:ly)?\s*(?:joiner|joining|available|start)|(?:date of joining|availability|joining date)\s*:?\s*immediate|no notice period/i.test(t)) add('noticePeriod', 'Notice period', 'Immediate');
  if (expYears !== null) add('experienceYears', 'Experience (years)', expYears);
  if (edu) {
    add('education.0.degree', 'Degree', edu.degree);
    add('education.0.institution', 'Institution', edu.institution);
    add('education.0.year', 'Graduation year', edu.year);
  }

  // Skills: anything recognised on the resume that the profile says you lack.
  const skillText = (s.skills || []).join('\n');
  // "Core" = listed in the Skills section or used in Experience (=> Strong); only mentioned elsewhere => Working.
  const coreText = [skillText, ...['experience', 'summary', 'certifications', 'projects'].map((k) => (s[k] || []).join('\n'))].join('\n');
  const skills = detectSkills(t).map((sk) => ({
    key: sk.key, label: sk.label, current: (profile.skills && profile.skills[sk.key]) || 'none',
    inSkillsSection: sk.patterns.some((p) => p.test(skillText)),
    core: sk.patterns.some((p) => p.test(coreText)),
  }));

  if (!s.experience) notes.push('No "Experience" heading found, so job details and bullets could not be read. Check your headings.');
  if (!s.education) notes.push('No "Education" heading found.');
  if (exp.company) notes.push(`Current company detected as "${exp.company}". Check it, since layouts with several jobs can confuse the reader.`);

  // Career field(s) and job titles to search, from the titles you've held and what the resume talks about.
  const F = require('./fields');
  const roles = parseAllRoles(s.experience);
  if (exp.role && !roles.some((r) => r.toLowerCase() === exp.role.toLowerCase())) roles.unshift(exp.role);
  const headline = (s.header || []).slice(0, 4).find((l) => ROLE_RE.test(l) && l.length <= 60 && !/@|\d{5}/.test(l));
  const careerFields = F.detectFields(t, headline ? [headline, ...roles] : roles);
  const suggestedTitles = F.suggestTitles(roles, careerFields);

  // Keywords: the skills section's items, plus general skills found anywhere (Excel, data entry, ...).
  const kwList = extractKeywords(s.skills || []);
  for (const g of generalSkills(t)) if (!kwList.some((k) => k.toLowerCase() === g.toLowerCase())) kwList.push(g);

  return {
    fields,
    roles,
    careerFields,
    suggestedTitles,
    keywords: kwList.slice(0, 60),
    bullets: exp.bullets.map((text) => ({ text, tags: detectSkills(text).map((x) => x.key) })),
    achievements: listItems(s.achievements),
    certifications: listItems(s.certifications),
    skills,
    sectionsFound: Object.keys(s).filter((k) => k !== 'header' && k !== 'other'),
    notes,
  };
}

module.exports = { parseResume, detectSkills, extractKeywords };
