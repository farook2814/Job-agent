"""Application tracker stored as tracker.csv (opens directly in Excel / Google Sheets)."""
import errno
import os
import re

from . import util
from .skills import _truthy
from .util import P, normalizeLink

COLUMNS = [
    'ID', 'Company', 'Job Title', 'Location', 'Region', 'Experience Required', 'Salary Range',
    'Required Skills', 'Missing Skills', 'Match Score', 'Verdict', 'Application Link', 'Source',
    'Posted', 'Recruiter Contact', 'Application Date', 'Status', 'Last Updated', 'Notes', 'Folder', 'Dedup Key',
]

STATUSES = ['Ready', 'Applied', 'Shortlisted', 'Interview', 'Offer', 'Rejected', 'Withdrawn', 'Skipped', 'Excluded']

_NEEDS_QUOTES = re.compile(r'[",\r\n]')


def csvEscape(v):
    s = '' if v is None else util.js_str(v)
    return '"' + s.replace('"', '""') + '"' if _NEEDS_QUOTES.search(s) else s


def parseCsv(text):
    rows = []
    row, field, q = [], [], False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if q:
            if c == '"' and i + 1 < n and text[i + 1] == '"':
                field.append('"')
                i += 1
            elif c == '"':
                q = False
            else:
                field.append(c)
        elif c == '"':
            q = True
        elif c == ',':
            row.append(''.join(field))
            field = []
        elif c == '\n' or c == '\r':
            if c == '\r' and i + 1 < n and text[i + 1] == '\n':
                i += 1
            row.append(''.join(field))
            rows.append(row)
            row, field = [], []
        else:
            field.append(c)
        i += 1
    if field or row:
        row.append(''.join(field))
        rows.append(row)
    return [r for r in rows if any(x != '' for x in r)]


def load():
    if not os.path.exists(P.tracker):
        return []
    text = util.read_text(P.tracker)
    if text.startswith('\ufeff'):
        text = text[1:]
    rows = parseCsv(text)
    if not rows:
        return []
    head = rows[0]
    idx = {c: (head.index(c) if c in head else -1) for c in COLUMNS}
    return [{c: (r[idx[c]] if 0 <= idx[c] < len(r) else '') for c in COLUMNS} for r in rows[1:]]


def save(records):
    lines = [','.join(COLUMNS)] + [','.join(csvEscape(r.get(c)) for c in COLUMNS) for r in records]
    text = '\ufeff' + '\r\n'.join(lines) + '\r\n'
    try:
        util.write_text(P.tracker, text)
    except OSError as e:
        if isinstance(e, PermissionError) or e.errno in (errno.EBUSY, errno.EPERM, errno.EACCES):
            raise util.JsError('tracker.csv is locked. Close it in Excel and run the command again.', status=None) from e
        raise


_NON_ALNUM = re.compile(r'[^a-z0-9]')


def _n(s):
    return _NON_ALNUM.sub('', (util.js_str(s) if _truthy(s) else '').lower())


def dedupKey(job):
    link = normalizeLink(job.get('link'))
    if link:
        return link
    return f"{_n(job.get('company'))}|{_n(job.get('title'))}|{_n(job.get('location'))}"


# Same link, or same company + title + location, counts as a duplicate.
def findDuplicate(records, job):
    key = dedupKey(job)
    ctl = f"{_n(job.get('company'))}|{_n(job.get('title'))}|{_n(job.get('location'))}"
    return next((r for r in records
                 if r.get('Dedup Key') == key or f"{_n(r.get('Company'))}|{_n(r.get('Job Title'))}|{_n(r.get('Location'))}" == ctl),
                None)


_NON_DIGIT = re.compile(r'[^0-9]')


def nextId(records):
    m = 0
    for r in records:
        digits = _NON_DIGIT.sub('', util.js_str(r.get('ID')))
        v = int(digits) if digits else 0
        if v > 2 ** 53:
            v = float(v)  # parseInt gives a double, like JavaScript
        m = max(m, v)
    return 'J' + util.js_str(m + 1).rjust(3, '0')


def find(records, id):
    return next((r for r in records if r['ID'].lower() == util.js_str(id).lower()), None)
