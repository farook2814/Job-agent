"""Scores a job posting against your profile (skills, keywords, experience, location, salary)."""
import re

from . import util
from .skills import SKILLS, BY_KEY, _js_re, _js_trim, _js_len, _js_slice, _truthy, _js_join
from .parse import sentences, parseExperience, parseSalary
from . import locations as LOC
from . import fields as F

REQUIRED_RE = _js_re(r'\b(must|required|mandatory|strong|proficien\w*|hands[- ]on|minimum|essential|solid|expert\w*|proven|in-depth)\b', 'i')
OPTIONAL_RE = _js_re(r'(\bplus\b|advantage|preferred|nice[- ]to[- ]have|good[- ]to[- ]have|bonus|desirable|familiarity|exposure)', 'i')
ALTERNATIVE_RE = _js_re(r'\b(or|such as|at least one|any (one )?of|one of|similar|equivalent|e\.g)\b', 'i')

CREDIT = {'strong': 1, 'working': 0.6, 'none': 0}

INDIA_RE = _js_re(r'\b(india|chennai|bangalore|bengaluru|hyderabad|pune|mumbai|navi mumbai|noida|gurgaon|gurugram|delhi|ncr|kolkata|coimbatore|kochi|cochin|trivandrum|thiruvananthapuram|ahmedabad|madurai|trichy|mysore|mysuru|jaipur|chandigarh|indore|vizag|visakhapatnam)\b', 'i')
UAE_RE = _js_re(r'\b(uae|u\.a\.e|united arab emirates|dubai|abu dhabi|sharjah|ajman|ras al khaimah|fujairah|al ain)\b', 'i')
REMOTE_RE = _js_re(r'\b(remote|work from home|wfh)\b', 'i')
# Testing-tool titles ("Playwright Automation Engineer") are testing roles too.
QA_TITLE_RE = _js_re(r'\b(qa|q\.a|quality|test|tester|testing|sdet|qe|playwright|selenium|cypress|appium|testautomat\w*)\b', 'i')
SENIOR_RE = _js_re(r'\b(senior|sr\.?|lead|principal|staff|manager|architect|head|director)\b', 'i')
IMMEDIATE_RE = _js_re(r'(immediate (joiner|joining|start)|join immediately|immediate joiners?|notice period[^.]{0,30}\b(0|7|10|15) ?days|0\s*(-|to)\s*15 ?days|serving notice only)', 'i')

_RE_AUTOMATION = _js_re('automation', 'i')
_RE_TESTWORDS = _js_re(r'\b(test|testing|qa|quality)\b', 'i')
_RE_WS = _js_re(r'\s+')
_RE_WS_G = _js_re(r'\s+', 'g')
_RE_ESC = re.compile(r'[.*+?^${}()|[\]\\]')
_RE_PARENS = _js_re(r'\s*\(.*?\)\s*', 'g')
_RE_PAREN_GROUPS = _js_re(r'\(([^)]+)\)', 'g')


def _esc(s):
    """s.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&')"""
    return _RE_ESC.sub(lambda m: '\\' + m.group(0), s)


def _tpl(obj, key):
    """`${obj.key}` (a missing property prints 'undefined')."""
    if key not in obj:
        return 'undefined'
    v = obj[key]
    return v if isinstance(v, str) else util.js_str(v)


def _num(x):
    return util.js_num_out(x)


def levelOf(profile, key):
    v = profile['skills'].get(key)
    return v if _truthy(v) else 'none'


# Which skills does the JD ask for, and how important is each?
def analyzeSkills(job, profile):
    found = {}  # key -> { weight, altCovered }
    text = f"{_tpl(job, 'title')}\n{_tpl(job, 'description')}"
    for sent in sentences(text):
        keys = [s['key'] for s in SKILLS if any(p.search(sent) for p in s['patterns'])]
        if not keys:
            continue
        req = bool(REQUIRED_RE.search(sent))
        opt = not req and bool(OPTIONAL_RE.search(sent))
        weight = 2 if req else 0.5 if opt else 1

        # "Selenium, Playwright, or Cypress" -> knowing one tool in a family covers the others.
        covered = set()
        if ALTERNATIVE_RE.search(sent):
            families = {}
            for k in keys:
                fam = BY_KEY[k].get('alt')
                if fam:
                    families.setdefault(fam, []).append(k)
            for ks in families.values():
                if len(ks) > 1 and any(levelOf(profile, k) != 'none' for k in ks):
                    covered.update(ks)
        for k in keys:
            prev = found.get(k)
            if not prev:
                found[k] = {'weight': weight, 'altCovered': k in covered}
            else:
                # Keep the highest importance; only stay "covered" if every mention was an alternative.
                if weight > prev['weight']:
                    prev['weight'] = weight
                prev['altCovered'] = prev['altCovered'] and k in covered

    items = []
    for key, f in found.items():
        level = levelOf(profile, key)
        credit = CREDIT.get(level, 0) if isinstance(level, str) else 0
        if level == 'none' and f['altCovered']:
            credit = 0.5
        items.append({'key': key, 'label': BY_KEY[key]['label'], 'group': BY_KEY[key]['group'], 'weight': f['weight'],
                      'level': level, 'altCovered': f['altCovered'], 'credit': credit})
    items.sort(key=lambda i: (-i['weight'], -i['credit']))

    totalW = 0
    for i in items:
        totalW = totalW + i['weight']
    gotW = 0
    for i in items:
        gotW = gotW + i['weight'] * i['credit']
    score = util.js_round((gotW / totalW) * 100) if totalW else 50

    return {
        'items': items,
        'score': score,
        'strong': [i for i in items if i['level'] == 'strong'],
        'working': [i for i in items if i['level'] == 'working'],
        'missingMust': [i for i in items if i['level'] == 'none' and not i['altCovered'] and i['weight'] >= 2],
        'missingOther': [i for i in items if i['level'] == 'none' and (i['altCovered'] or i['weight'] < 2)],
    }


def _ge_js(a, b):
    """a >= b where b may be a missing property (undefined -> false) or null (-> 0)."""
    if b is _MISSING:
        return False
    if b is None:
        b = 0
    return a >= b


_MISSING = object()


def scoreJob(job, profile):
    flags = []
    reasons = []  # hard exclusions
    years = profile.get('experienceYears') if _truthy(profile.get('experienceYears')) else 2

    # ---- Role relevance
    # Based on YOUR target roles and career field (from your resume), not a fixed job type.
    role = 100
    targets = (profile.get('targetRoles') or [])[:6]
    qa = F.isQaProfile(profile)
    title = job['title']
    desc = job['description']
    if F.titleRelevant(title, profile):
        # QA profiles: "automation" alone can be industrial/RPA automation rather than software testing.
        if qa and not QA_TITLE_RE.search(title) and _RE_AUTOMATION.search(title) and not _RE_TESTWORDS.search(desc):
            reasons.append('Not a software testing role (industrial/RPA automation)')
    elif any(_js_re('\\b' + _esc(_RE_WS.split(r)[0]), 'i').search(_js_slice(desc, 0, 800)) for r in targets):
        role = 60
        flags.append(f'Title "{title}" isn\'t one of your target roles - check the duties match what you do')
    else:
        reasons.append(f"Unrelated to your target roles ({_js_join(targets[:3], ', ') or 'set them on the Profile tab'})")

    # ---- Seniority (only matters early in your career)
    if years >= 5:
        pass  # experienced: senior titles are fine
    elif SENIOR_RE.search(title):
        role -= 40
        flags.append(f'Seniority in title ("{SENIOR_RE.search(title).group(0)}") - usually expects 4+ years')
    elif SENIOR_RE.search(_js_slice(desc, 0, 400)):
        role -= 20
        flags.append('JD intro mentions a senior/lead level')

    # ---- Experience
    exp = parseExperience(job.get('experience'), desc)
    exp_score = 70
    ys = util.js_str(years)
    if exp:
        et = util.js_str(exp['text'])
        if exp['min'] >= 5:
            reasons.append(f'Requires {et} (5+ years)')
        elif exp['min'] >= 4:
            exp_score = 30
            flags.append(f'Requires {et} - you have ~{ys}. Stretch.')
        elif exp['min'] > years + 0.5:
            exp_score = 70
            flags.append(f'Asks for {et} - slightly above your ~{ys} years')
        elif exp['max'] is not None and exp['max'] < 1:
            exp_score = 40
            flags.append('Fresher-level role - likely below your salary target')
        else:
            exp_score = 100
    else:
        flags.append('Experience requirement not stated')

    # ---- Location
    loc_text = job['location'] if _truthy(job.get('location')) else _js_slice(desc, 0, 800)
    region = LOC.regionOfText(loc_text, 'Remote' if REMOTE_RE.search(loc_text) else '')
    if not region:
        region = 'India' if INDIA_RE.search(loc_text) else 'UAE' if UAE_RE.search(loc_text) else 'Other' if _truthy(job.get('location')) else 'Unknown'
    # Regions you chose in your profile (India, UAE, UK, Europe, Remote) all score fully.
    wanted = LOC.regionsOf(LOC.preferredLocations(profile))
    loc = 70 if region == 'Unknown' else 100 if (region in wanted or (region == 'Remote' and wanted)) else 30
    if loc == 30:
        flags.append(f"Location \"{_tpl(job, 'location')}\" is outside your preferred locations ({', '.join(wanted)})")
    home_city = _js_trim((util.js_str(profile['location']) if _truthy(profile.get('location')) else '').split(',')[0])
    if home_city and _js_re('\\b' + _esc(home_city) + '\\b', 'i').search(loc_text):
        flags.append(f'{home_city} - no relocation needed')
    if region == 'UAE':
        flags.append('UAE role - check visa sponsorship and whether they hire from abroad')
    if region == 'UK':
        flags.append('UK role - check the job offers Skilled Worker visa sponsorship if you need it')
    if region == 'Europe':
        flags.append('Europe role - check visa / work permit sponsorship (e.g. EU Blue Card) and any local-language requirement')

    # ---- Salary
    sal = parseSalary(job.get('salary'), desc)
    sal_score = 70
    if sal and sal['currency'] == 'INR':
        es = profile['expectedSalary']
        target = es.get('indiaMinLPA', _MISSING)
        if _ge_js(sal['max'], target):
            sal_score = 100
        else:
            sal_score = 30
            ts = 'undefined' if target is _MISSING else util.js_str(target)
            flags.append(f"Salary {util.js_str(sal['min'])}-{util.js_str(sal['max'])} LPA is below your {ts} LPA target")
    elif sal and sal['currency'] == 'AED':
        sal_score = 100 if sal['max'] >= 7000 else 50
        if sal['max'] < 7000:
            flags.append(f"AED {util.js_round(sal['max'])}/month is low for Dubai cost of living")

    # ---- Notice period
    notice_penalty = 0
    if IMMEDIATE_RE.search(desc):
        notice_penalty = 10
        flags.append(f"Prefers immediate joiners - your notice is {_tpl(profile, 'noticePeriod')}. Mention you can try for early release.")

    # ---- Skills
    skills = analyzeSkills(job, profile)
    must_penalty = min(30, len(skills['missingMust']) * 10)

    # ---- Your keywords (from your resume + any you added)
    keywords = analyzeKeywords(job, profile)
    # QA/tech profiles: skills 40% + keywords 10% (skills 50% without keywords).
    # Other fields: the built-in skill list is tech-focused, so your resume keywords carry the full 50%.
    kw_only = keywords['score'] is not None and (not qa or len(skills['items']) < 2)
    skill_part = keywords['score'] * 0.5 if kw_only \
        else skills['score'] * 0.5 if keywords['score'] is None else skills['score'] * 0.4 + keywords['score'] * 0.1

    total = max(0, min(100, util.js_round(
        skill_part + exp_score * 0.2 + max(0, role) * 0.1 + loc * 0.1 + sal_score * 0.1 - must_penalty - notice_penalty
    )))

    if reasons:
        verdict, status = 'Excluded', 'Excluded'
    elif total >= 75:
        verdict, status = 'Strong match - apply now', 'Ready'
    elif total >= 60:
        verdict, status = 'Good match - apply', 'Ready'
    elif total >= 45:
        verdict, status = 'Stretch - apply only with tailored resume', 'Ready'
    else:
        verdict, status = 'Low chance - skip', 'Skipped'

    return {
        'total': 0 if reasons else total,
        'verdict': verdict,
        'status': status,
        'reasons': reasons,
        'flags': flags,
        'region': region,
        'experience': exp,
        'salary': sal,
        'breakdown': {'kwOnly': kw_only, 'skills': skills['score'], 'keywords': keywords['score'], 'experience': exp_score,
                      'role': max(0, role), 'location': loc, 'salary': sal_score, 'mustPenalty': must_penalty,
                      'noticePenalty': notice_penalty},
        'skills': skills,
        'keywords': keywords,
    }


# ---------------------------------------------------------------- keywords
_kw_cache = {}


def keywordRegexes(kw):
    if kw in _kw_cache:
        return _kw_cache[kw]

    def esc(s):
        return _RE_WS_G.sub(lambda m: '\\s+', _esc(s))

    # "Mobile Application Testing (Android)" also matches "Mobile Application Testing" and "Android".
    forms = [kw, _js_trim(_RE_PARENS.sub(' ', kw))] + [_js_slice(m.group(0), 1, _js_len(m.group(0)) - 1) for m in _RE_PAREN_GROUPS.finditer(kw)]
    forms = [f for f in (_js_trim(s) for s in forms) if _js_len(f) >= 2]
    res = [_js_re(f'(?<![A-Za-z0-9]){esc(f)}(?![A-Za-z0-9])', 'i') for f in dict.fromkeys(forms)]
    _kw_cache[kw] = res
    return res


def analyzeKeywords(job, profile):
    lst = list(dict.fromkeys(x for x in (_js_trim(k if isinstance(k, str) else util.js_str(k)) for k in (profile.get('keywords') or [])) if x))
    if not lst:
        return {'matched': [], 'total': 0, 'score': None}
    text = f"{_tpl(job, 'title') if _truthy(job.get('title')) else ''}\n{_tpl(job, 'description') if _truthy(job.get('description')) else ''}"
    matched = [k for k in lst if any(r.search(text) for r in keywordRegexes(k))]
    # 6 matching keywords = full marks; a short JD can't mention everything on a resume.
    return {'matched': matched, 'total': len(lst), 'score': min(100, util.js_round((len(matched) / min(6, len(lst))) * 100))}


# Quick "how well does my resume fit this posting" used on the home page (skills + keywords only).
def quickMatch(job, profile):
    desc = util.js_str(job['description']) if _truthy(job.get('description')) else ''
    skills = analyzeSkills(job, profile)
    kw = analyzeKeywords(job, profile)
    if not skills['items'] and not kw['matched']:
        # Nothing in common. For a long posting that's a real "low match"; for a short card we can't tell.
        return {'pct': 10, 'thin': False, 'have': [], 'keywords': [], 'missing': []} \
            if _js_len(desc) >= 300 and len(profile.get('keywords') or []) else None
    qa = F.isQaProfile(profile)
    raw = kw['score'] if (kw['score'] is not None and (not qa or not skills['items'])) \
        else skills['score'] if kw['score'] is None else skills['score'] * 0.8 + kw['score'] * 0.2
    # Little evidence (1-3 skills/keywords in the posting) = less certain: pull the % towards 50.
    evidence = min(1, (len(skills['items']) + len(kw['matched'])) / 4)
    pct = util.js_round(50 + (raw - 50) * evidence)
    return {
        'pct': pct,
        'thin': _js_len(desc) < 300,  # short card text (Indeed / Naukri): rough estimate
        # Non-QA profiles: explain the match with your own resume keywords (the built-in list is testing-focused).
        'have': [s['label'] for s in skills['strong'] + skills['working']][:8] if qa else kw['matched'][:8],
        'keywords': kw['matched'][:8] if qa else [],
        'missing': [s['label'] for s in skills['missingMust']][:5],
    }


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# "Apply now" pick: posted in the last 12 hours, resume match 60% or more, and experience close to yours
# (asks for at most 1 year more than you have, or doesn't say). Recruiters look hardest at the first applicants.
TOP_PICK = {'maxAgeHours': 12, 'minMatch': 60}


def topPick(job, match, profile):
    if _is_num(match):
        pct = match
    elif isinstance(match, dict) and _truthy(match) and _is_num(match.get('pct')):
        pct = match['pct']
    else:
        pct = None
    ref = job.get('postedAt') if _truthy(job.get('postedAt')) else job.get('firstSeen')
    age_hours = None
    if _truthy(ref):
        t = util.parse_date_ms(ref)
        # An unparseable date gives NaN in JavaScript (JSON null, never "fresh").
        if t is not None:
            age_hours = max(0, (util.now_ms() - t) / 3600e3)
    yv = util.js_number(profile.get('experienceYears')) if _truthy(profile) else 0
    years = yv if _truthy(yv) else 2
    exp_min = job.get('expMin')
    exp_fits = exp_min is None or exp_min <= years + 1
    fresh = age_hours is not None and age_hours <= TOP_PICK['maxAgeHours']
    out_age = None if age_hours is None else _num(util.js_round(age_hours * 10) / 10)
    return {'ageHours': out_age, 'expFits': exp_fits,
            'topPick': fresh and pct is not None and pct >= TOP_PICK['minMatch'] and exp_fits}
