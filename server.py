#!/usr/bin/env python3
"""Local web app for the Job Application Agent. Runs only on this computer (127.0.0.1)."""
import errno
import json
import math
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
# The bundled (embeddable) Python does not add the script folder to the module path, so add it here.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
# Started by the daily reminder (scheduled task) or the Startup folder: work from the app folder.
os.chdir(ROOT)
# Console output: never crash on characters the Windows console can't show, and flush each line
# (the background mode writes to background.log).
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, 'reconfigure'):
        try:
            _s.reconfigure(errors='replace', line_buffering=True)
        except Exception:
            pass

from lib import util  # noqa: E402
from lib import core  # noqa: E402
from lib.util import openTarget, normalizeLink  # noqa: E402
from lib.skills import SKILLS, _truthy, _js_trim, _js_slice  # noqa: E402
from lib import alerts  # noqa: E402
from lib import feed  # noqa: E402
from lib import locations as LOC  # noqa: E402
from lib.score import quickMatch, topPick  # noqa: E402
from lib import fields as FIELDS  # noqa: E402
from lib import notify  # noqa: E402
from lib import prepare  # noqa: E402
from lib import auth  # noqa: E402
from http.cookies import SimpleCookie, CookieError  # noqa: E402

LOCK = util.APP_LOCK
ARGV = sys.argv[1:]
NO_FEED = '--no-feed' in ARGV

feed.onUpdate(notify.onFeedUpdate)


def log_error(*parts):
    print(*parts, file=sys.stderr)


# Tells you (Windows notification + phone) when searching has quietly stopped working, and when it recovers.
# Waits until a check has finished since this app started, so a PC that was off for days doesn't raise a false alarm.
def watchHealth():
    notify.resolvePhoneChat()
    last = feed.getLastRun()
    # No alarm while offline or while the after-wake check hasn't finished: that's not the sites failing.
    if feed.isRunning() or not last or _truthy(last.get('offline')) or feed.isOffline():
        return
    # Only judge after a check that finished recently. After sleep the last check is old, so wait for the catch-up.
    hours = notify.intervalMinutes() / 60
    finished = util.parse_date_ms(last.get('finishedAt'))
    if finished is not None and util.now_ms() - finished > max(2 * hours, 2) * 3600e3:
        return
    with LOCK:
        h = feed.getHealth(hours)
    if h.get('stalled'):
        notify.sendSystemAlert('stalled', 'Job Agent cannot find new jobs', [
            f"{h.get('text')}.",
            'Check your internet connection. Open Job Agent for the status of each job site.',
        ])
    else:
        notify.clearSystemAlert('stalled', 'Job Agent is searching again', ['New jobs are being checked normally.'])
    # A single site that has stopped returning jobs (probably changed its page layout).
    for s in h.get('sources') or []:
        if s.get('status') == 'bad':
            notify.sendSystemAlert(f"source-{s.get('key')}", f"{s.get('name')} may have stopped working", [s.get('text')], 24)
        else:
            notify.clearSystemAlert(f"source-{s.get('key')}")


_pref_timer = None


def prefKey(p):
    return util.json_dumps([(p.get('targetRoles') or [])[:3], LOC.preferredLocations(p), p.get('careerFields') or []])


def _schedule_search(delay_s):
    global _pref_timer
    if _pref_timer is not None:
        _pref_timer.cancel()
    _pref_timer = util.set_timeout(lambda: feed.refresh(queueIfBusy=True), delay_s)


# New job titles, locations or career field: search for them (after a short pause, so edits can finish).
# A resume was uploaded / re-applied / undone: the job list starts empty and is searched again for this resume only.
def searchForNewResume():
    feed.clearForNewResume()
    if NO_FEED or not feed.hasResume(core.loadProfile()):
        return False
    _schedule_search(1.5)
    return True


def searchIfPrefsChanged(before, delay_ms=3000):
    if NO_FEED or prefKey(before) == prefKey(core.loadProfile()):
        return False
    _schedule_search(delay_ms / 1000)
    return True


# Follow-up reminder: once a day (9:00-20:00), when applications are 5+ days old with no follow-up yet.
def remindFollowUps():
    h = datetime.now().hour
    if h < 9 or h >= 20:
        return
    with LOCK:
        due = core.followUpsDue()
    if not due:
        notify.clearSystemAlert('followups')
        return
    lst = [f"{x['company']} - {x['title']} (applied {x['days']} days ago)" for x in due[:5]]
    notify.sendSystemAlert('followups', f"Follow up on {len(due)} application{'s' if len(due) > 1 else ''}", [
        *lst, *([f'+{len(due) - 5} more'] if len(due) > 5 else []),
        'Open Job Agent > My Applications: each job has a follow-up message ready to copy.',
    ], 20)


# Optional "--tab=alerts" opens the app on a specific tab (used by the daily reminder).
_tab_arg = next((a for a in ARGV if a.startswith('--tab=')), '')[6:]
# A query string (not #hash) survives being opened through Windows shell handlers.
START_PATH = f'/?tab={_tab_arg}' if _tab_arg in ('jobs', 'add', 'tracker', 'profile', 'alerts') else ''

HOST = '127.0.0.1'
# Own variable name, so a generic PORT set by other tools never moves the app off 4321.
_port = util.js_number(os.environ.get('JOB_AGENT_PORT'))
PORT = int(_port) if isinstance(_port, (int, float)) and _port == _port and _port and 0 < _port < 65536 else 4321
PUBLIC = os.path.join(ROOT, 'public')
MAX_BODY = 1024 * 1024  # 1 MB
ID_RE = re.compile(r'^J[0-9]{3,}$', re.I)
ALERT_ID_RE = re.compile(r'^A[a-z0-9]{4,24}$')
PDF_RE = re.compile(r'^/resume/(J[0-9]{3,})\.pdf$', re.I)
RESUME_RE = re.compile(r'^/resume/(J[0-9]{3,})$', re.I)

# Without a login, only the login page and what it needs (styles, icons) can be opened.
OPEN_PATHS = {'/login', '/login.js', '/style.css', '/theme.css', '/mobile.css', '/manifest.webmanifest',
              '/icon.svg', '/icon-192.png', '/icon-512.png', '/icon-maskable-512.png', '/apple-touch-icon.png'}
OPEN_API = {('GET', '/api/auth/status'), ('POST', '/api/auth/login')}
COOKIE_MAX_AGE = auth.SESSION_DAYS * 86400


def session_cookie(token):
    # HttpOnly: page scripts can't read it. SameSite=Lax: other sites can't send it with their requests.
    # (No "Secure" flag: phones reach Job Agent over plain http on your Wi-Fi.)
    return f'{auth.COOKIE}={token}; Path=/; Max-Age={COOKIE_MAX_AGE}; HttpOnly; SameSite=Lax'


CLEAR_COOKIE = f'{auth.COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax'

MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml',
        '.png': 'image/png', '.webmanifest': 'application/manifest+json; charset=utf-8'}


class Reply(Exception):
    """Raised by send() to end request handling with a finished response."""


def _clean_json(v):
    # JSON.stringify writes NaN and Infinity as null.
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, dict):
        return {k: _clean_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean_json(x) for x in v]
    return v


def to_json(body):
    try:
        return json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False, default=util._json_default)
    except ValueError:
        return util.json_dumps(_clean_json(body))


def ascii_name(name):
    return re.sub(r'[^\x20-\x7e]', '_', name).replace('"', '')


def is_dict(v):
    return isinstance(v, dict)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'JobAgent'
    sys_version = ''

    def log_message(self, format, *args):  # no request log (the Node version printed none)
        pass

    # ---------------------------------------------------------------- responses
    def send(self, status, body, type='application/json; charset=utf-8', headers=None):
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        elif isinstance(body, str):
            data = body.encode('utf-8')
        else:
            data = to_json(body).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', type)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)
        raise Reply()

    def read_body(self, limit=MAX_BODY):
        size = int(self.headers.get('Content-Length') or 0)
        if size > limit:
            self.close_connection = True
            raise core.AppError('Request too large', 413)
        raw = self.rfile.read(size) if size > 0 else b''
        if not raw:
            return {}
        try:
            return json.loads(raw.decode('utf-8'))
        except Exception:
            raise core.AppError('Invalid JSON')

    def body_dict(self, limit=MAX_BODY):
        b = self.read_body(limit)
        return b if is_dict(b) else {}

    def serve_static(self, file):
        # Prevent path traversal: resolved file must live inside /public.
        full = os.path.normpath(os.path.join(PUBLIC, '.' + file))
        if not full.startswith(PUBLIC + os.sep) or not os.path.isfile(full):
            self.send(404, 'Not found', 'text/plain')
        self.send(200, util.read_bytes(full), MIME.get(os.path.splitext(full)[1], 'application/octet-stream'))

    # ---------------------------------------------------------------- routing
    def do_GET(self): self.route()
    def do_POST(self): self.route()
    def do_PUT(self): self.route()
    def do_DELETE(self): self.route()
    def do_PATCH(self): self.route()
    def do_OPTIONS(self): self.route()
    def do_HEAD(self): self.route()

    def session_token(self):
        c = SimpleCookie()
        try:
            c.load(self.headers.get('Cookie') or '')
        except CookieError:
            return None
        m = c.get(auth.COOKIE)
        return m.value if m else None

    def check_access(self, pathname, url):
        """Who may open what. No password: only this PC. Password set: every device logs in first."""
        if not auth.hostAllowed(self.headers.get('Host')):
            self.send(400, 'Unknown host. Open Job Agent at its IP address.', 'text/plain')
        self.client_local = auth.isLocal(self.client_address[0])
        self.token = self.session_token()
        self.password_set = auth.passwordSet()
        if not self.password_set and not self.client_local:
            self.send(403, 'Phone access is off. Turn it on in Job Agent on the PC (Settings > Login & phone).', 'text/plain')
        self.authed = (not self.password_set) or auth.checkSession(self.token)
        if self.authed or pathname in OPEN_PATHS or (self.command, pathname) in OPEN_API:
            return
        if pathname.startswith('/api/'):
            raise core.AppError('Please log in', 401, {'login': True})
        if self.command in ('GET', 'HEAD'):
            target = pathname + (f'?{url.query}' if url.query else '')
            nxt = '' if target in ('/', '/index.html') else '?next=' + urllib.parse.quote(target, safe='')
            self.send(302, 'Please log in', 'text/plain', {'Location': '/login' + nxt})
        raise core.AppError('Please log in', 401, {'login': True})

    def route(self):
        try:
            url = urllib.parse.urlsplit(self.path)
            self.query = urllib.parse.parse_qs(url.query)
            pathname = url.path or '/'
            self.check_access(pathname, url)
            if pathname.startswith('/api/'):
                self.handle_api(pathname)
            self.handle_page(pathname)
        except Reply:
            return
        except Exception as e:
            status = getattr(e, 'status', None) or 500
            if status == 500:
                traceback.print_exc()
            message = getattr(e, 'message', None) or str(e)
            extra = dict(getattr(e, 'extra', None) or {})
            try:
                self.send(status, {'error': f'Unexpected error: {message}' if status == 500 else message, **extra})
            except Reply:
                pass
            except Exception:
                pass  # the browser already closed the connection

    def handle_page(self, pathname):
        m = self.command
        view = (self.query.get('view') or [''])[0] == '1'
        if pathname == '/login' and m in ('GET', 'HEAD'):
            if not self.password_set:
                self.send(302, 'No password is set', 'text/plain', {'Location': '/'})
            self.serve_static('/login.html')
        if pathname == '/resume/base' and m == 'GET':
            with LOCK:
                html = core.baseResumeHtml()
            self.send(200, html, MIME['.html'])
        if pathname == '/resume-file' and m == 'GET':
            with LOCK:
                f = core.resumeFileInfo()
                data = util.read_bytes(f['path'])
            disp = 'inline' if view else 'attachment'
            self.send(200, data, f['mime'], {'Content-Disposition': f'{disp}; filename="{ascii_name(f["name"])}"'})
        # Tailored resume as a PDF: /resume/J001.pdf downloads it, ?view=1 opens it in the browser.
        pdf = PDF_RE.match(pathname)
        if pdf and m == 'GET':
            jid = pdf.group(1).upper()
            file = core.ensureResumePdf(jid)  # waits for Chrome; manages the lock itself
            with LOCK:
                name = core.resumePdfName(jid)
            disp = 'inline' if view else 'attachment'
            self.send(200, util.read_bytes(file), 'application/pdf', {'Content-Disposition': f'{disp}; filename="{ascii_name(name)}"'})
        resume = RESUME_RE.match(pathname)
        if resume and m == 'GET':
            with LOCK:
                data = util.read_bytes(core.resumeHtmlPath(resume.group(1)))
            self.send(200, data, MIME['.html'])
        if pathname == '/search' and m == 'GET':
            with LOCK:
                data = util.read_bytes(core.writeSearchPage())
            self.send(200, data, MIME['.html'])

        if m != 'GET':
            self.send(405, 'Method not allowed', 'text/plain')
        self.serve_static('/index.html' if pathname == '/' else pathname)

    def handle_api(self, pathname):
        parts = [p for p in pathname.split('/') if p]  # ['api', ...]
        m = self.command
        p1 = parts[1] if len(parts) > 1 else None
        p2 = parts[2] if len(parts) > 2 else None
        p3 = parts[3] if len(parts) > 3 else None
        n = len(parts)

        # Blocks other websites from silently calling this local API (custom header forces a CORS preflight we never allow).
        if m != 'GET' and self.headers.get('x-job-agent') != '1':
            raise core.AppError('Forbidden', 403)

        if p1 == 'auth':
            self.handle_auth(m, p2, n)

        if p1 == 'jobs' and n == 2:
            if m == 'GET':
                with LOCK:
                    due = {x['id']: x['days'] for x in core.followUpsDue()}
                    prepared = prepare.load()
                    jobs = [{**r, 'followUpDays': due.get(r['ID']) if r['ID'] in due else None,
                             'prepared': _truthy(prepared.get(r['ID'])) and r.get('Status') == 'Ready'} for r in core.listJobs()]
                self.send(200, {'jobs': jobs, 'statuses': core.STATUSES})
            if m == 'POST':
                b = self.read_body()
                with LOCK:
                    r = core.addJob(b)
                self.send(201, r)
        if p1 == 'preview' and m == 'POST':
            b = self.read_body()
            with LOCK:
                r = core.previewJob(b)
            self.send(200, r)
        if p1 == 'skills' and m == 'GET':
            self.send(200, {'skills': [{'key': s['key'], 'label': s['label'], 'group': s['group']} for s in SKILLS]})
        if p1 == 'rebuild' and m == 'POST':
            with LOCK:
                r = core.rebuildAll()
            self.send(200, {'rebuilt': r})

        # ---- Recent jobs feed (home page)
        if p1 == 'feed':
            if n == 2 and m == 'GET':
                with LOCK:
                    f = self.feed_payload()
                self.send(200, f)
            # Tiny "did anything change?" answer. The home page asks for it every few seconds, and loads the whole
            # list only when a check has started or finished, so new jobs show up at once.
            if p2 == 'status' and m == 'GET':
                last = feed.getLastRun() or {}
                self.send(200, {'running': bool(feed.isRunning()), 'finishedAt': last.get('finishedAt')})
            if p2 == 'refresh' and m == 'POST':
                self.send(202, feed.refresh(manual=True))
            # Mark jobs as read: { ids: [...] } or { all: true }.
            if p2 == 'seen' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = feed.markSeen(ids=b['ids'][:500] if isinstance(b.get('ids'), list) else [], all=_truthy(b.get('all')))
                self.send(200, r)
            # "Show in my list" for a job your filters hid.
            if p2 == 'pin' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    ok = feed.pinJob(util.js_str(b.get('id') or ''))
                if not ok:
                    raise core.AppError('That job is no longer in the list', 404)
                self.send(200, {'ok': True})
            if p2 == 'apply' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    j = feed.findFeedJob(util.js_str(b.get('id') or ''))
                    if not j:
                        raise core.AppError('This job is no longer in the list. Refresh and try again.', 404)
                    try:
                        jid = core.addJob(feed.trackerInput(j))['record']['ID']
                    except util.JsError as e:
                        if not getattr(e, 'duplicateId', None):
                            raise
                        jid = e.duplicateId  # already tracked: reuse its tailored resume and email
                    feed.markSeen(ids=[j['id']])
                    r = {**core.markApplied(jid, _truthy(b.get('force'))), 'id': jid}
                self.send(200, r)

        # ---- New-job notifications
        if p1 == 'notify':
            if n == 2 and m == 'GET':
                with LOCK:
                    r = notify.getState()
                self.send(200, r)
            if n == 2 and m == 'PUT':
                b = self.read_body()
                with LOCK:
                    r = notify.updateSettings(b)
                self.send(200, r)
            if p2 == 'test' and m == 'POST':
                self.send(200, notify.sendTest())
            if p2 == 'read' and m == 'POST':
                with LOCK:
                    r = notify.markRead()
                self.send(200, r)
            if p2 == 'startup' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = notify.setStartup(_truthy(b.get('enabled')))
                self.send(200, r)
            # Phone alerts (Telegram). The bot token is accepted here but never returned.
            if p2 == 'phone':
                if p3 == 'connect' and m == 'POST':
                    self.send(200, notify.connectPhone(self.body_dict().get('token')))
                if p3 == 'test' and m == 'POST':
                    self.send(200, notify.sendPhoneTest())
                if n == 3 and m == 'DELETE':
                    with LOCK:
                        r = notify.disconnectPhone()
                    self.send(200, r)
            # WhatsApp alerts (FetchJob). The access token is accepted here but never returned.
            if p2 == 'whatsapp':
                if p3 == 'connect' and m == 'POST':
                    b = self.body_dict()
                    self.send(200, notify.connectWhatsApp({k: b[k] for k in ('token', 'phoneNumberId', 'wabaId', 'to') if k in b}))
                if p3 == 'test' and m == 'POST':
                    self.send(200, notify.sendWhatsAppTest())
                if n == 3 and m == 'DELETE':
                    with LOCK:
                        r = notify.disconnectWhatsApp()
                    self.send(200, r)

        # ---- Job alerts & portal profiles
        if p1 == 'alerts':
            if n == 2 and m == 'GET':
                with LOCK:
                    a = alerts.getAll()
                self.send(200, {**a, 'reminder': alerts.reminderStatus()})
            if n == 2 and m == 'POST':
                b = self.read_body()
                with LOCK:
                    r = alerts.createAlert(b)
                self.send(201, r)
            if p2 == 'recommended' and m == 'POST':
                with LOCK:
                    r = alerts.createRecommended()
                self.send(200, r)
            aid = p2
            if aid and not ALERT_ID_RE.match(aid):
                raise core.AppError('Invalid alert ID')
            if aid and n == 3 and m == 'PUT':
                b = self.read_body()
                with LOCK:
                    r = alerts.updateAlert(aid, b)
                self.send(200, r)
            if aid and n == 3 and m == 'DELETE':
                with LOCK:
                    r = alerts.deleteAlert(aid)
                self.send(200, r)
            if aid and p3 == 'checked' and m == 'POST':
                with LOCK:
                    r = alerts.markChecked(aid)
                self.send(200, r)
            if aid and p3 == 'setup' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = alerts.markSetUp(aid, b.get('portal'), b.get('done'))
                self.send(200, r)
        if p1 == 'portal-profiles' and m == 'PUT':
            b = self.read_body()
            with LOCK:
                r = alerts.savePortalProfiles(b)
            self.send(200, r)
        if p1 == 'checklist' and m == 'POST':
            b = self.body_dict()
            with LOCK:
                r = alerts.setChecklist(b.get('key'), b.get('done'))
            self.send(200, r)
        if p1 == 'reminder':
            if m == 'POST':
                self.send(200, alerts.scheduleReminder(self.body_dict().get('time')))
            if m == 'DELETE':
                self.send(200, alerts.removeReminder())

        if p1 == 'resume':
            # base64 inflates size by ~4/3, so allow 8 MB for a 5 MB file.
            if p2 == 'upload' and m == 'POST':
                b = self.read_body(8 * 1024 * 1024)
                with LOCK:
                    r = core.saveResumeFile(b)
                    r['searching'] = searchForNewResume()
                self.send(200, r)
            if p2 == 'file' and m == 'DELETE':
                with LOCK:
                    r = core.deleteResumeFile()
                    feed.clearForNewResume()
                self.send(200, r)
            if p2 == 'extract' and m == 'POST':
                with LOCK:
                    r = core.extractStoredResume()
                self.send(200, r)
            if p2 == 'apply' and m == 'POST':
                with LOCK:
                    before = core.loadProfile()
                    text = before.get('resumeText') or core.extractStoredResume().get('text')
                    r = core.applyResumeToProfile(text)
                    r['searching'] = searchForNewResume() if feed.searchKey(before) != feed.searchKey(core.loadProfile()) else False
                self.send(200, r)
            if p2 == 'undo' and m == 'POST':
                with LOCK:
                    r = core.undoResumeApply()
                    r['searching'] = searchForNewResume()
                self.send(200, r)
            if p2 == 'parse' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = core.parseResumeForProfile(b.get('text'))
                self.send(200, r)
            if p2 == 'scan' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = core.scanResumeText(b.get('text'))
                self.send(200, r)

        if p1 == 'profile' and n == 2:
            if m == 'GET':
                with LOCK:
                    profile = core.loadProfile()
                    r = {'profile': profile, 'placeholders': core.profilePlaceholders(profile),
                         'fields': [{'key': f['key'], 'label': f['label'], 'titles': f['titles']} for f in FIELDS.FIELDS],
                         'locations': LOC.publicList(), 'groups': LOC.GROUPS, 'preferredLocations': LOC.preferredLocations(profile)}
                self.send(200, r)
            if m == 'PUT':
                nxt = self.read_body()
                if not is_dict(nxt):
                    raise core.AppError('Invalid JSON')
                with LOCK:
                    r = self.save_profile(nxt)
                self.send(200, r)

        if p1 == 'jobs' and p2:
            jid = p2
            if not ID_RE.match(jid):
                raise core.AppError('Invalid job ID')
            action = p3
            if not action and m == 'GET':
                with LOCK:
                    r = core.getJobDetails(jid)
                self.send(200, r)
            if not action and m == 'DELETE':
                with LOCK:
                    r = core.deleteJob(jid)
                self.send(200, r)
            if action == 'status' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = core.setStatus(jid, b['status'] if 'status' in b else core._UNDEF, b.get('note'))
                self.send(200, r)
            if action == 'apply' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = core.markApplied(jid, _truthy(b.get('force')))
                self.send(200, r)
            if action == 'prep' and m == 'POST':
                with LOCK:
                    r = core.generatePrep(jid)
                self.send(200, r)
            # Follow-up done (or undo): { done: true|false }
            if action == 'followup' and m == 'POST':
                b = self.body_dict()
                with LOCK:
                    r = core.markFollowedUp(jid, b.get('done') is not False)
                self.send(200, r)
        raise core.AppError('Not found', 404)

    # ---------------------------------------------------------------- login & phone access
    def auth_status(self):
        s = {'passwordSet': self.password_set, 'loggedIn': bool(self.password_set and self.authed), 'local': self.client_local,
             'minLength': auth.MIN_LENGTH}
        if self.authed:
            urls, error = lan_status()
            s.update(phoneAccess=auth.phoneAccess(), phoneUrls=urls, phoneError=error, devices=auth.sessionCount() if self.password_set else 0)
        return s

    def handle_auth(self, m, p2, n):
        ua = self.headers.get('User-Agent') or ''
        if p2 == 'status' and m == 'GET':
            self.send(200, self.auth_status())
        if p2 == 'login' and m == 'POST':
            b = self.body_dict()
            token = auth.login(b.get('password'), self.client_address[0], ua)
            self.send(200, {'ok': True}, headers={'Set-Cookie': session_cookie(token)})
        if p2 == 'logout' and m == 'POST':
            auth.logout(self.token)
            self.send(200, {'ok': True}, headers={'Set-Cookie': CLEAR_COOKIE})
        # Everything below changes how Job Agent is protected, so it only works on the PC itself, never from a phone.
        if p2 in ('password', 'phone', 'logout-others') and not self.client_local:
            raise core.AppError('Change this on the PC where Job Agent runs', 403)
        if p2 == 'password' and m == 'POST':
            b = self.body_dict()
            token = auth.setPassword(b.get('new'), b.get('current'), ua)
            self.password_set = self.authed = True
            self.send(200, {**self.auth_status(), 'ok': True}, headers={'Set-Cookie': session_cookie(token)})
        if p2 == 'password' and m == 'DELETE':
            auth.removePassword(self.body_dict().get('current'))
            sync_lan()
            self.password_set, self.authed = False, True
            self.send(200, {**self.auth_status(), 'ok': True}, headers={'Set-Cookie': CLEAR_COOKIE})
        if p2 == 'phone' and m == 'POST':
            auth.setPhoneAccess(_truthy(self.body_dict().get('enabled')))
            sync_lan()
            self.send(200, self.auth_status())
        if p2 == 'logout-others' and m == 'POST':
            self.send(200, {'loggedOut': auth.logoutOthers(self.token), 'devices': auth.sessionCount()})
        raise core.AppError('Not found', 404)

    # ---------------------------------------------------------------- larger handlers
    def feed_payload(self):
        f = feed.getFeed(intervalHours=notify.intervalMinutes() / 60)
        # Jobs you've already applied to (by link) count as read and carry their status.
        by_link = {normalizeLink(r.get('Application Link')): r for r in core.listJobs()}
        me = core.loadProfile()
        BRIEF_KEYS = ('id', 'title', 'company', 'location', 'experience', 'source', 'site', 'region', 'locKey', 'posted', 'link', 'firstSeen')

        def brief(j):
            match = quickMatch(j, me)
            b = {k: j[k] for k in BRIEF_KEYS if k in j}
            b['match'] = match
            b.update(topPick(j, match, me))
            return b

        # Every job from your searches is shown. Jobs that may not fit (other field, too senior, more experience)
        # carry the reason in fitReason, so you can judge them yourself. Top picks are only jobs that fit.
        def row(j, fitReason):
            r = by_link.get(normalizeLink(j.get('link')))
            b = brief(j)
            out = dict(b)
            if 'topPick' in b:
                out['topPick'] = (not fitReason) if _truthy(b['topPick']) else b['topPick']
            out.update({'fitReason': fitReason, 'pinned': _truthy(j.get('pinned')), 'unread': _truthy(j.get('unread')) and not r,
                        'trackedId': r['ID'] if r else None, 'status': r['Status'] if r else None})
            return out

        def age(x):
            a = x.get('ageHours')
            return 1e9 if a is None else a

        # Only jobs related to your resume: other career fields (for example testing jobs after you upload a
        # Data Analyst resume) are left out. Related jobs that are senior or ask for more experience stay, with a note.
        hidden = f.get('hidden') or []
        related = [j for j in hidden if _truthy(j.get('pinned')) or not feed.offField(j, me)]
        f['offFieldCount'] = len(hidden) - len(related)
        f['jobs'] = sorted([*(row(j, '') for j in f.get('jobs') or []), *(row(j, j.get('hiddenReason') or '') for j in related)], key=age)
        f['notFitCount'] = len([j for j in f['jobs'] if j.get('fitReason')])
        f['hidden'] = []
        f['hiddenCount'] = 0
        f['locations'] = LOC.publicList()
        f['preferred'] = LOC.preferredLocations(me)
        return f

    def save_profile(self, nxt):
        before = core.loadProfile()
        # Keep locations valid and derive the regions used in resumes and match scores.
        if isinstance(nxt.get('preferredLocations'), list):
            nxt['preferredLocations'] = list(dict.fromkeys(k for k in nxt['preferredLocations'] if isinstance(k, str) and LOC.BY_KEY.get(k)))
            if nxt['preferredLocations']:
                nxt['preferredRegions'] = LOC.regionsOf(nxt['preferredLocations'])
        if isinstance(nxt.get('careerFields'), list):
            nxt['careerFields'] = list(dict.fromkeys(k for k in nxt['careerFields'] if isinstance(k, str) and FIELDS.BY_KEY.get(k)))
        if isinstance(nxt.get('keywords'), list):
            kw = {}
            for s in nxt['keywords']:
                k = _js_slice(_js_trim(util.js_str(s)), 0, 40)
                if k:
                    kw[k.lower()] = k
            nxt['keywords'] = list(kw.values())[:100]
        if isinstance(nxt.get('targetRoles'), list):
            roles = [_js_slice(_js_trim(util.js_str(s)), 0, 80) for s in nxt['targetRoles']]
            nxt['targetRoles'] = [s for s in roles if s][:10]
        # Skill levels follow your Skills list and experience (and the resume itself); there's no form for them.
        if 'resumeText' in before:
            nxt['resumeText'] = before['resumeText']
        else:
            nxt.pop('resumeText', None)
        nxt['skills'] = core.deriveSkillLevels(nxt)
        core.saveProfile(nxt)
        # New job titles, locations or field: search again once you've stopped editing (20 s).
        searching = searchIfPrefsChanged(before, 20000)
        return {'ok': True, 'rebuilt': core.rebuildAll(), 'searching': searching}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Never share the port: a second copy must fail to start (and just open the running one).
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


# ---------------------------------------------------------------- phone access (Wi-Fi listeners)
# The main listener is always 127.0.0.1 (this PC only). With phone access on, one more listener per Wi-Fi /
# network address of this PC answers phones on the same network; every request there needs a login.
_lan = {}          # ip -> Server
_lan_error = ''
_lan_lock = threading.Lock()


def _stop_server(srv):
    try:
        srv.shutdown()
    finally:
        srv.server_close()


def sync_lan():
    """Opens or closes the Wi-Fi listeners to match the phone access switch and this PC's current addresses."""
    global _lan_error
    with _lan_lock:
        want = auth.lanAddresses() if auth.phoneAccess() else []
        for ip in list(_lan):
            if ip not in want:
                threading.Thread(target=_stop_server, args=(_lan.pop(ip),), daemon=True).start()
        errors = []
        for ip in want:
            if ip in _lan:
                continue
            try:
                srv = Server((ip, PORT), Handler)
            except OSError as e:
                errors.append(f'{ip}: {e.strerror or e}')
                continue
            threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.5}, daemon=True).start()
            _lan[ip] = srv
            print(f'Phone access on: http://{ip}:{PORT}')
        if errors:
            _lan_error = 'Could not open phone access on ' + '; '.join(errors)
        elif auth.phoneAccess() and not want:
            _lan_error = 'This PC is not connected to a Wi-Fi or home network right now.'
        else:
            _lan_error = ''


def lan_status():
    with _lan_lock:
        return [f'http://{ip}:{PORT}' for ip in _lan], _lan_error


def lan_watch():
    # Wi-Fi addresses change (another network, router restart): keep the listeners in step.
    while True:
        time.sleep(30)
        try:
            sync_lan()
        except Exception as e:
            log_error('phone access check failed:', e)


def addr_in_use(e):
    return (getattr(e, 'errno', None) in (errno.EADDRINUSE, 10048, errno.EACCES, 10013)
            or getattr(e, 'winerror', None) in (10048, 10013))


# Keep the recent-jobs list fresh and notify about new jobs.
# Checks every 30 s whether the list is older than your chosen interval (Notifications > Check every).
def background_loop():
    def due():
        with LOCK:
            return feed.isStale(notify.scheduleMinutes() / 60)

    if due():
        feed.refresh()

    # Every 30 s: run a check when one is due, and notice when the PC was asleep or suspended
    # (the clock jumped). After waking, wait 20 s for the network, then catch up straight away.
    last_tick = util.now_ms()
    last_health = 0
    while True:
        time.sleep(30)
        try:
            now = util.now_ms()
            gap = now - last_tick
            last_tick = now
            if gap > 3 * 60e3:
                # Always a fresh check after waking (a check cut off by sleep may have just "finished" with old data).
                # The check itself waits until the internet is back (Wi-Fi / VPN can take a minute after waking).
                print(f'Woke up after {util.js_round(gap / 60000)} min. Catching up on new jobs in 20 seconds.')
                with LOCK:
                    feed.markWake()
                util.set_timeout(lambda: feed.refresh(queueIfBusy=True), 20)
                continue
            if due():
                feed.refresh()
            if now - last_health > 5 * 60e3:
                last_health = now
                threading.Thread(target=_guard, args=(watchHealth, 'health check failed:'), daemon=True).start()
                threading.Thread(target=_guard, args=(remindFollowUps, 'follow-up reminder failed:'), daemon=True).start()
        except Exception as e:
            log_error('background check failed:', getattr(e, 'message', None) or str(e))


def _guard(fn, label):
    try:
        fn()
    except Exception as e:
        log_error(label, getattr(e, 'message', None) or str(e))


def main():
    core.ensureDirs()
    try:
        httpd = Server((HOST, PORT), Handler)
    except OSError as e:
        if addr_in_use(e):
            print(f'Job Agent is already running. Opening http://{HOST}:{PORT}')
            openTarget(f'http://{HOST}:{PORT}{START_PATH}')
            time.sleep(0.5)
            sys.exit(0)
        log_error(e)
        sys.exit(1)
    url = f'http://{HOST}:{PORT}'
    print(f'Job Agent running at {url}')
    print('Keep this window open while you use the app. Close it (or press Ctrl+C) to stop.')
    if '--no-open' not in ARGV:
        openTarget(url + START_PATH)
    sync_lan()
    threading.Thread(target=lan_watch, daemon=True).start()
    if not NO_FEED:
        threading.Thread(target=background_loop, daemon=True).start()
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == '__main__':
    main()
