"""Heuristic resume parser: turns plain resume text into proposed profile values.
It never invents data - a field is only proposed when it is found in the text."""
import math
import re
from datetime import datetime

from . import util
from .skills import SKILLS, _js_re, _js_trim, _js_len, _js_slice, _truthy

# English + Indonesian month names (Mei, Agustus, Oktober, Desember).
MON = '(?:jan|feb|mar|apr|may|mei|jun|jul|aug|agu|sep|sept|oct|okt|nov|dec|des)[a-z]*\\.?'
DATE = f"(?:{MON}\\s*['’]?\\s*\\d{{2,4}}|\\d{{1,2}}\\s*[/.-]\\s*\\d{{4}}|(?:19|20)\\d{{2}})"
# Some PDF fonts turn the dash into a stray letter ("Jan 2023 t Aug 2026"), so a lone t/v between dates also counts.
RANGE_SRC = f"({DATE})\\s*(?:-|–|—|to|till|until|sampai|hingga|s\\/d|\\s[tv](?=\\s))\\s*(present|current|currently|till date|to date|now|ongoing|saat ini|sekarang|{DATE})"
RANGE_RE = _js_re(RANGE_SRC, 'i')
MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
MONTH_LABEL = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

BULLET_RE = _js_re(r'^\s*(?:[-•●▪◦‣∙*–—>➢✓✔→]|\d{1,2}[.)])\s+')
ROLE_RE = _js_re(r'\b(engineer|tester|analyst|qa|q\.a|sdet|developer|intern|associate|specialist|consultant|lead|executive|trainee|automation|quality|tutor|teacher|assistant|officer|coordinator|administrator|enumerator|manager|designer|staff|accountant|auditor|recruiter|representative|agent|advisor|adviser|architect|scientist|programmer|administrator|operator|technician|supervisor|clerk|receptionist|secretary|nurse|pharmacist|doctor|lecturer|professor|instructor|trainer|counsellor|counselor|writer|editor|journalist|marketer|salesperson|cashier|driver|chef|mechanic|electrician|planner|buyer|merchandiser|controller|head|director|partner|owner|founder|freelancer|volunteer|apprentice|fellow|researcher|surveyor|enumerator|banker|underwriter|actuary|economist|statistician|strategist|copywriter|photographer|animator|artist)\b', 'i')
DEGREE_RE = _js_re(r'\b(b\.?\s?e\b|b\.?\s?tech|m\.?\s?tech|m\.?\s?e\b|b\.?\s?sc|m\.?\s?sc|bca|mca|mba|bba|b\.?\s?com|m\.?\s?com|bachelor|master|diploma|ph\.?\s?d|b\.?\s?s\b|m\.?\s?s\b|hsc|sslc|12th|10th)', 'i')
INST_RE = _js_re(r'\b(college|university|institute|institution|school|academy|iit|nit|iiit|polytechnic|vidyalaya)\b', 'i')
CITY_RE = _js_re(r'\b(chennai|bangalore|bengaluru|hyderabad|pune|mumbai|noida|gurgaon|gurugram|delhi|new delhi|kolkata|coimbatore|kochi|trivandrum|madurai|trichy|tiruchirappalli|salem|vellore|mysore|ahmedabad|jaipur|dubai|abu dhabi|sharjah|jakarta|surabaya|bandung|medan|palembang|yogyakarta|semarang|makassar|london|manchester)\b', 'i')
UAE_CITY_RE = _js_re(r'\b(dubai|abu dhabi|sharjah)\b', 'i')
ID_CITY_RE = _js_re(r'\b(jakarta|surabaya|bandung|medan|palembang|yogyakarta|semarang|makassar)\b', 'i')
UK_CITY_RE = _js_re(r'\b(london|manchester)\b', 'i')

# Heading keyword -> section. Order matters ("skills summary" must hit skills first).
HEADINGS = [
    # English headings, plus common Indonesian ones (Pengalaman Kerja, Pendidikan, Keahlian, ...).
    ['projects', _js_re(r'^((academic |personal |key |major |professional )?projects?( undertaken)?|proyek|projek)$', 'i')],
    ['skills', _js_re(r'^((technical|core|key|professional|it|software) )?(skills|skill ?set|competencies|expertise|skills summary|skills ?(&|and) ?tools|tools ?(&|and) ?technologies|technologies|technical proficiency|tools)$|^(keahlian|keterampilan|kemampuan|kompetensi)( teknis| inti)?$', 'i')],
    ['experience', _js_re(r'^((work|professional|relevant|industry) )?(experience|employment( history)?|work history|career history|experience details)$|^pengalaman( kerja| profesional| organisasi)?$', 'i')],
    ['education', _js_re(r'^(education(al)?( background| qualifications?| details)?|academic( qualifications?| background| details)?|qualifications?|pendidikan( formal)?|riwayat pendidikan)$', 'i')],
    ['certifications', _js_re(r'^(certifications?|certificates?|certifications? ?(&|and) ?(training|courses)|courses|trainings?|licenses?( ?(&|and) ?certifications)?|sertifikasi|sertifikat|pelatihan)$', 'i')],
    ['achievements', _js_re(r'^(achievements?|key achievements|awards?( ?(&|and) ?(recognition|achievements))?|accomplishments|honou?rs( ?(&|and) ?awards)?|recognitions?|prestasi|penghargaan)$', 'i')],
    ['summary', _js_re(r'^((professional|career|profile|executive) )?(summary|profile|objective|about( me)?|overview)$|^(profil( singkat| diri)?|ringkasan|tentang saya)$', 'i')],
    ['other', _js_re(r'^(personal (details|information|profile)|declaration|languages?( known)?|hobbies|interests|references|strengths|extra[- ]curricular( activities)?|bahasa|data diri|organisasi)$', 'i')],
]

_RE_H_LEAD = _js_re(r'^[^A-Za-z]+')
_RE_H_TAIL = _js_re(r'[\s:–—-]+$')


def headingOf(line):
    l = _js_trim(_RE_H_TAIL.sub('', _RE_H_LEAD.sub('', line, count=1), count=1))
    if not l or _js_len(l) > 45:
        return None
    for key, rx in HEADINGS:
        if rx.search(l):
            return key
    return None


_RE_TAB = _js_re(r'\t', 'g')
_RE_WS2 = _js_re(r'\s{2,}', 'g')
_RE_FIELDCODE = _js_re(r'^[\d-]{5,}(?=[A-Z])')


def splitSections(text):
    sections = {'header': []}
    cur = 'header'
    for raw in text.split('\n'):
        # Some DOCX exports glue field codes onto lines: "12345678901JOHN SMITH", "12345-6789ACME LTD".
        line = _RE_FIELDCODE.sub('', _js_trim(_RE_WS2.sub(' ', _RE_TAB.sub(' ', raw))), count=1)
        if not line:
            continue
        h = headingOf(line)
        if h:
            cur = h
            sections.setdefault(cur, [])
            continue
        sections.setdefault(cur, []).append(line)
    return sections


def stripBullet(l):
    return _js_trim(BULLET_RE.sub('', l, count=1))


# "(1 Year 4 Months)", "2 yrs", "18 months", "1.5 years" -> a job length instead of dates.
DURATION_RE = _js_re(r'\(?\s*\b(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b(?:\s*(?:and\s*)?(\d+)\s*(?:months?|mos?)\b)?\s*\)?|\(?\s*\b(\d+)\s*(?:months?|mos?)\b\s*\)?', 'i')


def durationMonths(l):
    m = DURATION_RE.search(util.js_str(l))
    if not m:
        return None
    if m.group(3):
        return util.js_num_out(float(m.group(3)))
    return util.js_round(float(m.group(1)) * 12 + float(m.group(2) or 0))


_RE_END_PUNCT = _js_re(r'[.;:]$')
_RE_JOB_SPLIT = _js_re(r'\s+[–—-]\s+|\s*\|\s*|\s+(?:at|@)\s+')
_RE_WS = _js_re(r'\s+')


# "Company – Role", "Role | Company", "Role at Company": a job heading line (not a bullet, not a sentence).
def isJobHeading(l):
    s = _js_trim(util.js_str(l) if _truthy(l) else '')
    if not s or BULLET_RE.search(s) or _js_len(s) > 120 or _RE_END_PUNCT.search(s):
        return False
    sides = [x for x in (_js_trim(x) for x in _RE_JOB_SPLIT.split(DURATION_RE.sub(' ', s, count=1))) if x]
    return (2 <= len(sides) <= 4 and any(ROLE_RE.search(x) for x in sides)
            and all(len(_RE_WS.split(x)) <= 8 for x in sides))


_RE_PRESENT = _js_re(r'present|current|till|to date|now|ongoing|saat ini|sekarang')
_RE_YEAR = _js_re(r'(19|20)\d{2}')
_RE_Y2 = _js_re(r"['’]?\s*(\d{2})\b")
_RE_NUMMONTH = _js_re(r'^(\d{1,2})\s*[/.-]')


def _now_ym():
    n = datetime.now()
    return (n.year, n.month - 1)


# Dates are kept as (year, month0) tuples: the JS only ever reads getFullYear()/getMonth() of them.
def parseDate(s):
    if not s:
        return None
    t = s.lower()
    if _RE_PRESENT.search(t):
        return {'date': _now_ym(), 'present': True}
    ID_MONTHS = {'mei': 4, 'agu': 7, 'okt': 9, 'des': 11}  # Indonesian spellings
    mi = next((i for i, m in enumerate(MONTHS) if m in t), -1)
    if mi < 0:
        k = next((m for m in ID_MONTHS if m in t), None)
        if k:
            mi = ID_MONTHS[k]
    ym = _RE_YEAR.search(t)
    year = ym.group(0) if ym else None
    if not year:
        y2 = _RE_Y2.search(t)
        if y2:
            year = f'20{y2.group(1)}'
    if not year:
        return None
    month = mi
    num = _RE_NUMMONTH.search(t)
    if mi < 0 and num:
        month = min(11, max(0, int(num.group(1)) - 1))
    return {'date': (int(year), 0 if month < 0 else month), 'hasMonth': month >= 0, 'present': False}


def formatStart(p):
    y, mo = p['date']
    return f'{MONTH_LABEL[mo]} {y}' if p.get('hasMonth') else str(y)


def detectSkills(text):
    return [s for s in SKILLS if any(p.search(text) for p in s['patterns'])]


_RE_EMAIL = _js_re(r'[\w.+-]+@[\w-]+\.[\w.-]+\w')
_RE_PHONE = _js_re(r'\+?\d[\d\s().-]{8,16}\d', 'g')
_RE_NONDIGIT = _js_re(r'\D', 'g')
_RE_LINKEDIN = _js_re(r'(?:https?:\/\/)?(?:www\.)?linkedin\.com\/in\/[\w%-]+', 'i')
_RE_GITHUB = _js_re(r'(?:https?:\/\/)?(?:www\.)?github\.com\/[\w-]+', 'i')
_RE_PROTO = _js_re(r'^https?:\/\/(www\.)?', 'i')
_RE_NAMELINE = _js_re(r"^[A-Za-z][A-Za-z.'-]*(\s+[A-Za-z][A-Za-z.'-]*){0,3}$")
_RE_NAMEWORD = _js_re(r'\b([a-z])([a-z]*)', 'gi')
_RE_WORDSTART = _js_re(r'\b\w', 'g')


def _name_case(m):
    w, a, b = m.group(0), m.group(1), m.group(2)
    return a + b.lower() if w == w.upper() and len(w) > 1 else w


def _phone_ok(p):
    n = len(_RE_NONDIGIT.sub('', p))
    return 10 <= n <= 13


def parseContact(text, headerLines):
    top = headerLines[:8]
    em = _RE_EMAIL.search(text)
    email = em.group(0) if em else ''
    phone = next((p for p in (_js_trim(m.group(0)) for m in _RE_PHONE.finditer(text)) if _phone_ok(p)), None) or ''
    li = _RE_LINKEDIN.search(text)
    linkedin = _RE_PROTO.sub('', li.group(0) if li else '', count=1)
    gh = _RE_GITHUB.search(text)
    github = _RE_PROTO.sub('', gh.group(0) if gh else '', count=1)
    nameLine = next((l for l in top if _RE_NAMELINE.search(l) and _js_len(l) <= 40 and not headingOf(l) and not ROLE_RE.search(l)), None)
    name = _RE_NAMEWORD.sub(_name_case, nameLine) if nameLine else ''
    location = ''
    for l in top + text.split('\n')[:15]:
        m = CITY_RE.search(l)
        if m:
            city = _RE_WORDSTART.sub(lambda c: c.group(0).upper(), m.group(1))
            country = 'UAE' if UAE_CITY_RE.search(city) else 'Indonesia' if ID_CITY_RE.search(city) else 'UK' if UK_CITY_RE.search(city) else 'India'
            location = f'{city}, {country}'
            break
    return {'name': name, 'email': email, 'phone': phone, 'linkedin': linkedin, 'github': github, 'location': location}


def _find_index(arr, pred):
    for i, x in enumerate(arr):
        if pred(x):
            return i
    return -1


_RE_PARENS = _js_re(r'[()]', 'g')
_RE_ALPHA = _js_re(r'[A-Za-z]')
_RE_PLACE = _js_re(r'^(india|uae|remote|hybrid|onsite)$', 'i')
_RE_DATE_ONLY = _js_re(f'^{DATE}$', 'i')
_RE_ORG = _js_re(r'\b(pvt|private|ltd|limited|llp|inc|corp|corporation|company|co\.|group|technologies|technology|solutions|services|systems|consulting|consultancy|labs?|software|analytics|bank|university|college|school|hospital|foundation|agency|enterprises?|industries|global|india)\b', 'i')
_RE_CAND_SPLIT = _js_re(r'\s+(?:at|@)\s+|\s*[|,•·]\s*|\s+v\s+(?=[A-Z])')
_RE_DASH_SPLIT = _js_re(r'\s+[–—-]\s+')
_RE_LOWER_START = _js_re(r'^[a-z(&]')
_RE_UNFINISHED = _js_re(r'[,;:&\-–(]$|\b(and|or|of|to|the|with|for|in|by|a|an)$', 'i')
_RE_FIRST = _js_re(r'^(.)')


def _keep(p):
    return bool(p) and bool(_RE_ALPHA.search(p)) and not CITY_RE.search(p) and not _RE_PLACE.search(p) and not _RE_DATE_ONLY.search(p)


def _upper_first(m):
    c = m.group(1)
    # JS '.' matches one UTF-16 unit: the high surrogate of an astral character is left unchanged.
    return c if ord(c) > 0xFFFF else c.upper()


# Current job = the first dated block in the experience section.
def parseExperience(lines):
    out = {'role': '', 'company': '', 'start': None, 'end': None, 'months': None, 'bullets': []}
    if not lines:
        return out
    dateIdx = _find_index(lines, lambda l: RANGE_RE.search(l))
    if dateIdx >= 0:
        m = RANGE_RE.search(lines[dateIdx])
        out['start'] = parseDate(m.group(1))
        out['end'] = parseDate(m.group(2))
    # Resumes without dates give a length instead: "Acme Solutions – Data Analyst (1 Year 4 Months)".
    durIdx = -1 if dateIdx >= 0 else _find_index(lines[:6], lambda l: not BULLET_RE.search(l) and DURATION_RE.search(l))
    jobHead = -1 if dateIdx >= 0 else durIdx if durIdx >= 0 else _find_index(lines[:3], isJobHeading)
    if durIdx >= 0:
        out['months'] = durationMonths(lines[durIdx])

    # Title/company usually sit within 2 lines of the date line (or at the top of the section).
    anchor = dateIdx if dateIdx >= 0 else max(0, jobHead)

    # Header lines are short (title, company, location) or carry the date; long sentences are bullets.
    def isHeaderLine(l):
        return not BULLET_RE.search(l) and (bool(RANGE_RE.search(l)) or _js_len(l) < 45 or (jobHead >= 0 and l == lines[jobHead]))

    headerLines = [l for l in lines[max(0, anchor - 2):anchor + 2] if isHeaderLine(l)]
    candidates = [_js_trim(_RE_PARENS.sub(' ', DURATION_RE.sub(' ', RANGE_RE.sub('', l, count=1), count=1))) for l in headerLines]
    # Company: a line that looks like an organisation wins ("BrightPeople Consulting, Pune"); otherwise a non-title
    # piece from another line than the title; only then a piece of the title's own line ("HR Executive - Talent Acquisition"
    # is a title with a specialisation, not a company).
    companyCands = []
    roleLine = -1
    for li, c in enumerate(candidates):
        # Split on strong separators first ("Role at Company", "Role | Company, City").
        parts = [p for p in (_js_trim(p) for p in _RE_CAND_SPLIT.split(c)) if _keep(p)]
        for part in parts:
            # A dash can be inside a title ("Associate – QA Automation") or between title and company.
            sides = [x for x in (_js_trim(x) for x in _RE_DASH_SPLIT.split(part)) if _keep(x)]
            pieces = [part] if len(sides) > 1 and all(ROLE_RE.search(x) for x in sides) else sides
            for raw in pieces:
                p = _js_trim(_RE_WS2.sub(' ', raw))
                if not out['role'] and ROLE_RE.search(p) and _js_len(p) <= 70:
                    out['role'] = p
                    roleLine = li
                elif not ROLE_RE.search(p) and _js_len(p) <= 50:
                    companyCands.append({'p': p, 'li': li, 'org': bool(_RE_ORG.search(p))})
    pick = (next((x for x in companyCands if x['org']), None)
            or next((x for x in companyCands if x['li'] != roleLine), None)
            or (companyCands[0] if companyCands else None))
    if pick:
        out['company'] = pick['p']

    # Bullets: explicit bullet markers, or long sentences (Word lists lose their markers when extracted).
    usedHeader = set(headerLines)
    started = False
    bullets = out['bullets']
    for i, l in enumerate(lines):
        if RANGE_RE.search(l) and i > anchor and started:
            break  # next (older) job starts
        if dateIdx < 0 and i > anchor and started and not BULLET_RE.search(l) and (DURATION_RE.search(l) or isJobHeading(l)):
            break  # next job (no dates)
        if l in usedHeader:
            continue
        prev = bullets[-1] if bullets else None
        # A line without a bullet marker that starts lower-case (or follows an unfinished sentence) continues the previous bullet.
        continues = _truthy(prev) and not BULLET_RE.search(l) and not RANGE_RE.search(l) and bool(_RE_LOWER_START.search(l) or _RE_UNFINISHED.search(prev))
        if continues:
            bullets[-1] = f'{prev} {l}'
        elif BULLET_RE.search(l) or (_js_len(l) >= 45 and not RANGE_RE.search(l)):
            bullets.append(stripBullet(l))
            started = True
        if len(bullets) >= 12:
            break
    out['bullets'] = [b for b in (_RE_FIRST.sub(_upper_first, _RE_WS.sub(' ', b), count=1) for b in bullets) if _js_len(b) >= 20]
    return out


_RE_EDU_SPLIT = _js_re(r'\s*[|,–—]\s*|\s+-\s+|\s+from\s+', 'i')
_RE_NOYEAR = _js_re(r'\s*\(?(19|20)\d{2}\)?\s*$')
_RE_SCHOOL = _js_re(r'^(hsc|sslc|12th|10th)', 'i')
_RE_GRADES = _js_re(r'(19|20)\d{2}|cgpa|gpa|%', 'i')
_RE_BARE = _js_re(r'^(b\.?\s?e|b\.?\s?tech|m\.?\s?e|m\.?\s?tech|b\.?\s?sc|m\.?\s?sc|b\.?\s?com|m\.?\s?com|b\.?\s?a|m\.?\s?a|bca|mca|bba|mba|bachelor of (engineering|technology|science|arts|commerce)|master of (engineering|technology|science|arts|commerce|business administration))\.?$', 'i')
_RE_UPPER_START = _js_re(r'^[A-Z]')
_RE_EMPTY_PARENS = _js_re(r'\(\s*[–—-]?\s*\)', 'g')
_RE_TAIL_SEP = _js_re(r'[\s,–—-]+$')


def _no_year(p):
    return _js_trim(_RE_NOYEAR.sub('', p, count=1))


# "College (2018–2022)" leaves "()" once the years are taken out.
def _tidy(x):
    s = util.js_str(x) if _truthy(x) else ''
    return _js_trim(_RE_TAIL_SEP.sub('', _RE_WS2.sub(' ', _RE_EMPTY_PARENS.sub('', s)), count=1))


def parseEducation(lines):
    if not lines:
        return None
    degree = ''
    institution = ''
    for l in lines[:8]:
        parts = [p for p in (stripBullet(p) for p in _RE_EDU_SPLIT.split(RANGE_RE.sub('', l, count=1))) if p]
        k = 0
        while k < len(parts):
            p = parts[k]
            if not degree and DEGREE_RE.search(p) and not _RE_SCHOOL.search(p):
                degree = _no_year(p)
                nxt = parts[k + 1] if k + 1 < len(parts) else None
                plain = bool(nxt) and not CITY_RE.search(nxt) and not _RE_GRADES.search(nxt) and _js_len(nxt) <= 60
                # A bare degree ("Bachelor of Engineering", "B.Sc") is followed by its specialisation ("Information Technology").
                # A degree that already names it ("MBA Human Resource Management") is followed by the institution ("Symbiosis").
                bare = bool(_RE_BARE.search(degree))
                if plain and not INST_RE.search(nxt) and bare:
                    degree += f', {nxt}'
                    k += 1
                elif plain and not institution and _RE_UPPER_START.search(nxt):
                    institution = _no_year(nxt)
                    k += 1
            elif not institution and INST_RE.search(p):
                institution = _no_year(p)
            k += 1
        if degree and institution:
            break
    # Graduation year: the latest year mentioned near the degree.
    years = [int(m.group(0)) for m in _RE_YEAR.finditer(' '.join(lines[:6]))]
    year = str(max(years)) if years else ''
    if not degree and not institution:
        return None
    return {'degree': _tidy(degree), 'institution': _tidy(institution), 'year': year}


_RE_LIST_CONT = _js_re(r'^[a-z(]')


def listItems(lines, max=10):
    if not lines:
        return []
    items = []
    for l in lines:
        t = stripBullet(l)
        if not BULLET_RE.search(l) and items and _RE_LIST_CONT.search(t):
            items[-1] += f' {t}'
        elif 3 <= _js_len(t) <= 200:
            items.append(t)
        if len(items) >= max:
            break
    return items


def yearsBetween(start, end):
    months = (end[0] - start[0]) * 12 + (end[1] - start[1])
    return max(0, months)


_RE_COLON_END = _js_re(r':$')
_RE_LABEL = _js_re(r'^([A-Za-z][A-Za-z &/-]{1,40}):\s*(.+)$')
_RE_KW_SPLIT = _js_re(r'\s*[,|;•·]\s*')
_RE_ANDOR = _js_re(r'^(and|or)\s+', 'i')
_RE_DOT_TAIL = _js_re(r'[.\s]+$')
_RE_PDF_SPLIT = _js_re(r'\b([A-Za-z]{3,}) ([a-z]{1,2})\b(?![A-Za-z])', 'g')


# Keywords = every item listed in the resume's skills section ("TestRail", "UAT", "JSON", ...).
# Category labels like "API Testing:" or "Tools and Methodologies:" are dropped.
def extractKeywords(lines):
    out = []
    seen = set()
    for raw in lines:
        line = _js_trim(stripBullet(raw))
        if not line or _RE_COLON_END.search(line):
            continue  # a label on its own line
        m = _RE_LABEL.search(line)
        if m and len(_RE_WS.split(m.group(1))) <= 5:
            line = m.group(2)
        for part in _RE_KW_SPLIT.split(line):
            part = _RE_DOT_TAIL.sub('', _RE_ANDOR.sub('', part, count=1), count=1)
            part = _js_trim(_RE_PDF_SPLIT.sub(r'\1\2', part))  # PDF splits: "Modelin g" -> "Modeling"
            if _js_len(part) < 2 or _js_len(part) > 40 or len(_RE_WS.split(part)) > 5 or not _RE_ALPHA.search(part):
                continue
            k = part.lower()
            if k in seen:
                continue
            seen.add(k)
            out.append(part)
            if len(out) >= 60:
                return out
    return out


_RE_ROLE_SPLIT = _js_re(r'\s+(?:at|@)\s+|\s*[|,•·]\s*|\s+[–—-]\s+|\s+v\s+(?=[A-Z])')


# Every job title on the resume (newest first): the short line just above each date range.
def parseAllRoles(lines):
    roles = []
    lines = lines or []
    for i, l in enumerate(lines):
        if not RANGE_RE.search(l):
            continue
        near = [x for x in [RANGE_RE.sub('', l, count=1), lines[i - 1] if i >= 1 else None, lines[i - 2] if i >= 2 else None]
                if x and not BULLET_RE.search(x) and _js_len(x) <= 80]
        for cand in near:
            pieces = (_js_trim(_RE_WS2.sub(' ', _RE_PARENS.sub(' ', p))) for p in _RE_ROLE_SPLIT.split(RANGE_RE.sub(' ', cand)))
            piece = next((p for p in pieces if ROLE_RE.search(p) and _js_len(p) <= 60), None)
            if piece is not None:
                if not any(r.lower() == piece.lower() for r in roles):
                    roles.append(piece)
                break
    return roles[:6]


# General (non-technical) skills found anywhere in the resume, named in English because postings are.
GENERAL_SKILLS = [[name, _js_re(src, 'i')] for name, src in [
    ['Microsoft Excel', r'\b(ms |microsoft )?excel\b'], ['Microsoft Word', r'\b(ms |microsoft )word\b'], ['PowerPoint', r'\bpower ?point\b'],
    ['Google Sheets', r'google sheets?'], ['Data entry', r'data entry|input data|entri data'], ['Report writing', r'report writing|penyusunan laporan|menyusun laporan'],
    ['Documentation', r'documentation|pengelolaan dokumen|dokumentasi'], ['Administration', r'\badministration\b|\badministrasi\b'],
    ['Interpersonal communication', r'interpersonal|komunikasi interpersonal'], ['Communication', r'\bcommunication skills?\b|\bkomunikasi\b'],
    ['Public relations', r'public relations|hubungan masyarakat|\bhumas\b'], ['Public service', r'public service|pelayanan publik'],
    ['Customer service', r'customer service|layanan pelanggan|pelayanan pelanggan'], ['Coordination', r'\bcoordination\b|\bkoordinasi\b'],
    ['Teaching', r'\bteaching\b|\bmengajar\b'], ['Tutoring', r'\btutor(ing)?\b|les privat'], ['Lesson planning', r'lesson plan|materi pembelajaran|menyusun materi'],
    ['Interviewing', r'\binterview(ing)? (respondents|candidates)|wawancara'], ['Data collection', r'data collection|pendataan|pengumpulan data'],
    ['Information management', r'information management|pengelolaan informasi'], ['Scheduling', r'\bscheduling\b|penjadwalan'],
    ['Teamwork', r'\bteamwork\b|kerja sama tim|kerjasama tim'], ['Leadership', r'\bleadership\b|kepemimpinan'], ['Time management', r'time management|manajemen waktu'],
    ['Problem solving', r'problem[- ]solving|pemecahan masalah'], ['Public speaking', r'public speaking|berbicara di depan umum'],
    ['Presentation', r'\bpresentation(s)?\b|presentasi'], ['Negotiation', r'\bnegotiation\b|negosiasi'], ['Social media', r'social media|media sosial'],
    ['Content writing', r'content writing|copywriting|penulisan konten'], ['Canva', r'\bcanva\b'], ['Photoshop', r'photoshop'], ['Figma', r'\bfigma\b'],
    ['Tally', r'\btally\b'], ['SAP', r'\bsap\b'], ['Bookkeeping', r'bookkeeping|pembukuan'], ['Invoicing', r'\binvoic(e|es|ing)\b'],
    ['Recruitment', r'\brecruit(ment|ing)\b|rekrutmen'], ['Sales', r'\bsales\b|penjualan'], ['Marketing', r'\bmarketing\b|pemasaran'],
    ['SEO', r'\bseo\b'], ['Power BI', r'power ?bi'], ['Tableau', r'\btableau\b'], ['Statistics', r'\bstatistic(s|al)\b|\bstatistik\b'],
]]


def generalSkills(text):
    return [name for name, rx in GENERAL_SKILLS if rx.search(text)]


_RE_NEWLINES = _js_re(r'\r\n?', 'g')
_RE_LINE_FIELDCODE = _js_re(r'^(\s*)[\d-]{5,}(?=[A-Z])')
_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
_RE_NUM_WORD = _js_re(r'\b(one|two|three|four|five|six|seven|eight|nine|ten)\b(?=\s*\+?\s*(?:years?|yrs?)\b)', 'gi')
_RE_STATED = _js_re(r'(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)(?:\s+of)?\s+(?:\w+\s+){0,3}experience', 'i')
_RE_NOTICE = _js_re(r'notice period\s*[:\-–]?\s*(\d{1,3}\s*(?:days?|weeks?|months?))', 'i')
_RE_IMMEDIATE = _js_re(r'\bimmediate(?:ly)?\s*(?:joiner|joining|available|start)|(?:date of joining|availability|joining date)\s*:?\s*immediate|no notice period', 'i')
_RE_HEADLINE_SKIP = _js_re(r'@|\d{5}')


def _yrs_text(n):
    return '1 year' if n == 1 else f'{util.js_str(n)} years'


def _len_text(months):
    y = math.floor(months / 12)
    mo = months % 12
    parts = [x for x in [_yrs_text(y) if y else y, (f"{mo} month{'' if mo == 1 else 's'}" if mo else mo)] if _truthy(x)]
    return ' '.join(parts) or '0 months'


def parseResume(text, profile):
    from . import fields as F

    # Remove DOCX field-code numbers glued to line starts everywhere (they were read as phone numbers).
    t = _js_slice(_RE_NEWLINES.sub('\n', util.js_str(text) if _truthy(text) else ''), 0, 100000)
    t = '\n'.join(_RE_LINE_FIELDCODE.sub(r'\1', l, count=1) for l in t.split('\n'))
    s = splitSections(t)
    contact = parseContact(t, s.get('header') or [])
    exp = parseExperience(s.get('experience'))
    edu = parseEducation(s.get('education'))
    notes = []

    # Experience length: prefer an explicit "2+ years of experience" statement, else compute from dates.
    expYears = None
    expText = ''
    # "3 years of experience", also in words ("over one year of professional experience").
    # (An empty section list is truthy in JS, so s.summary || s.header only falls back when there is no summary.)
    summaryLines = s['summary'] if 'summary' in s else (s.get('header') or [])
    summaryText = _RE_NUM_WORD.sub(lambda w: str(_WORDS[w.group(0).lower()]), ' '.join(summaryLines))
    stated = _RE_STATED.search(summaryText)
    if _truthy(exp['months']):
        # The job's own length ("(1 Year 4 Months)") is more exact than a rounded summary line.
        expYears = util.js_round((exp['months'] / 12) * 10) / 10
        expText = _len_text(exp['months'])
    elif stated:
        expYears = float(stated.group(1))
        expText = _yrs_text(expYears)
    elif exp['start']:
        months = yearsBetween(exp['start']['date'], (exp['end'] and exp['end']['date']) or _now_ym())
        expYears = util.js_round((months / 12) * 2) / 2
        expText = f'{months} months' if months < 12 else f'{util.js_str(expYears)} years'
        notes.append(f'Experience calculated from your dates ({months} months at the current job). Adjust if you have earlier experience.')

    fields = []

    def add(path, label, value):
        if value is not None and _js_trim(util.js_str(value)) != '':
            fields.append({'path': path, 'label': label, 'value': _js_trim(util.js_str(value))})

    add('contact.name', 'Full name', contact['name'])
    add('contact.email', 'Email', contact['email'])
    add('contact.phone', 'Phone', contact['phone'])
    add('contact.linkedin', 'LinkedIn', contact['linkedin'])
    add('contact.github', 'GitHub', contact['github'])
    add('location', 'Location', contact['location'])
    add('currentCompany', 'Current company', exp['company'])
    add('currentRole', 'Current role', exp['role'])
    if exp['start']:
        add('experience.0.start', 'Start date (current job)', formatStart(exp['start']))
    add('experienceText', 'Experience (text)', expText)
    # Notice period, only when the resume states it ("Notice period: 30 days", "Immediate joiner").
    np = _RE_NOTICE.search(t)
    if np:
        add('noticePeriod', 'Notice period', _RE_WS.sub(' ', np.group(1)))
    elif _RE_IMMEDIATE.search(t):
        add('noticePeriod', 'Notice period', 'Immediate')
    if expYears is not None:
        add('experienceYears', 'Experience (years)', expYears)
    if edu:
        add('education.0.degree', 'Degree', edu['degree'])
        add('education.0.institution', 'Institution', edu['institution'])
        add('education.0.year', 'Graduation year', edu['year'])

    # Skills: anything recognised on the resume that the profile says you lack.
    skillText = '\n'.join(s.get('skills') or [])
    # "Core" = listed in the Skills section or used in Experience (=> Strong); only mentioned elsewhere => Working.
    coreText = '\n'.join([skillText] + ['\n'.join(s.get(k) or []) for k in ['experience', 'summary', 'certifications', 'projects']])
    psk = profile.get('skills')
    skills = [{
        'key': sk['key'], 'label': sk['label'],
        'current': (psk.get(sk['key']) if _truthy(psk) else None) or 'none',
        'inSkillsSection': any(p.search(skillText) for p in sk['patterns']),
        'core': any(p.search(coreText) for p in sk['patterns']),
    } for sk in detectSkills(t)]

    if 'experience' not in s:
        notes.append('No "Experience" heading found, so job details and bullets could not be read. Check your headings.')
    if 'education' not in s:
        notes.append('No "Education" heading found.')
    if exp['company']:
        notes.append(f'Current company detected as "{exp["company"]}". Check it, since layouts with several jobs can confuse the reader.')

    # Career field(s) and job titles to search, from the titles you've held and what the resume talks about.
    roles = parseAllRoles(s.get('experience'))
    if exp['role'] and not any(r.lower() == exp['role'].lower() for r in roles):
        roles.insert(0, exp['role'])
    headline = next((l for l in (s.get('header') or [])[:4] if ROLE_RE.search(l) and _js_len(l) <= 60 and not _RE_HEADLINE_SKIP.search(l)), None)
    careerFields = F.detectFields(t, [headline] + roles if headline else roles)
    suggestedTitles = F.suggestTitles(roles, careerFields)

    # Keywords: the skills section's items, plus general skills found anywhere (Excel, data entry, ...).
    kwList = extractKeywords(s.get('skills') or [])
    for g in generalSkills(t):
        if not any(k.lower() == g.lower() for k in kwList):
            kwList.append(g)

    return {
        'fields': fields,
        'roles': roles,
        'careerFields': careerFields,
        'suggestedTitles': suggestedTitles,
        'keywords': kwList[:60],
        'bullets': [{'text': b, 'tags': [x['key'] for x in detectSkills(b)]} for b in exp['bullets']],
        'achievements': listItems(s.get('achievements')),
        'certifications': listItems(s.get('certifications')),
        'skills': skills,
        'sectionsFound': [k for k in s if k != 'header' and k != 'other'],
        'notes': notes,
    }
