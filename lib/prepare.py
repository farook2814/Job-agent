"""Auto-prepare: when a new TOP PICK job appears (fresh, 60%+ match, experience fits), Job Agent adds it to My Applications,
writes the resume tailored to that job's description, the application email and the LinkedIn notes, and creates the PDF.
It does NOT apply and never logs in anywhere: you open the job, upload the PDF, submit, and mark it Applied."""
import json
import os
import sys
from datetime import datetime

from . import util
from .util import P
from .skills import _js_slice, _truthy

FILE = os.path.join(P.root, 'prepared.json')  # { ID: { at, day, pdf } }
PER_DAY = [5, 10, 20]

_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def load():
    try:
        # json.loads (not util.json_loads): JSON.parse does not accept a BOM either.
        return json.loads(util.read_text(FILE))
    except Exception:
        return {}


def save(d):
    util.write_text(FILE, util.json_dumps(d, 2))


def dayKey(d=None):
    """d.toDateString(): your local calendar day, e.g. 'Wed Jan 05 2025'."""
    if d is None:
        d = datetime.fromtimestamp(util.now_ms() / 1000)
    return f'{_DAYS[d.weekday()]} {_MONTHS[d.month - 1]} {d.day:02d} {d.year:04d}'


def preparedToday(store=None):
    if store is None:
        store = load()
    k = dayKey()
    return len([x for x in store.values() if _truthy(x) and isinstance(x, dict) and x.get('day') == k])


def isPrepared(id, store=None):
    if store is None:
        store = load()
    return _truthy(store.get(id if isinstance(id, str) else util.js_str(id)))


def _tpl(obj, key):
    """`${obj[key]}` in a template literal: missing -> 'undefined', null -> 'null'."""
    if not isinstance(obj, dict) or key not in obj:
        return 'undefined'
    return util.js_str(obj[key])


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# Telegram caption (max ~1000 chars): the job, the link, what to do, and a recruiter note you can paste.
def caption(rec, brief, notes):
    has = _truthy(brief)
    exp = brief.get('experience') if has else None
    bits = ' | '.join(x for x in [
        rec.get('Location'),
        f"{util.js_str(brief['match'])}% match" if has and _is_number(brief.get('match')) else '',
        exp if has and _truthy(exp) and exp != 'Not stated' else '',
    ] if _truthy(x))
    lines = [
        f"APPLY NOW: {_tpl(rec, 'Job Title')} - {_tpl(rec, 'Company')}",
        bits,
        f"Job: {_tpl(rec, 'Application Link')}",
        '',
        'Your resume tailored to this job is attached. Open the job, upload this PDF, submit, then mark it Applied in Job Agent.',
    ]
    if _truthy(notes) and _truthy(notes.get('recruiterNote')):
        lines += ['', 'LinkedIn note for the recruiter:', notes['recruiterNote']]
    kept = [l for i, l in enumerate(lines) if not (l == '' and i > 0 and lines[i - 1] == '')]
    return _js_slice('\n'.join(util.js_str(l) for l in kept), 0, 1000)


def _msg(e):
    return getattr(e, 'message', None) or str(e)


# ids: top picks (best first). Returns what was prepared: [{ id, record, pdfFile, pdfName, caption }].
# Blocking (async in the JS). The lock is held between what were awaits in JS, not while the PDF is rendered.
def prepareTopPicks(briefs, perDay=10):
    from . import core
    from . import feed
    with util.APP_LOCK:
        store = load()
        left = max(0, perDay - preparedToday(store))
    out = []
    for b in briefs:
        if left <= 0:
            break
        with util.APP_LOCK:
            j = feed.findFeedJob(b.get('id'))
        if not _truthy(j):
            continue
        try:
            with util.APP_LOCK:
                input = feed.trackerInput(j)
                pre = core.previewJob(input)
                if pre['duplicate']:
                    continue  # already in My Applications
                if pre['analysis']['status'] in ['Excluded', 'Skipped']:
                    continue  # the app itself says don't bother
                record = core.addJob(input)['record']
            pdfFile = None
            try:
                pdfFile = core.ensureResumePdf(record['ID'])
            except Exception as e:
                print(f"PDF for {record['ID']} failed: {_msg(e)}", file=sys.stderr)
            with util.APP_LOCK:
                store[record['ID']] = {'at': util.iso_now(), 'day': dayKey(), 'pdf': _truthy(pdfFile)}
                save(store)
                left -= 1
                notes = None
                try:
                    notes = core.getJobDetails(record['ID'])['outreach']['notes']
                except Exception:
                    pass  # caption works without it
                out.append({'id': record['ID'], 'record': record, 'pdfFile': pdfFile,
                            'pdfName': core.resumePdfName(record['ID']) if _truthy(pdfFile) else None,
                            'caption': caption(record, b, notes)})
        except Exception as e:
            print(f"Auto-prepare skipped \"{_tpl(b, 'title')}\": {_msg(e)}", file=sys.stderr)
    return out
