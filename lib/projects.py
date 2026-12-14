"""Reads the PROJECTS section of your uploaded resume (profile.resumeText), so a tailored resume can add the projects
that fit a job. Everything returned is your own wording from your own resume; nothing is written for you.

parseProjects(text) -> [{'name': 'Amazon Web Application - End-to-End Testing', 'note': 'Freelance QA Project',
                         'bullets': ['Designed test scenarios for ...', ...]}, ...]
No PROJECTS heading, or an empty section: an empty list (the resume is then built exactly as before)."""
import re

from .resumeparse import splitSections, stripBullet, BULLET_RE

MAX_TITLE = 90      # a project title is a short line
MIN_BULLET = 20     # shorter fragments are not points

_RE_ALNUM = re.compile(r'[A-Za-z0-9]')
_RE_LOWER_START = re.compile(r'^[a-z(&,;]')
_RE_DONE = re.compile(r'[.!?]["\')]?$')
_RE_WS = re.compile(r'\s+')


def _clean(s):
    s = _RE_WS.sub(' ', s or '').strip()
    return s[:1].upper() + s[1:]


def parseProjects(text):
    if not isinstance(text, str) or not text.strip():
        return []
    lines = splitSections(text.replace('\r\n', '\n').replace('\r', '\n')).get('projects') or []
    projects = []
    cur = None
    marker = False
    for l in lines:
        # A lone bullet symbol (PDF exports put it on its own line): the next line is the point itself.
        if not _RE_ALNUM.search(l):
            marker = True
            continue
        bulleted = marker or bool(BULLET_RE.search(l))
        marker = False
        # "| Freelance QA Project": a short note under the project title.
        if l.startswith('|'):
            if cur is not None and not cur['bullets'] and not cur['note']:
                cur['note'] = _clean(l.lstrip('| '))
            continue
        last = cur['bullets'][-1] if cur is not None and cur['bullets'] else None
        title_like = len(l) <= MAX_TITLE and not _RE_DONE.search(l)
        if last is not None and not bulleted and (_RE_LOWER_START.search(l) or not _RE_DONE.search(last)):
            cur['bullets'][-1] = f'{last} {l}'          # a wrapped line continues the point above
        elif not bulleted and title_like and (cur is None or cur['bullets'] or cur['note']):
            cur = {'name': _clean(l), 'note': '', 'bullets': []}   # a new project title
            projects.append(cur)
        elif not bulleted and title_like and cur is not None:
            cur['note'] = _clean(l)                     # a second short line under the title is its note
        else:
            if cur is None:                             # points before any title: one unnamed project
                cur = {'name': 'Project', 'note': '', 'bullets': []}
                projects.append(cur)
            cur['bullets'].append(stripBullet(l) if bulleted else l)
    out = []
    for p in projects:
        bullets = [b for b in (_clean(b) for b in p['bullets']) if len(b) >= MIN_BULLET]
        if bullets:
            out.append({'name': p['name'], 'note': p['note'], 'bullets': bullets})
    return out
