"""Skill taxonomy used to read job descriptions.
group = resume section; alt = family of interchangeable tools
(if a JD says "Selenium or Playwright", knowing one covers the family).

Also holds small JavaScript-compatibility helpers (_js_re, _js_trim, ...) shared by the ported
fields / locations / parse modules, so their regexes behave exactly like the JavaScript ones."""
import re

from . import util

# ---------------------------------------------------------------- JavaScript-compatibility helpers
# JavaScript's \s (and the characters trim() removes). Python's \s differs slightly (it also matches
# \x1c-\x1f and \x85, and not \ufeff), so patterns use this explicit class instead.
_JS_WS = '\t\n\x0b\x0c\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a' \
         '\u2028\u2029\u202f\u205f\u3000\ufeff'
_WS_CLS = '\\t\\n\\x0b\\x0c\\r \\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff'
_LT_CLS = '\\n\\r\\u2028\\u2029'  # line terminators: what JS '.' does not match, and where /m ^ $ match

_CANON_GROUPS = None


def _js_canon(ch):
    """Canonicalize() of a JavaScript /i regex without the u flag."""
    u = ch.upper()
    if len(u) != 1:
        return ch
    if ord(ch) >= 128 and ord(u) < 128:
        return ch
    return u


def _case_variants(ch):
    """All characters a JavaScript /i regex treats as equal to ch (used for non-ASCII letters)."""
    global _CANON_GROUPS
    if _CANON_GROUPS is None:
        groups = {}
        for cp in range(128, 0x10000):
            if 0xD800 <= cp <= 0xDFFF:
                continue
            c = chr(cp)
            groups.setdefault(_js_canon(c), []).append(c)
        _CANON_GROUPS = groups
    out = _CANON_GROUPS.get(_js_canon(ch), [])
    return out if ch in out else [ch] + out


def _cls_char(c):
    return '\\' + c if c in '\\]-^[&~|' else c


def _js_re(src, flags=''):
    """Compile a JavaScript regex source (as written between the slashes) to an equivalent Python pattern.
    Keeps JavaScript semantics: ASCII-only \\w \\d \\b and ASCII case folding for ASCII letters, JS \\s,
    '.' not matching line terminators, '$' only at the very end (or at line ends with m), [^] etc."""
    icase, multi, dotall = 'i' in flags, 'm' in flags, 's' in flags
    out = []
    i, n, in_cls = 0, len(src), False
    while i < n:
        c = src[i]
        if c == '\\':
            d = src[i + 1] if i + 1 < n else ''
            i += 2
            if d == 's':
                out.append(_WS_CLS if in_cls else '[' + _WS_CLS + ']')
            elif d == 'S':
                if in_cls:
                    raise ValueError('\\S inside a character class is not supported: ' + src)
                out.append('[^' + _WS_CLS + ']')
            elif d == 'b' and in_cls:
                out.append('\\x08')
            elif d == 'k' and i < n and src[i] == '<':
                j = src.index('>', i)
                out.append('(?P=' + src[i + 1:j] + ')')
                i = j + 1
            elif d in 'dDwWbBtnrfv0123456789xuc' or (not d.isalnum()):
                out.append('\\' + d if d != '/' else '/')
            else:
                out.append(d)  # identity escape (\e means 'e' in JavaScript without the u flag)
            continue
        if in_cls:
            if c == ']':
                in_cls = False
                out.append(']')
            elif icase and ord(c) >= 128 and len(_case_variants(c)) > 1:
                if src[i - 1] == '-' or (i + 1 < n and src[i + 1] == '-'):
                    raise ValueError('non-ASCII letter range is not supported: ' + src)
                out.append(''.join(_cls_char(x) for x in _case_variants(c)))
            elif c in '[&~|':
                out.append('\\' + c)
            else:
                out.append(c)
            i += 1
            continue
        if c == '[':
            if src.startswith('[^]', i):
                out.append('[\\s\\S]')
                i += 3
                continue
            if src.startswith('[]', i):
                out.append('(?!)')
                i += 2
                continue
            in_cls = True
            out.append('[')
            i += 1
            if i < n and src[i] == '^':
                out.append('^')
                i += 1
            continue
        if c == '.':
            out.append('[\\s\\S]' if dotall else '[^' + _LT_CLS + ']')
        elif c == '^':
            out.append('(?:\\A|(?<=[' + _LT_CLS + ']))' if multi else '^')
        elif c == '$':
            out.append('(?=[' + _LT_CLS + ']|\\Z)' if multi else '\\Z')
        elif c == '(' and src.startswith('(?<', i) and i + 3 < n and src[i + 3] not in '=!':
            out.append('(?P<')
            i += 3
            continue
        elif icase and ord(c) >= 128 and len(_case_variants(c)) > 1:
            out.append('[' + ''.join(_cls_char(x) for x in _case_variants(c)) + ']')
        else:
            out.append(c)
        i += 1
    return re.compile(''.join(out), re.ASCII | (re.I if icase else 0))


def _js_trim(s):
    """String.prototype.trim()"""
    return s.strip(_JS_WS)


def _js_len(s):
    """String length in UTF-16 code units, like JavaScript's .length."""
    return len(s) + sum(1 for ch in s if ord(ch) > 0xFFFF)


def _js_slice(s, start, end=None):
    """s.slice(start, end) counted in UTF-16 code units (non-negative arguments)."""
    if all(ord(ch) <= 0xFFFF for ch in s):
        return s[start:end]
    b = s.encode('utf-16-le', 'surrogatepass')
    return b[start * 2:None if end is None else end * 2].decode('utf-16-le', 'surrogatepass')


def _truthy(v):
    """JavaScript truthiness ([] and {} are truthy; 0, '', None, NaN are falsy)."""
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)):
        return v == v and v != 0
    if isinstance(v, str):
        return v != ''
    return True


def _js_join(arr, sep=','):
    """Array.prototype.join (null and undefined become '')."""
    return sep.join('' if x is None else util.js_str(x) for x in arr)


def _r(src, flags='i'):
    return _js_re(src, flags)


# ---------------------------------------------------------------- skills
SKILLS = [
    {'key': 'playwright', 'label': 'Playwright (Python)', 'group': 'Automation', 'alt': 'uitool', 'patterns': [_r(r'\bplaywright\b')]},
    {'key': 'selenium', 'label': 'Selenium WebDriver', 'group': 'Automation', 'alt': 'uitool', 'patterns': [_r(r'\bselenium\b'), _r(r'\bwebdriver\b')]},
    {'key': 'cypress', 'label': 'Cypress', 'group': 'Automation', 'alt': 'uitool', 'patterns': [_r(r'\bcypress\b')]},
    {'key': 'appium', 'label': 'Appium', 'group': 'Automation', 'alt': 'mobiletool', 'patterns': [_r(r'\bappium\b')]},
    {'key': 'pom', 'label': 'Page Object Model (POM)', 'group': 'Automation', 'patterns': [_r(r'page[- ]object'), _r(r'\bpom\b')]},
    {'key': 'framework', 'label': 'Automation framework development', 'group': 'Automation', 'patterns': [_r(r'\bframeworks?\b')]},
    {'key': 'bdd', 'label': 'Cucumber / BDD', 'group': 'Automation', 'alt': 'runner', 'patterns': [_r(r'\bcucumber\b'), _r(r'\bbdd\b'), _r(r'\bgherkin\b')]},
    {'key': 'testng', 'label': 'TestNG / JUnit', 'group': 'Automation', 'alt': 'runner', 'patterns': [_r(r'\btestng\b'), _r(r'\bjunit\b')]},
    {'key': 'pytest', 'label': 'Pytest', 'group': 'Automation', 'alt': 'runner', 'patterns': [_r(r'\bpytest\b')]},
    {'key': 'jsrunner', 'label': 'Jest / Mocha', 'group': 'Automation', 'alt': 'runner', 'patterns': [_r(r'\bjest\b'), _r(r'\bmocha\b')]},

    {'key': 'python', 'label': 'Python', 'group': 'Programming', 'alt': 'lang', 'patterns': [_r(r'\bpython\b')]},
    {'key': 'javascript', 'label': 'JavaScript', 'group': 'Programming', 'alt': 'lang', 'patterns': [_r(r'\bjavascript\b'), _r(r'\bjs\b'), _r(r'node\.?js')]},
    {'key': 'typescript', 'label': 'TypeScript', 'group': 'Programming', 'alt': 'lang', 'patterns': [_r(r'\btypescript\b')]},
    {'key': 'java', 'label': 'Java', 'group': 'Programming', 'alt': 'lang', 'patterns': [_r(r'\bjava\b')]},
    {'key': 'csharp', 'label': 'C# / .NET', 'group': 'Programming', 'alt': 'lang', 'patterns': [_r(r'c#'), _r(r'\.net\b')]},

    {'key': 'api', 'label': 'API testing (REST)', 'group': 'API', 'patterns': [_r(r'\bapis?\b'), _r(r'\brestful\b')]},
    {'key': 'postman', 'label': 'Postman', 'group': 'API', 'alt': 'apitool', 'patterns': [_r(r'\bpostman\b'), _r(r'\bnewman\b')]},
    {'key': 'restassured', 'label': 'REST Assured', 'group': 'API', 'alt': 'apitool', 'patterns': [_r(r'rest[- ]?assured')]},

    {'key': 'manual', 'label': 'Manual testing', 'group': 'Testing', 'patterns': [_r(r'\bmanual\b')]},
    {'key': 'functional', 'label': 'Functional testing', 'group': 'Testing', 'patterns': [_r(r'\bfunctional\b')]},
    {'key': 'regression', 'label': 'Regression testing', 'group': 'Testing', 'patterns': [_r(r'\bregression\b')]},
    {'key': 'smoke', 'label': 'Smoke / sanity testing', 'group': 'Testing', 'patterns': [_r(r'\bsmoke\b'), _r(r'\bsanity\b')]},
    # "end-to-end recruitment / sales" is not testing: needs a testing word right after it.
    {'key': 'e2e', 'label': 'End-to-end testing', 'group': 'Testing', 'patterns': [_r(r'end[- ]to[- ]end (?:\w+ )?(?:test|tests|testing|automation|scenarios?|flows?)\b'), _r(r'\be2e\b')]},
    {'key': 'integration', 'label': 'Integration testing', 'group': 'Testing', 'patterns': [_r(r'integration test'), _r(r'system integration'), _r(r'integration,')]},
    {'key': 'testdesign', 'label': 'Test plans, scenarios & test cases', 'group': 'Testing', 'patterns': [_r(r'test ?cases?'), _r(r'test scenarios?'), _r(r'test plan'), _r(r'test design'), _r(r'test strateg')]},
    {'key': 'web', 'label': 'Web application testing', 'group': 'Testing', 'patterns': [_r(r'\bweb\b')]},
    {'key': 'mobile', 'label': 'Mobile / device testing', 'group': 'Testing', 'patterns': [_r(r'\bmobile\b'), _r(r'\bandroid\b'), _r(r'\bios\b')]},
    {'key': 'crossbrowser', 'label': 'Cross-browser testing', 'group': 'Testing', 'patterns': [_r(r'cross[- ]browser')]},
    {'key': 'performance', 'label': 'Performance testing (JMeter/k6)', 'group': 'Testing', 'patterns': [_r(r'\bjmeter\b'), _r(r'performance testing'), _r(r'load testing'), _r(r'\bk6\b'), _r(r'\bgatling\b')]},
    {'key': 'security', 'label': 'Security testing', 'group': 'Testing', 'patterns': [_r(r'security testing'), _r(r'\bowasp\b'), _r(r'penetration test')]},
    {'key': 'devices', 'label': 'Consumer devices & streaming (Fire TV, Alexa, OTT)', 'group': 'Domain', 'patterns': [_r(r'fire ?tv'), _r(r'\balexa\b'), _r(r'\bott\b'), _r(r'streaming'), _r(r'video playback'), _r(r'smart ?tv'), _r(r'\biot\b'), _r(r'\bdevices?\b')]},

    {'key': 'sdlc', 'label': 'SDLC / STLC', 'group': 'Process', 'patterns': [_r(r'\bsdlc\b'), _r(r'\bstlc\b'), _r(r'(development|testing) life ?cycle')]},
    {'key': 'defects', 'label': 'Bug reporting & defect lifecycle', 'group': 'Process', 'patterns': [_r(r'\bbugs?\b'), _r(r'\bdefects?\b')]},
    {'key': 'agile', 'label': 'Agile / Scrum', 'group': 'Process', 'patterns': [_r(r'\bagile\b'), _r(r'\bscrum\b')]},

    {'key': 'jira', 'label': 'Jira', 'group': 'Tools', 'alt': 'tracker', 'patterns': [_r(r'\bjira\b')]},
    {'key': 'sql', 'label': 'SQL', 'group': 'Tools', 'patterns': [_r(r'\bsql\b'), _r(r'\bmysql\b'), _r(r'postgres'), _r(r'\boracle\b'), _r(r'\bdatabases?\b')]},
    {'key': 'adb', 'label': 'ADB logs / logcat', 'group': 'Tools', 'patterns': [_r(r'\badb\b'), _r(r'logcat')]},
    {'key': 'git', 'label': 'Git / GitHub', 'group': 'Tools', 'patterns': [_r(r'\bgit\b'), _r(r'github'), _r(r'gitlab'), _r(r'bitbucket')]},
    {'key': 'cloudgrid', 'label': 'BrowserStack / Sauce Labs', 'group': 'Tools', 'patterns': [_r(r'browserstack'), _r(r'sauce ?labs'), _r(r'lambdatest')]},
    {'key': 'genai', 'label': 'GenAI tools', 'group': 'Tools', 'patterns': [_r(r'gen ?ai\b'), _r(r'generative ai'), _r(r'\bllms?\b')]},

    # A "sales pipeline" is not CI/CD: only build / deployment / CI pipelines count.
    {'key': 'cicd', 'label': 'CI/CD', 'group': 'DevOps', 'patterns': [_r(r'ci\s*\/\s*cd'), _r(r'continuous (integration|delivery|deployment)'), _r(r'\b(ci|cd|build|deployment|release|jenkins|azure devops|gitlab|github actions)\s+pipelines?\b')]},
    {'key': 'jenkins', 'label': 'Jenkins', 'group': 'DevOps', 'alt': 'ci', 'patterns': [_r(r'\bjenkins\b')]},
    {'key': 'ghactions', 'label': 'GitHub Actions', 'group': 'DevOps', 'alt': 'ci', 'patterns': [_r(r'github actions')]},
    {'key': 'docker', 'label': 'Docker / Kubernetes', 'group': 'DevOps', 'patterns': [_r(r'\bdocker\b'), _r(r'kubernetes'), _r(r'\bk8s\b')]},
    {'key': 'cloud', 'label': 'Cloud (AWS / Azure / GCP)', 'group': 'DevOps', 'patterns': [_r(r'\baws\b'), _r(r'\bazure\b'), _r(r'\bgcp\b')]},

    {'key': 'istqb', 'label': 'ISTQB certification', 'group': 'Certification', 'patterns': [_r(r'istqb')]},
]

BY_KEY = {s['key']: s for s in SKILLS}

# How to close common gaps quickly - honest, practical guidance.
GAP_ADVICE = {
    'selenium': 'Concepts carry over from Playwright (locators, waits, POM). 3-4 evenings with Selenium + Python on a demo site is enough to discuss it honestly.',
    'java': 'Many Java-stack QA roles still accept Python/JS automation. Learning core Java (OOP, collections) takes 2-3 weeks; until then, apply only where Java is optional.',
    'restassured': 'REST Assured needs Java. Lead with your Postman API testing; mention you can automate APIs with Playwright request context or Python requests.',
    'cypress': 'Very close to Playwright JS/TS. A weekend building a small Cypress suite lets you talk about it credibly.',
    'appium': 'Your device testing helps, but Appium is a separate skill. Learn basic Appium + Android emulator before claiming it.',
    'performance': 'Do a short JMeter tutorial (thread groups, assertions, reports). Mention it as "learning", not experience.',
    'pytest': 'If you already run Playwright Python with pytest-playwright, set pytest to "strong" in profile.json. If not, learn fixtures/markers/parametrize - 2-3 days.',
    'testng': 'Java test runner. Only relevant if you take up Java.',
    'bdd': 'Cucumber/Gherkin basics take 1-2 days; pytest-bdd or playwright-bdd lets you show it with your current stack.',
    'cloudgrid': 'BrowserStack/Sauce Labs have free trials. Running your Playwright suite on one takes an afternoon.',
    'crossbrowser': 'Playwright runs Chromium, Firefox and WebKit out of the box. If you have done this, set crossbrowser to "working".',
    'docker': 'Learn to run Playwright tests in the official mcr.microsoft.com/playwright Docker image - one day of practice.',
    'cloud': 'Learn the basics of one cloud (e.g. running tests in AWS or Azure pipelines), and do not claim cloud skills you have not used.',
    'ghactions': 'Add a GitHub Actions workflow running your Playwright suite to a public repo - about one afternoon, and a good portfolio item.',
    'cicd': 'Build one Jenkins or GitHub Actions pipeline that runs your tests and publishes a report.',
    'jenkins': 'Build one Jenkins pipeline that runs your tests and publishes a report.',
    'istqb': 'ISTQB Foundation (CTFL) can be done in 2-4 weeks of study. Useful for UAE roles in particular.',
    'csharp': 'Likely a hard requirement for .NET shops. Usually better to skip these roles.',
    'integration': 'You probably already do this as part of E2E/module testing. If true, set integration to "working".',
    'security': 'Learn OWASP Top 10 basics before claiming any security testing.',
    'genai': 'Being able to discuss using AI tools for test-case generation is a quick win, but only claim what you have actually used.',
}
