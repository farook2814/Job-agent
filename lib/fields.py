"""Career fields: work out what kind of jobs a resume is for, suggest job titles to search,
and decide whether a posting's title belongs to your target roles.
Terms include common Indonesian words so non-English resumes are understood too."""
import re

from . import util
from .skills import _js_re, _js_trim, _js_len, _js_join, _truthy

FIELDS = [
    {'key': 'qa', 'label': 'Software Testing / QA',
     'terms': ['qa', 'quality assurance', 'software test', 'tester', 'testing', 'sdet', 'test automation', 'selenium', 'playwright', 'cypress', 'test cases', 'regression testing', 'manual testing',
               'test analyst', 'test engineer', 'test lead', 'qe', 'quality engineer', 'automation engineer', 'uat'],
     'titles': ['QA Engineer', 'Software Test Engineer', 'QA Automation Engineer', 'Manual Tester', 'SDET']},
    {'key': 'dev', 'label': 'Software Development',
     'terms': ['software developer', 'software engineer', 'developer', 'programmer', 'full stack', 'frontend', 'front-end', 'backend', 'back-end', 'react', 'node.js', 'angular', 'java developer', 'python developer', '.net', 'web developer', 'mobile developer', 'android developer', 'ios developer',
               'java', 'advanced java', 'spring boot', 'hibernate', 'servlets', 'jsp', 'web development', 'html', 'css', 'javascript', 'typescript', 'rest api development', 'microservices'],
     'titles': ['Software Developer', 'Software Engineer', 'Full Stack Developer', 'Web Developer', 'Backend Developer']},
    {'key': 'data', 'label': 'Data & Analytics',
     'terms': ['data analyst', 'data analysis', 'analisis data', 'data scientist', 'business analyst', 'power bi', 'tableau', 'excel dashboard', 'statistics', 'statistik', 'machine learning', 'reporting analyst', 'mis',
               'bi engineer', 'bi developer', 'business intelligence', 'dax', 'power query', 'data engineer', 'data engineering', 'etl', 'data warehouse', 'data warehousing', 'databricks', 'azure data factory', 'ssrs', 'semantic model', 'semantic modeling', 'analytics', 'data modeling', 'pyspark', 'looker', 'snowflake',
               'data conversion', 'data migration', 'data validation', 'data cleansing', 'data cleaning', 'data quality', 'data processing', 'data extraction', 'data reconciliation'],
     'titles': ['Data Analyst', 'Power BI Developer', 'BI Engineer', 'Data Engineer', 'Business Analyst', 'MIS Executive']},
    {'key': 'admin', 'label': 'Administration & Office',
     'terms': ['administrative', 'administration', 'administrasi', 'admin', 'office assistant', 'data entry', 'input data', 'clerk', 'receptionist', 'secretary', 'sekretaris', 'filing', 'invoice', 'back office', 'office administrator', 'administrator', 'administrative assistant', 'office manager', 'staf administrasi', 'rekap'],
     'titles': ['Administrative Assistant', 'Admin Executive', 'Office Administrator', 'Data Entry Operator', 'Back Office Executive']},
    {'key': 'education', 'label': 'Teaching & Education',
     'terms': ['teacher', 'tutor', 'teaching', 'lecturer', 'trainer', 'educator', 'guru', 'mengajar', 'pendidikan', 'les privat', 'curriculum', 'students', 'siswa', 'pengajar', 'instructor'],
     'titles': ['Teacher', 'Tutor', 'Academic Coordinator', 'Trainer', 'Teaching Assistant']},
    {'key': 'comms', 'label': 'Communications, PR & Content',
     'terms': ['communication', 'communications', 'komunikasi', 'public relations', 'hubungan masyarakat', 'humas', 'pr officer', 'journalist', 'jurnalis', 'content writer', 'copywriter', 'media relations', 'social media', 'media sosial', 'content creator', 'broadcast'],
     'titles': ['Communications Officer', 'Public Relations Officer', 'Content Writer', 'Social Media Executive', 'Communications Executive']},
    {'key': 'marketing', 'label': 'Marketing',
     'terms': ['marketing', 'pemasaran', 'digital marketing', 'seo', 'sem', 'brand', 'campaign', 'market research', 'growth', 'performance marketing'],
     'titles': ['Marketing Executive', 'Digital Marketing Executive', 'Marketing Coordinator', 'Brand Executive', 'SEO Executive']},
    {'key': 'sales', 'label': 'Sales & Business Development',
     'terms': ['sales', 'penjualan', 'business development', 'account manager', 'lead generation', 'inside sales', 'telesales', 'target', 'retail sales'],
     'titles': ['Sales Executive', 'Business Development Executive', 'Inside Sales Representative', 'Account Executive', 'Sales Coordinator']},
    {'key': 'support', 'label': 'Customer Service & Support',
     'terms': ['customer service', 'customer support', 'layanan pelanggan', 'pelayanan', 'call center', 'call centre', 'helpdesk', 'help desk', 'customer care', 'client service', 'technical support', 'pelayanan publik'],
     'titles': ['Customer Service Representative', 'Customer Support Executive', 'Customer Care Executive', 'Helpdesk Executive', 'Client Service Executive']},
    {'key': 'hr', 'label': 'Human Resources',
     'terms': ['human resources', 'hr ', 'recruiter', 'recruitment', 'talent acquisition', 'payroll', 'sumber daya manusia', 'sdm', 'rekrutmen', 'onboarding'],
     'titles': ['HR Executive', 'Recruiter', 'Talent Acquisition Executive', 'HR Assistant', 'HR Coordinator']},
    {'key': 'finance', 'label': 'Finance & Accounting',
     'terms': ['accountant', 'accounting', 'akuntansi', 'finance', 'keuangan', 'tax', 'pajak', 'financial audit', 'internal audit', 'statutory audit', 'audit assistant', 'bookkeeping', 'accounts payable', 'accounts receivable', 'tally', 'gst'],
     'titles': ['Accountant', 'Accounts Executive', 'Finance Executive', 'Accounts Assistant', 'Audit Assistant']},
    {'key': 'design', 'label': 'Design',
     'terms': ['graphic design', 'graphic designer', 'desain', 'ui/ux', 'ux designer', 'ui designer', 'figma', 'photoshop', 'illustrator', 'canva', 'video editing'],
     'titles': ['Graphic Designer', 'UI/UX Designer', 'Visual Designer', 'Video Editor', 'Creative Designer']},
    {'key': 'research', 'label': 'Research & Field Work',
     'terms': ['enumerator', 'survey', 'survei', 'surveyor', 'field officer', 'field data', 'pendataan', 'wawancara', 'research assistant', 'researcher', 'penelitian', 'data collection', 'responden'],
     'titles': ['Field Officer', 'Research Assistant', 'Survey Enumerator', 'Field Executive', 'Data Collection Executive']},
    {'key': 'ops', 'label': 'Operations & Logistics',
     'terms': ['operations', 'operasional', 'logistics', 'logistik', 'supply chain', 'procurement', 'inventory', 'warehouse', 'dispatch', 'coordinator'],
     'titles': ['Operations Executive', 'Operations Coordinator', 'Logistics Coordinator', 'Procurement Executive', 'Supply Chain Executive']},
]
BY_KEY = {f['key']: f for f in FIELDS}


def esc(s):
    return re.sub(r'[.*+?^${}()|[\]\\]', lambda m: '\\' + m.group(0), s)


def termRe(t):
    return _js_re(f'(?<![a-z0-9]){esc(_js_trim(t))}(?![a-z0-9])', 'i')


RE = {f['key']: [termRe(t) for t in f['terms']] for f in FIELDS}


def _s(v):
    """String(v || '')"""
    return util.js_str(v) if _truthy(v) else ''


def _known(k):
    return isinstance(k, str) and k in BY_KEY


# Scores every field from the resume: job titles count 4x, everything else 1x (capped per term).
def detectFields(text, roles=None):
    roles = [] if roles is None else roles
    t = _s(text).lower()
    titles = _js_join(roles, ' \n ').lower()
    scores = []
    for f in FIELDS:
        s = 0
        for rx in RE[f['key']]:
            if rx.search(titles):
                s += 4
            n = sum(1 for _ in rx.finditer(t))
            s += min(3, n)
        scores.append({'key': f['key'], 'label': f['label'], 'score': s})
    scores = sorted([x for x in scores if x['score'] >= 3], key=lambda x: -x['score'])
    # Keep fields at least 40% as strong as the top one (a resume can span 2-3 fields).
    if not scores:
        return []
    top = scores[0]['score'] * 0.4
    return [x for x in scores if x['score'] >= top][:3]


_RE_T1 = _js_re('\\s*[–—-]\\s*(regsosek|20\\d\\d|intern(ship)?\\b).*$', 'i')
_RE_T2 = _js_re('\\b(intern|trainee)\\b', 'i')
_RE_T3 = _js_re('^(senior|sr\\.?|junior|jr\\.?|principal|lead|staff)\\s+', 'i')
_RE_T4 = _js_re('\\s{2,}', 'g')
_RE_LEADISH = _js_re('\\b(lead|head|manager|director)$', 'i')
_RE_WS = _js_re('\\s+')
_RE_ADJ = _js_re('^[A-Za-z]+(ive|al|ary)$', 'i')


# Job titles to search: your real resume titles first, then typical titles for your fields.
def suggestTitles(roles, fields, max=6):
    out = []

    def add(t):
        # Search the role, not the seniority: "Senior BI Engineer" -> "BI Engineer"; project roles like "Data Lead" are skipped.
        clean = _RE_T1.sub('', _s(t), count=1)
        clean = _RE_T2.sub('', clean, count=1)
        clean = _RE_T3.sub('', clean, count=1)
        clean = _js_trim(_RE_T4.sub(' ', clean))
        if _RE_LEADISH.search(clean) and len(_RE_WS.split(clean)) <= 2:
            clean = ''
        # "Administrative Intern" -> "Administrative" -> "Administrative Assistant" (an adjective alone isn't a job title).
        if _RE_ADJ.search(clean):
            clean = f'{clean} Assistant'
        n = _js_len(clean)
        if 3 <= n <= 60 and not any(x.lower() == clean.lower() for x in out):
            out.append(clean)

    for r in roles[:3]:
        add(r)
    for f in fields:
        for t in BY_KEY[f['key']]['titles'][:3 if f is fields[0] else 2]:
            add(t)
    return out[:max]


# ---------------------------------------------------------------- relevance of a posting to your target roles
STOP = {'and', 'or', 'the', 'of', 'for', 'in', 'a', 'an', 'to', 'with', 'at', '&', '-', 'i', 'ii', 'iii', 'senior', 'junior', 'sr', 'jr', 'lead', 'staff', 'executive', 'officer', 'specialist', 'associate', 'assistant', 'manager', 'coordinator', 'engineer', 'representative', 'remote', 'hybrid', 'm/w/d', 'm/f/d', 'f/m/d', 'w/m/d'}

_RE_NONWORD = _js_re('[^a-z0-9+#./ ]', 'g')


def words(s):
    parts = _RE_WS.split(_RE_NONWORD.sub(' ', _s(s).lower()))
    return [w for w in parts if len(w) >= 2 and w not in STOP]


# True if the posting title shares a meaningful word with a target role or your fields' terms.
def titleRelevant(title, profile):
    tw = set(words(title))
    if not tw:
        return False
    mine = [k for k in (profile.get('careerFields') or []) if _known(k)]
    hits_mine = any(fieldMatches(title, k) for k in mine)
    # A title clearly from another field ("QA Analyst" for a data profile) doesn't fit, unless it also matches yours.
    if mine and not hits_mine and any(f['key'] not in mine and fieldMatches(title, f['key']) for f in FIELDS):
        return False
    if hits_mine:
        return True

    # Share enough words with one of your titles: 2 words, or 1 if the title has a single meaningful word ("BI Engineer").
    def shares_with(t):
        w = words(t)
        return bool(w) and len([x for x in w if x in tw]) >= min(2, len(w))

    if any(shares_with(t) for t in (profile.get('targetRoles') or [])):
        return True
    return any(any(shares_with(t) for t in BY_KEY[k]['titles']) for k in mine)


# Is QA one of this person's fields? (QA-specific filters, headline and interview questions only apply then.)
def fieldMatches(title, key):
    if not (isinstance(key, str) and key in RE):
        return False
    s = title if isinstance(title, str) else util.js_str(title)
    return any(rx.search(s) for rx in RE[key])


_RE_QA_ROLE = _js_re('\\b(qa|test|tester|testing|sdet|quality)\\b', 'i')


def isQaProfile(profile):
    f = profile.get('careerFields')
    if isinstance(f, list):
        return 'qa' in f  # the career field comes from the resume; no QA default
    return any(_RE_QA_ROLE.search(r if isinstance(r, str) else util.js_str(r)) for r in (profile.get('targetRoles') or []))


def fieldLabels(profile):
    out = []
    for k in (profile.get('careerFields') or []):
        label = BY_KEY[k].get('label') if _known(k) else None
        if _truthy(label):
            out.append(label)
    return out
