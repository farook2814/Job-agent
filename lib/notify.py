"""New-job notifications. After each feed refresh, jobs that were not in the previous list
are matched against your notification filters and announced with a Windows notification.
Works while Job Agent is running (optionally started at Windows login), even with Chrome closed."""
import base64
import copy
import functools
import os
import sys
from datetime import datetime

from . import util
from .util import P
from . import locations as LOC
from . import telegram
from . import whatsapp
from .score import quickMatch, topPick
from .skills import _js_re, _js_trim, _js_slice, _truthy as _js_truthy, _js_join

FILE = os.path.join(P.root, 'notify.json')
PORT = util.js_number(os.environ.get('JOB_AGENT_PORT')) if os.environ.get('JOB_AGENT_PORT') else 0
PORT = util.js_num_out(PORT) if isinstance(PORT, (int, float)) and PORT == PORT and PORT != 0 else 4321
STARTUP_DIR = os.path.join(os.environ.get('APPDATA') or '', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup')
STARTUP_FILE = os.path.join(STARTUP_DIR, 'Job Agent.vbs')
OLD_STARTUP_FILE = os.path.join(STARTUP_DIR, 'Job Agent.cmd')  # older versions: minimized window
INTERVALS = [30, 60, 120, 180, 360]


class NotifyError(util.JsError):
    def __init__(self, m='', status=400):
        util.JsError.__init__(self, m, status)


DEFAULTS = {
    'enabled': True,
    'windows': True,  # Windows notification (works with the browser closed)
    'sound': True,
    'browser': False,  # extra pop-up from the open Chrome tab
    'intervalMinutes': 60,
    'sources': ['LinkedIn', 'Naukri'],
    'title': '',  # comma-separated alternatives, e.g. "automation, sdet, api"
    'locations': [],  # [] = all your preferred locations; else 'region:UK', 'region:Europe', 'region:UAE', ... or location keys
    'experience': '',  # '' or years, e.g. "2"
    'includeNoExp': True,
    'quiet': {'enabled': True, 'start': '22:00', 'end': '08:00'},
    # Phone alerts (Telegram). minMatch: only jobs with at least this resume match % (jobs with no % always pass).
    'phone': {'enabled': True, 'minMatch': 0},
    # Auto-prepare: a new top pick is added to My Applications with its tailored resume (PDF), email and notes. Never applies.
    'autoPrepare': {'enabled': True, 'perDay': 10},
}
MIN_MATCHES = [0, 45, 60, 75]
PREPARE_PER_DAY = [5, 10, 20]

# A value JavaScript would see as `undefined` (missing property).
_UNDEF = type('Undefined', (), {'__bool__': lambda self: False, '__repr__': lambda self: 'undefined'})()


def _truthy(v):
    """JavaScript truthiness, with the `undefined` placeholder counted as falsy."""
    return v is not _UNDEF and _js_truthy(v)


def _g(o, k):
    """o.k in JavaScript: undefined when o is not an object or has no such key."""
    return o.get(k, _UNDEF) if isinstance(o, dict) else _UNDEF


def _obj(v):
    """`v && typeof v === 'object'` for values read from JSON (objects only)."""
    return v if isinstance(v, dict) else None


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _msg(e):
    return getattr(e, 'message', None) or str(e)


# ---------------------------------------------------------------- storage
def load():
    d = {}
    try:
        d = util.json_loads(util.read_text(FILE))
    except Exception:
        pass  # first run
    if not isinstance(d, dict):
        d = {}
    st = _obj(d.get('settings')) or {}
    s = copy.deepcopy(DEFAULTS)
    s.update(copy.deepcopy(st))
    for k in ('quiet', 'phone', 'autoPrepare'):
        sub = copy.deepcopy(DEFAULTS[k])
        sub.update(_obj(st.get(k)) or {})
        s[k] = sub
    # Older settings: a single "location" string, and only LinkedIn + Naukri.
    if not isinstance(s.get('locations'), list):
        s['locations'] = []
    if 'location' in s:
        old = util.js_str(s['location'] if _truthy(s['location']) else '')
        if old.startswith('region:'):
            key = old
        else:
            key = next((l for l in LOC.LOCATIONS if l['label'] == old), {}).get('key')
        if key and key not in s['locations']:
            s['locations'].append(key)
        del s['location']
    # Indeed is no longer collected, so it can't be a notification source.
    s['sources'] = [x for x in (s['sources'] if isinstance(s.get('sources'), list) else []) if x == 'LinkedIn' or x == 'Naukri']
    if not s['sources']:
        s['sources'] = ['LinkedIn', 'Naukri']
    s.pop('sourcesV2', None)
    return {
        'settings': s,
        'history': d['history'] if isinstance(d.get('history'), list) else [],
        'pending': d['pending'] if isinstance(d.get('pending'), list) else [],
        'lastReadAt': d.get('lastReadAt') if _truthy(d.get('lastReadAt')) else None,
        'telegram': _obj(d.get('telegram')),  # { token, chatId, botName, chatName }
        # WhatsApp (FetchJob): { token, phoneNumberId, wabaId, to, fromNumber, fromName, template: { status, reason, checkedAt } }
        'whatsapp': _obj(d.get('whatsapp')),
        'alerts': _obj(d.get('alerts')) or {},  # system alerts already sent: { key: { at, active } }
    }


def save(d):
    util.write_text(FILE, util.json_dumps(d, 2) + '\n')


HHMM = _js_re(r'^([01]\d|2[0-3]):[0-5]\d$')
_EXP_RE = _js_re(r'^\d{1,2}$')


def _uniq(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


def _num_in(v, allowed):
    n = util.js_num_out(util.js_number(v))
    return n if _is_num(n) and n in allowed else None


def cleanSettings(input, cur):
    s = dict(cur)

    def b(v, d):
        return v if isinstance(v, bool) else d

    s['enabled'] = b(_g(input, 'enabled'), cur['enabled'])
    s['windows'] = b(_g(input, 'windows'), cur['windows'])
    s['sound'] = b(_g(input, 'sound'), cur['sound'])
    s['browser'] = b(_g(input, 'browser'), cur['browser'])
    s['includeNoExp'] = b(_g(input, 'includeNoExp'), cur['includeNoExp'])
    if _g(input, 'intervalMinutes') is not _UNDEF:
        n = _num_in(input['intervalMinutes'], INTERVALS)
        if n is None:
            raise NotifyError(f"Check interval must be one of {', '.join(map(str, INTERVALS))} minutes")
        s['intervalMinutes'] = n
    if _g(input, 'sources') is not _UNDEF:
        src = [x for x in (input['sources'] if isinstance(input['sources'], list) else []) if isinstance(x, str) and x in ('LinkedIn', 'Naukri')]
        if not src:
            raise NotifyError('Choose at least one source')
        s['sources'] = _uniq(src)
    if _g(input, 'title') is not _UNDEF:
        s['title'] = _js_slice(util.js_str(input['title']), 0, 200)
    if _g(input, 'locations') is not _UNDEF:
        def ok(k):
            return (k[7:] in LOC.GROUPS) if k.startswith('region:') else bool(LOC.BY_KEY.get(k))
        locs = [util.js_str(x) for x in (input['locations'] if isinstance(input['locations'], list) else [])]
        s['locations'] = _uniq([k for k in locs if ok(k)])[:40]
    if _g(input, 'experience') is not _UNDEF:
        e = util.js_str(input['experience'])
        if e != '' and not _EXP_RE.search(e):
            raise NotifyError('Experience must be a number of years')
        s['experience'] = e
    ph = _g(input, 'phone')
    if _truthy(ph):
        p = dict(cur['phone'])
        p['enabled'] = b(_g(ph, 'enabled'), p.get('enabled'))
        if _g(ph, 'minMatch') is not _UNDEF:
            n = _num_in(ph['minMatch'], MIN_MATCHES)
            if n is None:
                raise NotifyError(f"Minimum match must be one of {', '.join(map(str, MIN_MATCHES))}")
            p['minMatch'] = n
        s['phone'] = p
    ap = _g(input, 'autoPrepare')
    if _truthy(ap):
        a = dict(cur['autoPrepare'])
        a['enabled'] = b(_g(ap, 'enabled'), a.get('enabled'))
        if _g(ap, 'perDay') is not _UNDEF:
            n = _num_in(ap['perDay'], PREPARE_PER_DAY)
            if n is None:
                raise NotifyError(f"Daily limit must be one of {', '.join(map(str, PREPARE_PER_DAY))}")
            a['perDay'] = n
        s['autoPrepare'] = a
    qi = _g(input, 'quiet')
    if _truthy(qi):
        q = dict(cur['quiet'])
        q['enabled'] = b(_g(qi, 'enabled'), q.get('enabled'))
        if _g(qi, 'start') is not _UNDEF:
            if not HHMM.search(util.js_str(qi['start'])):
                raise NotifyError('Quiet hours start must be HH:MM')
            q['start'] = qi['start']
        if _g(qi, 'end') is not _UNDEF:
            if not HHMM.search(util.js_str(qi['end'])):
                raise NotifyError('Quiet hours end must be HH:MM')
            q['end'] = qi['end']
        s['quiet'] = q
    return s


# ---------------------------------------------------------------- matching (same rules as the home page filters)
# A job matches a location choice by its region ("region:UK"), the location it was searched in,
# or its location text ("London" in "London, England, United Kingdom").
def locationMatches(job, choice):
    if choice.startswith('region:'):
        reg = job.get('region')
        return (reg if _truthy(reg) else LOC.regionOfText(job.get('location'))) == choice[7:]
    loc = job.get('location')
    return job.get('locKey') == choice or (bool(LOC.REGEX[choice].search(util.js_str(loc) if _truthy(loc) else '')) if choice in LOC.REGEX else False)


_RANGE_RE = _js_re(r'(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)')
_PLUS_RE = _js_re(r'(\d+(?:\.\d+)?)\s*\+')
_ONE_RE = _js_re(r'(\d+(?:\.\d+)?)')
_WS_SPLIT = _js_re(r'\s+')


def expRange(s):
    t = util.js_str(s) if _truthy(s) else ''
    m = _RANGE_RE.search(t)
    if m:
        return [util.js_number(m.group(1)), util.js_number(m.group(2))]
    m = _PLUS_RE.search(t)
    if m:
        return [util.js_number(m.group(1)), 99]
    m = _ONE_RE.search(t)
    return [util.js_number(m.group(1)), util.js_number(m.group(1))] if m else None


def matches(job, s):
    if job.get('source') not in s['sources']:
        return False
    terms = [w for w in ([x for x in _WS_SPLIT.split(_js_trim(t)) if x] for t in s['title'].lower().split(',')) if len(w)]
    title = (job.get('title') if _truthy(job.get('title')) else '')
    title = util.js_str(title).lower()
    if terms and not any(all(w in title for w in words) for words in terms):
        return False
    if len(s.get('locations') or []) and not any(locationMatches(job, c) for c in s['locations']):
        return False
    r = expRange(job.get('experience'))
    if not r:
        return s['includeNoExp']
    if s['experience'] != '':
        n = util.js_number(s['experience'])
        if n < r[0] or n > r[1]:
            return False
    return True


def inQuietHours(q, now=None):
    if not _truthy(q.get('enabled')):
        return False
    now = now or datetime.now()
    mins = now.hour * 60 + now.minute
    def hm(t):
        # const [h, m] = t.split(':').map(Number): a missing part is undefined -> NaN
        parts = [util.js_number(x) for x in t.split(':')] + [float('nan'), float('nan')]
        return parts[0], parts[1]
    sh, sm = hm(q['start'])
    eh, em = hm(q['end'])
    a = sh * 60 + sm
    b = eh * 60 + em
    return (mins >= a and mins < b) if a <= b else (mins >= a or mins < b)  # handles overnight ranges


# ---------------------------------------------------------------- Windows notification
_XML_MAP = {'<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;'}
_XML_RE = _js_re(r'[<>&"\']', 'g')


def xmlEsc(s):
    return _XML_RE.sub(lambda m: _XML_MAP[m.group(0)], '' if s is None or s is _UNDEF else util.js_str(s))


# Content is passed through an environment variable, never interpolated into the script.
TOAST_PS = """
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($env:JA_TOAST_XML)
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($doc))
'shown'"""
_SHOWN_RE = _js_re('shown')


def showToast(title, lines, url, sound):
    if not util.IS_WIN:
        return False
    # Clicking the notification opens Job Agent in Chrome (via the per-user "jobagent:" link).
    from . import browser
    url = f'{browser.PROTOCOL}:open' if browser.registerChromeProtocol(url) else url
    xml = (f'<toast activationType="protocol" launch="{xmlEsc(url)}" scenario="default">'
           + f'<visual><binding template="ToastGeneric"><text>{xmlEsc(title)}</text>{"".join(f"<text>{xmlEsc(l)}</text>" for l in lines[:2])}</binding></visual>'
           + f'<actions><action content="Open Job Agent" activationType="protocol" arguments="{xmlEsc(url)}"/></actions>'
           + ('<audio src="ms-winsoundevent:Notification.Default"/>' if _truthy(sound) else '<audio silent="true"/>')
           + '</toast>')
    enc = base64.b64encode(TOAST_PS.encode('utf-16-le')).decode('ascii')
    env = dict(os.environ)
    env['JA_TOAST_XML'] = xml
    ok, out, _err = util.run_process(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc],
                                     timeout=30, env=env, hide=True)
    return bool(ok and _SHOWN_RE.search(out))


# After the app was off, asleep or offline for this long, new jobs are announced as "while you were away".
AWAY_MINUTES = 180


def _tv(j, k):
    """`${j.k}` in a template literal."""
    v = _g(j, k)
    return 'undefined' if v is _UNDEF else util.js_str(v)


def describe(jobs, gapMinutes=0):
    away = gapMinutes >= AWAY_MINUTES
    n = len(jobs)
    title = f"{n} new job{'s' if n > 1 else ''} matching your resume"
    if away:
        since = datetime.fromtimestamp((util.now_ms() - gapMinutes * 60000) / 1000)
        same_day = since.date() == datetime.now().date()
        when = since.strftime('%I:%M %p') if same_day else since.strftime('%a %I:%M %p')
        title = f"{n} new job{'s' if n > 1 else ''} since {when} (while you were away)"
    first = []
    for j in jobs[:2]:
        comp = _g(j, 'company')
        exp = _g(j, 'experience')
        first.append(f"{_tv(j, 'title')}{' - ' + util.js_str(comp) if _truthy(comp) else ''}"
                     f"{' (' + util.js_str(exp) + ')' if _truthy(exp) and exp != 'Not stated' else ''}")
    more = f' +{n - 2} more' if n > 2 else ''
    srcs = []
    for j in jobs:
        v = _g(j, 'source')
        v = None if v is _UNDEF else v
        if v not in srcs:
            srcs.append(v)
    sources = _js_join(srcs, ' & ')
    return {'title': title, 'lines': [' | '.join(first) + more, f'From {sources} · click to open Job Agent'], 'away': away}


# ---------------------------------------------------------------- phone (Telegram)
lastPhoneError = ''

lastWaError = ''


def tgReady(d):
    t = d.get('telegram')
    return bool(t and _truthy(t.get('token')) and _truthy(t.get('chatId')))


def waReady(d):
    w = d.get('whatsapp')
    return bool(w and _truthy(w.get('token')) and _truthy(w.get('to')))


def _since_ms(iso):
    t = util.parse_date_ms(iso)
    return None if t is None else util.now_ms() - t


# Refreshes the FetchJob template status from Meta (at most every 5 minutes unless forced). Saves it in d.
def refreshTemplate(d, force=False):
    global lastWaError
    w = d.get('whatsapp')
    if not w:
        return None
    t = w.get('template') if _truthy(w.get('template')) else {}
    if t.get('status') == 'APPROVED' and not force:
        return t
    if not force and _truthy(t.get('checkedAt')):
        age = _since_ms(t.get('checkedAt'))
        if age is not None and age < 5 * 60e3:
            return t
    try:
        cur = whatsapp.templateStatus(w.get('token'), w.get('wabaId')) or whatsapp.ensureTemplate(w.get('token'), w.get('wabaId'))
        with util.APP_LOCK:
            w['template'] = dict(cur, checkedAt=util.iso_now())
    except Exception as e:
        with util.APP_LOCK:
            w['template'] = dict(t, checkedAt=util.iso_now())
        if isinstance(e, whatsapp.WhatsAppError):
            lastWaError = e.message
        else:
            raise
    with util.APP_LOCK:
        save(d)
    return w['template']


# Sends one alert to every connected phone channel that's switched on. Never throws.
# msg = { text } for Telegram, { headline, details } for WhatsApp (single-line template values).
# Returns true if any channel got it, false if all tried failed, null if no channel was tried.
def phoneSend(d, msg):
    global lastPhoneError, lastWaError
    if not _truthy(d['settings']['phone'].get('enabled')):
        return None
    tried = False
    ok = False
    if tgReady(d):
        tried = True
        try:
            telegram.send(d['telegram']['token'], d['telegram']['chatId'], msg['text'])
            lastPhoneError = ''
            ok = True
        except Exception as e:
            lastPhoneError = _msg(e)  # fixed, token-free sentences from telegram.py
    if waReady(d):
        tried = True
        try:
            t = refreshTemplate(d)
            if not t or t.get('status') != 'APPROVED':
                if t and t.get('status') == 'REJECTED':
                    reason = t.get('reason')
                    lastWaError = (f"Meta rejected the FetchJob message{' (' + util.js_str(reason) + ')' if _truthy(reason) else ''}. "
                                   'Disconnect and connect again to resubmit it.')
                else:
                    lastWaError = 'Waiting for Meta to approve the FetchJob message. Alerts start as soon as it is approved.'
            else:
                whatsapp.sendAlert(d['whatsapp'], msg['headline'], msg['details'])
                lastWaError = ''
                ok = True
        except Exception as e:
            lastWaError = e.message if isinstance(e, whatsapp.WhatsAppError) else 'Could not send the WhatsApp message.'
    return ok if tried else None


# Sends each prepared resume to your Telegram chat as a PDF file with the job link and a recruiter note.
# (WhatsApp can't carry these files without a paid business template, so they come through Telegram and the app.)
def sendPreparedToPhone(d, prepared):
    global lastPhoneError
    if not tgReady(d) or not _truthy(d['settings']['phone'].get('enabled')):
        return
    for p in prepared:
        if not _truthy(p.get('pdfFile')):
            continue
        try:
            name = p.get('pdfName') if _truthy(p.get('pdfName')) else f"{_tv(p, 'id')}.pdf"
            telegram.sendDocument(d['telegram']['token'], d['telegram']['chatId'], util.read_bytes(p['pdfFile']), name, p.get('caption', ''))
            lastPhoneError = ''
        except Exception as e:
            lastPhoneError = _msg(e)


# ---------------------------------------------------------------- called after every feed refresh
_BRIEF_KEYS = ('id', 'title', 'company', 'location', 'experience', 'source', 'region', 'link')


def brief(j, profile):
    match = None
    try:
        q = quickMatch(j, profile) if _truthy(profile) else None
        if _truthy(q):
            match = q.get('pct', _UNDEF)
    except Exception:
        pass  # no match info
    pick = topPick(j, None if match is _UNDEF else match, profile).get('topPick', _UNDEF)
    out = {k: j[k] for k in _BRIEF_KEYS if k in j}  # undefined values disappear, as in JSON.stringify
    if match is not _UNDEF:
        out['match'] = match
    if pick is not _UNDEF:
        out['topPick'] = pick
    return out


def _match_or(j):
    m = j.get('match')
    return -1 if m is None else m


def onFeedUpdate(opts=None, **kw):
    """onFeedUpdate({ newJobs, firstRun, manual, gapMinutes = 0, profile }) - a dict or keyword arguments."""
    o = dict(opts or {}, **kw)
    newJobs = o.get('newJobs')
    firstRun = o.get('firstRun')
    manual = o.get('manual')
    gapMinutes = o.get('gapMinutes')
    if gapMinutes is None:
        gapMinutes = 0
    profile = o.get('profile')

    resolvePhoneChat()
    with util.APP_LOCK:
        d = load()
        s = d['settings']
        if _truthy(firstRun):
            return None  # the first collection is a baseline, not "new"

        # You pressed Refresh: you're looking at the page, so every new job goes to the bell list
        # (shown as an in-page pop-up), without a Windows notification or phone message or quiet-hours delay.
        if _truthy(manual):
            if not newJobs:
                return None
            d['history'].insert(0, {'at': util.iso_now(), 'count': len(newJobs), 'shown': False, 'manual': True,
                                    'jobs': [brief(j, profile) for j in newJobs[:20]]})
            d['history'] = d['history'][:50]
            save(d)
            return None

        if not _truthy(s['enabled']):
            return None
        fresh = [brief(j, profile) for j in newJobs if matches(j, s)]
        if not fresh and not d['pending']:
            return None

        if inQuietHours(s['quiet']):
            # Hold them and announce together after quiet hours end.
            ids = set(_hashable(j.get('id')) for j in d['pending'])
            d['pending'].extend([j for j in fresh if _hashable(j.get('id')) not in ids])
            save(d)
            return None
        jobs = d['pending'] + [j for j in fresh if not any(p.get('id') == j.get('id') for p in d['pending'])]
        d['pending'] = []
        if not jobs:
            save(d)
            return None
        desc = describe(jobs, gapMinutes)
        title, lines, away = desc['title'], desc['lines'], desc['away']
    shown = showToast(title, lines, f'http://127.0.0.1:{PORT}/?tab=jobs', s['sound']) if _truthy(s['windows']) else False
    # Phone: only jobs at or above your minimum match (a job with no match % always passes), best first.
    # Top picks (fresh, 60%+ match, experience fits) come first and are marked "APPLY NOW".
    min_match = s['phone'].get('minMatch')
    forPhone = [j for j in jobs if not _is_num(j.get('match')) or j['match'] >= min_match]
    forPhone = sorted(forPhone, key=functools.cmp_to_key(
        lambda a, b: ((1 if _truthy(b.get('topPick')) else 0) - (1 if _truthy(a.get('topPick')) else 0)) or (_match_or(b) - _match_or(a))))
    # Auto-prepare: top picks get a tracker entry, a resume tailored to their job description (PDF), an email and notes.
    # It never applies for you. Needs no phone: the files are in My Applications either way.
    prepared = []
    if _truthy(s['autoPrepare'].get('enabled')):
        picks = sorted([j for j in jobs if _truthy(j.get('topPick'))], key=functools.cmp_to_key(lambda a, b: _match_or(b) - _match_or(a)))
        if picks:
            try:
                from . import prepare
                prepared = prepare.prepareTopPicks(picks, s['autoPrepare'].get('perDay'))
            except Exception as e:
                print(f'Auto-prepare failed: {_msg(e)}', file=sys.stderr)
    phone = None
    if (tgReady(d) or waReady(d)) and _truthy(s['phone'].get('enabled')) and forPhone:
        picks = len([j for j in forPhone if _truthy(j.get('topPick'))])
        n = len(forPhone)
        base = title if away else f"{n} new job{'s' if n > 1 else ''} matching your resume"
        ptitle = f'{base} ({picks} to apply now)' if picks else base
        if prepared:
            np_ = len(prepared)
            footer = (f"{np_} tailored resume{'s are' if np_ > 1 else ' is'} ready (sent as PDF below, and saved in My Applications). "
                      'Open the job, upload the PDF, submit, then mark it Applied.')
        else:
            footer = ('APPLY NOW = posted in the last 12 hours, 60%+ match, experience fits. Apply to these first.'
                      if picks else 'Open Job Agent on your PC to apply.')
        phone = phoneSend(d, {
            'text': telegram.formatJobs(ptitle, forPhone, footer),
            'headline': ptitle, 'details': whatsapp.formatJobs(forPhone),
        })
    if prepared:
        sendPreparedToPhone(d, prepared)
    with util.APP_LOCK:
        d['history'].insert(0, {'at': util.iso_now(), 'count': len(jobs), 'shown': shown, 'phone': phone, 'catchUp': away,
                                'prepared': [p.get('id') for p in prepared], 'jobs': jobs[:20]})
        d['history'] = d['history'][:50]
        save(d)
    return None


def _hashable(v):
    try:
        hash(v)
        return v
    except TypeError:
        return util.json_dumps(v)


# ---------------------------------------------------------------- system alerts (Job Agent itself has a problem)
# One alert per problem (re-sent after cooldownHours while it lasts). clearSystemAlert sends a short "all good" note.
def sendSystemAlert(key, title, lines, cooldownHours=12):
    with util.APP_LOCK:
        d = load()
        if not _truthy(d['settings']['enabled']):
            return False
        last = d['alerts'].get(key)
        if isinstance(last, dict) and _truthy(last.get('active')):
            age = _since_ms(last.get('at'))
            if age is not None and age < cooldownHours * 3600e3:
                return False
        d['alerts'][key] = {'at': util.iso_now(), 'active': True}
        save(d)  # mark first, so two checks can never send it twice
    toast = showToast(title, lines, f'http://127.0.0.1:{PORT}/?tab=jobs', d['settings']['sound']) if _truthy(d['settings']['windows']) else False
    phone = phoneSend(d, {'text': _js_join([title] + list(lines), '\n'), 'headline': title, 'details': _js_join(lines, ' ')})
    return toast or bool(phone)


def clearSystemAlert(key, title=None, lines=None):
    if lines is None:
        lines = []
    with util.APP_LOCK:
        d = load()
        a = d['alerts'].get(key)
        if not isinstance(a, dict) or not _truthy(a.get('active')):
            return False
        na = {}
        if 'at' in a:
            na['at'] = a['at']
        na['active'] = False
        d['alerts'][key] = na
        save(d)
        if not _truthy(title) or not _truthy(d['settings']['enabled']):
            return True
    if _truthy(d['settings']['windows']):
        showToast(title, lines, f'http://127.0.0.1:{PORT}/?tab=jobs', False)
    phoneSend(d, {'text': _js_join([title] + list(lines), '\n'), 'headline': title, 'details': _js_join(lines, ' ') or 'All good.'})
    return True


# ---------------------------------------------------------------- phone setup (Telegram)
HELLO = 'Job Agent is connected. New jobs matching your resume will be sent to this chat.'


def _tg_record(r):
    return {'token': r.get('token'), 'chatId': r.get('chatId'), 'botName': r.get('botName'), 'chatName': r.get('chatName')}


def connectPhone(token=None):
    global lastPhoneError
    with util.APP_LOCK:
        d = load()
    t = d['telegram']
    useToken = _js_trim(util.js_str(token) if _truthy(token) else '') or (t and t.get('token') if t else None) or ''
    try:
        r = telegram.connect(useToken)
    except telegram.TelegramError as e:
        raise NotifyError(e.message, 400)  # friendly, token-free message
    with util.APP_LOCK:
        d['telegram'] = _tg_record(r)
        save(d)
        lastPhoneError = ''
        return getState()


# Token saved but no chat linked yet (you hadn't pressed Start when you clicked Connect): look again.
# Called before sending and every few minutes, so pressing Start in Telegram is enough.
def resolvePhoneChat():
    global lastPhoneError
    with util.APP_LOCK:
        d = load()
    t = d['telegram']
    if not t or not _truthy(t.get('token')) or _truthy(t.get('chatId')):
        return False
    try:
        r = telegram.connect(t['token'])
        if not _truthy(r.get('chatId')):
            return False
        with util.APP_LOCK:
            d['telegram'] = _tg_record(r)
            save(d)
            lastPhoneError = ''
        try:
            telegram.send(r['token'], r['chatId'], HELLO)
        except Exception:
            pass
        return True
    except Exception:
        return False


def sendPhoneTest():
    global lastPhoneError
    with util.APP_LOCK:
        d = load()
    if not d['telegram'] or not _truthy(d['telegram'].get('chatId')):
        raise NotifyError('Connect Telegram first.')
    try:
        telegram.send(d['telegram'].get('token'), d['telegram']['chatId'], HELLO)
        lastPhoneError = ''
        return {'ok': True}
    except Exception as e:
        lastPhoneError = _msg(e)
        raise NotifyError(_msg(e), 502)


def disconnectPhone():
    global lastPhoneError
    d = load()
    d['telegram'] = None
    save(d)
    lastPhoneError = ''
    return getState()


# ---------------------------------------------------------------- WhatsApp setup (FetchJob)
# Empty fields reuse what's saved, so "Check approval" only needs a click.
def connectWhatsApp(input=None):
    global lastWaError
    if input is None:
        input = {}
    with util.APP_LOCK:
        d = load()
    w = d['whatsapp'] or {}

    def pick(k):
        v = _g(input, k)
        return _js_trim(util.js_str(v) if _truthy(v) else '') or (w.get(k) if _truthy(w.get(k)) else None) or ''

    to_in = _g(input, 'to')
    to = _js_trim(util.js_str(to_in) if _truthy(to_in) else '') or (f"+{util.js_str(w['to'])}" if _truthy(w.get('to')) else '')
    try:
        r = whatsapp.connect({'token': pick('token'), 'phoneNumberId': pick('phoneNumberId'), 'wabaId': pick('wabaId'), 'to': to})
    except whatsapp.WhatsAppError as e:
        raise NotifyError(e.message, 400)  # friendly, token-free message
    with util.APP_LOCK:
        d['whatsapp'] = r
        save(d)
        lastWaError = ''
        return getState()


def sendWhatsAppTest():
    global lastWaError
    with util.APP_LOCK:
        d = load()
    if not waReady(d):
        raise NotifyError('Connect WhatsApp first.')
    try:
        t = refreshTemplate(d, True)
        if t and t.get('status') == 'APPROVED':
            whatsapp.sendAlert(d['whatsapp'], 'Job Agent is connected', 'New jobs matching your resume will be sent to this chat.')
            lastWaError = ''
            return {'ok': True, 'hello': False, 'templateStatus': t['status']}
        # Still in review: Meta's built-in sample proves the token, IDs and your number work.
        whatsapp.sendHello(d['whatsapp'])
        out = {'ok': True, 'hello': True}
        if t:
            if 'status' in t:
                out['templateStatus'] = t['status']
        else:
            out['templateStatus'] = 'PENDING'
        return out
    except whatsapp.WhatsAppError as e:
        lastWaError = e.message
        raise NotifyError(e.message, 502)


def disconnectWhatsApp():
    global lastWaError
    d = load()
    d['whatsapp'] = None
    save(d)
    lastWaError = ''
    return getState()


def sendTest():
    s = load()['settings']
    ok = showToast('Job Agent notifications are on',
                   ['You will be notified here when new jobs matching your filters are posted.', 'Click to open Job Agent'],
                   f'http://127.0.0.1:{PORT}/?tab=jobs', s['sound'])
    if not ok:
        raise NotifyError('Windows could not show the notification. Check Settings > System > Notifications is on, and Focus assist / Do not disturb is off.', 500)
    return {'ok': True}


# ---------------------------------------------------------------- start with Windows (Startup folder)
def startupInstalled():
    try:
        return os.path.exists(STARTUP_FILE) or os.path.exists(OLD_STARTUP_FILE)
    except Exception:
        return False


def _python_launcher():
    """pythonw.exe next to this interpreter (no console window), else this interpreter."""
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), 'pythonw.exe')
    return w if os.path.exists(w) else exe


# A VBScript that starts the server with no window at all (runs in the background, your Windows user only).
def backgroundLauncher():
    def q(s):
        return s.replace('"', '""')
    return '\r\n'.join([
        "' Starts Job Agent in the background (no window). Stop it with \"Stop Job Agent.bat\".",
        'Set sh = CreateObject("WScript.Shell")',
        f'sh.CurrentDirectory = "{q(P.root)}"',
        # Output goes to background.log (there is no window to show errors).
        f'sh.Run "cmd /c """"{q(_python_launcher())}"" server.py --no-open >> background.log 2>&1""", 0, False',
        '',
    ])


def setStartup(enabled):
    if not util.IS_WIN:
        raise NotifyError('Only supported on Windows')
    if os.path.exists(OLD_STARTUP_FILE):
        os.remove(OLD_STARTUP_FILE)
    if not _truthy(enabled):
        if os.path.exists(STARTUP_FILE):
            os.remove(STARTUP_FILE)
        return {'startup': False}
    if not os.path.exists(STARTUP_DIR):
        raise NotifyError('Windows Startup folder not found', 500)
    util.write_text(STARTUP_FILE, backgroundLauncher())
    return {'startup': True}


# ---------------------------------------------------------------- API helpers
def getState():
    d = load()
    unread = 0
    for h in d['history']:
        at = h.get('at') if isinstance(h, dict) else None
        if not d['lastReadAt'] or (isinstance(at, str) and at > d['lastReadAt']):
            unread += h.get('count', 0)
    # Location choices = your preferred regions, then your preferred locations within them.
    pref = LOC.preferredLocations(util.loadProfile())
    options = ([{'value': f'region:{g}', 'label': f'{g} - all', 'group': g} for g in LOC.regionsOf(pref)]
               + [{'value': k, 'label': LOC.BY_KEY[k]['label'], 'group': LOC.BY_KEY[k]['group']} for k in pref])
    # The bot token is never sent to the browser.
    t = d['telegram']
    phone = {'tokenSaved': bool(t and _truthy(t.get('token'))), 'connected': bool(t and _truthy(t.get('chatId')))}
    if not t:
        phone['botName'] = ''
        phone['chatName'] = ''
    else:
        if 'botName' in t:
            phone['botName'] = t['botName']
        if 'chatName' in t:
            phone['chatName'] = t['chatName']
    phone['error'] = lastPhoneError
    phone['minMatches'] = MIN_MATCHES
    # WhatsApp: the access token is never sent to the browser. The IDs and your own number are not secret.
    w = d['whatsapp']
    if w:
        tpl = w.get('template')

        def tv(k):
            return tpl.get(k) if isinstance(tpl, dict) and _truthy(tpl.get(k)) else None

        def wv(k):
            return w[k] if _truthy(w.get(k)) else ''

        wa = {
            'connected': waReady(d), 'to': f"+{util.js_str(w['to'])}" if _truthy(w.get('to')) else '', 'fromNumber': wv('fromNumber'), 'fromName': wv('fromName'),
            'phoneNumberId': wv('phoneNumberId'), 'wabaId': wv('wabaId'),
            'templateStatus': tv('status') or 'PENDING', 'templateReason': tv('reason') or '', 'error': lastWaError,
        }
    else:
        wa = {'connected': False, 'error': lastWaError}
    return {'settings': d['settings'], 'history': d['history'][:30], 'pending': len(d['pending']), 'unread': unread,
            'quietNow': inQuietHours(d['settings']['quiet']), 'startup': startupInstalled(), 'intervals': INTERVALS,
            'locationOptions': options, 'phone': phone, 'whatsapp': wa}


def updateSettings(input):
    d = load()
    d['settings'] = cleanSettings(input if _truthy(input) else {}, d['settings'])
    save(d)
    return getState()


def markRead():
    d = load()
    d['lastReadAt'] = util.iso_now()
    save(d)
    return {'ok': True}


def intervalMinutes():
    return load()['settings']['intervalMinutes']


# During quiet hours alerts are held until morning anyway, so background checks slow to every 2 hours.
# Fewer requests at night means LinkedIn and Naukri are far less likely to ask Job Agent to slow down.
def scheduleMinutes():
    s = load()['settings']
    q = s.get('quiet')
    return max(120, s['intervalMinutes']) if q and _truthy(q.get('enabled')) and inQuietHours(q) else s['intervalMinutes']


_test = {'matches': matches, 'inQuietHours': inQuietHours, 'describe': describe, 'brief': brief}
