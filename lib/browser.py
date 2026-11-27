"""Job Agent always opens in Google Chrome. Falls back to the default browser only if Chrome isn't installed."""
import os
from concurrent.futures import ThreadPoolExecutor

from . import util

_env = os.environ


def _join(a, b):
    """path.join(a, b) (normalised, like Node)."""
    return os.path.normpath(os.path.join(a, b)) if (a or b) else '.'


CHROME_PATHS = [p for p in [
    _env.get('CHROME_PATH'),
    _join(_env.get('ProgramFiles') or 'C:\\Program Files', 'Google\\Chrome\\Application\\chrome.exe'),
    _join(_env.get('ProgramFiles(x86)') or 'C:\\Program Files (x86)', 'Google\\Chrome\\Application\\chrome.exe'),
    _join(_env.get('LOCALAPPDATA') or '', 'Google\\Chrome\\Application\\chrome.exe'),
] if p]

_UNSET = object()
_cached = _UNSET


def findChrome():
    global _cached
    if _cached is not _UNSET:
        return _cached

    def exists(p):
        try:
            return os.path.exists(p)
        except Exception:
            return False
    _cached = next((p for p in CHROME_PATHS if exists(p)), None)
    return _cached


# Opens a web address or an HTML file in Chrome. Returns True if Chrome was used.
def openInChrome(target):
    chrome = findChrome()
    if not chrome:
        return False
    try:
        # Arguments are passed directly, without a shell. A running Chrome opens it as a new tab.
        util.spawn_detached([chrome, target], show_window=True)
        return True
    except Exception:
        return False


# Windows notifications open "protocol" links with the default browser. A per-user "jobagent:" link
# that starts Chrome makes clicking a notification open Job Agent in Chrome too.
# It lives under HKEY_CURRENT_USER only (no admin rights); Windows Settings > Apps > Default apps lists it.
PROTOCOL = 'jobagent'
_registered = None


def registerChromeProtocol(appUrl):
    """Blocking version of the JavaScript promise: returns True when all three registry entries were written."""
    global _registered
    if not util.IS_WIN:
        return False
    chrome = findChrome()
    if not chrome:
        return False
    key = f'HKCU\\Software\\Classes\\{PROTOCOL}'
    command = f'"{chrome}" "{util.js_str(appUrl)}"'
    if _registered == command:
        return True

    def reg(args):
        return util.run_process(['reg.exe'] + args, hide=True)[0]

    with ThreadPoolExecutor(max_workers=3) as ex:
        r = list(ex.map(reg, [
            ['add', key, '/ve', '/d', 'URL:Job Agent', '/f'],
            ['add', key, '/v', 'URL Protocol', '/d', '', '/f'],
            ['add', f'{key}\\shell\\open\\command', '/ve', '/d', command, '/f'],
        ]))
    ok = all(r)
    if ok:
        _registered = command
    return ok
