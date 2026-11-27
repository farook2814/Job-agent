"""Turns a tailored resume.html into resume.pdf with Chrome (or Edge) running hidden, in a throw-away profile.
The resume page already hides its "tip" box when printing, and uses a single plain column that ATS systems read well."""
import os
import shutil
import tempfile
import threading

from . import util
from .browser import findChrome


def findEdge():
    e = os.environ

    def exists(p):
        try:
            return os.path.exists(p)
        except Exception:
            return False
    return next((p for p in [
        os.path.normpath(os.path.join(e.get('ProgramFiles') or 'C:\\Program Files', 'Microsoft\\Edge\\Application\\msedge.exe')),
        os.path.normpath(os.path.join(e.get('ProgramFiles(x86)') or 'C:\\Program Files (x86)', 'Microsoft\\Edge\\Application\\msedge.exe')),
    ] if exists(p)), None)


def isPdf(file):
    try:
        with open(file, 'rb') as f:
            return f.read(5) == b'%PDF-'
    except Exception:
        return False


# Characters Node's pathToFileURL() percent-encodes (WHATWG path percent-encode set, plus "%").
_URL_ENCODE = set('%"#<>?`{} ')


def _path_to_file_url(p):
    """url.pathToFileURL(p).href"""
    p = os.path.abspath(p)
    if util.IS_WIN:
        if p.startswith('\\\\'):  # UNC path: \\server\share\... -> file://server/share/...
            host, _, rest = p[2:].partition('\\')
            return 'file://' + host.lower() + _encode_path('/' + rest.replace('\\', '/'))
        p = p.replace('\\', '/')
    if not p.startswith('/'):
        p = '/' + p
    return 'file://' + _encode_path(p)


def _encode_path(p):
    out = []
    for ch in p:
        o = ord(ch)
        if o < 0x21 or o > 0x7e or ch in _URL_ENCODE:
            if 0xd800 <= o <= 0xdfff:
                ch = '\ufffd'
            out.append(''.join(f'%{b:02X}' for b in ch.encode('utf-8')))
        else:
            out.append(ch)
    return ''.join(out)


# One at a time: several Chrome windows at once make PDF output flaky.
_chain = threading.Lock()


def render(htmlFile, pdfFile):
    with _chain:
        return _run(htmlFile, pdfFile)


def _run(htmlFile, pdfFile):
    browser = findChrome() or findEdge()
    if not browser:
        raise Exception('Chrome or Edge is needed to create the PDF resume')
    profileDir = tempfile.mkdtemp(prefix='ja-chrome-', dir=tempfile.gettempdir())
    tmp = f'{pdfFile}.tmp'
    try:
        if os.path.exists(tmp):
            os.remove(tmp)
    except Exception:
        pass  # none
    args = ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', f'--user-data-dir={profileDir}',
            '--no-pdf-header-footer', f'--print-to-pdf={tmp}', _path_to_file_url(htmlFile)]
    ok, _out, err_text = util.run_process([browser] + args, timeout=60)
    # Same first line as Node's execFile error message.
    err = None if ok else f'Command failed: {" ".join([browser] + args)}'
    util.set_timeout(lambda: shutil.rmtree(profileDir, ignore_errors=True), 2)
    if not isPdf(tmp):
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass  # none
        raise Exception(f'Could not create the PDF resume{f" ({err.split(chr(10))[0]})" if err else ""}')
    os.replace(tmp, pdfFile)
    return pdfFile
