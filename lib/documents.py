"""Builds the tailored resume, application email and match analysis for one job.
Rule: content comes ONLY from profile.json. JD keywords the user lacks are
reported as gaps, never inserted into the resume."""
import functools
import re

from . import util
from . import fields as F
from .skills import SKILLS, BY_KEY, GAP_ADVICE, _js_re, _js_trim, _js_slice, _truthy, _js_join
from .util import escapeHtml
from .projects import parseProjects
from .resumeparse import detectSkills

GROUP_ORDER = ['Automation', 'Programming', 'API', 'Testing', 'Domain', 'Process', 'Tools', 'DevOps', 'Certification']
GROUP_TITLE = {
    'Automation': 'Test Automation', 'Programming': 'Programming', 'API': 'API Testing', 'Testing': 'Testing Types',
    'Domain': 'Domain', 'Process': 'Process', 'Tools': 'Tools', 'DevOps': 'CI/CD', 'Certification': 'Certifications',
}

_NOT_LISTED = ['devices', 'web', 'manual']


def _tpl(obj, key):
    """`${obj.key}` in a template literal: missing -> 'undefined', null -> 'null'."""
    if not isinstance(obj, dict) or key not in obj:
        return 'undefined'
    return util.js_str(obj[key])


def _or(*vals):
    """a || b || c"""
    for v in vals[:-1]:
        if _truthy(v):
            return v
    return vals[-1]


def _first(arr):
    """(arr || [])[0]"""
    arr = arr if _truthy(arr) else []
    return arr[0] if len(arr) else None


def _index_of(arr, x):
    try:
        return arr.index(x)
    except ValueError:
        return -1


def _sign(x):
    return (x > 0) - (x < 0)


def _matched_kws(analysis):
    """(analysis.keywords && analysis.keywords.matched) || []"""
    k = analysis.get('keywords')
    m = k.get('matched') if _truthy(k) else k
    return m if _truthy(m) else []


def jdWeightMap(analysis):
    return {i['key']: i['weight'] for i in analysis['skills']['items']}


def skillLabel(key, level):
    return f"{BY_KEY[key]['label']} (working knowledge)" if level == 'working' else BY_KEY[key]['label']


# Skills the user actually has, ordered so JD-relevant ones come first.
def rankedOwnSkills(profile, analysis):
    w = jdWeightMap(analysis)
    ps = profile['skills']
    own = [s for s in SKILLS if ps.get(s['key']) in ('strong', 'working')]
    own = [{**s, 'level': ps.get(s['key']), 'jd': _or(w.get(s['key']), 0), 'idx': idx} for idx, s in enumerate(own)]

    def cmp(a, b):
        return (b['jd'] - a['jd']) \
            or ((-1 if a['level'] == 'strong' else 1) - (-1 if b['level'] == 'strong' else 1)) \
            or (a['idx'] - b['idx'])
    return sorted(own, key=functools.cmp_to_key(lambda a, b: _sign(cmp(a, b))))


# Your keywords, the ones this job mentions first (used when the built-in tech skill list doesn't fit your field).
def jdKeywordsFirst(profile, analysis):
    jd = {k.lower() for k in _matched_kws(analysis)}
    kws = list(profile.get('keywords') or [])
    return sorted(kws, key=lambda k: 0 if util.js_str(k).lower() in jd else 1)


_RE_LABEL_TAIL = _js_re(r'\s*\/.*$')


# " in manual and automation testing" for QA, " in administration and teaching" etc. for other fields.
def area(profile):
    if F.isQaProfile(profile):
        return ' in manual and automation testing'
    labels = [_js_trim(_RE_LABEL_TAIL.sub('', l, count=1)).lower() for l in F.fieldLabels(profile)]
    return f' in {joinList(labels[0:2])}' if len(labels) else ''


def headlineArea(profile):
    if F.isQaProfile(profile):
        return 'Manual & Automation Testing'
    return _js_join(F.fieldLabels(profile)[0:2], ' | ')


_RE_BRACKETS = _js_re(r'\(.*?\)|\[.*?\]', 'g')
_RE_REQ = _js_re(r'\b(req|job|id|ref)[\s_#:-]*\d+\b', 'gi')
_RE_DASH_TAIL = _js_re(r'\s[-–—|]\s.*$')
_RE_WS = _js_re(r'\s+', 'g')


# "QA Automation Engineer (Playwright, TypeScript, and Postman) REQ_135" -> "QA Automation Engineer"
def cleanJobTitle(t):
    s = util.js_str(t) if _truthy(t) else ''
    s = _RE_BRACKETS.sub(' ', s)
    s = _RE_REQ.sub(' ', s)
    s = _RE_DASH_TAIL.sub('', s, count=1)
    s = _RE_WS.sub(' ', s)
    return _js_slice(_js_trim(s), 0, 70)


_RE_WORDS = _js_re(r'[a-z0-9+#]+', 'g')


# Skills you have that this job asks for (JD-weighted, Strong before Working), then your resume keywords it mentions.
def matchedForJob(own, analysis):
    skills = [skillLabel(s['key'], s['level']) for s in own if s['jd'] > 0 and s['key'] not in _NOT_LISTED][0:10]

    # A keyword is skipped when every word of it is already in a listed item ("Regression" in "Regression testing").
    def wordsOf(x):
        return _RE_WORDS.findall(util.js_str(x).lower())
    have = [wordsOf(s) for s in skills]
    kws = []
    for k in _matched_kws(analysis):
        w = wordsOf(k)
        if not len(w) or any(all(x in h for x in w) for h in have):
            continue
        have.append(w)
        kws.append(k)
    return (skills + kws)[0:14]


_RE_WORKING = _js_re(r'\(working knowledge\)')


def buildSummary(profile, job, analysis, matched=None, target=''):
    matched = [] if matched is None else matched
    own = [s for s in rankedOwnSkills(profile, analysis) if s['level'] == 'strong' and s['key'] not in ['devices', 'manual', 'web']]
    top = [phrase(s['label']) for s in own[0:5]]
    working = [s['label'] for s in analysis['skills']['working'] if s['key'] in ['javascript', 'typescript']]
    # Every part is optional, so a partly filled profile still reads naturally.
    role = _or(profile.get('currentRole'), _first(profile.get('targetRoles')), 'Professional')
    # Non-QA fields: the built-in skill list is testing-focused, so name your own resume skills instead.
    if not F.isQaProfile(profile):
        top[:] = jdKeywordsFirst(profile, analysis)[0:5]
    elif not len(top):
        top.extend(jdKeywordsFirst(profile, analysis)[0:5])
    cc = profile.get('currentCompany')
    txt = f"{util.js_str(role)}{(' at ' + util.js_str(cc)) if _truthy(cc) else ''}"
    et = profile.get('experienceText')
    txt += f' with {util.js_str(et)} of experience{area(profile)}' if _truthy(et) else f' experienced{area(profile)}'
    txt += '. '
    if len(top):
        txt += f'Hands-on with {joinList(top)}'
        txt += f', with working knowledge of {joinList(working)}. ' if len(working) else '. '
    # Names the job and the strengths it asks for (only ones you have), so the summary reads as written for this role.
    asks = [m for m in matched if not _RE_WORKING.search(util.js_str(m))][0:4]
    if target and len(asks):
        txt += f'Seeking the {target} role, where {joinList(asks)} are central.'
    elif target:
        txt += f'Seeking the {target} role.'
    return _js_trim(txt)


_RE_PHRASE = _js_re(r'^(Bug|Manual|Functional|Regression|Smoke|End|Test|Web|Mobile|Automation|Consumer|Cross|Performance|Security|Integration)\b')


# Lower-case generic labels when used mid-sentence ("bug reporting", but keep "Playwright", "SQL").
def phrase(label):
    return _RE_PHRASE.sub(lambda m: m.group(0).lower(), label, count=1)


def joinList(arr):
    if len(arr) <= 1:
        return _js_join(arr, '')
    return f"{_js_join(arr[0:-1], ', ')} and {util.js_str(arr[-1])}"


# Words the job description uses (title + description), for matching your bullets to what this employer wrote.
JD_STOP = set('the and for with you your our are will this that from have has can who what their they them about into over under such not but all any more most other than then also etc per via using use used work working team teams role roles job jobs years year experience required requirements preferred responsibilities responsible ability able strong good excellent knowledge skills skill including include must should would could may might new well within across both each one two three least plus based part full time company candidate candidates looking join help ensure build make like great need needs'.split())
_RE_TERM = _js_re(r'[a-z][a-z0-9+#.]{2,}', 'g')
_RE_TRAIL_DOTS = _js_re(r'\.+$')


def jdTerms(job):
    t1 = util.js_str(job.get('title')) if _truthy(job.get('title')) else ''
    d = util.js_str(job.get('description')) if _truthy(job.get('description')) else ''
    text = f'{t1} {t1} {d}'.lower()
    counts = {}
    for w in _RE_TERM.findall(text):
        t = _RE_TRAIL_DOTS.sub('', w, count=1)
        if len(t) < 3 or t in JD_STOP:
            continue
        counts[t] = counts.get(t, 0) + 1
    return counts


def bulletOverlap(text, terms):
    if not terms:
        return 0
    seen = set()
    for w in _RE_TERM.findall(util.js_str(text).lower()):
        t = _RE_TRAIL_DOTS.sub('', w, count=1)
        if t in terms:
            seen.add(t)
    return len(seen)


def rankedBullets(exp, analysis, job):
    w = jdWeightMap(analysis)
    terms = jdTerms(job) if _truthy(job) else None
    items = []
    for i, b in enumerate(exp['bullets']):
        s = 0
        for t in (b.get('tags') or []):
            s = s + _or(w.get(t), 0)
        items.append({**b, 'rel': s + 0.6 * min(8, bulletOverlap(b.get('text'), terms)), 'i': i})

    def cmp(a, b):
        return (b['rel'] - a['rel']) or (a['i'] - b['i'])
    return [b.get('text') for b in sorted(items, key=functools.cmp_to_key(lambda a, b: _sign(cmp(a, b))))]


# ---- Extra tailoring: projects from your own resume that fit THIS job.
# Your uploaded resume can hold more than the profile keeps (a PROJECTS section, for example). For each job the projects
# whose points match the job description best are added as a "Projects" section, most relevant first. Only your own
# words from your own resume: nothing is written for you, so the rule above still holds.
MAX_PROJECTS = 2
MAX_PROJECT_BULLETS = 4
_RE_NORM = re.compile(r'[^a-z0-9]+')


def _norm(s):
    return _RE_NORM.sub(' ', util.js_str(s).lower()).strip()


def projectsForJob(profile, job, analysis):
    if _truthy(job.get('general')):
        return []
    try:
        found = parseProjects(profile.get('resumeText'))
    except Exception:
        return []  # an odd resume text must never break building the resume
    if not found:
        return []
    w = jdWeightMap(analysis)
    terms = jdTerms(job)
    # A point that is already on the resume (an experience point or an achievement) is not repeated.
    shown = {_norm(b.get('text')) for e in (profile.get('experience') or []) for b in (e.get('bullets') or [])}
    shown |= {_norm(a) for a in (profile.get('achievements') or [])}
    out = []
    for idx, p in enumerate(found):
        pts = []
        for i, text in enumerate(p['bullets']):
            if _norm(text) in shown:
                continue
            rel = sum(w.get(s['key'], 0) for s in detectSkills(text)) + 0.6 * min(8, bulletOverlap(text, terms))
            pts.append({'text': text, 'rel': rel, 'i': i})
        if not pts:
            continue
        pts.sort(key=lambda x: (-x['rel'], x['i']))
        score = sum(x['rel'] for x in pts[0:3])
        if score > 0:  # a project that has nothing to do with this job is left out
            out.append({'score': score, 'idx': idx, 'heading': p['name'], 'sub': p['note'],
                        'bullets': [x['text'] for x in pts[0:MAX_PROJECT_BULLETS]]})
    out.sort(key=lambda x: (-x['score'], x['idx']))
    return [{'heading': x['heading'], 'sub': x['sub'], 'bullets': x['bullets']} for x in out[0:MAX_PROJECTS]]


def buildResumeModel(profile, job, analysis):
    own = rankedOwnSkills(profile, analysis)
    groups = {}
    for s in own:
        groups.setdefault(s['group'], []).append(skillLabel(s['key'], s['level']))

    # Order groups by how much the JD cares about them.
    def groupWeight(g):
        t = 0
        for s in own:
            if s['group'] == g:
                t = t + s['jd']
        return t

    def gcmp(a, b):
        return (groupWeight(b) - groupWeight(a)) or (_index_of(GROUP_ORDER, a) - _index_of(GROUP_ORDER, b))
    skillGroups = [{'title': GROUP_TITLE.get(g) or g, 'items': groups[g]}
                   for g in sorted(groups.keys(), key=functools.cmp_to_key(lambda a, b: _sign(gcmp(a, b))))]

    # Non-QA fields: drop the testing-specific groups; your resume's own skills (keywords) lead instead.
    qaProfile = F.isQaProfile(profile)
    if not qaProfile:
        testing = ['Test Automation', 'API Testing', 'Testing Types', 'Process', 'Domain']
        skillGroups = [g for g in skillGroups if g['title'] not in testing]
    # Your own keywords that aren't already listed above; ones this job mentions come first.
    listed = _js_join([x for g in skillGroups for x in g['items']], ' | ').lower()
    jdKw = {k.lower() for k in _matched_kws(analysis)}
    extra = [k for k in (profile.get('keywords') or []) if _truthy(k) and util.js_str(k).lower() not in listed]
    extra = sorted(extra, key=lambda k: 0 if k.lower() in jdKw else 1)[0:20]
    if len(extra):
        if qaProfile:
            skillGroups.append({'title': 'Other Skills', 'items': extra})
        else:
            skillGroups.insert(0, {'title': 'Key Skills', 'items': extra})

    # First group: what THIS job asks for that you have (your Strong/Working skills and resume keywords it mentions).
    # ATS and recruiters see the match straight away. Nothing is added that isn't already in your profile.
    matched = matchedForJob(own, analysis)
    if len(matched) and not _truthy(job.get('general')):
        skillGroups.insert(0, {'title': 'Matched to This Role', 'items': matched})

    c = profile['contact']
    target = '' if _truthy(job.get('general')) else cleanJobTitle(job.get('title'))
    m = {}
    if 'name' in c:
        m['name'] = c['name']
    m['headline'] = _js_join([x for x in [_or(profile.get('currentRole'), _first(profile.get('targetRoles'))),
                                         profile.get('experienceText'), headlineArea(profile)] if _truthy(x)], ' | ')
    m['target'] = f'Target role: {target}' if target else ''
    m['contact'] = [x for x in [profile.get('location'), c.get('phone'), c.get('email'), c.get('linkedin'), c.get('github')] if _truthy(x)]
    m['summary'] = buildSummary(profile, job, analysis, matched, target)
    m['skillGroups'] = skillGroups
    experience = []
    for e in profile['experience']:
        start = e.get('start')
        experience.append({
            'heading': _or(_js_join([x for x in [e.get('role'), e.get('company')] if _truthy(x)], ' - '), 'Experience'),
            'sub': _js_join([x for x in [e.get('location'), f"{util.js_str(start)} - {util.js_str(_or(e.get('end'), 'Present'))}" if _truthy(start) else '']
                             if _truthy(x)], ' | '),
            'bullets': rankedBullets(e, analysis, job),
        })
    m['experience'] = experience
    m['achievements'] = _or(profile.get('achievements'), [])
    m['education'] = [_js_join([x for x in [e.get('degree'), e.get('institution'), e.get('year')] if _truthy(x)], ' - ')
                      for e in _or(profile.get('education'), [])]
    m['certifications'] = _or(profile.get('certifications'), [])
    np = profile.get('noticePeriod')
    regions = _or(profile.get('preferredRegions'), [])
    m['extra'] = _js_join([x for x in [_truthy(np) and f'Notice period: {util.js_str(np)}',
                                       len(regions) and f"Open to: {_js_join(profile['preferredRegions'], ', ')}"] if _truthy(x)], ' | ')
    m['projects'] = projectsForJob(profile, job, analysis)
    return m


def renderResumeText(m):
    L = []
    L += [m['name'].upper(), m['headline']]
    if m['target']:
        L.append(m['target'])
    L += [_js_join(m['contact'], ' | '), '']
    L += ['PROFESSIONAL SUMMARY', m['summary'], '']
    L.append('SKILLS')
    for g in m['skillGroups']:
        L.append(f"{util.js_str(g['title'])}: {_js_join(g['items'], ', ')}")
    L += ['', 'PROFESSIONAL EXPERIENCE']
    for e in m['experience']:
        L += [e['heading'], e['sub']]
        for b in e['bullets']:
            L.append(f'- {util.js_str(b)}')
        L.append('')
    if m.get('projects'):
        L.append('PROJECTS')
        for p in m['projects']:
            L.append(_js_join([x for x in [p['heading'], p['sub']] if x], ' | '))
            for b in p['bullets']:
                L.append(f'- {util.js_str(b)}')
            L.append('')
    L.append('ACHIEVEMENTS')
    for a in m['achievements']:
        L.append(f'- {util.js_str(a)}')
    if len(m['education']):
        L += ['', 'EDUCATION']
        for e in m['education']:
            L.append(f'- {util.js_str(e)}')
    if len(m['certifications']):
        L += ['', 'CERTIFICATIONS']
        for e in m['certifications']:
            L.append(f'- {util.js_str(e)}')
    L += ['', m['extra']]
    return _js_join(L, '\n') + '\n'


# Single-column, no tables/icons/columns: parses cleanly in ATS systems. Print to PDF from the browser.
def renderResumeHtml(m, job):
    e = escapeHtml

    def lst(arr):
        return f"<ul>{''.join(f'<li>{e(x)}</li>' for x in arr)}</ul>"
    nl = '\n'
    if _truthy(job.get('general')):
        tip = '<strong>General resume</strong> (not tailored to a specific job)'
    else:
        tip = f"Tailored for <strong>{e(job.get('title'))}</strong> at <strong>{e(job.get('company'))}</strong>"
    target = f'<p class="headline target">{e(m["target"])}</p>' if m['target'] else ''
    skills = nl.join(f"<p><strong>{e(g['title'])}:</strong> {', '.join(e(x) for x in g['items'])}</p>" for g in m['skillGroups'])
    exp = nl.join(f"<h3>{e(x['heading'])}</h3><p class=\"sub\">{e(x['sub'])}</p>{lst(x['bullets'])}" for x in m['experience'])
    proj = ''
    if m.get('projects'):
        parts = []
        for x in m['projects']:
            sub = '<p class="sub">' + e(x['sub']) + '</p>' if x['sub'] else ''
            parts.append('<h3>' + e(x['heading']) + '</h3>' + sub + lst(x['bullets']))
        proj = '<h2>Projects</h2>\n' + nl.join(parts) + '\n'
    edu = f"<h2>Education</h2>{lst(m['education'])}" if len(m['education']) else ''
    certs = f"<h2>Certifications</h2>{lst(m['certifications'])}" if len(m['certifications']) else ''
    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{e(m.get('name'))} - Resume - {e(job.get('company'))}</title>
<style>
  body {{ font-family: Calibri, Arial, sans-serif; font-size: 11pt; line-height: 1.35; color: #111; max-width: 780px; margin: 24px auto; padding: 0 24px; }}
  h1 {{ font-size: 20pt; margin: 0; }}
  .headline {{ font-weight: 600; margin: 2px 0; }}
  .headline.target {{ font-weight: 400; }}
  .contact {{ margin: 2px 0 10px; }}
  h2 {{ font-size: 12pt; text-transform: uppercase; border-bottom: 1px solid #333; margin: 14px 0 6px; padding-bottom: 2px; }}
  h3 {{ font-size: 11pt; margin: 6px 0 0; }}
  .sub {{ color: #333; margin: 0 0 4px; }}
  ul {{ margin: 4px 0 6px 18px; padding: 0; }}
  li {{ margin: 2px 0; }}
  p {{ margin: 4px 0; }}
  .tip {{ background: #fff7d6; border: 1px solid #e0c060; padding: 8px; font-family: Arial, sans-serif; font-size: 10pt; }}
  @media print {{ .tip {{ display: none; }} body {{ margin: 0 auto; }} @page {{ margin: 14mm; }} }}
</style></head>
<body>
<p class="tip">{tip}. The PDF version (the one to upload) is made for you: use "Download resume PDF" in Job Agent. This box doesn't appear in the PDF. Review every line before sending.</p>
<h1>{e(m.get('name'))}</h1>
<p class="headline">{e(m['headline'])}</p>
{target}
<p class="contact">{' | '.join(e(x) for x in m['contact'])}</p>
<h2>Professional Summary</h2>
<p>{e(m['summary'])}</p>
<h2>Skills</h2>
{skills}
<h2>Professional Experience</h2>
{exp}
{proj}<h2>Achievements</h2>
{lst(m['achievements'])}
{edu}
{certs}
<p>{e(m['extra'])}</p>
</body></html>
'''


_RE_GREET_SPLIT = _js_re(r'[-<(|,]')
_RE_PHONEISH = _js_re(r'^\+?\d')


def recruiterGreeting(recruiter):
    if not _truthy(recruiter):
        return 'Hiring Team'
    name = _js_trim(_RE_GREET_SPLIT.split(recruiter)[0])
    if not name or '@' in name or _RE_PHONEISH.search(name):
        return 'Hiring Team'
    return name


def buildEmail(profile, job, analysis):
    c = profile['contact']
    top = [phrase(s['label']) for s in rankedOwnSkills(profile, analysis)
           if s['level'] == 'strong' and s['jd'] > 0 and s['key'] not in _NOT_LISTED][0:5]
    # Only skills the user marked Strong are claimed. No fallback list, so nothing is invented.
    # The 2 experience points from your resume that fit this job best.
    exp0 = profile['experience'][0] if len(profile['experience']) and _truthy(profile['experience'][0]) else {'bullets': []}
    bullets = rankedBullets(exp0, analysis, job)[0:2]

    # Non-QA fields: use the resume keywords this job mentions (they're all from your own resume).
    if not F.isQaProfile(profile):
        top[:] = _matched_kws(analysis)[0:5]
    elif not len(top):
        top.extend(_matched_kws(analysis)[0:5])
    role = _or(profile.get('currentRole'), _first(profile.get('targetRoles')), 'Professional')
    cc = profile.get('currentCompany')
    at = f' at {util.js_str(cc)}' if _truthy(cc) else ''
    np = profile.get('noticePeriod')
    et = profile.get('experienceText')
    subjectBits = [x for x in [f'{util.js_str(role)}{at}', et, _truthy(np) and f'{util.js_str(np)} notice'] if _truthy(x)]
    subject = f"Application for {_tpl(job, 'title')} - {_js_join(subjectBits, ', ')}"
    highlightLines = [x for x in [len(top) and f'- Hands-on with {joinList(top)}'] + [f'- {util.js_str(b)}' for b in bullets] if _truthy(x)]
    loc = job.get('location')
    body = [
        f"Dear {util.js_str(recruiterGreeting(job.get('recruiter')))},",
        '',
        f"I'm writing to apply for the {_tpl(job, 'title')} role at {_tpl(job, 'company')}{(' (' + util.js_str(loc) + ')') if _truthy(loc) else ''}. "
        f"I'm currently a {util.js_str(role)}{at}{(' with ' + util.js_str(et) + ' of experience' + area(profile)) if _truthy(et) else ''}, and my skills match what this role needs.",
        *(['', 'Relevant highlights:', *highlightLines] if len(highlightLines) else []),
        '',
        f"{('My notice period is ' + util.js_str(np) + '. ') if _truthy(np) else ''}My resume is attached, and I'd welcome a short call to discuss how I can contribute to your team.",
        '',
        'Best regards,',
        c.get('name'),
        _js_join([x for x in [c.get('phone'), c.get('email')] if _truthy(x)], ' | '),
        _js_join([x for x in [c.get('linkedin'), c.get('github')] if _truthy(x)], ' | '),
    ]
    return f"Subject: {subject}\n\n{_js_join(body, chr(10))}\n"


def buildAnalysis(profile, job, a, id):
    s = a['skills']
    S = util.js_str

    def lab(x):
        return f"{S(x['label'])}{' (must-have)' if x['weight'] >= 2 else ' (nice-to-have)' if x['weight'] < 1 else ''}"
    L = []
    L += [f"# {S(id)} - {_tpl(job, 'title')} at {_tpl(job, 'company')}", '']
    L += [f"Match score: {_tpl(a, 'total')}/100 - {_tpl(a, 'verdict')}", '']
    if len(a['reasons']):
        L += ['Why excluded:', *[f'- {S(r)}' for r in a['reasons']], '']
    L += ['| Factor | Score |', '|---|---|']
    bd = a['breakdown']
    if _truthy(bd.get('kwOnly')):
        L.append(f"| Your skills & keywords (50%) | {_tpl(bd, 'keywords')} ({len(a['keywords']['matched'])} of {_tpl(a['keywords'], 'total')} found) |")
    elif bd.get('keywords') is None:
        L.append(f"| Skills match (50%) | {_tpl(bd, 'skills')} |")
    else:
        L.append(f"| Skills match (40%) | {_tpl(bd, 'skills')} |")
        L.append(f"| Your keywords (10%) | {_tpl(bd, 'keywords')} ({len(a['keywords']['matched'])} of {_tpl(a['keywords'], 'total')} found) |")
    L.append(f"| Experience fit (20%) | {_tpl(bd, 'experience')} |")
    L.append(f"| Role relevance (10%) | {_tpl(bd, 'role')} |")
    L.append(f"| Location (10%) | {_tpl(bd, 'location')} |")
    L.append(f"| Salary (10%) | {_tpl(bd, 'salary')} |")
    if _truthy(bd.get('mustPenalty')):
        L.append(f"| Missing must-haves | -{S(bd['mustPenalty'])} |")
    if _truthy(bd.get('noticePenalty')):
        L.append(f"| Notice period | -{S(bd['noticePenalty'])} |")
    L.append('')
    exp = a.get('experience')
    sal = a.get('salary')
    L += [f"Location: {S(job.get('location')) if _truthy(job.get('location')) else 'not stated'} ({_tpl(a, 'region')}) | "
          f"Experience asked: {_tpl(exp, 'text') if _truthy(exp) else 'not stated'} | Salary: {_tpl(sal, 'text') if _truthy(sal) else 'not stated'}", '']
    if len(a['flags']):
        L += ['## Flags', *[f'- {S(f)}' for f in a['flags']], '']

    if _truthy(a.get('keywords')) and len(a['keywords']['matched']):
        L += ['## Your keywords found in this job', _js_join(a['keywords']['matched'], ', '), '']
    L.append('## Skills you match')
    L.append('\n'.join(f'- {lab(x)}' for x in s['strong']) if len(s['strong']) else '- none detected')
    L.append('')
    if len(s['working']):
        L.append('## Working knowledge (be ready to explain your actual level)')
        L += [*[f'- {lab(x)}' for x in s['working']], '']
    L.append('## Missing keywords / skill gaps (NOT added to your resume)')
    if not len(s['missingMust']) and not len(s['missingOther']):
        L.append('- No gaps detected.')
    for x in s['missingMust']:
        L.append(f"- MUST-HAVE: {S(x['label'])} - {GAP_ADVICE.get(x['key']) or 'Learn the basics before claiming it.'}")
    for x in s['missingOther']:
        alt = _truthy(x.get('altCovered'))
        L.append(f"- {'Covered by an alternative you know' if alt else 'Nice-to-have'}: {S(x['label'])}{'' if alt else ' - ' + (GAP_ADVICE.get(x['key']) or '')}")
    L.append('')
    L += ['If any "missing" skill is actually something you have used, set it to "working" or "strong" in profile.json and run `py agent.py analyze --rebuild` to regenerate. Never add a skill you could not discuss in an interview.', '']

    L.append('## Recommended action')
    if a.get('status') == 'Excluded':
        L.append('- Skip. This role is outside your target criteria.')
    elif a.get('status') == 'Skipped':
        L.append('- Low shortlist chance. Spend your time on higher-ranked roles.')
    else:
        L.append('- Review resume.html, then save it as PDF.')
        L.append(f'- Run `py agent.py apply {S(id)}`. This opens the apply page and copies your email to the clipboard.')
        if _truthy(job.get('recruiter')):
            L.append(f"- Also message the recruiter directly: {S(job['recruiter'])}")
        else:
            L.append('- Find the recruiter or hiring manager on LinkedIn and send a short note with the email text.')
        if len(s['missingMust']):
            L.append('- Expect questions on the must-have gaps. Answer honestly and say what you are doing to learn them (see interview prep).')
    L += ['', f"Link: {S(job.get('link')) if _truthy(job.get('link')) else 'not provided'}"]
    return _js_join(L, '\n') + '\n'
