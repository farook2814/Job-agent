"""Password login, and opening Job Agent on your phone over Wi-Fi.

auth.json (personal, never shared or committed) holds:
  password    PBKDF2-SHA256 hash with a random salt. The password itself is never stored.
  sessions    one entry per logged-in device. The browser cookie holds a random token; the file holds only
              its SHA-256, so a copy of auth.json can't be used to log in.
  phoneAccess also answer on this PC's Wi-Fi address (only allowed once a password is set).

No password set: Job Agent works as before (only this PC can open it, no login).
Password set: every device logs in, this PC included; a login lasts 30 days on that device.
Forgot the password: run `py agent.py reset-password` on the PC."""
import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
import threading
import time

from . import util
from .util import P

FILE = os.path.join(P.root, 'auth.json')
COOKIE = 'ja_session'
SESSION_DAYS = 30
MAX_SESSIONS = 20
ITERATIONS = 600_000  # PBKDF2-SHA256, OWASP 2023 recommendation
MIN_LENGTH = 8
MAX_LENGTH = 200
# Wrong passwords: 5 free tries per device, then a pause that doubles (30 s, 1 min, 2 min ... up to 15 min).
FREE_TRIES = 5
MAX_LOCK_S = 15 * 60
# All devices together: more than 50 wrong passwords in an hour locks logins for 15 minutes.
GLOBAL_FAILS = 50

_lock = threading.Lock()
_cache = {'mtime': None, 'data': None}
_fails = {}       # ip -> {'count': n, 'until': epoch seconds}
_global = []      # epoch seconds of recent wrong passwords


class AuthError(util.JsError):
    def __init__(self, message, status=400, extra=None):
        util.JsError.__init__(self, message, status, extra)


# ---------------------------------------------------------------- storage
def _empty():
    return {'password': None, 'sessions': [], 'phoneAccess': False}


def _load():
    """auth.json, re-read when the file changes (so `py agent.py reset-password` works while the app runs)."""
    try:
        mtime = os.path.getmtime(FILE)
    except OSError:
        _cache.update(mtime=None, data=_empty())
        return _cache['data']
    if _cache['mtime'] != mtime or _cache['data'] is None:
        d = util.read_json(FILE, None)
        if not isinstance(d, dict):
            d = _empty()
        d.setdefault('password', None)
        d['sessions'] = [s for s in (d.get('sessions') or []) if isinstance(s, dict) and s.get('id')]
        d['phoneAccess'] = bool(d.get('phoneAccess')) and bool(d.get('password'))
        _cache.update(mtime=mtime, data=d)
    return _cache['data']


def _save(d):
    tmp = FILE + '.tmp'
    util.write_json(tmp, d)
    os.replace(tmp, FILE)
    _cache.update(mtime=os.path.getmtime(FILE), data=d)


def _hash(password, salt, iterations):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations).hex()


def _token_id(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _check_password(d, password):
    p = d.get('password') or {}
    try:
        salt = bytes.fromhex(p['salt'])
        want = p['hash']
        it = int(p['iterations'])
    except (KeyError, TypeError, ValueError):
        return False
    return hmac.compare_digest(_hash(password or '', salt, it), want)


def _validate_new(password):
    if not isinstance(password, str) or len(password) < MIN_LENGTH:
        raise AuthError(f'Use at least {MIN_LENGTH} characters for the password')
    if len(password) > MAX_LENGTH:
        raise AuthError(f'Use at most {MAX_LENGTH} characters for the password')
    if not password.strip():
        raise AuthError('The password cannot be only spaces')


def _new_session(d, device):
    token = secrets.token_urlsafe(32)
    now = util.iso_now()
    d['sessions'].append({'id': _token_id(token), 'created': now, 'lastUsed': now, 'device': (device or '')[:120]})
    d['sessions'] = d['sessions'][-MAX_SESSIONS:]
    return token


def _alive(s, now_ms):
    used = util.parse_date_ms(s.get('lastUsed')) or 0
    return now_ms - used < SESSION_DAYS * 86400e3


# ---------------------------------------------------------------- state
def passwordSet():
    with _lock:
        return bool(_load().get('password'))


def phoneAccess():
    with _lock:
        d = _load()
        return bool(d.get('password')) and bool(d.get('phoneAccess'))


def checkSession(token):
    """True when the cookie token belongs to a logged-in device (and refreshes its 30 days, at most hourly)."""
    if not token:
        return False
    with _lock:
        d = _load()
        if not d.get('password'):
            return False
        tid = _token_id(token)
        now = util.now_ms()
        for s in d['sessions']:
            if hmac.compare_digest(s['id'], tid):
                if not _alive(s, now):
                    return False
                if now - (util.parse_date_ms(s.get('lastUsed')) or 0) > 3600e3:
                    s['lastUsed'] = util.iso_now()
                    _save(d)
                return True
        return False


def sessionCount():
    with _lock:
        now = util.now_ms()
        return len([s for s in _load()['sessions'] if _alive(s, now)])


# ---------------------------------------------------------------- login / logout
def _lock_seconds(count):
    if count < FREE_TRIES:
        return 0
    return min(MAX_LOCK_S, 30 * 2 ** (count - FREE_TRIES))


def login(password, ip, device=''):
    """Returns a new session token. Wrong passwords are counted per device address and pause further tries."""
    with _lock:
        d = _load()
        if not d.get('password'):
            raise AuthError('No password is set. Open Job Agent on the PC.', 400)
        now = time.time()
        _global[:] = [t for t in _global if now - t < 3600]
        f = _fails.get(ip) or {'count': 0, 'until': 0}
        wait = max(f['until'] - now, (_global[-1] + MAX_LOCK_S - now) if len(_global) >= GLOBAL_FAILS else 0)
        if wait > 0:
            secs = int(wait) + 1
            raise AuthError(f'Too many wrong passwords. Try again in {_human(secs)}.', 429, {'retryAfter': secs})
        if not _check_password(d, password if isinstance(password, str) else ''):
            f['count'] += 1
            f['until'] = now + _lock_seconds(f['count'])
            _fails[ip] = f
            _global.append(now)
            left = FREE_TRIES - f['count']
            extra = {'retryAfter': int(f['until'] - now)} if f['until'] > now else {}
            msg = 'Wrong password.' + (f' {left} more tr{"y" if left == 1 else "ies"} before a short pause.' if 0 < left <= 2 else '')
            if extra:
                msg = f"Wrong password. Try again in {_human(extra['retryAfter'])}."
            raise AuthError(msg, 401, extra)
        _fails.pop(ip, None)
        token = _new_session(d, device)
        now_ms = util.now_ms()
        d['sessions'] = [s for s in d['sessions'] if _alive(s, now_ms)]
        _save(d)
        return token


def _human(secs):
    return f'{secs} seconds' if secs < 90 else f'{(secs + 59) // 60} minutes'


def logout(token):
    with _lock:
        d = _load()
        tid = _token_id(token or '')
        n = len(d['sessions'])
        d['sessions'] = [s for s in d['sessions'] if not hmac.compare_digest(s['id'], tid)]
        if len(d['sessions']) != n:
            _save(d)


def logoutOthers(token):
    """Logs out every device except the one making the request."""
    with _lock:
        d = _load()
        tid = _token_id(token or '')
        before = len(d['sessions'])
        d['sessions'] = [s for s in d['sessions'] if hmac.compare_digest(s['id'], tid)]
        _save(d)
        return before - len(d['sessions'])


# ---------------------------------------------------------------- password and phone access (from the PC only)
def setPassword(new, current=None, device=''):
    """First password, or a change (needs the current one). Logs out every other device; returns a token
    so the PC that made the change stays logged in."""
    _validate_new(new)
    with _lock:
        d = _load()
        if d.get('password') and not _check_password(d, current if isinstance(current, str) else ''):
            raise AuthError('Your current password is not right', 403)
        salt = secrets.token_bytes(16)
        d['password'] = {'algo': 'pbkdf2-sha256', 'iterations': ITERATIONS, 'salt': salt.hex(), 'hash': _hash(new, salt, ITERATIONS),
                         'changed': util.iso_now()}
        d['sessions'] = []
        token = _new_session(d, device)
        _save(d)
        return token


def removePassword(current):
    with _lock:
        d = _load()
        if not d.get('password'):
            return
        if not _check_password(d, current if isinstance(current, str) else ''):
            raise AuthError('Your current password is not right', 403)
        _save(_empty())


def setPhoneAccess(enabled):
    with _lock:
        d = _load()
        if enabled and not d.get('password'):
            raise AuthError('Set a password first: anyone on your Wi-Fi could open Job Agent without one')
        d['phoneAccess'] = bool(enabled)
        _save(d)
        return d['phoneAccess']


def reset():
    """Forgot the password (`py agent.py reset-password`): removes it, logs out every device, turns phone access off."""
    with _lock:
        if os.path.exists(FILE):
            os.remove(FILE)
        _cache.update(mtime=None, data=None)
        _fails.clear()
        _global.clear()


# ---------------------------------------------------------------- network
def isLocal(ip):
    """A request from this PC itself."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_loopback


def lanAddresses():
    """This PC's addresses on home/office networks (private IPv4), main one first."""
    found = []
    try:
        # Picks the address Windows would use to reach the network. UDP connect sends nothing.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('10.254.254.254', 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out = []
    for ip in found:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_private and not a.is_loopback and not a.is_link_local and ip not in out:
            out.append(ip)
    return out


def hostAllowed(host_header):
    """Blocks DNS-rebinding: a web page on another site pointing its own domain at this PC. Only IP addresses,
    localhost and this computer's name are accepted as the Host."""
    host = (host_header or '').strip().lower()
    if not host:
        return False
    if host.startswith('['):
        name = host[1:host.find(']')] if ']' in host else host
    else:
        name = host.rsplit(':', 1)[0] if host.count(':') == 1 else host
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    me = socket.gethostname().lower()
    return name in ('localhost', me, f'{me}.local', f'{me}.lan', f'{me}.home')
