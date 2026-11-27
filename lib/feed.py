"""Collects recently posted jobs (last 24 hours) from LinkedIn and Naukri (naukri.com for India,
naukrigulf.com for the UAE), for the job titles and locations chosen in your profile.
- LinkedIn: public, logged-out job search endpoints (no account used).
- Naukri: search pages rendered in a hidden Chrome window (their APIs block plain requests).

"Never miss a job" design:
- A priority scheduler picks the searches that are the most overdue / most productive (fixed budget per board).
- Busy LinkedIn searches go deeper (more pages) only while the pages still contain unseen jobs.
- Failed or rate-limited searches go to a retry queue and run first next time.
- LinkedIn: at most 18 requests per check / per 10 minutes and 36 per hour, spaced out; if it still limits, it backs off 30 min -> 4 h
  (saved in feed.json, so restarting the app doesn't end the pause early).
- Per-source health is tracked so a silently broken source is noticed.
- Jobs that your filters remove are kept (with the reason) so you can review them; nothing is silently lost.
These are unofficial page formats and may change.

Threads: refresh() runs the check on a background thread. Inside it the Chrome searches (Naukri / Naukri Gulf) run
on worker threads while the LinkedIn loop runs. util.APP_LOCK is held while the shared `state` or feed.json is read or
changed, never during network calls, Chrome runs or sleeps."""
import itertools
import math
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import util
from . import locations as LOC
from . import fields as F
from .parse import parseExperience
from .util import P, loadProfile, slugify, normalizeLink
from .skills import _js_re, _js_trim, _js_len, _js_slice, _truthy, _js_join

FEED_FILE = os.path.join(P.root, 'feed.json')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
MAX_AGE_HOURS = 24
KEEP_HOURS = 36  # "1 day ago" on some boards can mean up to ~36 h
BUDGET = {'linkedin': 8, 'naukri': 3, 'naukrigulf': 2}  # searches per check (they rotate, so all run within a few checks)
BOARD_NAME = {'linkedin': 'LinkedIn', 'naukri': 'Naukri', 'naukrigulf': 'Naukri Gulf'}
CHROME_PARALLEL = 3
MAX_DETAILS = 6  # LinkedIn job pages read per check (cached details are reused, so only new jobs cost one)
# LinkedIn's public pages limit how fast they can be read. Job Agent stays well under that: a fixed number of
# requests in any 60 minutes, spaced a few seconds apart. Searches come first, job details use what's left.
# (Seen in practice: LinkedIn refused after ~29 requests in 5 minutes, and job detail pages after ~15 in a minute.)
LI_PER_HOUR = 36
LI_PER_10MIN = 18  # a manual Refresh right after a scheduled check can't burst past this
LI_PER_CHECK = 18  # so two checks in the same hour each get a fair share
LI_SEARCH_SHARE = 12  # extra result pages stop here, so job details (experience) still get requests
GAP_SCALE = 0.001 if os.environ.get('JOB_AGENT_TEST_FAST') else 1  # tests only


# (Nov 2026: LinkedIn refused 4 requests within 10 s, so requests are now spread out, with some random variation.)
def jitter(ms):
    return util.js_round(ms * (0.8 + random.random() * 0.5))


LI_GAP_MS = 9000 * GAP_SCALE  # between searches
LI_PAGE_GAP_MS = 7000 * GAP_SCALE  # between result pages of one search
LI_DETAIL_GAP_MS = 10000 * GAP_SCALE  # between job detail pages (LinkedIn is strictest here)
LI_429_RETRIES = 2  # a random 429 is retried this many times before it counts as a real limit
LI_429_WAIT_MS = 25000 * GAP_SCALE  # wait before each retry (tests showed 20 s is usually enough)
LI_SHORT_PAUSE_MIN = 15  # pause when LinkedIn limited a check in which other searches still worked
MAX_PAGES = 3  # LinkedIn result pages per search (only while a page still has unseen jobs)
HIDDEN_CAP = 500  # jobs that may not fit your profile (shown in the list with the reason)


def sleep(ms):
    if ms > 0:
        time.sleep(ms / 1000)


QA_RE = _js_re(r'\b(qa|q\.a|quality|test|tester|testing|sdet|qe|automation|tester[a-z]*|testautomat\w*|qualitätssicherung)\b', 'i')
SENIOR_RE = _js_re(r'\b(senior|sr\.?|lead|principal|staff|manager|architect|architekt|head|director|vp|avp|svp|leiter|teamlead)\b', 'i')
NOT_SOFTWARE_RE = _js_re(r'\b(plc|scada|electrical|mechanical|civil|hvac|clinical|lab technician|laboratory|sales|marketing|industrial automation|rpa developer|food|pharma|manufacturing|production|operative|welding|construction|qa\/qc|qc|quality control(ler)?|roads|infrastructure|automotive|piping|mep|hse|oil|gas|hospital|nursing|textile|garment|warehouse|inspector|werkstudent|praktikum|praktikant\w*|stagiaire|becario)\b', 'i')
# Titles that are clearly software testing on their own.
SOFTWARE_TITLE_RE = _js_re(r'\b(sdet|software|tester|testing|test engineer|test analyst|test automation|automation test|qa automation|qa engineer|playwright|selenium|cypress|appium|api|testautomat\w*|softwaretest\w*)\b', 'i')
# For generic titles ("Quality Assurance Officer"): the description must mention software work.
SOFTWARE_CONTEXT_RE = _js_re(r'\b(software|api|selenium|playwright|cypress|automation|web app|mobile app|application testing|jira|test cases?|agile|scrum|sql|devops|ci\/cd|saas|regression testing)\b', 'i')

_NAN = float('nan')
_UNDEF = object()


# ---------------------------------------------------------------- JavaScript-compat bits used here
class FeedError(Exception):
    """new Error(message)"""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _msg(e):
    return getattr(e, 'message', None) or str(e)


def _s(v):
    """String(v || '')"""
    return (v if isinstance(v, str) else util.js_str(v)) if _truthy(v) else ''


def _tpl(v):
    """${v} in a template literal (a missing property prints 'undefined')."""
    if v is _UNDEF:
        return 'undefined'
    return v if isinstance(v, str) else util.js_str(v)


def _ms(v):
    """+new Date(v): milliseconds, NaN for an invalid date."""
    r = util.parse_date_ms(v)
    return _NAN if r is None else r


def _jsmax(*a):
    """Math.max (NaN if any argument is NaN)."""
    if any(isinstance(x, float) and math.isnan(x) for x in a):
        return _NAN
    return max(a)


def _iso(ms):
    """new Date(ms).toISOString() (throws for an invalid date like JavaScript)."""
    if isinstance(ms, float) and (math.isnan(ms) or math.isinf(ms)):
        raise FeedError('Invalid time value')
    return util.iso_from_ms(int(ms))  # TimeClip truncates towards zero


def _clock(ms):
    """new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })"""
    if isinstance(ms, float) and math.isnan(ms):
        return 'Invalid Date'
    return datetime.fromtimestamp(ms / 1000).strftime('%I:%M %p')


def _num(x):
    return util.js_num_out(x)


def _encode_uri_component(s):
    return urllib.parse.quote(s if isinstance(s, str) else util.js_str(s), safe="-_.!~*'()")


def _len(v):
    """v.length for arrays / strings (0 where JavaScript gives undefined)."""
    return len(v) if isinstance(v, (list, str)) else 0


def _years(profile):
    """Number(profile.experienceYears) || 2"""
    n = util.js_number(profile.get('experienceYears'))
    return n if _truthy(n) else 2


def _arr(v):
    return v if isinstance(v, list) else []


# ---------------------------------------------------------------- helpers
_RE_BR = _js_re(r'<br\s*\/?>', 'gi')
_RE_BLOCK_END = _js_re(r'<\/(p|li|div|h\d)>', 'gi')
_RE_LI = _js_re(r'<li[^>]*>', 'gi')
_RE_TAG = _js_re(r'<[^>]+>', 'g')
_RE_APOS = _js_re(r'&#39;|&#x27;', 'g')
_RE_NUM_ENT = _js_re(r'&#(\d+);', 'g')
_RE_SPACES = _js_re(r'[ \t]+', 'g')
_RE_BLANK_LINES = _js_re(r'\n\s*\n+', 'g')


def _from_char_code(n):
    try:
        c = int(float(n)) & 0xFFFF
    except (ValueError, OverflowError):
        c = 0
    # A lone surrogate can't be written as UTF-8 (Node writes U+FFFD for it).
    return '\ufffd' if 0xD800 <= c <= 0xDFFF else chr(c)


def decodeHtml(s):
    t = _s(s)
    t = _RE_BR.sub('\n', t)
    t = _RE_BLOCK_END.sub('\n', t)
    t = _RE_LI.sub('- ', t)
    t = _RE_TAG.sub(' ', t)
    t = t.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')
    t = _RE_APOS.sub("'", t).replace('&nbsp;', ' ')
    t = _RE_NUM_ENT.sub(lambda m: _from_char_code(m.group(1)), t)
    t = _RE_SPACES.sub(' ', t)
    t = _RE_BLANK_LINES.sub('\n', t)
    return _js_trim(t)


def text1(html, rx):
    m = rx.search(html if isinstance(html, str) else util.js_str(html))
    return decodeHtml((m.group(1) if m else None) or '')


def _fetch_total(url, timeout_ms, headers):
    """fetch() with an AbortController timeout: util.fetch's timeout is per socket operation, so the whole
    request (connect + headers + body) is run on a helper thread and abandoned when the total time is up."""
    box = {}

    def work():
        try:
            box['r'] = util.fetch(url, headers=headers, timeout=timeout_ms / 1000)
        except BaseException as e:  # noqa: BLE001 - re-raised on the caller's thread
            box['e'] = e

    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(timeout_ms / 1000)
    if th.is_alive():
        raise util.FetchError('This operation was aborted', 'AbortError')
    if 'e' in box:
        raise box['e']
    return box['r']


def get(url, timeoutMs=20000):
    # The standard Accept header every browser sends. Since Nov 2026 LinkedIn answers 429 ("slow down") to requests
    # without it, even the first request of the hour, which looked like rate-limiting and paused LinkedIn for hours.
    r = _fetch_total(url, timeoutMs, {'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8', 'Accept-Language': 'en-US,en;q=0.9'})
    if r.status == 429:
        raise FeedError('LinkedIn is rate-limiting, try again later')
    if not r.ok:
        raise FeedError(f'HTTP {r.status}')
    return r.text()


_RETRY_SKIP = _js_re(r'rate-limit|human check|captcha|did not finish loading', 'i')


# One quick retry for temporary problems (network blip, page load timeout). Rate limits and
# human checks are not retried: hammering a site that asked us to slow down makes it worse.
def withRetry(fn, opts=None, **kw):
    o = dict(opts or {}, **kw)
    retries = o.get('retries', 1)
    delay = o.get('delay', 3000)
    skip = o.get('skip', _RETRY_SKIP)
    last_err = None
    for i in range(retries + 1):
        try:
            return fn()
        except Exception as e:
            last_err = e
            if skip.search(_msg(e)) or i == retries:
                break
            sleep(delay)
    raise last_err


MONTHS = {'jan': 0, 'feb': 1, 'mar': 2, 'apr': 3, 'may': 4, 'jun': 5, 'jul': 6, 'aug': 7, 'sep': 8, 'oct': 9, 'nov': 10, 'dec': 11}
_RE_AGE_NOW = _js_re(r'just (now|posted)|today|few (hours|mins?|minutes)|moments?|^new$')
_RE_AGE_YDAY = _js_re(r'yesterday')
_RE_AGE_N = _js_re(r'(\d+)\+?\s*(min|minute|hour|hr|day|week|month)')
_RE_AGE_DATE = _js_re(r'^(\d{1,2})\s+([a-z]{3})')


def _local_date_ms(year, month0, day, hour):
    """new Date(year, month0, day, hour) in local time (day overflow rolls over like JavaScript)."""
    year += month0 // 12
    month0 %= 12
    dt = datetime(year, month0 + 1, 1, hour) + timedelta(days=day - 1)
    return int(dt.timestamp() * 1000)


# "6 hours ago", "1 day ago", "Just now", "Few Hours Ago", "5 mins ago", "Yesterday", "11 Nov" -> hours
def ageHours(label):
    t = _js_trim(_s(label).lower())
    if not t:
        return None
    if _RE_AGE_NOW.search(t):
        return 1
    if _RE_AGE_YDAY.search(t):
        return 24
    m = _RE_AGE_N.search(t)
    if m:
        n = int(m.group(1))
        return _num({'min': n / 60, 'minute': n / 60, 'hour': n, 'hr': n, 'day': n * 24, 'week': n * 168, 'month': n * 720}[m.group(2)])
    d = _RE_AGE_DATE.search(t)
    if d and d.group(2) in MONTHS:
        now = util.now_ms()
        year = datetime.now().year
        dt = _local_date_ms(year, MONTHS[d.group(2)], int(d.group(1)), 12)
        if dt > now:
            dt = _local_date_ms(year - 1, MONTHS[d.group(2)], int(d.group(1)), 12)
        return _num(max(1, (now - dt) / 3600e3))
    return None


def formatAge(iso):
    if not _truthy(iso):
        return ''
    h = (util.now_ms() - _ms(iso)) / 3600e3
    if h < 1:
        return 'Just now'
    if h < 24:
        r = util.js_round(h)
        return f"{r} hour{'' if r == 1 else 's'} ago"
    return '1 day ago'


def expLabel(exp):
    if not _truthy(exp):
        return ''
    mx = exp.get('max')
    return f"{_tpl(exp.get('min', _UNDEF))}-{_tpl(mx)} yrs" if mx is not None else f"{_tpl(exp.get('min', _UNDEF))}+ yrs"


# ---------------------------------------------------------------- same job on several boards
CITY_ALIAS = {'bangalore': 'bengaluru', 'gurgaon': 'gurugram', 'bombay': 'mumbai', 'madras': 'chennai', 'calcutta': 'kolkata', 'cochin': 'kochi'}
_RE_CITY_HYBRID = _js_re(r'\b(hybrid\w*|remote|homeoffice)\b.*?\bin\b')
_RE_CITY_ZIP = _js_re(r'\d{4,6}', 'g')
_RE_CITY_SPLIT = _js_re(r'[,/(|-]')
_RE_CITY_KEEP = _js_re(r'[^a-z\u00c0-\u024f ]', 'g')
_RE_WS = _js_re(r'\s+', 'g')
_RE_PLAIN = _js_re(r'[^a-z0-9\u00c0-\u024f]', 'g')


# "Chennai, Tamil Nadu, India" / "Chennai" / "Hybrid work in Cambridge" / "10117 Berlin" -> a plain city word.
def cityOf(location):
    t = _RE_CITY_HYBRID.sub(' ', _s(location).lower(), count=1)
    t = _RE_CITY_ZIP.sub(' ', t)
    t = _js_trim(_RE_WS.sub(' ', _RE_CITY_KEEP.sub('', _RE_CITY_SPLIT.split(t)[0])))
    return CITY_ALIAS.get(t) or t


def plain(s):
    return _RE_PLAIN.sub('', _s(s).lower())


# The same title at the same company in two different cities is two different jobs.
def dedupeKey(j):
    company = plain(j.get('company'))
    return f"{plain(j.get('title'))}|{company or 'id:' + _tpl(j.get('id', _UNDEF))}|{cityOf(j.get('location'))}"


# ---------------------------------------------------------------- LinkedIn
LI_SENIORITY = {'internship': '0 yrs', 'entry level': '0-2 yrs', 'associate': '1-4 yrs', 'mid-senior level': '4+ yrs', 'director': '10+ yrs', 'executive': '10+ yrs'}
_RE_RATE = _js_re(r'rate-limit')
_RE_LI_SPLIT = _js_re(r'<li>')
_RE_LI_ID = _js_re(r'urn:li:jobPosting:(\d+)')
_RE_LI_TITLE = _js_re(r'base-search-card__title[^>]*>([^]*?)<\/h3>')
_RE_LI_COMPANY = _js_re(r'base-search-card__subtitle[^>]*>([^]*?)<\/h4>')
_RE_LI_LOCATION = _js_re(r'job-search-card__location[^>]*>([^]*?)<\/span>')
_RE_LI_TIME = _js_re(r'<time[^>]*>([^]*?)<\/time>')
_RE_LI_DESC = _js_re(r'show-more-less-html__markup[^>]*>([^]*?)<\/div>')
_RE_LI_SENIORITY = _js_re(r'Seniority level\s*<\/h3>\s*<span[^>]*>([^]*?)<\/span>', 'i')


# Reads up to maxPages result pages (newest first). It only goes to the next page while the current one
# still contained unseen jobs, so quiet searches cost one request and busy ones are read deeper.
# LinkedIn often answers a single request with 429 ("slow down") at random, and the same request works
# 20-30 seconds later. So a 429 is retried after a wait (up to LI_429_RETRIES times) before it counts as a
# real limit. Each retry uses the request budget (allowRetry), so retries never push past the hourly limits.
def liGet(url, allowRetry=None):
    if allowRetry is None:
        allowRetry = lambda: True  # noqa: E731
    for i in itertools.count():
        try:
            return get(url)
        except Exception as e:
            if not _RE_RATE.search(_msg(e)) or i >= LI_429_RETRIES or not allowRetry():
                raise
            sleep(jitter(LI_429_WAIT_MS))


def linkedinSearch(keywords, loc, opts=None):
    if isinstance(opts, (int, float)) and not isinstance(opts, bool):
        opts = {'maxPages': opts}
    opts = opts or {}
    max_pages = opts.get('maxPages') or 1
    is_known = opts.get('isKnown') or (lambda _id: False)
    out = []
    for p in range(10 ** 9):
        if p >= max_pages:
            break
        url = (f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={_encode_uri_component(keywords)}"
               f"&location={_encode_uri_component(loc.get('li'))}&f_TPR=r86400&f_E=1%2C2%2C3{'&f_WT=2' if _truthy(loc.get('liRemote')) else ''}"
               f"&sortBy=DD&start={p * 10}")
        html = liGet(url, opts.get('allowRetry'))
        cards = _RE_LI_SPLIT.split(html)[1:]
        unseen = 0
        for c in cards:
            m = _RE_LI_ID.search(c)
            _id = m.group(1) if m else None
            if not _id:
                continue
            if not is_known(f'li-{_id}'):
                unseen += 1
            out.append({
                'id': f'li-{_id}', 'liId': _id, 'source': 'LinkedIn', 'site': 'linkedin.com',
                'title': text1(c, _RE_LI_TITLE),
                'company': text1(c, _RE_LI_COMPANY),
                'location': text1(c, _RE_LI_LOCATION),
                'posted': text1(c, _RE_LI_TIME),
                'link': f'https://www.linkedin.com/jobs/view/{_id}/',
                'experience': '', 'description': '',
            })
        if len(cards) < 10:
            break  # last page
        if unseen < 3:
            break  # this page was already known, so older pages are too
        if p + 1 >= max_pages:
            break
        if opts.get('allow') and not opts['allow']():
            break  # this hour's LinkedIn requests are used up
        sleep(jitter(LI_PAGE_GAP_MS))
    return out


def linkedinDetail(job, allowRetry=None):
    html = liGet(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{_tpl(job.get('liId', _UNDEF))}", allowRetry)
    m = _RE_LI_DESC.search(html)
    desc = decodeHtml((m.group(1) if m else None) or '')
    seniority = text1(html, _RE_LI_SENIORITY).lower()
    exp = parseExperience('', desc)
    job['description'] = _js_slice(desc, 0, 20000)
    job['experience'] = expLabel(exp) if exp else (LI_SENIORITY.get(seniority) or 'Not stated')
    job['expMin'] = exp['min'] if exp else (4 if seniority == 'mid-senior level' else None)
    job['seniority'] = seniority


# ---------------------------------------------------------------- hidden Chrome (Naukri)
def _path_join(a, b):
    """path.join(a, b) (normalised, like Node)."""
    return os.path.normpath(os.path.join(a, b)) if (a or b) else '.'


def findBrowser():
    env = os.environ
    c = [p for p in [
        env.get('CHROME_PATH'),
        _path_join(env.get('ProgramFiles') or 'C:\\Program Files', 'Google\\Chrome\\Application\\chrome.exe'),
        _path_join(env.get('ProgramFiles(x86)') or 'C:\\Program Files (x86)', 'Google\\Chrome\\Application\\chrome.exe'),
        _path_join(env.get('LOCALAPPDATA') or '', 'Google\\Chrome\\Application\\chrome.exe'),
        _path_join(env.get('ProgramFiles') or 'C:\\Program Files', 'Microsoft\\Edge\\Application\\msedge.exe'),
        _path_join(env.get('ProgramFiles(x86)') or 'C:\\Program Files (x86)', 'Microsoft\\Edge\\Application\\msedge.exe'),
    ] if p]
    for p in c:
        try:
            if os.path.exists(p):
                return p
        except Exception:
            pass
    return None


# At most CHROME_PARALLEL hidden Chrome windows at a time (withSlot in the JavaScript version).
_slots = threading.BoundedSemaphore(CHROME_PARALLEL)


def withSlot(fn):
    with _slots:
        return fn()


def renderPage(url, opts=None, **kw):
    wait_ms = dict(opts or {}, **kw).get('waitMs', 15000)
    chrome = findBrowser()
    if not chrome:
        raise FeedError('Chrome or Edge is needed to read Naukri')

    def run():
        # Separate throw-away profile so it never touches your normal Chrome session.
        profile_dir = tempfile.mkdtemp(prefix='ja-chrome-', dir=tempfile.gettempdir())
        args = ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', f'--user-data-dir={profile_dir}',
                f'--user-agent={UA}', f'--virtual-time-budget={util.js_str(wait_ms)}', '--dump-dom', url]
        ok, stdout, _stderr = util.run_process([chrome] + args, timeout=70)
        util.set_timeout(lambda: shutil.rmtree(profile_dir, ignore_errors=True), 2)
        if not ok and not stdout:
            # Node's execFile error message starts with "Command failed: <command line>".
            raise FeedError(f"could not load the page (Command failed: {' '.join([chrome] + args)})")
        return stdout or ''

    return withSlot(run)


# ---------------------------------------------------------------- Naukri (India)
# What kind of page did Naukri give us? Every Naukri page has a hidden Google reCAPTCHA frame and captcha CSS,
# so those words alone mean nothing. Only a visible check counts (Job Agent never tries to get past one).
#   listings  job cards present         empty      a normal "0 jobs" results page
#   challenge a real human check / block page    loading    the job list hadn't rendered yet
NAUKRI_BLOCK = 'Naukri asked for a captcha'
NAUKRI_BUSY = 'Naukri was busy (it showed "Something went wrong"); this search runs again next check'


def naukriSearch(keywords, years, loc):
    city = f"-in-{loc['naukri']}" if _truthy(loc.get('naukri')) else ''
    url = f'https://www.naukri.com/{slugify(keywords)}-jobs{city}?experience={util.js_round(years)}&jobAge=1'
    # A page whose job list hadn't appeared yet is read once more with more time before giving up.
    # Up to 3 tries: a page whose job list hadn't appeared gets more time; "Oops! Something went wrong" means Naukri is
    # briefly throttling pages loaded close together, so wait 45 s first. A real captcha or a result stops at once.
    html = renderPage(url)
    kind = classifyNaukriPage(html)
    attempt = 2
    while attempt <= 3 and kind in ('loading', 'busy'):
        if kind == 'busy':
            sleep(45000 * GAP_SCALE)
        html = renderPage(url, waitMs=30000 if kind == 'loading' else 20000)
        kind = classifyNaukriPage(html)
        attempt += 1
    if kind == 'challenge':
        raise FeedError(NAUKRI_BLOCK)
    if kind == 'busy':
        raise FeedError(NAUKRI_BUSY)
    if kind == 'loading':
        raise FeedError('Naukri page did not finish loading (slow connection or the site is busy)')
    if kind == 'empty':
        return []
    return naukriFromHtml(html)


_RE_NK_LISTINGS = _js_re(r'class="srp-jobtuple-wrapper')
_RE_NK_BUSY = _js_re(r'Oops! Something went wrong|There was an error loading the page', 'i')
_RE_SCRIPT = _js_re(r'<script[^]*?<\/script>', 'gi')
_RE_STYLE = _js_re(r'<style[^]*?<\/style>', 'gi')
_RE_TITLE = _js_re(r'<title[^>]*>([^<]*)<', 'i')
_RE_NK_TITLE_BLOCK = _js_re(r'access denied|captcha|verify|are you a robot|blocked|forbidden', 'i')
_RE_NK_BODY_BLOCK = _js_re(r'class="[^"]*bot-guard-captcha(?!-portal)[^"]*"|verify you are (a )?human|unusual traffic', 'i')
_RE_NK_EMPTY = _js_re(r'no-result-container|\b- 0 [^<]*Job Vacancies', 'i')


def classifyNaukriPage(html):
    h = _s(html)
    if _RE_NK_LISTINGS.search(h):
        return 'listings'
    if _RE_NK_BUSY.search(h):
        return 'busy'
    body = _RE_STYLE.sub('', _RE_SCRIPT.sub('', h))
    m = _RE_TITLE.search(h)
    title = (m.group(1) if m else None) or ''
    if _RE_NK_TITLE_BLOCK.search(title) or _RE_NK_BODY_BLOCK.search(body):
        return 'challenge'
    if _RE_NK_EMPTY.search(h):
        return 'empty'
    return 'loading'


_RE_NK_SPLIT = _js_re(r'class="srp-jobtuple-wrapper')
_RE_NK_A1 = _js_re(r'<a[^>]+class="title[^"]*"[^>]*title="([^"]*)"[^>]*href="([^"]+)"')
_RE_NK_A2 = _js_re(r'<a[^>]+class="title[^"]*"[^>]*href="([^"]+)"[^>]*>([^<]+)<')
_RE_NK_JOBID = _js_re(r'-(\d{9,})(?:\?|$)')
_RE_NK_EXP = _js_re(r'class="expwdth"[^>]*>([^<]+)')
_RE_NK_TAG = _js_re(r'<li class="[^"]*tag-li[^"]*"[^>]*>([^<]+)<\/li>', 'g')
_RE_NK_DESC = _js_re(r'class="\s*job-desc[^"]*"[^>]*>([^]*?)<\/span>')
_RE_RANGE = _js_re(r'(\d+)\s*-\s*(\d+)')
_RE_NK_COMP1 = _js_re(r'class="\s*comp-name[^"]*"[^>]*title="([^"]+)"')
_RE_NK_COMP2 = _js_re(r'class="\s*comp-name[^"]*"[^>]*>([^<]+)')
_RE_NK_LOC1 = _js_re(r'title="([^"]+)"\s+class="locWdth"')
_RE_NK_LOC2 = _js_re(r'class="locWdth"[^>]*>([^<]+)')
_RE_NK_POSTED = _js_re(r'class="job-post-day[^"]*"[^>]*>([^<]+)')
_RE_YRS = _js_re(r'Yrs?', 'i')


def naukriFromHtml(html):
    out = []
    for block in _RE_NK_SPLIT.split(html)[1:]:
        a = _RE_NK_A1.search(block) or _RE_NK_A2.search(block)
        if not a:
            continue
        title, link = (a.group(1), a.group(2)) if 'title="' in a.group(0) else (a.group(2), a.group(1))
        jm = _RE_NK_JOBID.search(link)
        job_id = (jm.group(1) if jm else None) or slugify(link, 80)
        exp = text1(block, _RE_NK_EXP)
        tags = [decodeHtml(m.group(1)) for m in _RE_NK_TAG.finditer(block)]
        desc = text1(block, _RE_NK_DESC)
        em = _RE_RANGE.search(exp)
        out.append({
            'id': f'nk-{job_id}', 'source': 'Naukri', 'site': 'naukri.com',
            'title': decodeHtml(title),
            'company': text1(block, _RE_NK_COMP1) or text1(block, _RE_NK_COMP2),
            'location': text1(block, _RE_NK_LOC1) or text1(block, _RE_NK_LOC2),
            'posted': text1(block, _RE_NK_POSTED),
            'link': decodeHtml(link).split('?')[0],
            'experience': _js_trim(_RE_YRS.sub('yrs', exp, count=1)) or 'Not stated',
            'expMin': int(em.group(1)) if em else None,
            'description': '\n'.join(x for x in [desc, f"Key skills: {', '.join(tags)}" if tags else ''] if x),
        })
    return out


# ---------------------------------------------------------------- Naukrigulf (UAE) - Naukri's Gulf site
_RE_NG_SPLIT = _js_re(r'class="ng-box srp-tuple"')
_RE_NG_HREF = _js_re(r'<a[^>]+href="(https:\/\/www\.naukrigulf\.com\/[^"]+-jid-(\d+))"')
_RE_NG_EXP = _js_re(r'class="info-exp[^"]*"[^>]*>[^]*?<span>([^<]+)<\/span>')
_RE_NG_TITLE = _js_re(r'class="designation-title"[^>]*>([^<]+)<')
_RE_NG_ORG = _js_re(r'class="info-org[^"]*"[^>]*title="([^"]+)"')
_RE_NG_LOC = _js_re(r'class="info-loc[^"]*"[^>]*>[^]*?<span>([^<]+)<\/span>')
_RE_NG_DASH = _js_re(r'\s*-\s*')
_RE_NG_TIME = _js_re(r'class="time"[^>]*>([^<]+)<')
_RE_NG_DESC = _js_re(r'class="description"[^>]*>([^]*?)<\/p>')
_RE_YEARS = _js_re(r'Years?', 'i')


def naukrigulfSearch(keywords, loc):
    url = f"https://www.naukrigulf.com/{slugify(keywords)}-jobs-in-{_tpl(loc.get('ng', _UNDEF))}?sort=date"
    html = renderPage(url)
    out = []
    for block in _RE_NG_SPLIT.split(html)[1:]:
        href = _RE_NG_HREF.search(block)
        if not href or not href.group(1):
            continue
        exp = text1(block, _RE_NG_EXP)
        em = _RE_RANGE.search(exp)
        out.append({
            'id': f'ng-{href.group(2)}', 'source': 'Naukri', 'site': 'naukrigulf.com',
            'title': text1(block, _RE_NG_TITLE),
            'company': text1(block, _RE_NG_ORG),
            'location': _RE_NG_DASH.sub(', ', text1(block, _RE_NG_LOC), count=1),
            'posted': text1(block, _RE_NG_TIME),
            'link': href.group(1),
            'experience': f'{em.group(1)}-{em.group(2)} yrs' if em else (_RE_YEARS.sub('yrs', exp, count=1) if exp else 'Not stated'),
            'expMin': int(em.group(1)) if em else None,
            'description': text1(block, _RE_NG_DESC),
        })
    return out


# ---------------------------------------------------------------- filtering (with reasons)
# Why a posting's title doesn't fit this person ('' = it fits). Based on target roles and career field.
def titleReason(job, profile):
    t = job.get('title') or ''
    if not t:
        return 'The posting has no title'
    if not F.titleRelevant(t, profile):
        return 'Title is not one of your target roles or career fields'
    other_field = any(k != 'qa' and F.fieldMatches(t, k) for k in (profile.get('careerFields') or []))
    if F.isQaProfile(profile) and QA_RE.search(t) and not other_field:
        # A testing title: keep only software testing (not QA/QC in construction, food, labs...).
        if NOT_SOFTWARE_RE.search(t):
            return 'Looks like QA/QC in another industry, not software testing'
        if not SOFTWARE_TITLE_RE.search(t) and not SOFTWARE_CONTEXT_RE.search(_s(job.get('description'))):
            return 'Generic quality title with no software work mentioned'
    return ''


def titleFits(job, profile):
    return not titleReason(job, profile)


# Full reason a job is hidden from your list ('' = shown): title fit, seniority, required experience.
def hiddenReason(job, years, profile):
    why = titleReason(job, profile)
    if why:
        return why
    t = job.get('title') or ''
    if years < 5 and SENIOR_RE.search(t):
        m = SENIOR_RE.search(t)
        return f'Senior-level title ("{m.group(0) if m else ""}") for {util.js_str(years)} years of experience'
    em = job.get('expMin')
    if em is not None:
        if em >= 5:
            return f'Asks for {util.js_str(em)}+ years of experience'
        if em > years + 1:
            return f'Asks for {util.js_str(em)}+ years (you have {util.js_str(years)})'
    return ''


def relevant(job, years, profile):
    return not hiddenReason(job, years, profile)


# ---------------------------------------------------------------- planning
# Every (board, title, location) search the profile asks for.
# Job titles that employers actually post, from your resume titles and your career fields.
# "Associate Quality Services – QA Automation" (a company's internal title) becomes "QA Automation";
# a title with no words from your field is only used when nothing else is left; overlapping titles are merged
# ("QA Automation" already finds "QA Automation Engineer").
SEARCH_TITLES = 4
_RE_PARENS = _js_re(r'\(.*?\)', 'g')
_RE_LEVEL = _js_re(r'\b(senior|sr\.?|junior|jr\.?|lead|principal|i{1,3}|[1-3])\b', 'gi')
_RE_ROLE_SPLIT = _js_re(r'\s+[–—-]\s+|\s*[|,/]\s*')


def _field_key(k):
    return isinstance(k, str) and k in F.BY_KEY


def searchTitles(profile):
    fields = [k for k in (profile.get('careerFields') or []) if _field_key(k)]

    def in_field(t):
        return not fields or any(F.fieldMatches(t, k) for k in fields)

    def clean(t):
        return _js_trim(_RE_WS.sub(' ', _RE_LEVEL.sub(' ', _RE_PARENS.sub(' ', _s(t)))))

    good = []
    weak = []
    for role in (profile.get('targetRoles') or []):
        parts = [p for p in (clean(x) for x in _RE_ROLE_SPLIT.split(role if isinstance(role, str) else util.js_str(role))) if _js_len(p) >= 2]
        fit = [p for p in parts if in_field(p)]
        if fit:
            good.extend(fit)
        else:
            weak.extend(parts)
    field_titles = [t for k in fields for t in F.BY_KEY[k]['titles']]
    pool = good + field_titles + weak  # no built-in defaults: titles come from your resume only

    def words(t):
        return [w for w in _RE_WS.split(t.lower()) if w]

    out = []
    for t in pool:
        w = words(t)
        # Skip if an already chosen title's words are all in this one (that search already finds it), or a duplicate.
        if any(all(x in w for x in words(o)) for o in out):
            continue
        out.append(t)
        if len(out) >= SEARCH_TITLES:
            break
    return out


# ---------------------------------------------------------------- jobs belong to the current resume
# Every job found is stamped with the search it came from (the resume's job titles + career field). A new resume
# (or new titles / field) means a new search key: the old list is cleared and only jobs found for the current
# resume are ever shown. No resume uploaded = nothing is searched or shown.
def hasResume(profile):
    if not _truthy(profile) or not _truthy(profile.get('resumeFile')):
        return False
    roles = profile.get('targetRoles')
    return _len(roles if _truthy(roles) else []) > 0


def _js_sort_strings(arr):
    """[...arr].sort(): compares as strings (UTF-16 code units)."""
    key = lambda v: (v if isinstance(v, str) else util.js_str(v)).encode('utf-16-be', 'surrogatepass')  # noqa: E731
    return sorted(arr, key=key)


def searchKey(profile):
    if not hasResume(profile):
        return ''
    return '#'.join([
        '|'.join(_js_sort_strings([t.lower() for t in searchTitles(profile)])),
        _js_join(_js_sort_strings(list(profile.get('careerFields') or [])), ','),
    ])


# Empty the stored list (called when a resume is uploaded, re-applied or undone).
def clearForNewResume():
    with util.APP_LOCK:
        d = load()
        save({'jobs': [], 'hidden': [], 'updated': None, 'errors': [], 'health': d.get('health') or {}, 'searchKey': None, 'seeded': [], 'taskStats': {}, 'retry': [], 'reviewed': [], 'pinned': []})
        state['lastRun'] = None
        state['lastAttempt'] = 0


def searchPlan(profile):
    titles = searchTitles(profile)
    loc_keys = LOC.preferredLocations(profile)
    locs = [LOC.BY_KEY[k] for k in loc_keys]
    tasks = {'linkedin': [], 'naukri': [], 'naukrigulf': []}
    for i, title in enumerate(titles):
        for loc in locs:
            if _truthy(loc.get('li')):
                tasks['linkedin'].append({'board': 'linkedin', 'title': title, 'loc': loc['key']})
            if i < 2 and 'naukri' in loc and loc['key'] != 'remote':
                tasks['naukri'].append({'board': 'naukri', 'title': title, 'loc': loc['key']})
            if i < 2 and _truthy(loc.get('ng')):
                tasks['naukrigulf'].append({'board': 'naukrigulf', 'title': title, 'loc': loc['key']})
    return {'titles': titles, 'locKeys': loc_keys, 'tasks': tasks, 'years': _years(profile)}


def taskKey(t):
    return f"{t['board']}|{t['title']}|{t['loc']}"


# Priority scheduler: retries first, then the searches that are the most overdue, weighted by how many
# new jobs they have been finding (busy searches are visited more often than quiet ones).
def pickTasks(lst, budget, stats, retrySet, now=None):
    if now is None:
        now = util.now_ms()
    if len(lst) <= budget:
        return list(lst)
    scored = []
    for t in lst:
        k = taskKey(t)
        s = stats.get(k)
        hours = max(0, (now - s['lastRun']) / 3600e3) if s else 1000  # never searched = most overdue
        scored.append({'t': t, 'p': (1e6 if k in retrySet else 0) + hours * (1 + min(3, (s.get('avgNew') if s else 0) or 0))})
    scored.sort(key=lambda x: -x['p'])
    return [x['t'] for x in scored[:budget]]


# ---------------------------------------------------------------- storage
state = {'running': False, 'progress': '', 'startedAt': None}
listeners = []


def onUpdate(fn):
    with util.APP_LOCK:
        listeners.append(fn)


_RE_INDEED_KEY = _js_re(r'^indeed\|')
_RE_INDEED_SEED = _js_re(r'^Indeed\|')
_RE_INDEED_ERR = _js_re(r'^Indeed')


def _str(v):
    return v if isinstance(v, str) else util.js_str(v)


def load():
    with util.APP_LOCK:
        try:
            d = util.json_loads(util.read_text(FEED_FILE))
        except Exception:
            return {'jobs': [], 'hidden': [], 'updated': None, 'errors': []}
        # A list saved by an older version has no read/unread state: everything already in it counts as read,
        # so updating the app doesn't suddenly mark every job as unread.
        if not isinstance(d.get('reviewed'), list) and (_len(d.get('jobs') or []) or _len(d.get('hidden') or [])):
            d['reviewed'] = [j.get('id') for j in (_arr(d.get('jobs')) + _arr(d.get('hidden')))]
        # Indeed is no longer collected: drop its saved jobs, status and search history.

        def not_indeed(j):
            return _truthy(j) and (j.get('source') if isinstance(j, dict) else None) != 'Indeed'

        if isinstance(d.get('jobs'), list):
            d['jobs'] = [j for j in d['jobs'] if not_indeed(j)]
        if isinstance(d.get('hidden'), list):
            d['hidden'] = [j for j in d['hidden'] if not_indeed(j)]
        if _truthy(d.get('health')) and isinstance(d['health'], dict):
            d['health'].pop('indeed', None)
        if _truthy(d.get('plan')) and isinstance(d['plan'], dict) and isinstance(d['plan'].get('boards'), dict):
            d['plan']['boards'].pop('indeed', None)
        if isinstance(d.get('retry'), list):
            d['retry'] = [k for k in d['retry'] if not _RE_INDEED_KEY.search(_str(k))]
        if _truthy(d.get('taskStats')) and isinstance(d['taskStats'], dict):
            for k in list(d['taskStats'].keys()):
                if _RE_INDEED_KEY.search(k):
                    del d['taskStats'][k]
        if isinstance(d.get('seeded'), list):
            d['seeded'] = [k for k in d['seeded'] if not _RE_INDEED_SEED.search(_str(k))]
        if isinstance(d.get('errors'), list):
            d['errors'] = [e for e in d['errors'] if not _RE_INDEED_ERR.search(_str(e))]
        return d


def save(d):
    with util.APP_LOCK:
        util.write_text(FEED_FILE, util.json_dumps(d, 2))


# Older saved jobs (before locations existed) get a location key and posted time.
def upgrade(j):
    if not _truthy(j.get('locKey')):
        j['locKey'] = 'uae' if LOC.regionOfText(j.get('location'), 'India') == 'UAE' else 'india'
    if not _truthy(j.get('postedAt')):
        base = _ms(j['firstSeen']) if _truthy(j.get('firstSeen')) else util.now_ms()
        j['postedAt'] = _iso(base - (ageHours(j.get('posted')) or 0) * 3600e3)
    if not _truthy(j.get('region')):
        lk = j.get('locKey')
        j['region'] = LOC.regionOfText(j.get('location'), LOC.BY_KEY[lk]['group'] if isinstance(lk, str) and lk in LOC.BY_KEY else 'India')
    if not _truthy(j.get('site')):
        src = j.get('source')
        j['site'] = ({'LinkedIn': 'linkedin.com', 'Naukri': 'naukri.com'}.get(src) if isinstance(src, str) else None) or ''
    return j


# ---------------------------------------------------------------- health
def rel(ms):
    m = max(0, util.js_round(ms / 60000))
    if m < 2:
        return 'just now'
    if m < 90:
        return f'{m} min ago'
    h = util.js_round(m / 60)
    return f'{h} h ago' if h < 36 else f'{util.js_round(h / 24)} days ago'


# Per-source status. A board that quietly returns nothing for 3 checks in a row is flagged as probably broken.
def computeHealth(d, intervalHours=1):
    with util.APP_LOCK:
        now = util.now_ms()
        stale_ms = max(3 * intervalHours, 4) * 3600e3
        h = d.get('health') or {}
        boards = (d.get('plan') or {}).get('boards') or {}
        sources = []
        for key in BOARD_NAME:
            if not _truthy(boards.get(key)):
                continue  # not part of your searches
            s = h.get(key) or {}
            status = 'ok'
            text = None
            li_pause = _jsmax(_ms(s['pausedUntil']) if _truthy(s.get('pausedUntil')) else 0, state.get('liPausedUntil') or 0) if key == 'linkedin' else 0
            if key == 'naukri' and _truthy(s.get('pausedUntil')) and now < _ms(s['pausedUntil']):
                status = 'warn'
                text = f"Paused until {_clock(_ms(s['pausedUntil']))} because Naukri showed a captcha. Job Agent never tries to get past it; Naukri Gulf and LinkedIn keep working, and the skipped searches run first afterwards."
            elif _truthy(li_pause) and now < li_pause:
                status = 'warn'
                text = f'Paused until {_clock(li_pause)} because LinkedIn asked Job Agent to slow down. Naukri keeps working, and the skipped LinkedIn searches run first afterwards. Nothing for you to do.'
            elif not _truthy(s.get('lastRunAt')):
                status = 'idle'
                text = 'Not searched yet'
            elif (s.get('consecutiveErrors') or 0) >= 2:
                status = 'bad'
                text = f"Failing: {_tpl(s.get('lastError') or 'unknown error')}"
            elif (s.get('consecutiveEmpty') or 0) >= 3:
                status = 'bad'
                text = 'No listings for 3 checks in a row. The site may have changed its page layout.'
            elif not _truthy(s.get('lastOkAt')) or now - _ms(s['lastOkAt']) > stale_ms:
                status = 'warn'
                since = f"since {rel(now - _ms(s['lastOkAt']))}" if _truthy(s.get('lastOkAt')) else 'yet'
                last = f". Last problem: {_tpl(s['lastError'])}" if _truthy(s.get('lastError')) else ''
                text = f'No successful search {since}{last}'
            else:
                raw = s.get('lastRaw', _UNDEF)
                text = f"OK. {_tpl(raw)} listing{'' if raw == 1 and raw is not True else 's'} read {rel(now - _ms(s['lastOkAt']))}"
                if key == 'linkedin' and _truthy(s.get('detailPausedUntil')) and now < _ms(s['detailPausedUntil']):
                    text += f". Job details (experience) paused until {_clock(_ms(s['detailPausedUntil']))} because LinkedIn asked to slow down; new jobs still appear"
            sources.append({'key': key, 'name': BOARD_NAME[key], 'status': status, 'text': text, 'lastOkAt': s.get('lastOkAt') or None})
        goods = [_ms(s['lastOkAt']) for s in sources if _truthy(s['lastOkAt'])]
        last_good = _jsmax(*goods) if goods else (_ms(d['updated']) if _truthy(d.get('updated')) else None)
        stalled = _truthy(last_good) and now - last_good > stale_ms
        return {
            'sources': sources,
            'lastGoodAt': _iso(last_good) if _truthy(last_good) else None,
            'stalled': stalled,
            'text': f"No successful check for {rel(now - last_good).replace(' ago', '', 1)}" if stalled else '',
        }


def getHealth(intervalHours=1):
    with util.APP_LOCK:
        return computeHealth(load(), intervalHours)


_RE_PAUSED = _js_re(r'^Paused until')


# For the screen: "no successful check for X hours" is only shown once a check has finished since this app
# started (after a PC was off for a day, the first check is still on its way, which is not an alarm).
def healthForScreen(d, intervalHours):
    with util.APP_LOCK:
        h = computeHealth(d, intervalHours)
        if not _truthy(state.get('lastRun')) or state['running']:
            h['stalled'] = False
            h['text'] = ''
        # Just woke up / offline: say what's happening instead of "no successful search for 8 h".
        note = ('Waiting for the internet connection. Job Agent checks again automatically.' if state.get('offline')
                else 'The PC was asleep. Checking again now...' if state.get('catchingUp') else '')
        if note:
            h['stalled'] = False
            h['text'] = ''
            for s in h['sources']:
                if s['status'] != 'ok' and not _RE_PAUSED.search(s['text']):
                    s['status'] = 'idle'
                    s['text'] = note
        return h


# The last check finished since this app started (null until one has), and whether one is running now.
def getLastRun():
    with util.APP_LOCK:
        return state.get('lastRun') or None


def isRunning():
    with util.APP_LOCK:
        return state['running']


# ---------------------------------------------------------------- internet + sleep handling
INTERRUPTED_MS = 15 * 60e3
PROBES = ['https://www.gstatic.com/generate_204', 'https://www.linkedin.com/robots.txt', 'https://www.naukri.com/robots.txt']


def online():
    for u in PROBES:
        try:
            r = _fetch_total(u, 8000, {'User-Agent': UA})
            if r.status < 500:
                return True
        except Exception:
            pass  # try the next one
    return False


def waitForNetwork(maxMs):
    end = util.now_ms() + maxMs
    while True:
        if online():
            return True
        if util.now_ms() >= end:
            return False
        sleep(min(10000, max(1000, end - util.now_ms())))


# Called when the PC wakes up: the status says "checking again" (not "no success for 8 h") until a fresh check is done.
def markWake():
    with util.APP_LOCK:
        state['catchingUp'] = True


# ---------------------------------------------------------------- refresh
def refresh(opts=None, **kw):
    """refresh({ manual, queueIfBusy }) - a dict (or keyword arguments). Starts the check on a background thread
    and returns at once."""
    o = dict(opts or {}, **kw)
    manual = o.get('manual', False)
    queue_if_busy = o.get('queueIfBusy', False)
    with util.APP_LOCK:
        if state['running']:
            if queue_if_busy:
                state['rerun'] = True  # e.g. your preferences changed mid-check: search again afterwards
            return {'started': False, 'running': True}
        if not hasResume(loadProfile()):
            return {'started': False, 'needsResume': True}  # jobs are only searched for an uploaded resume
        state['running'] = True
        state['lastAttempt'] = util.now_ms()
        state['startedAt'] = util.iso_now()
        state['progress'] = 'Starting...'
    util.run_in_background(_refresh_task, manual)
    return {'started': True, 'running': True}


def _refresh_task(manual):
    try:
        _run_check(manual)
    except Exception as e:
        try:
            with util.APP_LOCK:
                d = load()
                d['errors'] = [f'Refresh failed: {_msg(e)}']
                save(d)
                state['lastRun'] = {'finishedAt': util.iso_now(), 'manual': manual, 'firstRun': False, 'gapMinutes': 0, 'newIds': [], 'total': _len(d.get('jobs') or []), 'errors': 1, 'failed': _msg(e)}
        except Exception as e2:  # an unhandled rejection in Node would be logged
            print(f'Background task failed: {_msg(e2)}', file=sys.stderr)
    finally:
        with util.APP_LOCK:
            state['running'] = False
            state['progress'] = ''
            if state.get('rerun'):
                state['rerun'] = False
                util.set_timeout(refresh, 2)


def _run_check(manual):
    # No internet yet (just woke up, Wi-Fi or VPN reconnecting): wait for it instead of failing every search,
    # which would wrongly look like the sites blocking us and start long pauses.
    with util.APP_LOCK:
        state['progress'] = 'Checking the internet connection...'
    if not waitForNetwork(15000 if manual else 120000):
        with util.APP_LOCK:
            state['offline'] = True
            d = load()
            d['errors'] = ['No internet connection. Job Agent checks again automatically when it is back.']
            save(d)
            state['lastRun'] = {'finishedAt': util.iso_now(), 'manual': manual, 'firstRun': False, 'gapMinutes': 0, 'newIds': [], 'total': _len(d.get('jobs') or []), 'errors': 1, 'offline': True}
        return

    lock = util.APP_LOCK
    with lock:
        state['offline'] = False
        profile = loadProfile()
        plan = searchPlan(profile)
        prev = load()
        # A different resume / titles / field than the stored list: start from nothing. No job from an earlier
        # resume is kept, and the first search for this resume is a quiet baseline (no alert flood).
        key = searchKey(profile)
        if prev.get('searchKey') != key:
            prev.update({'jobs': [], 'hidden': [], 'updated': None, 'seeded': [], 'taskStats': {}, 'retry': [], 'reviewed': [], 'pinned': []})
        prev['jobs'] = [upgrade(j) for j in (prev.get('jobs') or []) if j.get('searchKey') == key]
        prev['hidden'] = [upgrade(j) for j in (prev.get('hidden') or []) if j.get('searchKey') == key]
        prev_by_id = {}
        for j in prev['jobs']:
            prev_by_id[j.get('id')] = j
        prev_hidden_ids = set(j.get('id') for j in prev['hidden'])
        seeded = dict.fromkeys(prev.get('seeded') or [])  # board|location combos searched before
        stats = dict(prev.get('taskStats') or {})
        retry_set = dict.fromkeys(prev.get('retry') or [])
        pinned = dict.fromkeys(prev.get('pinned') or [])
        health = dict(prev.get('health') or {})
        found = {}
        errors = []
        ran_this_time = {}
        now = util.now_ms()
        gap_minutes = util.js_round((now - _ms(prev['updated'])) / 60000) if _truthy(prev.get('updated')) and not math.isnan(_ms(prev['updated'])) else (None if _truthy(prev.get('updated')) else 0)
        task_new = {}  # taskKey -> unseen jobs it found (feeds the scheduler)
        ok_tasks = []
        fail_tasks = {}
        hb = {b: {'ran': 0, 'raw': 0, 'errors': 0, 'lastError': ''} for b in BUDGET}

    def known_id(_id):
        return _id in prev_by_id or _id in prev_hidden_ids

    def add(j, task):
        if j['id'] in found:
            return
        loc = LOC.BY_KEY[task['loc']]
        j['locKey'] = task['loc']
        j['region'] = 'Remote' if loc['group'] == 'Remote' else LOC.regionOfText(j.get('location'), loc['group'])
        h = ageHours(j.get('posted'))
        j['postedAt'] = _iso(now - (12 if h is None else h) * 3600e3)
        j['searchKey'] = key  # this job belongs to the current resume's search
        found[j['id']] = j
        if not known_id(j['id']):
            tk = taskKey(task)
            task_new[tk] = task_new.get(tk, 0) + 1

    # This check's searches: retries first, then the most overdue / most productive.
    run = {b: pickTasks(plan['tasks'][b], BUDGET[b], stats, retry_set, now) for b in BUDGET}
    total = sum(len(l) for l in run.values())
    counter = {'done': 0}

    def tick(label):
        with lock:
            counter['done'] += 1
            state['progress'] = f"Searching {label} ({counter['done']}/{total})..."

    # Naukri pages render in hidden Chrome (3 at a time) while LinkedIn runs.
    # naukri.com: after a real captcha it pauses (30 min, then 1 h, 2 h, 4 h; saved) and its searches run first afterwards.
    # Its searches also run one at a time, a few seconds apart. Naukri Gulf is separate and keeps running.
    nk = health['naukri'] = dict(health.get('naukri') or {})
    nk_paused = _truthy(nk.get('pausedUntil')) and now < _ms(nk['pausedUntil'])
    if nk_paused and run['naukri']:
        errors.append(f"Naukri paused until {_clock(_ms(nk['pausedUntil']))} after it showed a captcha")
        for t in run['naukri']:
            fail_tasks[taskKey(t)] = None
            tick('Naukri')
    chrome_tasks = ([] if nk_paused else run['naukri']) + run['naukrigulf']
    # naukri.com searches run one at a time, in the order they were queued (the promise chain in the JS version).
    nk_chain = ThreadPoolExecutor(max_workers=1, thread_name_prefix='feed-naukri')
    nk_flag = {'blocked': False}

    def run_chrome(t):
        loc = LOC.BY_KEY[t['loc']]
        if t['board'] != 'naukri':
            return naukrigulfSearch(t['title'], loc)

        def job():
            with lock:
                blocked = nk_flag['blocked']
            if blocked:
                raise FeedError(f'{NAUKRI_BLOCK} (skipped, runs first next time)')
            try:
                return naukriSearch(t['title'], plan['years'], loc)
            finally:
                sleep(20000 * GAP_SCALE)  # Naukri throttles pages loaded close together
        return nk_chain.submit(job).result()

    def chrome_task(t):
        try:
            try:
                return withRetry(lambda: run_chrome(t))
            except Exception as e:
                if t['board'] == 'naukri' and _msg(e).startswith(NAUKRI_BLOCK):
                    with lock:
                        nk_flag['blocked'] = True
                raise
        finally:
            tick('Naukri')

    chrome_pool = ThreadPoolExecutor(max_workers=max(1, len(chrome_tasks)), thread_name_prefix='feed-chrome')
    chrome_futures = [chrome_pool.submit(chrome_task, t) for t in chrome_tasks]

    with lock:
        state['progress'] = f'Searching LinkedIn and Naukri (0/{total})...'
    # LinkedIn: at most LI_PER_HOUR requests in any 60 minutes (searches first, job details with what's left),
    # spaced out. If it still limits requests, pause 30 min, then 1 h, 2 h, 4 h (saved, so a restart keeps it).
    # Naukri keeps running either way.
    li = health['linkedin'] = dict(health.get('linkedin') or {})
    li['requests'] = [ts for ts in (li.get('requests') or []) if now - ts < 3600e3]
    with lock:
        li_paused_until = _jsmax(_ms(li['pausedUntil']) if _truthy(li.get('pausedUntil')) else 0, state.get('liPausedUntil') or 0)
    limited = now < li_paused_until
    li_used = 0
    li_ok = 0

    def li_allow():
        nonlocal li_used
        t = util.now_ms()
        if (limited or len(li['requests']) >= LI_PER_HOUR or li_used >= LI_PER_CHECK
                or len([x for x in li['requests'] if t - x < 600e3]) >= LI_PER_10MIN):
            return False
        li['requests'].append(util.now_ms())
        li_used += 1
        return True

    # Called only after the waits and retries in liGet also got 429. If other searches worked in this
    # check, LinkedIn is only briefly strict: pause 15 minutes. If nothing worked, back off 30 min, 1, 2, 4 h.
    def li_limited():
        nonlocal limited
        limited = True
        if li_ok > 0:
            li['backoffMinutes'] = 0
            li['pausedUntil'] = _iso(util.now_ms() + LI_SHORT_PAUSE_MIN * 60e3)
            return
        li['backoffMinutes'] = min(240, li['backoffMinutes'] * 2) if _truthy(li.get('backoffMinutes')) else 30
        li['pausedUntil'] = _iso(util.now_ms() + li['backoffMinutes'] * 60e3)

    if limited:
        errors.append(f'LinkedIn paused until {_clock(li_paused_until)} after it limited requests')
    max_pages = MAX_PAGES if _truthy(prev.get('updated')) else 2
    li_budget_hit = False
    for ti, t in enumerate(run['linkedin']):
        searches_left = len(run['linkedin']) - ti - 1  # each still needs its first page
        # Skipped (paused, or this hour's requests used up): runs first next time.
        if limited or not li_allow():
            if not limited:
                li_budget_hit = True
            fail_tasks[taskKey(t)] = None
            tick('LinkedIn')
            continue
        try:
            r = withRetry(lambda: linkedinSearch(t['title'], LOC.BY_KEY[t['loc']], {
                'maxPages': max_pages, 'allow': lambda: li_used + searches_left < LI_SEARCH_SHARE and li_allow(),
                'allowRetry': li_allow, 'isKnown': lambda _id: known_id(_id) or _id in found}))
            hb['linkedin']['ran'] += 1
            hb['linkedin']['raw'] += len(r)
            li_ok += 1
            for j in r:
                add(j, t)
            ran_this_time[f"LinkedIn|{t['loc']}"] = None
            ok_tasks.append(t)
        except Exception as e:
            hb['linkedin']['ran'] += 1
            hb['linkedin']['errors'] += 1
            hb['linkedin']['lastError'] = _msg(e)
            errors.append(f"LinkedIn \"{t['title']}\" ({LOC.BY_KEY[t['loc']]['label']}): {_msg(e)}")
            fail_tasks[taskKey(t)] = None
            if _RE_RATE.search(_msg(e)):
                li_limited()
        tick('LinkedIn')
        sleep(jitter(LI_GAP_MS))
    if li_budget_hit:
        errors.append('LinkedIn: request limit for now reached (Job Agent stays under LinkedIn\'s limits), the remaining searches run in about 10 minutes')
        # A new resume shouldn't wait for the next 30-minute check: search again once the 10-minute allowance frees up.
        with lock:
            if not _truthy(prev.get('updated')) and not state.get('followUpTimer'):
                def follow_up():
                    with lock:
                        state['followUpTimer'] = None
                    refresh({'queueIfBusy': True})
                state['followUpTimer'] = util.set_timeout(follow_up, 11 * 60 * GAP_SCALE)

    chrome_results = []
    for f in chrome_futures:
        try:
            chrome_results.append(('fulfilled', f.result()))
        except Exception as e:
            chrome_results.append(('rejected', e))
    chrome_pool.shutdown(wait=False)
    nk_chain.shutdown(wait=False)
    for i, (status, value) in enumerate(chrome_results):
        t = chrome_tasks[i]
        name = BOARD_NAME[t['board']]
        hb[t['board']]['ran'] += 1
        if status == 'fulfilled':
            hb[t['board']]['raw'] += len(value)
            for j in value:
                add(j, t)
            ran_this_time[f"Naukri|{t['loc']}"] = None
            ok_tasks.append(t)
        else:
            hb[t['board']]['errors'] += 1
            hb[t['board']]['lastError'] = _msg(value)
            errors.append(f"{name} \"{t['title']}\" ({LOC.BY_KEY[t['loc']]['label']}): {_msg(value)}")
            fail_tasks[taskKey(t)] = None

    # naukri.com back-off: a real captcha pauses it; a check where it answered normally ends the back-off.
    if nk_flag['blocked']:
        nk['backoffMinutes'] = min(240, nk['backoffMinutes'] * 2) if _truthy(nk.get('backoffMinutes')) else 30
        nk['pausedUntil'] = _iso(util.now_ms() + nk['backoffMinutes'] * 60e3)
    elif not nk_paused and hb['naukri']['ran'] > hb['naukri']['errors']:
        nk['backoffMinutes'] = 0
        nk['pausedUntil'] = None

    # ---- Classify everything found: fits you (shown) or hidden (with the reason).
    cands = list(found.values())
    years = plan['years']

    def is_pinned(j):
        return j.get('id') in pinned

    pre_ok = [j for j in cands if is_pinned(j) or not hiddenReason(j, years, profile)]

    # LinkedIn details (experience + description): only for jobs that pass so far, reuse cached details.
    n = 0
    detail_ok = 0
    details_paused = _truthy(li.get('detailPausedUntil')) and now < _ms(li['detailPausedUntil'])
    for j in [x for x in pre_ok if x.get('source') == 'LinkedIn']:
        cached = prev_by_id.get(j['id'])
        if cached and _truthy(cached.get('description')):
            for k in ('description', 'experience', 'expMin', 'seniority'):
                if k in cached:
                    j[k] = cached[k]
                else:
                    j.pop(k, None)  # undefined in JavaScript: left out of feed.json
            continue
        if n >= MAX_DETAILS or limited or details_paused or not li_allow():
            j['experience'] = j.get('experience') or 'Not stated'
            continue
        n += 1
        with lock:
            state['progress'] = f'Reading LinkedIn job details ({n})...'
        try:
            linkedinDetail(j, li_allow)
            detail_ok += 1
        except Exception as e:
            j['experience'] = j.get('experience') or 'Not stated'
            # LinkedIn is stricter with job detail pages than with searches: pause only the details, stop at once.
            if _RE_RATE.search(_msg(e)):
                details_paused = True
                # Some detail pages worked in this check: a short pause. None worked: 30 min, 1, 2, 4 h.
                li['detailBackoffMinutes'] = 0 if detail_ok else (min(240, li['detailBackoffMinutes'] * 2) if _truthy(li.get('detailBackoffMinutes')) else 30)
                li['detailPausedUntil'] = _iso(util.now_ms() + (li['detailBackoffMinutes'] or LI_SHORT_PAUSE_MIN) * 60e3)
                errors.append(f"LinkedIn job details paused until {_clock(_ms(li['detailPausedUntil']))} (LinkedIn asked to slow down). Searches continue; those jobs show \"Not stated\" experience for now.")
        sleep(jitter(LI_DETAIL_GAP_MS))

    with lock:
        if detail_ok and not details_paused:
            li['detailBackoffMinutes'] = 0
            li['detailPausedUntil'] = None
        # Any search that worked ends the long back-off, so one strict moment can't keep LinkedIn at 4-hour pauses.
        if li_ok:
            li['backoffMinutes'] = 0
        if li_ok and not limited:
            li['pausedUntil'] = None
        state['liPausedUntil'] = 0
        fresh = [j for j in pre_ok if is_pinned(j) or not hiddenReason(j, years, profile)]
        fresh_ids = set(j['id'] for j in fresh)

        # Earlier jobs that are still young enough and in your locations: keep fitting ones, move the others to hidden.
        def young_ok(j):
            return j.get('locKey') in plan['locKeys'] and (now - _ms(j.get('postedAt'))) / 3600e3 <= KEEP_HOURS

        keep_prev = []
        demoted = []
        for j in prev['jobs']:
            if j.get('id') in fresh_ids or j.get('id') in found or not young_ok(j):
                continue
            (keep_prev if is_pinned(j) or relevant(j, years, profile) else demoted).append(j)
        for j in fresh:
            p = prev_by_id.get(j['id'])
            if p:
                j['firstSeen'] = p.get('firstSeen')
                ah = ageHours(j.get('posted'))
                if (99 if ah is None else ah) >= (now - _ms(p.get('postedAt'))) / 3600e3:
                    j['postedAt'] = p.get('postedAt')

        # Same job on two boards counts once, but the same title at the same company in another city does not.
        # Jobs you already know come first, so the surviving copy stays stable between checks.
        lst = sorted(fresh + keep_prev, key=lambda j: 0 if j.get('id') in prev_by_id else 1)
        seen_keys = set()
        deduped = []
        for j in lst:
            dk = dedupeKey(j)
            if dk in seen_keys:
                continue
            seen_keys.add(dk)
            deduped.append(j)
        lst = deduped
        for j in lst:
            j['firstSeen'] = j.get('firstSeen') or util.iso_now()
        lst.sort(key=lambda j: -_ms(j.get('postedAt')))
        jobs = lst[:500]
        job_ids = set(j['id'] for j in jobs)

        # Hidden jobs (kept 36 h, newest 200) with the reason they were hidden.
        hidden_pool = {}

        def hide(j):
            if j.get('id') in job_ids or j.get('id') in hidden_pool:
                return
            c = dict(j)
            c['description'] = _js_slice(_s(j.get('description')), 0, 4000)
            c['hiddenReason'] = hiddenReason(j, years, profile) or 'Does not fit your profile'
            hidden_pool[j.get('id')] = c

        for j in cands:
            if j['id'] not in fresh_ids:
                hide(j)
        for j in demoted:
            hide(j)
        for j in prev['hidden']:
            if j.get('id') not in found and young_ok(j):
                hide(j)
        hidden = sorted(hidden_pool.values(), key=lambda j: -_ms(j.get('postedAt')))[:HIDDEN_CAP]

        # "New" = not seen before, from a board+location that was already being searched
        # (a newly added location or board starts as a quiet baseline).
        first_run = not _truthy(prev.get('updated'))
        new_jobs = [] if first_run else [j for j in jobs if not known_id(j['id']) and f"{j.get('source')}|{j.get('locKey')}" in seeded]
        seeded_next = list(dict.fromkeys(list(seeded) + list(ran_this_time)))

        # ---- Learn from this run: scheduler stats, retry queue, per-source health.
        plan_keys = set(taskKey(t) for l in plan['tasks'].values() for t in l)
        ok_keys = set(taskKey(t) for t in ok_tasks)
        for t in ok_tasks:
            k = taskKey(t)
            cnt = task_new.get(k, 0)
            stats[k] = {'lastRun': now, 'avgNew': _num(util.js_round((0.6 * stats[k]['avgNew'] + 0.4 * cnt) * 100) / 100) if stats.get(k) else cnt}
        for k in list(stats.keys()):
            if k not in plan_keys:
                del stats[k]
        retry = list(dict.fromkeys([k for k in retry_set if k not in ok_keys and k in plan_keys] + list(fail_tasks)))[:30]

        # A check normally takes 1-3 minutes. One that took much longer was interrupted (the PC slept mid-check):
        # its failures (Chrome closed by sleep, network gone) say nothing about the sites, and its data is old.
        interrupted = util.now_ms() - now > INTERRUPTED_MS
        if interrupted:
            errors.insert(0, 'The PC went to sleep during this check, so a fresh check runs now.')
        for b in BUDGET:
            x = hb[b]
            if not x['ran']:
                continue
            h = health[b] = dict(health.get(b) or {})
            h['lastRunAt'] = _iso(now)
            h['lastRaw'] = x['raw']
            if x['errors'] < x['ran']:
                h['lastOkAt'] = h['lastRunAt']
                h['consecutiveErrors'] = 0
                h['consecutiveEmpty'] = (h.get('consecutiveEmpty') or 0) + 1 if x['raw'] == 0 else 0
            elif not interrupted:
                h['consecutiveErrors'] = (h.get('consecutiveErrors') or 0) + 1
                h['lastError'] = x['lastError']
        # After an interrupted check, run a fresh one straight away (it waits for the internet first).
        if interrupted:
            state['rerun'] = True
        else:
            state['catchingUp'] = False

        # ---- Read / pinned state. Jobs already in an older list count as read (so an update doesn't flood "unread").
        live = set([j['id'] for j in jobs] + [j['id'] for j in hidden])
        reviewed = prev['reviewed'] if isinstance(prev.get('reviewed'), list) else [j.get('id') for j in prev['jobs'] + prev['hidden']]
        reviewed = [i for i in reviewed if _hashable(i) and i in live]
        pinned_next = [i for i in pinned if i in live]

        save({
            # An interrupted check's data is as old as its start, so it doesn't count as "just updated".
            'jobs': jobs, 'hidden': hidden, 'updated': _iso(now if interrupted else util.now_ms()), 'errors': errors,
            'plan': {'titles': plan['titles'], 'locKeys': plan['locKeys'], 'searches': total, 'searchesTotal': sum(len(l) for l in plan['tasks'].values()), 'boards': {b: len(l) for b, l in plan['tasks'].items()}},
            'taskStats': stats, 'retry': retry, 'seeded': seeded_next, 'health': health, 'reviewed': reviewed, 'pinned': pinned_next, 'searchKey': key,
        })

        state['lastRun'] = {'finishedAt': util.iso_now(), 'manual': manual, 'firstRun': first_run, 'gapMinutes': gap_minutes, 'newIds': [j['id'] for j in new_jobs], 'total': len(jobs), 'errors': len(errors)}
        fns = list(listeners)
    # The JavaScript version awaits each listener in turn (the check counts as running until they finish).
    for fn in fns:
        try:
            fn({'jobs': jobs, 'newJobs': new_jobs, 'firstRun': first_run, 'manual': manual, 'gapMinutes': gap_minutes, 'profile': profile})
        except Exception as e:
            print('feed listener failed:', _msg(e), file=sys.stderr)


def _hashable(v):
    try:
        hash(v)
        return True
    except TypeError:
        return False


# ---------------------------------------------------------------- reading the list
# Shown jobs (fit your profile now, or you pinned them) and hidden jobs with the reason. Re-evaluated on every
# read, so changing your titles or resume immediately moves jobs between the two lists.
def getFeed(opts=None, **kw):
    o = dict(opts or {}, **kw)
    interval_hours = o.get('intervalHours', 1)
    with util.APP_LOCK:
        d = load()
        profile = loadProfile()
        years = _years(profile)
        pinned = set(x for x in (d.get('pinned') or []) if _hashable(x))
        reviewed = set(x for x in (d.get('reviewed') or []) if _hashable(x))
        pool = {}
        # Only jobs found for the current resume (nothing saved from an earlier resume is shown).
        key = searchKey(profile)
        for j in _arr(d.get('jobs') or []) + _arr(d.get('hidden') or []):
            if key and j.get('searchKey') == key and j.get('id') not in pool:
                pool[j.get('id')] = upgrade(j)
        shown = []
        hidden = []
        for j in pool.values():
            reason = '' if j.get('id') in pinned else hiddenReason(j, years, profile)
            out = dict(j)
            posted = formatAge(j.get('postedAt')) or j.get('posted', _UNDEF)
            if posted is _UNDEF:
                out.pop('posted', None)  # undefined: left out of the JSON
            else:
                out['posted'] = posted
            out['unread'] = j.get('id') not in reviewed
            out.pop('hiddenReason', None)
            if reason:
                hidden.append({**out, 'hiddenReason': reason})
            else:
                shown.append({**out, 'pinned': j.get('id') in pinned})
        shown.sort(key=lambda j: -_ms(j.get('postedAt')))
        hidden.sort(key=lambda j: -_ms(j.get('postedAt')))
        return {
            'updated': (d.get('updated') or None) if key and d.get('searchKey') == key else None, 'errors': d.get('errors') or [], 'plan': d.get('plan') or None,
            'needsResume': not hasResume(profile),  # no resume uploaded yet: nothing is searched
            'searchingForResume': bool(key) and d.get('searchKey') != key,  # a new resume: its first search hasn't finished yet
            'jobs': shown, 'hidden': hidden[:HIDDEN_CAP], 'hiddenCount': len(hidden),
            'health': healthForScreen(d, interval_hours),
            'running': state['running'], 'progress': state['progress'], 'lastRun': state.get('lastRun') or None,
        }


def findFeedJob(id):
    with util.APP_LOCK:
        d = load()
        return next((j for j in _arr(d.get('jobs') or []) + _arr(d.get('hidden') or []) if j.get('id') == id), None)


# Mark jobs as read (Open / Apply / "Mark all as seen"). all=true marks every job currently in your list.
def markSeen(opts=None, **kw):
    o = dict(opts or {}, **kw)
    ids = o.get('ids', [])
    all_ = o.get('all', False)
    with util.APP_LOCK:
        d = load()
        s = dict.fromkeys(x for x in (d.get('reviewed') or []) if _hashable(x))
        if _truthy(all_):
            for j in (d.get('jobs') or []):
                s[j.get('id')] = None
        for _id in ids:
            if isinstance(_id, str) and _js_len(_id) < 120:
                s[_id] = None
        d['reviewed'] = list(s)[-3000:]
        save(d)
        return {'ok': True}


# "Show in my list": keeps a hidden job visible even though the filters would hide it.
def pinJob(id):
    with util.APP_LOCK:
        d = load()
        if not any(j.get('id') == id for j in (d.get('hidden') or [])) and not any(j.get('id') == id for j in (d.get('jobs') or [])):
            return False
        s = dict.fromkeys(x for x in (d.get('pinned') or []) if _hashable(x))
        s[id] = None
        d['pinned'] = list(s)[-500:]
        # Move it into the main list so it also survives the next refresh like any shown job.
        j = next((x for x in (d.get('hidden') or []) if x.get('id') == id), None)
        if j:
            copy = dict(j)
            copy.pop('hiddenReason', None)
            d['jobs'] = [copy] + list(d.get('jobs') or [])
            d['hidden'] = [x for x in d['hidden'] if x.get('id') != id]
        save(d)
        return True


# Description used when a feed job is added to the tracker for applying.
def trackerInput(j):
    g = lambda k: j.get(k, _UNDEF)  # noqa: E731
    desc = '\n'.join([
        _s(j.get('description')) if _truthy(j.get('description')) else '',
        f"Posted: {_tpl(formatAge(j.get('postedAt')) or j.get('posted') or 'recently')} on {_tpl(g('source'))} ({_tpl(j.get('site') or '')}).",
        f"Experience: {_tpl(j.get('experience') or 'not stated')}.",
    ])
    out = {'company': j.get('company') or 'Unknown company'}
    for k in ('title', 'location'):
        if k in j:
            out[k] = j[k]
    if 'experience' in j:
        out['experience'] = '' if j['experience'] == 'Not stated' else j['experience']
    for k in ('link', 'source'):
        if k in j:
            out[k] = j[k]
    pa = j.get('postedAt')
    posted = _js_slice(pa if isinstance(pa, str) else _s(pa), 0, 10) if _truthy(pa) else ''
    if posted:
        out['posted'] = posted
    elif 'posted' in j:
        out['posted'] = j['posted']
    if _js_len(desc) >= 80:
        out['description'] = desc
    else:
        d2 = f"{desc}\nRole: {_tpl(g('title'))} at {_tpl(g('company'))} ({_tpl(g('location'))})."
        out['description'] = d2 + ' ' * max(0, 80 - _js_len(d2))
    return out


def isStale(hours=3):
    with util.APP_LOCK:
        profile = loadProfile()
        if not hasResume(profile):
            return False  # nothing to search for until a resume is uploaded
        d = load()
        last = state.get('lastAttempt')
        # The list was searched for another resume (or not yet for this one): search now.
        if d.get('searchKey') != searchKey(profile) and not (_truthy(last) and util.now_ms() - last < 5 * 60e3):
            return True
        limit = hours * 3600e3
        # Never retry sooner than the interval, even if the last attempt failed.
        if _truthy(last) and util.now_ms() - last < limit:
            return False
        return not _truthy(d.get('updated')) or util.now_ms() - _ms(d['updated']) > limit


# Does a stored job fit the profile (after the resume / titles changed)?
def fits(job, profile):
    return relevant(job, _years(profile), profile)


# A job from a different career field than your resume (wrong title, QA in another industry, ...).
def offField(job, profile):
    return bool(titleReason(job, profile))


def isOffline():
    with util.APP_LOCK:
        return bool(state.get('offline'))


_test = {
    'naukriSearch': naukriSearch, 'naukrigulfSearch': naukrigulfSearch, 'linkedinSearch': linkedinSearch, 'linkedinDetail': linkedinDetail,
    'relevant': relevant, 'hiddenReason': hiddenReason, 'searchPlan': searchPlan,
    'pickTasks': pickTasks, 'taskKey': taskKey, 'dedupeKey': dedupeKey, 'searchTitles': searchTitles, 'classifyNaukriPage': classifyNaukriPage,
    'naukriFromHtml': naukriFromHtml, 'cityOf': cityOf, 'computeHealth': computeHealth, 'withRetry': withRetry, 'ageHours': ageHours, 'state': state,
}
