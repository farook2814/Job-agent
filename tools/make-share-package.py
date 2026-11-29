#!/usr/bin/env python3
"""Builds dist/JobAgent.zip: a ready-to-run copy of Job Agent for someone else.
Includes the app code and a bundled Python runtime. Never includes your personal data
(profile, resume, tracker, generated documents, alerts, notification history, job lists).

  py tools/make-share-package.py

The bundled runtime is the official "embeddable" Python for Windows from python.org (same version as the
Python running this script). It is downloaded once and kept in dist/.cache. To build offline, set
JA_PYTHON_EMBED to the path of a python-<version>-embed-amd64.zip you downloaded yourself."""
import io
import json
import os
import re
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import util  # noqa: E402  (HTTPS with the same trusted certificates as the app)

DIST = os.path.join(ROOT, 'dist')
OUT = os.path.join(DIST, 'JobAgent')
ZIP = os.path.join(DIST, 'JobAgent.zip')
CACHE = os.path.join(DIST, '.cache')
# Allow-list: only these are copied. Everything else (your data) stays behind.
INCLUDE = [
    'agent.py', 'server.py', 'Start Job Agent.bat', 'Start Job Agent (background).vbs', 'Stop Job Agent.bat',
    'profile.template.json', 'README.md',
    'lib', 'public', 'jobs/TEMPLATE.txt',
]


def skip(p):
    name = os.path.basename(p)
    if re.match(r'^zz[^\\/]*\.html$', name):  # temporary test pages
        return True
    if name == '__pycache__' or name.endswith('.pyc'):
        return True
    # The old Node.js modules in lib are not part of the app any more (public/app.js is the browser page, kept).
    return name.endswith('.js') and os.path.basename(os.path.dirname(p)) == 'lib'


def copy(rel):
    src = os.path.join(ROOT, rel)
    dst = os.path.join(OUT, rel)
    if not os.path.exists(src):
        raise SystemExit(f'Missing {rel}')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isdir(src):
        shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if skip(os.path.join(d, n))])
    else:
        shutil.copy2(src, dst)


def walk(d):
    out = []
    for base, _dirs, files in os.walk(d):
        out += [os.path.join(base, f) for f in files]
    return out


def embed_zip():
    """Path to the embeddable Python zip matching this Python (downloaded on first use)."""
    own = os.environ.get('JA_PYTHON_EMBED')
    if own:
        if not os.path.isfile(own):
            raise SystemExit(f'JA_PYTHON_EMBED points to a missing file: {own}')
        return own
    ver = '%d.%d.%d' % sys.version_info[:3]
    name = f'python-{ver}-embed-amd64.zip'
    cached = os.path.join(CACHE, name)
    if os.path.isfile(cached):
        return cached
    url = f'https://www.python.org/ftp/python/{ver}/{name}'
    print(f'Downloading {url} ...')
    try:
        r = util.fetch(url, timeout=120)
    except util.FetchError as e:
        raise SystemExit(f'Could not download the Python runtime ({e.message}). Download {url} yourself and set JA_PYTHON_EMBED to it.')
    if r.status != 200 or not zipfile.is_zipfile(io.BytesIO(r.body)):
        raise SystemExit(f'Could not download the Python runtime (HTTP {r.status}). Download {url} yourself and set JA_PYTHON_EMBED to it.')
    os.makedirs(CACHE, exist_ok=True)
    util.write_bytes(cached, r.body)
    return cached


def add_runtime():
    # Bundled runtime, so the other person doesn't need to install Python.
    src = embed_zip()
    rt = os.path.join(OUT, 'runtime', 'python')
    with zipfile.ZipFile(src) as z:
        z.extractall(rt)
    if not os.path.isfile(os.path.join(rt, 'python.exe')) or not os.path.isfile(os.path.join(rt, 'pythonw.exe')):
        raise SystemExit(f'{src} is not an embeddable Python package (python.exe / pythonw.exe missing)')
    ver = '%d.%d.%d' % sys.version_info[:3] if not os.environ.get('JA_PYTHON_EMBED') else os.path.basename(src)
    util.write_text(os.path.join(OUT, 'runtime', 'ABOUT.txt'),
                    f'Python {ver} (embeddable package, PSF licence, https://www.python.org) is bundled so Job Agent runs without installing anything.\r\n')


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    if os.path.exists(ZIP):
        os.remove(ZIP)
    os.makedirs(OUT, exist_ok=True)
    for rel in INCLUDE:
        copy(rel)
    os.makedirs(os.path.join(OUT, 'jobs', 'inbox'), exist_ok=True)
    add_runtime()
    shutil.copy2(os.path.join(ROOT, 'tools', 'HOW TO USE.txt'), os.path.join(OUT, 'HOW TO USE.txt'))
    # Safety check: refuse to build if any of the current user's personal details ended up in the package.
    secrets = []
    try:
        p = util.json_loads(util.read_text(os.path.join(ROOT, 'profile.json')))
        c = p.get('contact') or {}
        secrets += [c.get('name'), c.get('email'), c.get('phone'), c.get('linkedin'), c.get('github'), (p.get('resumeFile') or {}).get('name')]
        if c.get('phone'):
            secrets.append(re.sub(r'\D', '', c['phone'])[-10:])
    except Exception:
        pass  # no profile on this machine
    needles = [str(s).lower() for s in secrets if s and len(str(s).strip()) >= 5]
    forbidden_files = ['profile.json', 'tracker.csv', 'feed.json', 'notify.json', 'alerts.json', 'prepared.json', 'followups.json', 'auth.json']
    problems = []
    runtime_dir = os.path.join(OUT, 'runtime') + os.sep
    for f in walk(OUT):
        rel = os.path.relpath(f, OUT)
        if os.path.basename(f) in forbidden_files or re.match(r'^(resume|output)[\\/]', rel) or re.match(r'^jobs[\\/]processed', rel):
            problems.append(f'personal file included: {rel}')
        if f.startswith(runtime_dir):
            continue  # the official Python runtime, not our files
        text = util.read_bytes(f).decode('utf-8', errors='ignore').lower()
        for n in needles:
            if n in text:
                problems.append(f'"{n}" found in {rel}')
    if problems:
        shutil.rmtree(OUT, ignore_errors=True)
        print('STOPPED: personal data would have been shared:\n - ' + '\n - '.join(problems), file=sys.stderr)
        sys.exit(1)
    # The zip holds the JobAgent folder itself, like Windows "Send to > Compressed folder".
    with zipfile.ZipFile(ZIP, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in walk(OUT):
            z.write(f, os.path.join('JobAgent', os.path.relpath(f, OUT)))
    files = len(walk(OUT))
    mb = os.path.getsize(ZIP) / 1048576
    print(f'Built {ZIP}\n  {files} files, {mb:.1f} MB. Checked: no personal data inside.')


if __name__ == '__main__':
    main()
