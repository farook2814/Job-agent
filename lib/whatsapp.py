"""WhatsApp alerts from "FetchJob": your own free Meta app using the official WhatsApp Cloud API.
Meta gives every app a free test number that can message up to 5 numbers you add and verify yourself.
WhatsApp only lets a business start a chat with an approved "message template", so Job Agent creates one
template (fetchjob_alert) in your account and fills in the jobs each time.
The access token is stored only in notify.json on this computer and is never sent to the browser or put in
error messages. What leaves your PC: the job titles, companies, locations and links in each alert, sent to Meta."""
import json
import os
import re

from . import util
from .skills import _js_re, _js_trim, _js_len, _js_slice, _truthy, _js_join


def API():
    return re.sub(r'/+\Z', '', util.js_str(os.environ.get('JOB_AGENT_WHATSAPP_API') or 'https://graph.facebook.com/v25.0'), count=1)


TEMPLATE = 'fetchjob_alert'
TEMPLATE_LANG = 'en'
TEMPLATE_BODY = 'FetchJob: {{1}}\n\n{{2}}\n\nOpen Job Agent on your PC to see every job and apply.'
TEMPLATE_EXAMPLE = ['3 new jobs matching your resume', '1) QA Engineer - Example Labs (Chennai, 82% match) https://www.linkedin.com/jobs/view/123']
TOKEN_RE = _js_re(r'^EA[A-Za-z0-9]{40,}$')
ID_RE = _js_re(r'^\d{8,20}$')


class WhatsAppError(util.JsError):
    def __init__(self, message=''):
        util.JsError.__init__(self, message, status=None)


# ---------------------------------------------------------------- JavaScript value helpers
_UNDEF = type('Undefined', (), {'__bool__': lambda self: False, '__repr__': lambda self: 'undefined'})()


def _get(o, k):
    """o[k] with JavaScript semantics: missing -> _UNDEF, reading from null/undefined raises TypeError."""
    if o is None or o is _UNDEF:
        raise TypeError(f"Cannot read properties of {'null' if o is None else 'undefined'} (reading '{k}')")
    if isinstance(o, dict):
        return o.get(k, _UNDEF)
    return _UNDEF


def _t(v):
    return v is not _UNDEF and _truthy(v)


def _tpl(v):
    """${v} in a template literal."""
    return 'undefined' if v is _UNDEF else util.js_str(v)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _eq(v, n):
    """v === n for a number n."""
    return _is_num(v) and v == n


def _rel(v):
    """The number JavaScript uses for v in < and >= comparisons (nan when it is NaN)."""
    if v is _UNDEF or isinstance(v, dict):
        return float('nan')
    if isinstance(v, list):
        v = _js_join(v)
    r = util.js_number(v)
    return r


def _clean(d):
    """Drop undefined values, like JSON.stringify does."""
    return {k: v for k, v in d.items() if v is not _UNDEF}


_LONE_SURROGATE = re.compile('[\ud800-\udfff]')


def _stringify(obj):
    """JSON.stringify(obj): lone UTF-16 surrogates are written as \\uXXXX escapes."""
    return _LONE_SURROGATE.sub(lambda m: '\\u%04x' % ord(m.group(0)), util.json_dumps(obj))


def _bad_constant(name):
    raise ValueError(name)


def _read_json(r):
    """await r.json(): UTF-8 (BOM removed), strict JSON."""
    txt = r.body.decode('utf-8', 'replace')
    if txt.startswith('\ufeff'):
        txt = txt[1:]
    return json.loads(txt, parse_constant=_bad_constant)


def _upper(v):
    return util.js_str(v).upper()


_RE_MISSING = _js_re(r'does not exist|Unsupported (get|post) request', 'i')


# Meta error codes -> fixed sentences (never the raw text, which could echo what we sent).
def friendly(err, status):
    code = _get(err, 'code') if _t(err) else err
    sub = _get(err, 'error_subcode') if _t(err) else err
    m = _get(err, 'message') if _t(err) else err
    msg = util.js_str(m) if _t(m) else ''
    c = _rel(code)
    if _eq(code, 190) or status == 401:
        return 'Meta did not accept this access token, or it has expired. Temporary tokens last 24 hours: create a permanent System user token (step 4).'
    if _eq(code, 131030):
        return 'Your WhatsApp number is not in the FetchJob app\'s allowed list. In Meta API Setup, open "To" > Manage phone number list, add your number and enter the code WhatsApp sends you.'
    if _eq(code, 10) or _eq(code, 200) or _eq(code, 3) or (c >= 200 and c < 300):
        return 'This token is missing a permission. Generate it again with whatsapp_business_messaging and whatsapp_business_management ticked.'
    if _eq(code, 100) and (_eq(sub, 33) or _RE_MISSING.search(msg)):
        return 'Meta cannot find this Phone number ID or WhatsApp Business Account ID. Copy both again from WhatsApp > API Setup.'
    if _eq(code, 132001) or _eq(code, 132000) or _eq(code, 132015) or _eq(code, 132016):
        return 'Meta has not approved the FetchJob message yet (or paused it). Click "Check approval" in a few minutes.'
    if _eq(code, 131026):
        return 'WhatsApp could not deliver to your number. Check the number has WhatsApp and includes the country code.'
    if _eq(code, 133010):
        return 'The sending number is not registered with WhatsApp yet. Use the free test number from API Setup.'
    if _eq(code, 131047):
        return 'WhatsApp needs a reply from you first. Send "hi" to FetchJob, then try again.'
    if _eq(code, 4) or _eq(code, 80007) or _eq(code, 130429) or _eq(code, 131056) or status == 429:
        return 'Meta asked us to slow down. Try again in a few minutes.'
    if _eq(code, 100):
        return 'Meta rejected the request (invalid parameter). Check the IDs and your number, then connect again.'
    return f"WhatsApp error{f' {_tpl(code)}' if _t(code) else ''}{f' (HTTP {util.js_str(status)})' if _truthy(status) else ''}. Check the details and try again."


def call(token, method, path, body=None, timeoutMs=20000):
    try:
        headers = {'Authorization': f'Bearer {_tpl(token)}'}
        if _truthy(body):
            headers['Content-Type'] = 'application/json'
        r = util.fetch(f'{API()}/{path}', method=method, headers=headers,
                       body=_stringify(body) if _truthy(body) else None, timeout=timeoutMs / 1000)
        j = None
        try:
            j = _read_json(r)
        except Exception:
            pass  # not JSON
        if not r.ok or not _truthy(j) or _t(_get(j, 'error')):
            raise WhatsAppError(friendly(_get(j, 'error') if _truthy(j) else j, 0 if r.ok else r.status))
        return j
    except WhatsAppError:
        raise
    except Exception as e:
        raise WhatsAppError('Meta did not answer in time. Check your internet connection.'
                            if getattr(e, 'name', None) == 'AbortError'
                            else 'Could not reach WhatsApp (Meta). Check your internet connection.') from None


# "+91 98765 43210" -> "919876543210". Needs the country code.
def normalizeNumber(input):
    raw = _js_trim(util.js_str(input) if _truthy(input) else '')
    digits = re.sub(r'[^0-9]', '', raw)
    if raw.startswith('00'):
        digits = digits[2:]
    if not digits:
        raise WhatsAppError('Enter your WhatsApp number with the country code, for example +91 98765 43210.')
    if len(digits) == 10 and not raw.startswith('+'):
        raise WhatsAppError('Add your country code to the number, for example +91 98765 43210 for India.')
    if len(digits) < 8 or len(digits) > 15:
        raise WhatsAppError('That does not look like a phone number. Use the format +91 98765 43210.')
    return digits


# Template parameters can't contain new lines, tabs or more than 4 spaces in a row.
def param(s, max):
    t = _js_trim(re.sub(r' {2,}', ' ', re.sub(r'[\r\n\t]+', ' ', util.js_str(s) if _truthy(s) else '')))
    return (f'{_js_slice(t, 0, max - 3)}...' if _js_len(t) > max else t) or '-'


def templateStatus(token, wabaId):
    j = call(token, 'GET', f'{_tpl(wabaId)}/message_templates?name={TEMPLATE}&fields=name,status,language,rejected_reason&limit=50')
    data = _get(j, 'data')
    data = data if _t(data) else []
    if not isinstance(data, list):
        raise TypeError('(j.data || []).find is not a function')

    def ok(x):
        if _get(x, 'name') != TEMPLATE:
            return False
        lang = _get(x, 'language')
        return not _t(lang) or lang == TEMPLATE_LANG
    t = next((x for x in data if ok(x)), _UNDEF)
    if t is _UNDEF:
        return None
    st = _get(t, 'status')
    rr = _get(t, 'rejected_reason')
    return {'status': _upper(st if _t(st) else 'PENDING'), 'reason': util.js_str(rr) if _t(rr) and rr != 'NONE' else ''}


# Creates the FetchJob message template once. Meta reviews it, usually within minutes.
def ensureTemplate(token, wabaId):
    cur = templateStatus(token, wabaId)
    if cur:
        return cur
    j = call(token, 'POST', f'{_tpl(wabaId)}/message_templates', {
        'name': TEMPLATE, 'language': TEMPLATE_LANG, 'category': 'UTILITY',
        'components': [{'type': 'BODY', 'text': TEMPLATE_BODY, 'example': {'body_text': [TEMPLATE_EXAMPLE]}}],
    })
    st = _get(j, 'status')
    return {'status': _upper(st if _t(st) else 'PENDING'), 'reason': ''}


def _str_trim(v):
    return _js_trim(util.js_str(v) if _t(v) else '')


# Checks the token and IDs, makes sure the FetchJob template exists, and remembers your number.
def connect(opts=None, **kw):
    """connect({token, phoneNumberId, wabaId, to}) - a dict (or keyword arguments)."""
    o = dict(opts or {}, **kw)
    t = _str_trim(o.get('token', _UNDEF))
    if not TOKEN_RE.search(t):
        raise WhatsAppError('That does not look like a Meta access token. It starts with "EA" and is very long. Copy it again (step 4).')
    pid = _str_trim(o.get('phoneNumberId', _UNDEF))
    wid = _str_trim(o.get('wabaId', _UNDEF))
    if not ID_RE.search(pid):
        raise WhatsAppError('The Phone number ID is a long number shown under the "From" number in WhatsApp > API Setup.')
    if not ID_RE.search(wid):
        raise WhatsAppError('The WhatsApp Business Account ID is a long number shown in WhatsApp > API Setup.')
    if pid == wid:
        raise WhatsAppError('The Phone number ID and the WhatsApp Business Account ID are two different numbers. Copy each one again.')
    num = normalizeNumber(o.get('to'))
    info = call(t, 'GET', f'{pid}?fields=display_phone_number,verified_name')
    template = ensureTemplate(t, wid)
    dn = _get(info, 'display_phone_number')
    vn = _get(info, 'verified_name')
    return {
        'token': t, 'phoneNumberId': pid, 'wabaId': wid, 'to': num,
        'fromNumber': util.js_str(dn) if _t(dn) else '', 'fromName': util.js_str(vn) if _t(vn) else '',
        'template': {**template, 'checkedAt': util.iso_now()},
    }


def _cfg(cfg, k):
    return _get(cfg, k)


# One alert = the template with a headline and a single-line list of jobs.
def sendAlert(cfg, headline, details):
    return call(_cfg(cfg, 'token'), 'POST', f"{_tpl(_cfg(cfg, 'phoneNumberId'))}/messages", _clean({
        'messaging_product': 'whatsapp', 'recipient_type': 'individual', 'to': _cfg(cfg, 'to'), 'type': 'template',
        'template': {
            'name': TEMPLATE, 'language': {'code': TEMPLATE_LANG},
            'components': [{'type': 'body', 'parameters': [{'type': 'text', 'text': param(headline, 120)}, {'type': 'text', 'text': param(details, 760)}]}],
        },
    }))


# Meta's built-in sample message: proves the connection while FetchJob's own message is still being reviewed.
def sendHello(cfg):
    return call(_cfg(cfg, 'token'), 'POST', f"{_tpl(_cfg(cfg, 'phoneNumberId'))}/messages", _clean({
        'messaging_product': 'whatsapp', 'to': _cfg(cfg, 'to'), 'type': 'template', 'template': {'name': 'hello_world', 'language': {'code': 'en_US'}},
    }))


# "1) Power BI Developer - Tiger Analytics (Chennai, 82% match) https://... 2) ..."
def formatJobs(jobs, max=4):
    parts = []
    for i, j in enumerate(jobs[:max]):
        g = lambda k: j.get(k, _UNDEF)  # noqa: E731
        loc = g('location')
        city = _js_trim((util.js_str(loc) if _t(loc) else '').split(',')[0])
        match = g('match')
        meta = _js_join([x for x in [city, f'{util.js_str(match)}% match' if _is_num(match) else ''] if _t(x)], ', ')
        company = g('company')
        link = g('link')
        parts.append(_js_trim(f"{i + 1}) {_tpl(g('title'))}{f' - {_tpl(company)}' if _t(company) else ''}"
                              f"{f' ({meta})' if meta else ''} {util.js_str(link) if _t(link) else ''}"))
    if len(jobs) > max:
        parts.append(f'+{len(jobs) - max} more in Job Agent.')
    return '  '.join(parts)


_test = {'friendly': friendly, 'param': param}
