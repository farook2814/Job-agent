"""Shared application logic used by both the web app (server) and the CLI (agent)."""
import base64
import binascii
import json
import os
import re
import shutil

from . import util
from .util import P, ensureDirs, loadProfile, profilePlaceholders, slugify
from .parse import parseJobFile, cleanJob, validateJob
from .score import scoreJob
from . import documents as docs
from .interview import buildInterviewPrep
from . import tracker
from .search import buildSearchPage
from . import outreach
from . import resumepdf
from .skills import _js_re, _js_trim, _js_len, _js_slice, _truthy, _js_join

AUTO_STATUSES = ['Ready', 'Skipped', 'Excluded']
APPLIED_OR_LATER = ['Applied', 'Shortlisted', 'Interview', 'Offer', 'Rejected', 'Withdrawn']

_UNDEF = object()  # a JavaScript `undefined` value (the key disappears from JSON)


class AppError(util.JsError):
    def __init__(self, message, status=400, extra=None):
        util.JsError.__init__(self, message, status, extra)


def _today():
    return util.today()


def _s(v):
    """String(v || '')"""
    return util.js_str(v) if _truthy(v) else ''


def _msg(e):
    return getattr(e, 'message', None) or str(e)


def _assign(obj, key, value):
    """obj[key] = value, where value may be undefined (then the key is left out of the JSON)."""
    if value is _UNDEF:
        obj.pop(key, None)
    else:
        obj[key] = value


def _get(obj, key):
    """obj.key, _UNDEF when missing."""
    return obj[key] if isinstance(obj, dict) and key in obj else _UNDEF


def jobDir(rec):
    # path.join normalises the result (Folder could contain "..").
    return os.path.normpath(os.path.join(P.jobsOut, rec['Folder']))


def requireJob(records, id):
    rec = tracker.find(records, id) if _truthy(id) else None
    if not rec:
        raise AppError(f'Job "{util.js_str(id) if _truthy(id) else ""}" not found', 404)
    return rec


def readJobJson(rec):
    jf = os.path.join(jobDir(rec), 'job.json')
    if not os.path.exists(jf):
        raise AppError(f"Saved job data for {rec['ID']} is missing", 404)
    # json.loads (not util.json_loads): JSON.parse does not accept a BOM either.
    data = json.loads(util.read_text(jf))
    return data.get('job') if isinstance(data, dict) else None


def writeDocs(profile, job, analysis, id, folder):
    d = os.path.normpath(os.path.join(P.jobsOut, folder))
    os.makedirs(d, exist_ok=True)
    util.write_text(os.path.join(d, 'job.json'), util.json_dumps({'id': id, 'job': job}, 2))
    util.write_text(os.path.join(d, 'analysis.md'), docs.buildAnalysis(profile, job, analysis, id))
    if analysis['status'] != 'Excluded':
        model = docs.buildResumeModel(profile, job, analysis)
        util.write_text(os.path.join(d, 'resume.html'), docs.renderResumeHtml(model, job))
        util.write_text(os.path.join(d, 'resume.txt'), docs.renderResumeText(model))
        util.write_text(os.path.join(d, 'email.txt'), docs.buildEmail(profile, job, analysis))
    return d


def recordFields(job, a):
    """Tracker fields for a scored job. Values that are undefined in JS (field missing from job.json) are _UNDEF."""
    s = a['skills']
    exp = a.get('experience')
    sal = a.get('salary')
    return {
        'Company': _get(job, 'company'),
        'Job Title': _get(job, 'title'),
        'Location': job.get('location') if _truthy(job.get('location')) else 'Not stated',
        'Region': a['region'],
        'Experience Required': job.get('experience') if _truthy(job.get('experience')) else (exp['text'] if exp else 'Not stated'),
        'Salary Range': job.get('salary') if _truthy(job.get('salary')) else (sal['text'] if sal else 'Not disclosed'),
        'Required Skills': '; '.join(i['label'] for i in s['items'] if i['weight'] >= 1),
        'Missing Skills': '; '.join([f"{i['label']} (must)" for i in s['missingMust']]
                                    + [i['label'] for i in s['missingOther'] if not i.get('altCovered')]),
        'Match Score': util.js_str(a['total']),
        'Verdict': a['verdict'],
        'Application Link': _get(job, 'link'),
        'Source': _get(job, 'source'),
        'Posted': _get(job, 'posted'),
        'Recruiter Contact': _get(job, 'recruiter'),
        'Dedup Key': tracker.dedupKey(job),
    }


def _apply_fields(rec, fields):
    for k, v in fields.items():
        _assign(rec, k, v)


# Compact analysis for the UI.
def summarize(a):
    s = a['skills']

    def pick(arr):
        out = []
        for i in arr:
            o = {'label': i['label'], 'must': i['weight'] >= 2, 'nice': i['weight'] < 1}
            if 'altCovered' in i:
                o['covered'] = i['altCovered']
            out.append(o)
        return out

    kw = a.get('keywords')
    matched = kw.get('matched') if _truthy(kw) else None
    total = kw.get('total') if _truthy(kw) else None
    return {
        'total': a['total'], 'verdict': a['verdict'], 'status': a['status'], 'reasons': a['reasons'], 'flags': a['flags'], 'region': a['region'],
        'experience': a['experience']['text'] if a.get('experience') else None, 'salary': a['salary']['text'] if a.get('salary') else None,
        'breakdown': a['breakdown'],
        'keywordsMatched': matched if _truthy(matched) else [],
        'keywordsTotal': total if _truthy(total) else 0,
        'matched': pick(s['strong']), 'working': pick(s['working']), 'missingMust': pick(s['missingMust']), 'missingOther': pick(s['missingOther']),
    }


# Score a job without saving it ("Check match").
def previewJob(input):
    job = cleanJob(input)
    errors = validateJob(job)
    if errors:
        raise AppError('. '.join(errors), 400, {'errors': errors})
    records = tracker.load()
    dup = tracker.findDuplicate(records, job)
    return {'analysis': summarize(scoreJob(job, loadProfile())), 'duplicate': {'id': dup['ID'], 'status': dup['Status']} if dup else None}


# Validate, de-duplicate, score, generate documents and add to tracker.
def addJob(input, records=None, options=None, save=None):
    if records is None:
        records = tracker.load()
    if save is None:
        save = (options or {}).get('save', True)
    job = cleanJob(input)
    errors = validateJob(job)
    if errors:
        raise AppError('. '.join(errors), 400, {'errors': errors})
    dup = tracker.findDuplicate(records, job)
    if dup:
        raise AppError(f"Duplicate: already tracked as {dup['ID']} ({dup['Company']} - {dup['Job Title']}, status {dup['Status']})", 409, {'duplicateId': dup['ID']})

    profile = loadProfile()
    id = tracker.nextId(records)
    a = scoreJob(job, profile)
    folder = f"{id}-{slugify(job['company'], 25)}-{slugify(job['title'], 35)}"
    writeDocs(profile, job, a, id, folder)
    record = {'ID': id}
    _apply_fields(record, recordFields(job, a))
    record.update({'Application Date': '', 'Status': a['status'],
                   'Last Updated': _today(), 'Notes': '; '.join(a['reasons']), 'Folder': folder})
    records.append(record)
    if _truthy(save):
        tracker.save(records)
    return {'record': record, 'analysis': summarize(a)}


# Process text files dropped into jobs/inbox (CLI workflow).
def processInbox():
    records = tracker.load()
    results = []
    for f in [x for x in os.listdir(P.inbox) if x.lower().endswith('.txt')]:
        full = os.path.join(P.inbox, f)
        job = parseJobFile(util.read_text(full))['job']
        try:
            r = addJob(job, records, save=False)
            record, analysis = r['record'], r['analysis']
            os.replace(full, os.path.join(P.processed, f"{record['ID']}-{f}"))
            results.append({'file': f, 'ok': True, 'record': record, 'analysis': analysis})
        except Exception as e:
            dup_id = getattr(e, 'duplicateId', None)
            if _truthy(dup_id):
                os.replace(full, os.path.join(P.processed, f'duplicate-of-{dup_id}-{f}'))
            results.append({'file': f, 'ok': False, 'error': _msg(e), 'duplicate': _truthy(dup_id)})
    tracker.save(records)
    return results


# Re-score every tracked job and regenerate documents (after a profile change).
def rebuildAll():
    profile = loadProfile()
    records = tracker.load()
    count = 0
    for rec in records:
        try:
            job = readJobJson(rec)
        except Exception:
            continue
        a = scoreJob(job, profile)
        writeDocs(profile, job, a, rec['ID'], rec['Folder'])
        _apply_fields(rec, recordFields(job, a))
        rec['Last Updated'] = _today()
        if rec.get('Status') in AUTO_STATUSES:
            rec['Status'] = a['status']
        prep = os.path.join(jobDir(rec), 'interview-prep.md')
        if os.path.exists(prep):
            util.write_text(prep, buildInterviewPrep(profile, job, a, rec['ID']))
        count += 1
    tracker.save(records)
    return count


def generatePrep(id):
    records = tracker.load()
    rec = requireJob(records, id)
    job = readJobJson(rec)
    profile = loadProfile()
    md = buildInterviewPrep(profile, job, scoreJob(job, profile), rec['ID'])
    file = os.path.join(jobDir(rec), 'interview-prep.md')
    util.write_text(file, md)
    return {'file': file, 'markdown': md}


def setStatus(id, statusArg=_UNDEF, note=None):
    records = tracker.load()
    rec = requireJob(records, id)
    arg = '' if statusArg is _UNDEF else _s(statusArg)
    status = next((s for s in tracker.STATUSES if s.lower() == arg.lower()), None)
    if not status:
        shown = 'undefined' if statusArg is _UNDEF else util.js_str(statusArg)
        raise AppError(f"Unknown status \"{shown}\". Use one of: {', '.join(tracker.STATUSES)}")
    rec['Status'] = status
    rec['Last Updated'] = _today()
    if status in APPLIED_OR_LATER and status != 'Withdrawn' and not _truthy(rec.get('Application Date')):
        rec['Application Date'] = _today()
    if _truthy(note):
        rec['Notes'] = ' | '.join(x for x in [rec.get('Notes'), f'{_today()}: {_js_slice(util.js_str(note), 0, 500)}'] if _truthy(x))
    tracker.save(records)
    prep = generatePrep(rec['ID']) if status in ['Shortlisted', 'Interview'] else None
    return {'record': rec, 'prep': prep}


# Checks whether applying is allowed, then marks the job Applied.
def markApplied(id, force=False):
    records = tracker.load()
    rec = requireJob(records, id)
    if rec.get('Status') in APPLIED_OR_LATER and not _truthy(force):
        raise AppError(f"Already {rec['Status']} (applied {rec.get('Application Date') or 'date unknown'}). Duplicate application prevented.", 409, {'canForce': True})
    if rec.get('Status') in ['Excluded', 'Skipped'] and not _truthy(force):
        notes = f" ({rec['Notes']})" if _truthy(rec.get('Notes')) else ''
        raise AppError(f"{rec['ID']} is {rec['Status']}: {rec.get('Verdict')}{notes}.", 409, {'canForce': True})
    ph = profilePlaceholders(loadProfile())
    if ph and not _truthy(force):
        raise AppError(f"Your profile still has {len(ph)} placeholder(s) ({', '.join(ph[0:4])}). Fill them in on the Profile tab first so your resume has real contact details.", 409, {'canForce': True})
    rec['Status'] = 'Applied'
    rec['Application Date'] = _today()
    rec['Last Updated'] = _today()
    tracker.save(records)
    extra = {}
    try:
        profile = loadProfile()
        extra = {'outreach': outreachFor(rec, summarize(scoreJob(readJobJson(rec), profile)), profile)}
    except Exception:
        pass  # job.json missing: dialog works without it
    return {'record': rec, 'email': readOptional(os.path.join(jobDir(rec), 'email.txt')), **extra}


def deleteJob(id):
    records = tracker.load()
    rec = requireJob(records, id)
    tracker.save([r for r in records if r is not rec])
    d = jobDir(rec)
    # Only ever remove a folder inside output/jobs.
    if _truthy(rec.get('Folder')) and os.path.dirname(d) == P.jobsOut and os.path.exists(d):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        else:
            try:
                os.remove(d)
            except OSError:
                pass
    return {'id': rec['ID']}


def readOptional(file):
    return util.read_text(file) if os.path.exists(file) else ''


# Tailoring summary, LinkedIn notes and follow-up state for one tracked job.
def outreachFor(rec, summary, profile=None):
    if profile is None:
        profile = loadProfile()
    return {'tailoring': outreach.tailoring(summary), 'notes': outreach.notes(profile, rec, summary), 'followUp': outreach.followUpState(rec)}


def getJobDetails(id):
    records = tracker.load()
    rec = requireJob(records, id)
    job = readJobJson(rec)
    d = jobDir(rec)
    profile = loadProfile()
    analysis = summarize(scoreJob(job, profile))
    return {
        'record': rec,
        'job': job,
        'analysis': analysis,
        'outreach': outreachFor(rec, analysis, profile),
        'analysisMd': readOptional(os.path.join(d, 'analysis.md')),
        'email': readOptional(os.path.join(d, 'email.txt')),
        'resumeText': readOptional(os.path.join(d, 'resume.txt')),
        'hasResume': os.path.exists(os.path.join(d, 'resume.html')),
        'prep': readOptional(os.path.join(d, 'interview-prep.md')),
    }


# The tailored resume as a PDF (saved as resume.pdf in the job's folder). Rebuilt when the resume changed since.
# Blocking (async in the JS): the lock is held only for the checks, not while Chrome renders the PDF.
def ensureResumePdf(id):
    with util.APP_LOCK:
        rec = requireJob(tracker.load(), id)
        d = jobDir(rec)
        html = os.path.join(d, 'resume.html')
        if not os.path.exists(html):
            raise AppError('No resume was generated for this job', 404)
        pdf = os.path.join(d, 'resume.pdf')
        if os.path.exists(pdf) and os.stat(pdf).st_mtime_ns >= os.stat(html).st_mtime_ns and resumepdf.isPdf(pdf):
            return pdf
    try:
        return resumepdf.render(html, pdf)
    except Exception as e:
        raise AppError(_msg(e), 500) from e


_RE_PDFNAME_BAD = _js_re(r'[^\w .()&-]+', 'g')
_RE_WS = _js_re(r'\s+', 'g')


# "Name - Resume - Company.pdf" with characters that are safe in a file name.
def resumePdfName(id):
    rec = requireJob(tracker.load(), id)
    contact = loadProfile().get('contact')
    name = contact.get('name') if isinstance(contact, dict) and _truthy(contact.get('name')) else 'Resume'
    s = f"{util.js_str(name)} - Resume - {util.js_str(rec.get('Company'))}"
    s = _RE_WS.sub(' ', _RE_PDFNAME_BAD.sub('', _bmp(s)))
    return _js_slice(_js_trim(s), 0, 90) + '.pdf'


def _bmp(s):
    """Characters outside the BMP are two UTF-16 units in JS: a regex without the u flag sees two characters."""
    if all(ord(c) <= 0xFFFF for c in s):
        return s
    # Split into surrogate pairs so a removed/replaced character counts twice, as in JS.
    return ''.join(c if ord(c) <= 0xFFFF else chr(0xD800 + ((ord(c) - 0x10000) >> 10)) + chr(0xDC00 + ((ord(c) - 0x10000) & 0x3FF))
                   for c in s)


def resumeHtmlPath(id):
    rec = requireJob(tracker.load(), id)
    file = os.path.join(jobDir(rec), 'resume.html')
    if not os.path.exists(file):
        raise AppError('No resume for this job (it was excluded)', 404)
    return file


def writeSearchPage():
    out = os.path.join(P.output, 'search-links.html')
    util.write_text(out, buildSearchPage(loadProfile()))
    return out


def _uniq(items):
    """[...new Set(items)] (objects count by identity)."""
    out, seen = [], set()
    for x in items:
        try:
            k = ('v', type(x) is bool, x)
            hash(k)
        except TypeError:
            k = ('id', id(x))
        if k in seen:
            continue
        seen.add(k)
        out.append(x)
    return out


def saveProfile(profile):
    if not isinstance(profile, dict) or not _truthy(profile.get('contact')) or not _truthy(profile.get('skills')) \
            or not isinstance(profile.get('experience'), list):
        raise AppError('Invalid profile data')
    # Tag every experience bullet with the skills it mentions, so bullets are ranked per job.
    from .resumeparse import detectSkills
    for e in profile['experience']:
        bullets = e.get('bullets') if _truthy(e.get('bullets')) else []
        out = []
        for b in bullets:
            text = b.get('text') if isinstance(b, dict) else None
            if not _truthy(b) or not _js_trim(_s(text)):
                continue
            tags = b.get('tags') if isinstance(b.get('tags'), list) else []
            out.append({
                'text': _js_trim(util.js_str(text)),
                'tags': _uniq(list(tags) + [s['key'] for s in detectSkills(util.js_str(text))]),
            })
        e['bullets'] = out
    util.write_text(P.profile, util.json_dumps(profile, 2) + '\n')


# Proposed profile values extracted from resume text (shown for review, never saved automatically).
def parseResumeForProfile(text):
    if _js_len(_js_trim(_s(text))) < 50:
        raise AppError('Add your resume text first (upload a DOCX/TXT or paste the text)')
    from . import resumeparse
    return resumeparse.parseResume(text, loadProfile())


# ---------------------------------------------------------------- Your own resume file
RESUME_TYPES = {
    '.pdf': {'mime': 'application/pdf', 'magic': lambda b: b[0:5] == b'%PDF-'},
    '.docx': {'mime': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'magic': lambda b: len(b) > 4 and b[0:4] == b'PK\x03\x04'},
    '.txt': {'mime': 'text/plain; charset=utf-8', 'magic': lambda b: True},
}
MAX_RESUME_BYTES = 5 * 1024 * 1024


def _basename(p):
    """path.basename (win32): trailing separators are ignored."""
    s = p.rstrip('/\\')
    return os.path.basename(s) if s else ''


def _extname(b):
    """path.extname of a base name."""
    i = b.rfind('.')
    if i <= 0 or (i == len(b) - 1 and b[:i].strip('.') == ''):
        return ''
    return b[i:]


def _b64decode(s):
    """Buffer.from(s, 'base64'): lenient (skips invalid characters, accepts URL-safe and missing padding)."""
    s = re.sub(r'[^A-Za-z0-9+/\-_=]', '', s)
    i = s.find('=')
    if i >= 0:
        s = s[:i]
    s = s.replace('-', '+').replace('_', '/')
    if len(s) % 4 == 1:
        s = s[:-1]
    s += '=' * (-len(s) % 4)
    try:
        return base64.b64decode(s)
    except (binascii.Error, ValueError):
        return b''


def _utf8(buf):
    """buf.toString('utf8') without the leading BOM."""
    t = buf.decode('utf-8', errors='replace')
    return t[1:] if t.startswith('\ufeff') else t


_RE_NAME_BAD = _js_re(r'[^\w .()-]', 'g')


def saveResumeFile(opts=None, **kw):
    o = dict(opts or {}, **kw)
    name, data = o.get('name'), o.get('data')
    base = _js_slice(_RE_NAME_BAD.sub('_', _bmp(_basename(_s(name)))), 0, 120)
    ext = _extname(base).lower()
    type = RESUME_TYPES.get(ext)
    if not type:
        raise AppError('Upload a .pdf, .docx or .txt file (save .doc files as .docx first)')
    buf = _b64decode(_s(data))
    if not buf:
        raise AppError('The file is empty')
    if len(buf) > MAX_RESUME_BYTES:
        raise AppError('File is larger than 5 MB')
    if not type['magic'](buf):
        raise AppError(f"This doesn't look like a real {ext} file")

    text = ''
    note = ''
    if ext == '.docx':
        try:
            from . import docx
            text = docx.extractDocxText(buf)
        except Exception as e:
            note = f'Saved, but text could not be read ({_msg(e)}). Paste it in manually.'
    elif ext == '.txt':
        text = _utf8(buf)
    else:
        try:
            from . import pdf
            text = pdf.extractPdfText(buf)
        except Exception as e:
            note = f'PDF saved, but its text could not be read ({_msg(e)}). Open it, press Ctrl+A then Ctrl+C, and paste the text below.'

    os.makedirs(P.resumeDir, exist_ok=True)
    for f in os.listdir(P.resumeDir):
        if f.startswith('original.'):
            os.remove(os.path.join(P.resumeDir, f))
    util.write_bytes(os.path.join(P.resumeDir, f'original{ext}'), buf)

    profile = loadProfile()
    profile['resumeFile'] = {'name': base, 'file': f'original{ext}', 'size': len(buf), 'uploaded': _today()}
    if text:
        profile['resumeText'] = _js_slice(text, 0, 100000)
    saveProfile(profile)
    # A new resume replaces what the profile knows about you, so matching follows the resume you actually send.
    applied = applyResumeToProfile(text) if text else None
    return {'resumeFile': profile['resumeFile'], 'text': text, 'note': note, 'applied': applied}


# ---------------------------------------------------------------- resume -> profile (automatic)
def BACKUP():
    return os.path.join(P.resumeDir, 'profile-before-resume.json')


_RE_DIGITS = re.compile(r'^[0-9]+$')


def _child(c, k):
    """c[k] (None for undefined/null)."""
    if isinstance(c, dict):
        return c.get(k)
    if isinstance(c, list) and _RE_DIGITS.match(k):
        i = int(k)
        return c[i] if i < len(c) else None
    return None


def _set_child(c, k, v):
    if isinstance(c, list):
        i = int(k)
        while len(c) <= i:
            c.append(None)
        c[i] = v
    else:
        c[k] = v


def setPath(o, p, v):
    ks = p.split('.')
    c = o
    for i, k in enumerate(ks[:-1]):
        if _child(c, k) is None:
            _set_child(c, k, [] if _RE_DIGITS.match(ks[i + 1]) else {})
        c = _child(c, k)
    _set_child(c, ks[-1], v)


def getPath(o, p):
    v = o
    for k in p.split('.'):
        v = None if v is None else _child(v, k)
    return v


_RE_NOT_AZ = re.compile(r'[^a-z]')
_RE_NOT_AZ_PLUS = re.compile(r'[^a-z]+')
_RE_LINKEDIN_IN = _js_re(r'^.*linkedin\.com\/in\/')
_RE_SPLIT_WS = _js_re(r'\s+')
_RE_ANYWHERE = re.compile(r'anywhere')


def _field_value(parsed, p):
    f = next((f for f in parsed['fields'] if f['path'] == p), None)
    return f.get('value') if f else None


# Fills the profile from the resume. Only details found on the resume are changed;
# notice period, salary, job titles and locations are never touched. A backup allows Undo.
def applyResumeToProfile(text=None):
    if text is None:
        text = loadProfile().get('resumeText')
    if _js_len(_js_trim(_s(text))) < 50:
        raise AppError('No resume text to read. Upload your resume first.')
    from .skills import SKILLS
    from . import resumeparse
    profile = loadProfile()
    parsed = resumeparse.parseResume(text, profile)
    backupEdu = json.loads(util.json_dumps(profile['education'] if _truthy(profile.get('education')) else []))
    os.makedirs(P.resumeDir, exist_ok=True)
    util.write_text(BACKUP(), util.json_dumps(profile, 2))

    contact = profile['contact']
    changes = []
    # A resume for a different person: contact details it doesn't contain must not be carried over
    # (otherwise applications would go out with someone else's email or phone).
    newName = _field_value(parsed, 'contact.name')

    def norm(s):
        return _RE_NOT_AZ.sub('', _s(s).lower())
    # Also catches leftovers: an email / LinkedIn that shares nothing with the resume's name and isn't on the resume.
    nameParts = [w for w in _RE_NOT_AZ_PLUS.split((_s(newName) or _s(contact.get('name'))).lower()) if len(w) >= 3]
    lowText = util.js_str(text).lower()

    def foreign(v):
        s = _s(v).lower()
        if not s or s in lowText:
            return False
        handle = _RE_LINKEDIN_IN.sub('', s, count=1).split('@')[0]
        return len(nameParts) > 0 and not any(p in handle for p in nameParts)

    otherPerson = (_truthy(newName) and _truthy(contact.get('name')) and norm(newName) != norm(contact.get('name'))) \
        or foreign(contact.get('email')) or foreign(contact.get('linkedin'))
    if otherPerson:
        for k, label in [['email', 'Email'], ['phone', 'Phone'], ['linkedin', 'LinkedIn'], ['github', 'GitHub']]:
            if _truthy(contact.get(k)) and not any(f['path'] == f'contact.{k}' for f in parsed['fields']):
                changes.append({'label': f'{label} (not readable on this resume, cleared: please type it in)', 'from': contact[k], 'to': ''})
                contact[k] = ''
    for f in parsed['fields']:
        before = getPath(profile, f['path'])
        val = util.js_number(f['value']) if f['path'] == 'experienceYears' else f['value']
        is_nan = isinstance(val, float) and val != val
        if _js_trim(util.js_str('' if before is None else before)) == _js_trim(util.js_str(val)):
            continue
        if is_nan:
            val = None  # NaN is written as null in JSON
        setPath(profile, f['path'], val)
        changes.append({'label': f['label'], 'from': '' if before is None else before, 'to': val})
    # "Devices / products tested" and "Highlights line" are no longer used (everything comes from the resume).
    profile.pop('domainsTested', None)
    profile.pop('highlights', None)

    # The resume is the source of truth: everything it covers is replaced completely, so nothing from an
    # earlier resume (old college, certifications, achievements, company) stays behind. Undo restores the previous profile.
    def val(p):
        v = _field_value(parsed, p)
        return v if _truthy(v) else ''
    # Another person's resume: the previous person's job details must not stay (role, company, experience length).
    if otherPerson:
        for k, label, empty in [['currentCompany', 'Current company', ''], ['currentRole', 'Current role', ''], ['experienceText', 'Experience (text)', ''], ['experienceYears', 'Experience (years)', 0]]:
            if not _truthy(val(k)) and _truthy(profile.get(k)):
                changes.append({'label': f'{label} (not readable on this resume, cleared)', 'from': profile[k], 'to': ''})
                profile[k] = empty
    # Same person: a detail the resume doesn't show (often the graduation year) keeps what you typed.
    # Another person's resume: anything it doesn't show is cleared.
    first_edu = backupEdu[0] if isinstance(backupEdu, list) and backupEdu else None
    prevEdu = first_edu if (not otherPerson and _truthy(first_edu)) else {}
    prev_year = prevEdu.get('year') if isinstance(prevEdu, dict) else None
    edu = {'degree': val('education.0.degree'), 'institution': val('education.0.institution'),
           'year': val('education.0.year') or (prev_year if _truthy(prev_year) else '')}
    if _truthy(edu['degree']) or _truthy(edu['institution']):
        profile['education'] = [edu]
    elif otherPerson:
        profile['education'] = []

    def replaceList(key, label, lst):
        before = _js_join(profile[key] if _truthy(profile.get(key)) else [], '\n')
        if before == _js_join(lst, '\n'):
            return
        profile[key] = lst
        changes.append({'label': label, 'to': f'{len(lst)} from your resume' if lst else 'none on this resume (cleared)'})
    replaceList('achievements', 'Achievements', parsed['achievements'])
    replaceList('certifications', 'Certifications', parsed['certifications'])
    exps = profile['experience']
    e0 = exps[0] if exps and _truthy(exps[0]) else None
    if e0 is None:
        e0 = {'bullets': []}
        _set_child(exps, '0', e0)
    _assign(e0, 'company', profile['currentCompany'] if 'currentCompany' in profile else _UNDEF)
    if _truthy(profile.get('currentRole')):
        e0['role'] = profile['currentRole']
    if _truthy(profile.get('location')):
        e0['location'] = profile['location']
    if _truthy(val('experience.0.start')):
        e0['start'] = val('experience.0.start')
    elif otherPerson:
        e0['start'] = ''
    e0['end'] = 'Present'
    if parsed['bullets']:
        e0['bullets'] = parsed['bullets']
        changes.append({'label': 'Experience', 'to': f"{len(parsed['bullets'])} points from your resume"})
    elif otherPerson:
        e0['bullets'] = []
    profile['experience'] = [e0]

    # Skills follow the resume: on it = Strong (or keep Working if you set that), not on it = None.
    # Safety: only clear skills when the resume was read properly (enough text + a recognised
    # Experience or Skills heading). Otherwise skills are only added, never removed.
    # Skills always follow the resume. Only a resume that is almost unreadable (very little text, e.g. a scanned
    # image PDF) keeps the previous skills, so a failed read can't wipe them.
    words = len([w for w in _RE_SPLIT_WS.split(util.js_str(text)) if w])
    confident = words >= 40
    notes = list(parsed['notes'])
    if not confident:
        notes.append('Very little text could be read from this resume (is it a scanned image?), so your skills were kept. Upload a text PDF or DOCX for best results.')
    found = {s['key'] for s in parsed['skills']}
    coreSkills = {s['key'] for s in parsed['skills'] if _truthy(s.get('core'))}

    # Career field + job titles to search come from the resume, so non-testing resumes get their own jobs.
    if parsed['careerFields']:
        before = _js_join(profile['careerFields'] if _truthy(profile.get('careerFields')) else [], ',')
        profile['careerFields'] = [f['key'] for f in parsed['careerFields']]
        if before != _js_join(profile['careerFields'], ','):
            from . import fields
            changes.append({'label': 'Career field', 'from': ', '.join(fields.fieldLabels({'careerFields': before.split(',') if before else []})),
                            'to': ', '.join(f['label'] for f in parsed['careerFields'])})
    if parsed['suggestedTitles']:
        before = _js_join((profile['targetRoles'] if _truthy(profile.get('targetRoles')) else [])[0:5], ', ')
        profile['targetRoles'] = parsed['suggestedTitles']
        if before != _js_join(parsed['suggestedTitles'][0:5], ', '):
            changes.append({'label': 'Job titles to search', 'from': before, 'to': _js_join(parsed['suggestedTitles'], ', ')})
    # The resume's city/country is added to your preferred locations (nothing is removed).
    from . import locations as LOC
    resumeLoc = _s(profile.get('location'))
    pref = LOC.preferredLocations(profile)
    city = _js_trim(resumeLoc.split(',')[0]).lower()
    add = [l for l in LOC.LOCATIONS if l['group'] != 'Remote' and LOC.REGEX[l['key']].search(resumeLoc)
           and (l['key'] == city or _RE_ANYWHERE.search(l['label'])) and l['key'] not in pref]
    if add:
        profile['preferredLocations'] = list(pref) + [l['key'] for l in add]
        profile['preferredRegions'] = LOC.regionsOf(profile['preferredLocations'])
        changes.append({'label': 'Locations added', 'to': ', '.join(l['label'] for l in add)})
    cf = profile.get('careerFields')
    if confident and not found and _truthy(cf) and 'qa' in cf:
        notes.append('This resume mentions none of the QA / testing tools Job Agent recognises, so testing jobs will score low with it.')
    added = []
    removed = []
    for s in SKILLS:
        cur = profile['skills'].get(s['key']) or 'none'
        nxt = ('strong' if s['key'] in coreSkills else 'working') if s['key'] in found else ('none' if confident else cur)
        if cur == nxt:
            continue
        (removed if nxt == 'none' else added).append(s['label'])
        profile['skills'][s['key']] = nxt

    # Keywords: replace the ones from the previous resume, keep the ones you typed yourself.
    oldResumeKw = {util.js_str(k).lower() for k in (profile['resumeKeywords'] if _truthy(profile.get('resumeKeywords')) else [])}
    # Skills you typed yourself are kept for the same person; a resume for someone else starts clean.
    own = [] if otherPerson else [k for k in (profile['keywords'] if _truthy(profile.get('keywords')) else []) if util.js_str(k).lower() not in oldResumeKw]
    kw = []
    for k in list(parsed['keywords']) + own:
        if not any(util.js_str(x).lower() == util.js_str(k).lower() for x in kw):
            kw.append(k)
    profile['keywords'] = kw
    profile['resumeKeywords'] = parsed['keywords']
    profile['resumeAppliedAt'] = util.iso_now()

    saveProfile(profile)
    rebuilt = rebuildAll()
    return {
        'changes': changes, 'skillsAdded': added, 'skillsRemoved': removed,
        'keywords': len(parsed['keywords']), 'ownKeywords': len(own),
        'notes': notes, 'confident': confident, 'sectionsFound': parsed['sectionsFound'], 'rebuilt': rebuilt, 'canUndo': True,
    }


# Skill levels used for matching, worked out from your own words (there's no skill-level form to fill in):
# in your Skills list or experience points = Strong, only mentioned elsewhere on your resume = Working, else None.
def deriveSkillLevels(profile):
    from .skills import SKILLS
    from .resumeparse import detectSkills
    items = list(profile['keywords'] if _truthy(profile.get('keywords')) else [])
    for e in (profile['experience'] if _truthy(profile.get('experience')) else []):
        for b in (e['bullets'] if _truthy(e.get('bullets')) else []):
            items.append(b.get('text') if isinstance(b, dict) else None)
    listed = _js_join(items, '\n')
    strong = {s['key'] for s in detectSkills(listed)}
    elsewhere = {s['key'] for s in detectSkills(_s(profile.get('resumeText')))}
    out = {}
    for s in SKILLS:
        out[s['key']] = 'strong' if s['key'] in strong else ('working' if s['key'] in elsewhere else 'none')
    return out


def undoResumeApply():
    if not os.path.exists(BACKUP()):
        raise AppError('Nothing to undo', 404)
    prev = json.loads(util.read_text(BACKUP()))
    cur = loadProfile()
    # Keep the current resume file; restore everything else.
    _assign(prev, 'resumeFile', _get(cur, 'resumeFile'))
    _assign(prev, 'resumeText', _get(cur, 'resumeText'))
    saveProfile(prev)
    os.remove(BACKUP())
    return {'ok': True, 'rebuilt': rebuildAll()}


# Re-read text from the already-uploaded file and store it in the profile.
def extractStoredResume():
    f = resumeFileInfo()
    buf = util.read_bytes(f['path'])
    ext = _extname(os.path.basename(f['path'])).lower()
    try:
        if ext == '.pdf':
            from . import pdf
            text = pdf.extractPdfText(buf)
        elif ext == '.docx':
            from . import docx
            text = docx.extractDocxText(buf)
        else:
            text = _utf8(buf)
    except Exception as e:
        raise AppError(f"Could not read text from {util.js_str(f.get('name')) if 'name' in f else 'undefined'} ({_msg(e)}). Paste the text in manually.", 422) from e
    profile = loadProfile()
    profile['resumeText'] = _js_slice(text, 0, 100000)
    saveProfile(profile)
    return {'text': profile['resumeText']}


def resumeFileInfo():
    rf = loadProfile().get('resumeFile')
    if not _truthy(rf) or not _truthy(rf.get('file') if isinstance(rf, dict) else None):
        raise AppError('No resume uploaded yet', 404)
    full = os.path.join(P.resumeDir, _basename(util.js_str(rf['file'])))
    if not os.path.exists(full):
        raise AppError('Resume file is missing - upload it again', 404)
    t = RESUME_TYPES.get(_extname(os.path.basename(full)).lower())
    if t is None:
        raise TypeError("Cannot read properties of undefined (reading 'mime')")
    out = {'path': full}
    if 'name' in rf:
        out['name'] = rf['name']
    out['mime'] = t['mime']
    return out


def deleteResumeFile():
    profile = loadProfile()
    rf = profile.get('resumeFile')
    if _truthy(rf) and isinstance(rf, dict) and _truthy(rf.get('file')):
        full = os.path.join(P.resumeDir, _basename(util.js_str(rf['file'])))
        if os.path.exists(full):
            os.remove(full)
    profile.pop('resumeFile', None)
    profile.pop('resumeText', None)
    saveProfile(profile)
    return {'ok': True}


_RE_PHONE = _js_re(r'\+?\d[\d\s().-]{8,16}\d', 'g')
_RE_NON_DIGIT = _js_re(r'\D', 'g')
_RE_FIRSTLINE_NAME = _js_re(r"^[A-Za-z][A-Za-z .'-]{2,40}$")
_RE_EMAIL = _js_re(r'[\w.+-]+@[\w-]+\.[\w.-]+\w')
_RE_LINKEDIN = _js_re(r'linkedin\.com\/in\/[\w-]+', 'i')
_RE_GITHUB = _js_re(r'github\.com\/[\w-]+', 'i')


# Compares your actual resume text with your profile - honesty and consistency check.
def scanResumeText(text, profile=None):
    if profile is None:
        profile = loadProfile()
    from .skills import SKILLS
    t = _js_slice(_s(text), 0, 100000)
    phone = next((p for p in (_js_trim(m.group(0)) for m in _RE_PHONE.finditer(t)) if len(_RE_NON_DIGIT.sub('', p)) >= 10), '')
    firstLine = next((l for l in (_js_trim(x) for x in t.split('\n')) if l), '')

    def first(rx):
        m = rx.search(t)
        return m.group(0) if m else ''
    contact = {
        'name': firstLine if _RE_FIRSTLINE_NAME.search(firstLine) else '',
        'email': first(_RE_EMAIL),
        'phone': phone,
        'linkedin': first(_RE_LINKEDIN),
        'github': first(_RE_GITHUB),
    }
    found = [s for s in SKILLS if any(p.search(t) for p in s['patterns'])]
    foundKeys = {s['key'] for s in found}

    def lvl(k):
        return profile['skills'].get(k) or 'none'
    return {
        'contact': contact,
        'words': len([w for w in _RE_SPLIT_WS.split(t) if w]),
        'found': [{'key': s['key'], 'label': s['label'], 'level': lvl(s['key'])} for s in found],
        'onResumeNotInProfile': [{'key': s['key'], 'label': s['label']} for s in found if lvl(s['key']) == 'none'],
        'inProfileNotOnResume': [{'key': s['key'], 'label': s['label']} for s in SKILLS if lvl(s['key']) == 'strong' and s['key'] not in foundKeys],
    }


# A general (not job-specific) version of the generated resume.
def baseResumeHtml():
    from .skills import SKILLS
    profile = loadProfile()
    working = [{'key': s['key'], 'label': s['label']} for s in SKILLS if profile['skills'].get(s['key']) == 'working']
    analysis = {'skills': {'items': [], 'strong': [], 'working': working, 'missingMust': [], 'missingOther': []}}
    job = {'title': 'General', 'company': 'General', 'general': True}
    return docs.renderResumeHtml(docs.buildResumeModel(profile, job, analysis), job)


def listJobs():
    return tracker.load()


STATUSES = tracker.STATUSES


def followUpsDue():
    return outreach.dueList(tracker.load())


def markFollowedUp(id, done=None):
    requireJob(tracker.load(), id)
    # JS passes `done` through; undefined there means outreach's default (true). None is treated as undefined.
    return outreach.markFollowedUp(id) if done is None else outreach.markFollowedUp(id, done)
