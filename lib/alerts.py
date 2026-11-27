"""Job alert rules, portal profiles and an optional Windows daily reminder.
The portals have no public API, so alerts are created by the user on each portal
via pre-filtered search links; this module stores rules and tracks set-up and check-ins."""
import math
import os
import random
import sys
import urllib.parse

from . import util
from .util import P, slugify, loadProfile
from .skills import _js_re, _js_trim, _js_slice, _truthy

ALERTS_FILE = os.path.join(P.root, 'alerts.json')
TASK_NAME = os.environ.get('JOB_AGENT_TASK') or 'JobAgent\\DailyJobCheck'  # env override is for testing only
UAE_RE = _js_re(r'\b(uae|dubai|abu dhabi|sharjah|ajman|united arab emirates)\b', 'i')
_INDIA_RE = _js_re(r'^india$', 'i')
_REGION_LABEL_RE = _js_re(r'^(india|uae|united arab emirates)$', 'i')
_TIME_RE = _js_re(r'^([01]\d|2[0-3]):[0-5]\d$')
_LINK_RE = _js_re(r'^(https?:\/\/)?[\w.-]+\.[a-z]{2,}(\/\S*)?$', 'i')
_HTTP_WWW_RE = _js_re(r'^https?:\/\/(www\.)?', 'i')


def enc(s):
    """encodeURIComponent"""
    return urllib.parse.quote(util.js_str(s), safe="-_.!~*'()")


class AlertError(util.JsError):
    def __init__(self, m='', status=400):
        util.JsError.__init__(self, m, status)


def _s(v):
    """String(v) inside a template literal (a missing value prints as 'undefined')."""
    return 'undefined' if v is _MISSING else util.js_str(v)


_MISSING = object()


def _num_or0(v):
    """Number(v) || 0"""
    n = util.js_number(v)
    if not isinstance(n, (int, float)) or n != n or n == 0:
        return 0
    return n


def _exp(a):
    return _num_or0(a.get('experience'))


def _n(x):
    return util.js_str(util.js_num_out(x))


# ---------------------------------------------------------------- Portals
def _linkedin(a, uae=False):
    return (f"https://www.linkedin.com/jobs/search/?keywords={enc(a.get('keywords', 'undefined'))}"
            f"&location={enc(locLabel(a.get('location'), uae))}&f_TPR=r86400&sortBy=DD{expFilter(a)}")


def _naukri(a, uae=False):
    loc = a.get('location')
    tail = f'-in-{slugify(loc)}' if _truthy(loc) and not _INDIA_RE.search(util.js_str(loc)) else ''
    return f"https://www.naukri.com/{slugify(a.get('keywords'))}-jobs{tail}?experience={_n(_exp(a))}&jobAge=1"


def _indeed(a, uae=False):
    return (f"https://{'ae' if uae else 'in'}.indeed.com/jobs?q={enc(a.get('keywords', 'undefined'))}"
            f"&l={enc(a.get('location') if _truthy(a.get('location')) else '')}&fromage=1&sort=date")


def _foundit(a, uae=False):
    e = _exp(a)
    return (f"https://www.{'founditgulf.com' if uae else 'foundit.in'}/srp/results?query={enc(a.get('keywords', 'undefined'))}"
            f"&locations={enc(a.get('location') if _truthy(a.get('location')) else '')}"
            f"&experienceRanges={_n(max(0, e - 1))}~{_n(e + 1)}")


def _bayt(a, uae=False):
    return f"https://www.bayt.com/en/uae/jobs/{slugify(a.get('keywords'))}-jobs/"


PORTALS = {
    'linkedin': {
        'name': 'LinkedIn', 'regions': ['India', 'UAE'],
        'search': _linkedin,
        'setup': 'On the results page, switch on "Set alert" (top of the list). Pick Daily and turn on email + app notifications.',
        'profileHint': 'linkedin.com/in/your-name',
    },
    'naukri': {
        'name': 'Naukri', 'regions': ['India'],
        'search': _naukri,
        'setup': 'On the results page, click "Create Job Alert" (or "Set alert"), name it and choose daily emails. Turn on notifications in the Naukri app.',
        'profileHint': 'naukri.com/mnjuser/profile',
    },
    'indeed': {
        'name': 'Indeed', 'regions': ['India', 'UAE'],
        'search': _indeed,
        'setup': 'Use the "Get new jobs for this search by email" box on the results page.',
        'profileHint': 'profile.indeed.com',
    },
    'foundit': {
        'name': 'Foundit', 'regions': ['India', 'UAE'],
        'search': _foundit,
        'setup': 'On the results page, use "Create Job Alert" and pick daily.',
        'profileHint': 'foundit.in/seeker/profile',
    },
    'instahyre': {
        'name': 'Instahyre', 'regions': ['India'],
        'search': lambda a, uae=False: google('instahyre.com', a),
        'setup': 'Instahyre matches you automatically. Complete your profile and turn on "Actively looking" so recruiters reach out.',
        'profileHint': 'instahyre.com/candidate/profile',
    },
    'wellfound': {
        'name': 'Wellfound', 'regions': ['India', 'UAE'],
        'search': lambda a, uae=False: google('wellfound.com/jobs', a),
        'setup': 'Set your job preferences (role, locations, salary) in your Wellfound profile to get matching startup jobs by email.',
        'profileHint': 'wellfound.com/u/your-name',
    },
    'gulftalent': {
        'name': 'GulfTalent', 'regions': ['UAE'],
        'search': lambda a, uae=False: google('gulftalent.com', a),
        'setup': 'In GulfTalent, create a job alert from your search and keep "Open to opportunities" on.',
        'profileHint': 'gulftalent.com/candidate',
    },
    'bayt': {
        'name': 'Bayt', 'regions': ['UAE'],
        'search': _bayt,
        'setup': 'On the results page, click "Create job alert" and choose daily.',
        'profileHint': 'bayt.com/en/myworkspace',
    },
}


def locLabel(loc, uae):
    if not _truthy(loc):
        return 'United Arab Emirates' if uae else 'India'
    if _REGION_LABEL_RE.search(util.js_str(loc)):
        return loc
    return f"{util.js_str(loc)}, {'United Arab Emirates' if uae else 'India'}"


def expFilter(a):
    y = _exp(a)
    return '&f_E=1%2C2' if y <= 1 else '&f_E=2%2C3' if y <= 4 else '&f_E=3%2C4'


def google(site, a):
    loc = a.get('location')
    q = _js_trim(f"site:{site} \"{_s(a.get('keywords', _MISSING))}\" {util.js_str(loc) if _truthy(loc) else ''}")
    return f'https://www.google.com/search?q={enc(q)}&tbs=qdr:d'


# Profile checklists: settings that make portals notify you and recruiters find you.
CHECKLIST = {
    'linkedin': [
        'Headline names your target role and top skills, e.g. "QA Engineer | Playwright | Python | API Testing"',
        'Open to Work is on (Recruiters only), with your target job titles and every city you would work in',
        'Skills section lists your real testing skills (e.g. Playwright, Selenium, Postman, API Testing, SQL, Jira)',
        'About section and Experience match your resume, with measurable achievements',
        'Job alerts are set to Daily, with email + push notifications on',
    ],
    'naukri': [
        'Resume headline matches your target role and key skills',
        'Key skills list your real testing tools and skills',
        'Latest resume uploaded, notice period and expected CTC filled in',
        'Preferred locations include all the cities you would move to',
        'Profile refreshed every few days (any small edit), since recently updated profiles show higher in recruiter searches',
        'Naukri app notifications are on',
    ],
    'gulf': [
        'GulfTalent and Bayt profiles completed, with notice period and willingness to relocate',
        'Resume uploaded on both, with UAE as a preferred location',
    ],
}


# ---------------------------------------------------------------- Storage
def _or(a, b):
    return a if _truthy(a) else b


def load():
    try:
        d = util.json_loads(util.read_text(ALERTS_FILE))
        return {'alerts': _or(d.get('alerts'), []), 'checklist': _or(d.get('checklist'), {}), 'schedule': _or(d.get('schedule'), None)}
    except Exception:
        return {'alerts': [], 'checklist': {}, 'schedule': None}


def save(d):
    util.write_text(ALERTS_FILE, util.json_dumps(d, 2) + '\n')


def withLinks(a):
    uae = bool(UAE_RE.search(util.js_str(_or(a.get('location'), ''))))
    region = 'UAE' if uae else 'India'
    links = {}
    for k in a['portals']:
        p = PORTALS.get(k) if isinstance(k, str) else None
        if p and region in p['regions']:
            links[k] = p['search'](a, uae)
    r = dict(a)
    r['region'] = region
    r['links'] = links
    return r


def _base36(n):
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    out = ''
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if not n:
            return out


def clean(input, existing=None):
    existing = existing or {}

    def s(v, max):
        return _js_slice(_js_trim('' if v is None else util.js_str(v)), 0, max)

    exp = _num_or0(input.get('experience'))
    portals_in = input.get('portals') if isinstance(input.get('portals'), list) else []
    portals = []
    for k in portals_in:
        if isinstance(k, str) and k in PORTALS and k not in portals:
            portals.append(k)
    t = input.get('time')
    a = {
        'id': _or(existing.get('id'), None) or f"A{_base36(util.now_ms())}{''.join(random.choice('0123456789abcdefghijklmnopqrstuvwxyz') for _ in range(3))}",
        'name': s(input.get('name'), 80),
        'keywords': s(input.get('keywords'), 100),
        'location': s(input.get('location'), 60),
        'experience': util.js_num_out(min(30, max(0, exp))),
        'portals': portals,
        'frequency': 'weekly' if input.get('frequency') == 'weekly' else 'daily',
        'time': t if _TIME_RE.search(util.js_str(_or(t, ''))) else '09:00',
        'active': input.get('active', True) is not False,
        'setUp': _or(existing.get('setUp'), {}),
        'lastChecked': _or(existing.get('lastChecked'), None),
        'created': _or(existing.get('created'), None) or util.iso_now(),
    }
    if not a['keywords']:
        raise AlertError('Keywords are required (e.g. "QA Automation Engineer")')
    if not a['portals']:
        raise AlertError('Choose at least one portal')
    if not a['name']:
        a['name'] = f"{a['keywords']}{' - ' + a['location'] if a['location'] else ''}"
    return a


def getAll():
    d = load()
    profile = loadProfile()
    pp = _or(profile.get('portals'), {})
    profiles = dict(pp)
    profiles['linkedin'] = _or(profile['contact'].get('linkedin'), None) or _or(pp.get('linkedin'), None) or ''
    return {
        'alerts': [withLinks(a) for a in d['alerts']],
        'checklist': d['checklist'],
        'checklistItems': CHECKLIST,
        'portals': {k: {'name': p['name'], 'regions': p['regions'], 'setup': p['setup'], 'profileHint': p['profileHint']} for k, p in PORTALS.items()},
        'profiles': profiles,
        'schedule': d['schedule'],
    }


def _same(x, a):
    return x['keywords'].lower() == a['keywords'].lower() and x['location'].lower() == a['location'].lower()


def createAlert(input):
    d = load()
    if len(d['alerts']) >= 50:
        raise AlertError('You already have 50 alerts. Delete some first.')
    a = clean(input)
    dup = next((x for x in d['alerts'] if _same(x, a)), None)
    if dup:
        raise AlertError(f"You already have an alert for \"{a['keywords']}\" in {a['location'] or 'any location'}", 409)
    d['alerts'].append(a)
    save(d)
    return withLinks(a)


def updateAlert(id, input):
    d = load()
    i = next((n for n, x in enumerate(d['alerts']) if x.get('id') == id), -1)
    if i < 0:
        raise AlertError('Alert not found', 404)
    merged = dict(d['alerts'][i])
    merged.update(input or {})
    d['alerts'][i] = clean(merged, d['alerts'][i])
    save(d)
    return withLinks(d['alerts'][i])


def deleteAlert(id):
    d = load()
    before = len(d['alerts'])
    d['alerts'] = [x for x in d['alerts'] if x.get('id') != id]
    if len(d['alerts']) == before:
        raise AlertError('Alert not found', 404)
    save(d)
    return {'ok': True}


def _find(d, id):
    return next((x for x in d['alerts'] if x.get('id') == id), None)


def markChecked(id):
    d = load()
    a = _find(d, id)
    if not a:
        raise AlertError('Alert not found', 404)
    a['lastChecked'] = util.iso_now()
    save(d)
    return withLinks(a)


def markSetUp(id, portal, done):
    d = load()
    a = _find(d, id)
    if not a:
        raise AlertError('Alert not found', 404)
    if not (isinstance(portal, str) and portal in PORTALS):
        raise AlertError('Unknown portal')
    su = dict(_or(a.get('setUp'), {}))
    su[portal] = _truthy(done)
    a['setUp'] = su
    save(d)
    return withLinks(a)


# Recommended alerts built from the profile's target roles and preferred regions.
def createRecommended():
    profile = loadProfile()
    ey = util.js_number(_or(profile.get('experienceYears'), 2))
    exp = util.js_round(ey) if isinstance(ey, (int, float)) and not (isinstance(ey, float) and (math.isnan(ey) or math.isinf(ey))) else 0
    india = ['linkedin', 'naukri', 'indeed', 'foundit']
    uae = ['linkedin', 'indeed', 'gulftalent', 'bayt']
    # Built from this user's own target roles and home city.
    roles = [r for r in _or(profile.get('targetRoles'), []) if _truthy(r)]
    # Titles come from your resume only (no built-in defaults).
    if not roles:
        raise AlertError('Upload your resume on the Profile tab first: recommended alerts use the job titles from it.')
    kw = roles[:4]
    city = _js_trim(util.js_str(_or(profile.get('location'), '')).split(',')[0])
    recs = [{'keywords': k, 'location': city if city and i % 2 == 0 else 'India', 'portals': india} for i, k in enumerate(kw)]
    recs.append({'keywords': kw[0], 'location': 'India', 'portals': ['linkedin', 'naukri', 'instahyre', 'wellfound']})
    if 'UAE' in _or(profile.get('preferredRegions'), []):
        recs.append({'keywords': 'QA Engineer', 'location': 'Dubai', 'portals': uae})
    d = load()
    added = 0
    for r in recs:
        if any(_same(x, r) for x in d['alerts']):
            continue
        d['alerts'].append(clean(dict(r, experience=exp, frequency='daily', time='09:00')))
        added += 1
    save(d)
    return {'added': added}


def setChecklist(key, done):
    valid = any(f'{g}.{i}' == key for g, items in CHECKLIST.items() for i in range(len(items)))
    if not valid:
        raise AlertError('Unknown checklist item')
    d = load()
    d['checklist'][key] = _truthy(done)
    save(d)
    return {'ok': True}


def savePortalProfiles(input):
    from .core import saveProfile  # imported here (as in the JS) to avoid a circular import
    profile = loadProfile()
    portals = {}
    src = input if isinstance(input, dict) else {}
    for k in PORTALS:
        v = _js_slice(_js_trim(util.js_str(_or(src.get(k), ''))), 0, 300)
        if v and not _LINK_RE.search(v):
            raise AlertError(f"{PORTALS[k]['name']}: enter a valid profile link")
        portals[k] = v
    profile['portals'] = portals
    profile['contact']['linkedin'] = _HTTP_WWW_RE.sub('', portals['linkedin'], count=1)
    saveProfile(profile)
    return {'ok': True}


# ---------------------------------------------------------------- Windows daily reminder (optional)
def run(cmd, args):
    ok, out, err = util.run_process([cmd] + list(args), hide=True)
    return {'ok': ok, 'out': out or err or ''}


def _python_launcher():
    """The Python interpreter for a windowless start: pythonw.exe next to this interpreter, else this interpreter."""
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), 'pythonw.exe')
    return w if os.path.exists(w) else exe


def scheduleReminder(time):
    if not util.IS_WIN:
        raise AlertError('Daily reminders are only supported on Windows')
    if not _TIME_RE.search(util.js_str(_or(time, ''))):
        raise AlertError('Time must be HH:MM, e.g. 09:00')
    server = os.path.join(P.root, 'server.py')
    # Runs only for the current user, opens the app on the Alerts tab.
    # (The Node version ran "Start Job Agent.bat"; this starts the Python app directly, with no window.)
    r = run('schtasks', ['/Create', '/F', '/SC', 'DAILY', '/TN', TASK_NAME, '/TR', f'"{_python_launcher()}" "{server}" --tab=alerts', '/ST', time])
    if not r['ok']:
        raise AlertError(f"Windows could not create the reminder: {_js_trim(r['out'])}", 500)
    with util.APP_LOCK:
        d = load()
        d['schedule'] = {'time': time, 'created': util.iso_now()}
        save(d)
        return {'schedule': d['schedule']}


def removeReminder():
    if util.IS_WIN:
        run('schtasks', ['/Delete', '/F', '/TN', TASK_NAME])
    with util.APP_LOCK:
        d = load()
        d['schedule'] = None
        save(d)
    return {'ok': True}


def reminderStatus():
    if not util.IS_WIN:
        return {'supported': False}
    r = run('schtasks', ['/Query', '/TN', TASK_NAME])
    return {'supported': True, 'installed': r['ok']}
