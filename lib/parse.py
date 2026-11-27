"""Parses a job file: "Key: value" header lines, a line of ---, then the full job description."""
from decimal import Decimal, ROUND_HALF_UP

from . import util
from .skills import _js_re, _js_trim, _js_len, _js_slice, _truthy

HEADER_KEYS = {
    'company': 'company', 'title': 'title', 'job title': 'title', 'role': 'title',
    'location': 'location', 'experience': 'experience', 'salary': 'salary', 'ctc': 'salary',
    'link': 'link', 'url': 'link', 'apply link': 'link', 'application link': 'link',
    'source': 'source', 'portal': 'source', 'recruiter': 'recruiter', 'recruiter contact': 'recruiter',
    'posted': 'posted', 'posted date': 'posted',
}

_RE_BOM = _js_re('^\\uFEFF')
_RE_CRLF = _js_re('\\r\\n?', 'g')
_RE_SEP = _js_re('^-{3,}\\s*$', 'm')
_RE_SEP_START = _js_re('^-{3,}\\s*\\n?')
_RE_HEADER = _js_re('^\\s*([A-Za-z ]+?)\\s*:\\s*(.*)$')
_RE_HTTP = _js_re('^https?:\\/\\/', 'i')


def parseJobFile(raw):
    text = _RE_CRLF.sub('\n', _RE_BOM.sub('', raw, count=1))
    job = {'company': '', 'title': '', 'location': '', 'experience': '', 'salary': '', 'link': '', 'source': '',
           'recruiter': '', 'posted': '', 'description': ''}
    m = _RE_SEP.search(text)
    sep = m.start() if m else -1
    head = text[:sep] if sep >= 0 else ''
    body = _RE_SEP_START.sub('', text[sep:], count=1) if sep >= 0 else text
    for line in head.split('\n'):
        m = _RE_HEADER.search(line)
        if not m:
            continue
        key = HEADER_KEYS.get(m.group(1).lower())
        if key:
            job[key] = _js_trim(m.group(2))
    job['description'] = _js_trim(body)
    return {'job': job, 'errors': validateJob(job)}


JOB_FIELDS = ['company', 'title', 'location', 'experience', 'salary', 'link', 'source', 'recruiter', 'posted', 'description']


# Normalises a job object from any source (file or web form) and returns validation errors.
def cleanJob(input):
    job = {}
    for f in JOB_FIELDS:
        # (input && input[f]) ?? ''
        if not _truthy(input):
            v = input
        else:
            v = input.get(f) if isinstance(input, dict) else None
        s = '' if v is None else util.js_str(v)
        job[f] = _js_slice(_js_trim(s), 0, 50000 if f == 'description' else 500)
    return job


def _length(v):
    """v.length (None where JavaScript gives undefined)."""
    if isinstance(v, str):
        return _js_len(v)
    if isinstance(v, list):
        return len(v)
    return None


def validateJob(job):
    errors = []
    if not _truthy(job.get('company')):
        errors.append('Company is required')
    if not _truthy(job.get('title')):
        errors.append('Job title is required')
    desc = job.get('description')
    n = _length(desc if _truthy(desc) else '')
    if n is not None and n < 80:
        errors.append('Job description is missing or too short - paste the full JD')
    link = job.get('link')
    if _truthy(link) and not _RE_HTTP.search(link if isinstance(link, str) else util.js_str(link)):
        errors.append('Application link must start with http:// or https://')
    return errors


_RE_SENT = _js_re('\\n|[•●▪;]|\\.(?=\\s|[A-Z])|:(?=[A-Z0-9])')


# Splits a JD into sentence-like chunks. Handles JDs copied from web pages
# where sentences run together ("applications.Minimum 2 years").
def sentences(text):
    return [s for s in (_js_trim(x) for x in _RE_SENT.split(text)) if s]


_RE_EXP = _js_re('(\\d+(?:\\.\\d+)?)\\s*(?:\\+\\s*)?(?:(?:-|–|—|to)\\s*(\\d+(?:\\.\\d+)?)\\s*\\+?\\s*)?(?:years?|yrs?)', 'gi')


# Returns { min, max, source } or null. When several ranges exist, the strictest
# (highest minimum) wins, because that is what the recruiter filters on.
def parseExperience(headerValue, description):
    def scan(txt):
        found = []
        txt = txt if isinstance(txt, str) else util.js_str(txt)
        for m in _RE_EXP.finditer(txt):
            mn = util.parse_float(m.group(1))
            mx = util.parse_float(m.group(2)) if m.group(2) else None
            if mn <= 20 and (mx is None or mx <= 25):
                found.append({'min': mn, 'max': mx, 'text': m.group(0)})
        return found

    found = scan(headerValue) if _truthy(headerValue) else []
    source = 'header'
    if not found:
        found = scan(description)
        source = 'description'
    if not found:
        return None
    strictest = found[0]
    for b in found[1:]:
        if b['min'] > strictest['min']:
            strictest = b
    return {**strictest, 'source': source}


def _to_fixed(x, digits):
    """Number.prototype.toFixed: exact decimal value of the double, ties go up."""
    return str(Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


_RE_SAL_WORD = _js_re('(lpa|lakhs?|lacs?|₹|inr|aed|dirham|ctc)', 'i')
_RE_DIGIT = _js_re('\\d')
_RE_COMMA = _js_re(',', 'g')
_RE_NUM = _js_re('\\d+(?:\\.\\d+)?', 'g')
_RE_AED = _js_re('(aed|dhs?\\b|dirham)', 'i')
_RE_YEARLY = _js_re('(year|annum|annual|p\\.?a\\.?\\b)', 'i')
_RE_LPA = _js_re('(lpa|lakhs?|lacs?|\\bl\\b)', 'i')
_RE_INR = _js_re('(₹|inr|rs\\.?)', 'i')
_RE_MONTHLY = _js_re('(month|p\\.?m\\.?\\b)', 'i')


# Returns { currency, min, max, unit, text } or null.
# INR is normalised to LPA (lakhs per annum). AED is kept as monthly when stated.
def parseSalary(headerValue, description):
    src = headerValue
    if not _truthy(src):
        src = next((s for s in sentences(description) if _RE_SAL_WORD.search(s) and _RE_DIGIT.search(s)), None) or ''
    if not src:
        return None
    t = _RE_COMMA.sub('', src)
    nums = [n for n in (util.js_number(x.group(0)) for x in _RE_NUM.finditer(t)) if n > 0]
    if not nums:
        return None
    lo = min(nums[:2])
    hi = max(nums[:2])
    out = util.js_num_out
    if _RE_AED.search(t):
        yearly = bool(_RE_YEARLY.search(t))
        return {'currency': 'AED', 'min': out(lo / 12 if yearly else lo), 'max': out(hi / 12 if yearly else hi),
                'unit': 'per month', 'text': _js_trim(src)}
    if _RE_LPA.search(t):
        return {'currency': 'INR', 'min': out(lo), 'max': out(hi), 'unit': 'LPA', 'text': _js_trim(src)}
    if _RE_INR.search(t) or hi >= 100000:
        monthly = bool(_RE_MONTHLY.search(t))
        f = 12 / 100000 if monthly else 1 / 100000
        return {'currency': 'INR', 'min': out(float(_to_fixed(lo * f, 1))), 'max': out(float(_to_fixed(hi * f, 1))),
                'unit': 'LPA', 'text': _js_trim(src)}
    return None
