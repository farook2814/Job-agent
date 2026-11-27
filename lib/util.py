"""Shared helpers: project paths, profile loading, text helpers, and small JavaScript-compatible
building blocks (dates, rounding, fetch, child processes) used by the other modules."""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Paths(dict):
    __getattr__ = dict.__getitem__


P = _Paths(
    root=ROOT,
    profile=os.path.join(ROOT, 'profile.json'),
    inbox=os.path.join(ROOT, 'jobs', 'inbox'),
    processed=os.path.join(ROOT, 'jobs', 'processed'),
    output=os.path.join(ROOT, 'output'),
    jobsOut=os.path.join(ROOT, 'output', 'jobs'),
    tracker=os.path.join(ROOT, 'tracker.csv'),
    resumeDir=os.path.join(ROOT, 'resume'),
)

IS_WIN = sys.platform == 'win32'
IS_MAC = sys.platform == 'darwin'

# One lock for shared state and data files. The Node version ran on a single thread, so code between two
# awaits never overlapped; holding this lock gives background threads and web requests the same guarantee.
APP_LOCK = threading.RLock()


# ---------------------------------------------------------------- errors
class JsError(Exception):
    """Error with an HTTP status and extra fields (sent to the browser with the message)."""

    def __init__(self, message='', status=400, extra=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = dict(extra or {})
        for k, v in self.extra.items():
            setattr(self, k, v)


# ---------------------------------------------------------------- files
def read_text(path):
    """Read a UTF-8 file like fs.readFileSync(path, 'utf8') (line endings kept as they are)."""
    with open(path, 'r', encoding='utf-8', newline='') as f:
        return f.read()


def write_text(path, text):
    """Write a UTF-8 file like fs.writeFileSync (no newline translation, no BOM)."""
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def write_bytes(path, data):
    with open(path, 'wb') as f:
        f.write(data)


def json_dumps(obj, indent=None):
    """JSON.stringify(obj, null, indent)."""
    if indent is None:
        return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), default=_json_default)
    return json.dumps(obj, ensure_ascii=False, indent=indent, default=_json_default)


def _json_default(o):
    if isinstance(o, (set, frozenset)):
        return {}  # JSON.stringify(new Set()) is {}
    raise TypeError(f'Object of type {type(o).__name__} is not JSON serializable')


def json_loads(text):
    return json.loads(text.lstrip('\ufeff'))


def read_json(path, default=None):
    try:
        return json_loads(read_text(path))
    except Exception:
        return default


def write_json(path, obj, indent=2):
    write_text(path, json_dumps(obj, indent))


def ensureDirs():
    for d in (P.inbox, P.processed, P.output, P.jobsOut, P.resumeDir):
        os.makedirs(d, exist_ok=True)


# First run on a new computer: start from the blank template (each user has their own profile.json).
def ensureProfile():
    if os.path.exists(P.profile):
        return
    shutil.copyfile(os.path.join(ROOT, 'profile.template.json'), P.profile)


def loadProfile():
    ensureProfile()
    return json_loads(read_text(P.profile))


# Returns a list of profile fields that still contain placeholders or are required but empty.
def profilePlaceholders(profile):
    out = []
    c = profile.get('contact') or {}
    for k in ('name', 'email', 'phone'):
        if not js_str(c.get(k) or '').strip():
            out.append(f'contact.{k}')

    def walk(v, p):
        if isinstance(v, str):
            if 'FILL_ME' in v:
                out.append(p)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f'{p}[{i}]')
        elif isinstance(v, dict):
            for k in v:
                if not k.startswith('_'):
                    walk(v[k], f'{p}.{k}' if p else k)

    walk(profile, '')
    return out


def slugify(s, max=50):
    s = re.sub(r'[^a-z0-9]+', '-', js_str(s or '').lower())
    s = re.sub(r'^-+|-+$', '', s)
    return s[:max] or 'job'


def today():
    return datetime.now().strftime('%Y-%m-%d')


_HTML_ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}


def escapeHtml(s):
    return re.sub(r'[&<>"\']', lambda m: _HTML_ESC[m.group(0)], '' if s is None else js_str(s))


# Normalise a job URL for duplicate detection (drop tracking query/hash, trailing slash).
def normalizeLink(url):
    if not url:
        return ''
    u = url.strip()
    try:
        parts = urllib.parse.urlsplit(u)
        if not parts.scheme or not (parts.netloc or parts.path):
            raise ValueError
        host = (parts.hostname or '')
        host = re.sub(r'^www\.', '', host)
        path = parts.path or ('/' if parts.netloc else '')
        if parts.scheme in ('http', 'https') and not path:
            path = '/'
        return (host + re.sub(r'/+$', '', path)).lower()
    except Exception:
        return u.lower()


# Open a URL or file with the OS default handler. Arguments are passed without a shell.
def openTarget(target):
    # Web pages and HTML files (the app, resumes, job links) always open in Chrome when it's installed.
    if re.match(r'^https?://', target, re.I) or re.search(r'\.html?$', target, re.I):
        from . import browser
        if browser.openInChrome(target):
            return True
    try:
        if IS_WIN:
            spawn_detached(['explorer.exe', target])
        elif IS_MAC:
            spawn_detached(['open', target])
        else:
            spawn_detached(['xdg-open', target])
        return True
    except Exception:
        return False


def copyToClipboard(text):
    try:
        data = text.encode('utf-8')
        if IS_WIN:
            # Text is passed via stdin, never interpolated into the command.
            # Python sends UTF-8 bytes, so PowerShell is told to read stdin as UTF-8.
            subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                            '[Console]::InputEncoding = [Text.Encoding]::UTF8; $input | Out-String | Set-Clipboard'],
                           input=data, check=True, creationflags=CREATE_NO_WINDOW, capture_output=True)
        elif IS_MAC:
            subprocess.run(['pbcopy'], input=data, check=True)
        else:
            subprocess.run(['xclip', '-selection', 'clipboard'], input=data, check=True)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- JavaScript-compatible helpers
def now_ms():
    """Date.now()"""
    return int(time.time() * 1000)


def iso_from_ms(ms):
    """new Date(ms).toISOString()"""
    ms = int(ms)
    d = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return d.strftime('%Y-%m-%dT%H:%M:%S.') + f'{ms % 1000:03d}Z'


def iso_now():
    """new Date().toISOString()"""
    return iso_from_ms(now_ms())


_ISO_RE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?(Z|[+-]\d{2}:?\d{2})?)?$')


def parse_date_ms(value):
    """+new Date(value) for numbers and ISO date strings. Returns None where JavaScript gives NaN."""
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if isinstance(value, float) and math.isnan(value) else int(value)
    m = _ISO_RE.match(str(value).strip())
    if not m:
        return None
    y, mo, d, h, mi, s, frac, tz = m.groups()
    try:
        ms = int((frac or '0')[:3].ljust(3, '0'))
        dt = datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0), ms * 1000)
    except ValueError:
        return None
    if tz is None and h is None:
        tzinfo = timezone.utc  # date-only strings are UTC in JavaScript
    elif tz is None:
        return int(dt.timestamp() * 1000)  # date-time without zone: local time
    elif tz == 'Z':
        tzinfo = timezone.utc
    else:
        from datetime import timedelta
        sign = 1 if tz[0] == '+' else -1
        digits = tz[1:].replace(':', '')
        tzinfo = timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:])))
    return int(dt.replace(tzinfo=tzinfo).timestamp() * 1000)


def js_round(x):
    """Math.round: halves round up (towards +infinity)."""
    return int(math.floor(x + 0.5))


def js_str(v):
    """String(v)"""
    if v is None:
        return 'null'
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    if isinstance(v, float):
        if math.isnan(v):
            return 'NaN'
        if math.isinf(v):
            return 'Infinity' if v > 0 else '-Infinity'
        if v == int(v) and abs(v) < 1e21:
            return str(int(v))
        return repr(v)
    if isinstance(v, list):
        return ','.join('' if x is None else js_str(x) for x in v)
    if isinstance(v, dict):
        return '[object Object]'
    return str(v)


def js_number(v):
    """Number(v). Returns float('nan') where JavaScript gives NaN; ints stay ints."""
    if v is None:
        return 0
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    if s == '':
        return 0
    try:
        if re.match(r'^[+-]?\d+$', s):
            return int(s)
        if re.match(r'^0[xX][0-9a-fA-F]+$', s):
            return int(s, 16)
        f = float(s)
        return int(f) if f == int(f) and 'e' not in s.lower() and '.' not in s else f
    except (ValueError, OverflowError):
        return float('nan')


def parse_int(v):
    """parseInt(v, 10). Returns None where JavaScript gives NaN."""
    m = re.match(r'^\s*([+-]?\d+)', js_str(v) if not isinstance(v, str) else v)
    return int(m.group(1)) if m else None


def parse_float(v):
    """parseFloat(v). Returns None where JavaScript gives NaN."""
    m = re.match(r'^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)', js_str(v) if not isinstance(v, str) else v)
    if not m:
        return None
    f = float(m.group(1))
    return int(f) if f == int(f) and abs(f) < 1e15 else f


def js_num_out(x):
    """Make a computed number serialise like JavaScript (3.0 -> 3)."""
    if isinstance(x, float) and x == x and not math.isinf(x) and x == int(x):
        return int(x)
    return x


# ---------------------------------------------------------------- fetch()
class FetchError(Exception):
    """Network failure or timeout (where fetch() rejects). name is 'AbortError' for timeouts."""

    def __init__(self, message, name='TypeError'):
        super().__init__(message)
        self.message = message
        self.name = name


class Response:
    def __init__(self, status, headers, body, url):
        self.status = status
        self.ok = 200 <= status < 300
        self.headers = headers  # dict with lower-case keys
        self.body = body
        self.url = url

    def text(self):
        ct = self.headers.get('content-type', '')
        m = re.search(r'charset=([\w-]+)', ct, re.I)
        try:
            return self.body.decode(m.group(1) if m else 'utf-8', errors='replace')
        except LookupError:
            return self.body.decode('utf-8', errors='replace')

    def json(self):
        return json_loads(self.text())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


CA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cacert.pem')
_ssl_ctx = None


def ssl_context():
    """Certificates trusted for HTTPS: the Windows store plus the Mozilla root list that Node.js bundles (cacert.pem).
    Windows adds roots to its store only on demand, so on some PCs Python alone rejects sites Node accepted
    (for example api.telegram.org)."""
    global _ssl_ctx
    if _ssl_ctx is None:
        import ssl
        ctx = ssl.create_default_context()
        if os.path.exists(CA_FILE):
            ctx.load_verify_locations(cafile=CA_FILE)
        _ssl_ctx = ctx
    return _ssl_ctx


def fetch(url, method='GET', headers=None, body=None, timeout=20, redirect='follow'):
    """Minimal fetch(): returns a Response for every HTTP status (like fetch, no exception on 4xx/5xx).
    Raises FetchError on network errors and timeouts. body may be str, bytes or None."""
    if isinstance(body, str):
        body = body.encode('utf-8')
    req = urllib.request.Request(url, data=body, method=method, headers=dict(headers or {}))
    handlers = [urllib.request.HTTPSHandler(context=ssl_context())]
    if redirect != 'follow':
        handlers.append(_NoRedirect())
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as r:
            data = r.read()
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, data, r.geturl())
    except urllib.error.HTTPError as e:
        try:
            data = e.read()
        except Exception:
            data = b''
        return Response(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, data, url)
    except (TimeoutError, OSError) as e:
        reason = getattr(e, 'reason', e)
        if isinstance(reason, TimeoutError) or 'timed out' in str(reason).lower():
            raise FetchError('This operation was aborted', 'AbortError') from e
        raise FetchError('fetch failed') from e


# ---------------------------------------------------------------- child processes
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
DETACHED_PROCESS = 0x00000008 if IS_WIN else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WIN else 0


def spawn_detached(args, show_window=True):
    """spawn(cmd, args, { detached: true, stdio: 'ignore' }).unref()"""
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if IS_WIN:
        kw['creationflags'] = CREATE_NEW_PROCESS_GROUP | (0 if show_window else CREATE_NO_WINDOW)
    else:
        kw['start_new_session'] = True
    return subprocess.Popen(args, **kw)


def run_process(args, timeout=None, input=None, env=None, hide=True):
    """execFile(cmd, args, { windowsHide, timeout }). Returns (ok, stdout_text, stderr_text); never raises."""
    try:
        r = subprocess.run(args, input=input, capture_output=True, timeout=timeout, env=env,
                           creationflags=CREATE_NO_WINDOW if (IS_WIN and hide) else 0)
        dec = lambda b: (b or b'').decode('utf-8', errors='replace')
        return r.returncode == 0, dec(r.stdout), dec(r.stderr)
    except subprocess.TimeoutExpired as e:
        dec = lambda b: (b or b'').decode('utf-8', errors='replace') if isinstance(b, bytes) else (b or '')
        return False, dec(e.stdout), dec(e.stderr)
    except OSError as e:
        return False, '', str(e)


def set_timeout(fn, seconds):
    """setTimeout(fn, ms).unref(): runs fn on a daemon thread after a delay. Returns a cancellable timer."""
    t = threading.Timer(seconds, fn)
    t.daemon = True
    t.start()
    return t


def run_in_background(fn, *args, **kwargs):
    """Start fn on a daemon thread (an async task that nobody awaits)."""
    def wrapper():
        try:
            fn(*args, **kwargs)
        except Exception as e:  # an unhandled rejection in Node would be logged
            print(f'Background task failed: {e}', file=sys.stderr)
    t = threading.Thread(target=wrapper, daemon=True)
    t.start()
    return t
