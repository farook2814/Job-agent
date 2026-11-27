"""After you apply: what the tailored resume puts first, short LinkedIn notes to reach a person (recruiter or a
referral), and follow-up reminders 5-7 days later. Everything is built from your own profile; nothing is sent
automatically. You copy a note and send it yourself."""
import json
import math
import os
import urllib.parse

from . import util
from .util import P
from .skills import _js_re, _js_trim, _js_len, _js_slice, _truthy, _js_join

FILE = os.path.join(P.root, 'followups.json')
FOLLOW_UP_DAYS = 5  # remind from day 5 (follow up within 5-7 days)
FOLLOW_UP_MAX_DAYS = 21  # after 3 weeks with no reply, stop reminding (move on to new applications)
NOTE_MAX = 200  # LinkedIn connection notes: 200 characters is safe on free accounts (300 on paid)

_RE_WS = _js_re(r'\s+')
_RE_WS_G = _js_re(r'\s+', 'g')
_RE_TAIL_WORD = _js_re(r'\s+\S*$')
_RE_NON_ALNUM = _js_re('[^a-z0-9]', 'g')
_RE_COMMA_AMP = _js_re('[,&]')
_RE_DASH_SEP = _js_re(r'\s+[–—-]\s+')
_RE_LEVEL_WORDS = _js_re(r'\b(senior|sr\.?|junior|jr\.?|associate|lead)\b', 'gi')
_RE_SPACE_PUNCT = _js_re(r'\s+([.,!)])', 'g')
_RE_FIELD = _js_re(r'\b(qa|quality|test\w*|sdet|bi|data|developer|engineer|analyst)\b', 'i')


def enc(s):
    """encodeURIComponent"""
    return urllib.parse.quote(s, safe="-_.!~*'()")


def _s(v):
    """String(v || '')"""
    if not _truthy(v):
        return ''
    return v if isinstance(v, str) else util.js_str(v)


def _t(v):
    """`${v}`"""
    return v if isinstance(v, str) else util.js_str(v)


def firstName(name):
    return _RE_WS.split(_js_trim(_s(name)))[0] or ''


def joinList(a):
    return _js_join(a, '') if len(a) <= 1 else f"{_js_join(a[:-1], ', ')} and {_t(a[-1])}"


def fit(s, max=NOTE_MAX):
    return s if _js_len(s) <= max else f"{_RE_TAIL_WORD.sub('', _js_slice(s, 0, max - 3), count=1)}..."


# What the tailored resume leads with for this job, and which job skills it does not claim.
# summary = core.summarize(scoreJob(...)).
def tailoring(summary):
    if not _truthy(summary):
        return {'first': [], 'notClaimed': []}
    seen = set()
    cand = [s.get('label') for s in (summary.get('matched') or []) if not _truthy(s.get('nice'))] \
        + [s.get('label') for s in (summary.get('working') or []) if not _truthy(s.get('nice'))] \
        + list(summary.get('keywordsMatched') or [])
    first = []
    for x in cand:
        k = _RE_NON_ALNUM.sub('', _t(x).lower())
        if not k or k in seen:
            continue
        seen.add(k)
        first.append(x)
    first = first[:8]
    not_claimed = [s.get('label') for s in list(summary.get('missingMust') or []) + list(summary.get('missingOther') or [])
                   if not _truthy(s.get('covered'))][:8]
    return {'first': first, 'notClaimed': not_claimed}


# Short notes you can paste into LinkedIn. Only skills you have (Strong/Working) are mentioned.
def notes(profile, rec, summary):
    company = rec.get('Company') if _truthy(rec.get('Company')) else 'your company'
    title = rec.get('Job Title') if _truthy(rec.get('Job Title')) else 'this role'
    me = profile.get('contact') if _truthy(profile.get('contact')) else {}
    # Your area of work, not a company's internal title: "Associate Quality Services – QA Automation" -> "QA Automation".
    if _truthy(profile.get('currentRole')):
        raw_role = profile['currentRole']
    else:
        tr = profile.get('targetRoles') if _truthy(profile.get('targetRoles')) else []
        raw_role = tr[0] if tr and _truthy(tr[0]) else ''
    area = _js_trim(_RE_WS_G.sub(' ', _RE_LEVEL_WORDS.sub('', _RE_DASH_SEP.split(_t(raw_role))[-1])))
    if _truthy(profile.get('experienceText')):
        years = profile['experienceText']
    else:
        years = f"{_t(profile['experienceYears'])} years" if _truthy(profile.get('experienceYears')) else ''
    # Short skill names only (long labels like "Test plans, scenarios & test cases" don't fit a note).
    all_skills = [s for s in tailoring(summary)['first'] if _js_len(s) <= 22 and not _RE_COMMA_AMP.search(s)]
    skills = all_skills[:3]
    name = firstName(me.get('name'))

    def tidy(s):
        return _js_trim(_RE_SPACE_PUNCT.sub(lambda m: m.group(1), _RE_WS_G.sub(' ', s)))

    # Longest version that fits, dropping detail step by step, so a note is never cut off mid-sentence.
    def best(build):
        for n in range(min(3, len(skills)), -1, -1):
            for with_years in (True, False):
                s = tidy(build(skills[:n], with_years))
                if _js_len(s) <= NOTE_MAX:
                    return s
        return fit(tidy(build([], False)))

    def intro(sk, with_years):
        exp = ' '.join(x for x in [_t(years) if (with_years and _truthy(years)) else '', f'in {area}' if area else ''] if x)
        parts = [f'I have {exp}' if exp else '',
                 f"{'working with' if exp else 'I work with'} {joinList(sk)}" if sk else '']
        return ', '.join(x for x in parts if x)

    def recruiter(sk, y):
        i = intro(sk, y)
        return f"Hi, I just applied for the {_t(title)} role at {_t(company)}.{f' {i}.' if i else ''} Happy to share more. Thanks! {name}"

    def referral(sk, y):
        i = intro(sk, y)
        return f"Hi, I'm applying for the {_t(title)} role at {_t(company)}.{f' {i}.' if i else ''} Could you refer me, or point me to the hiring manager? Thanks! {name}"

    recruiter_note = best(recruiter)
    referral_note = best(referral)
    app_date = rec.get('Application Date') if _truthy(rec.get('Application Date')) else 'recently'
    fits = f', and my experience with {joinList(all_skills[:4])} fits what the role needs' if all_skills else ''
    notice = f"My notice period is {_t(profile['noticePeriod'])}. " if _truthy(profile.get('noticePeriod')) else ''
    follow_up = _js_trim('\n'.join([
        f'Subject: Following up: {_t(title)} application',
        '',
        'Hi,',
        '',
        f"I applied for the {_t(title)} role at {_t(company)} on {_t(app_date)} and wanted to check on the status. I'm still very interested{fits}.",
        '',
        f'{notice}Happy to share anything else that helps.',
        '',
        'Best regards,',
        _t(me['name']) if _truthy(me.get('name')) else '',
        _js_join([x for x in [me.get('phone'), me.get('email')] if _truthy(x)], ' | '),
    ]))

    # LinkedIn people search: recruiters at the company, and people doing your kind of job there (for a referral).
    m = _RE_FIELD.search(title)
    field = m.group(0) if m else ''
    return {
        'recruiterNote': recruiter_note, 'referralNote': referral_note, 'followUp': follow_up, 'noteMax': NOTE_MAX,
        'findRecruiter': f"https://www.linkedin.com/search/results/people/?keywords={enc(f'{_t(company)} recruiter')}",
        'findReferral': f"https://www.linkedin.com/search/results/people/?keywords={enc(_js_trim(f'{_t(company)} {field}'))}",
    }


# ---------------------------------------------------------------- follow-ups (followups.json: { ID: { doneAt } })
def load():
    try:
        # json.loads (not util.json_loads): JSON.parse does not accept a BOM either.
        return json.loads(util.read_text(FILE))
    except Exception:
        return {}


def save(d):
    util.write_text(FILE, util.json_dumps(d, 2))


def daysSince(date, now=None):
    if now is None:
        now = util.now_ms()
    t = util.parse_date_ms(_js_slice(_s(date), 0, 10))
    return math.floor((now - t) / 86400e3) if t is not None else None


def _key(rec):
    """rec.ID used as an object key (a missing ID is the key 'undefined')."""
    return util.js_str(rec['ID']) if 'ID' in rec else 'undefined'


# { due, days, doneAt }: due = still "Applied", applied 5+ days ago and not followed up yet.
def followUpState(rec, store=None, now=None):
    if store is None:
        store = load()
    if now is None:
        now = util.now_ms()
    entry = store.get(_key(rec))
    done = entry.get('doneAt') if isinstance(entry, dict) else None
    days = daysSince(rec.get('Application Date'), now) if rec.get('Status') == 'Applied' else None
    return {'due': not _truthy(done) and days is not None and FOLLOW_UP_DAYS <= days <= FOLLOW_UP_MAX_DAYS,
            'days': days, 'doneAt': done if _truthy(done) else None}


def dueList(records, now=None):
    if now is None:
        now = util.now_ms()
    store = load()
    xs = [{'r': r, 's': followUpState(r, store, now)} for r in records]
    xs = [x for x in xs if x['s']['due']]
    xs.sort(key=lambda x: -x['s']['days'])
    out = []
    for x in xs:
        o = {}
        # undefined properties are left out of the JSON, as JSON.stringify does.
        for k, src in (('id', 'ID'), ('company', 'Company'), ('title', 'Job Title')):
            if src in x['r']:
                o[k] = x['r'][src]
        o['days'] = x['s']['days']
        out.append(o)
    return out


def markFollowedUp(id, done=True):
    d = load()
    k = id if isinstance(id, str) else util.js_str(id)
    if _truthy(done):
        d[k] = {'doneAt': util.iso_now()}
    else:
        d.pop(k, None)
    save(d)
    return {'id': id, 'doneAt': d[k]['doneAt'] if _truthy(done) else None}


_test = {'fit': fit, 'daysSince': daysSince}
