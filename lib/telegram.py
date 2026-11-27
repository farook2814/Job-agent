"""Phone alerts through a Telegram bot that YOU create (free, takes about a minute with @BotFather).
Job Agent sends messages to your own chat with that bot. The bot token is stored only in notify.json on this
computer and is never sent to the browser or written to logs or error messages.
What leaves your PC: the job titles, companies and links in each alert, sent to Telegram's servers."""
import json
import os
import random
import re

from . import util
from .skills import _js_re, _js_trim, _js_slice, _truthy, _js_join


def API():
    return re.sub(r'/+\Z', '', util.js_str(os.environ.get('JOB_AGENT_TELEGRAM_API') or 'https://api.telegram.org'), count=1)


TOKEN_RE = _js_re(r'^\d{6,12}:[A-Za-z0-9_-]{30,}$')


class TelegramError(util.JsError):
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


_RE_UNAUTH = _js_re(r'unauthorized|not found', 'i')
_RE_CHAT = _js_re(r'chat', 'i')
_RE_CHAT_NF = _js_re(r'chat not found', 'i')
_RE_BLOCKED = _js_re(r'blocked by the user|bot was blocked', 'i')
_RE_WEBHOOK = _js_re(r'webhook', 'i')


def friendly(desc, status):
    d = util.js_str(desc) if _t(desc) else ''
    if status == 401 or status == 404 or (_RE_UNAUTH.search(d) and not _RE_CHAT.search(d)):
        return 'Telegram did not accept this bot token. Copy it again from @BotFather.'
    if _RE_CHAT_NF.search(d):
        return 'Telegram cannot find your chat. Open your bot, press Start, then connect again.'
    if _RE_BLOCKED.search(d):
        return 'You blocked the bot in Telegram. Unblock it, then try again.'
    if status == 409 or _RE_WEBHOOK.search(d):
        return 'This bot already has a webhook set. Create a new bot with @BotFather for Job Agent.'
    if status == 429:
        return 'Telegram asked us to slow down. Try again in a minute.'
    return f'Telegram error: {_js_slice(d, 0, 120) or util.js_str(status)}'


def _request(url, timeoutMs, **kw):
    try:
        r = util.fetch(url, method='POST', timeout=timeoutMs / 1000, **kw)
        j = None
        try:
            j = _read_json(r)
        except Exception:
            pass  # not JSON
        if not r.ok or not _truthy(j) or not _t(_get(j, 'ok')):
            raise TelegramError(friendly(_get(j, 'description') if _truthy(j) else j, r.status))
        return _get(j, 'result')
    except TelegramError:
        raise
    except Exception as e:
        raise TelegramError('Telegram did not answer in time. Check your internet connection.'
                            if getattr(e, 'name', None) == 'AbortError'
                            else 'Could not reach Telegram. Check your internet connection.') from None


# Never put the token in a message. Failures are reduced to fixed, friendly sentences.
def call(token, method, body=None, timeoutMs=15000):
    """Returns j.result (_UNDEF when the answer has no result)."""
    return _request(f'{API()}/bot{_tpl(token)}/{_tpl(method)}', timeoutMs,
                    headers={'Content-Type': 'application/json'},
                    body=_stringify(body if _truthy(body) else {}))


def _out(v):
    return None if v is _UNDEF else v


# Checks the token, then looks for the chat you started with the bot (you press Start once).
def connect(token):
    t = _js_trim(util.js_str(token) if _truthy(token) else '')
    if not TOKEN_RE.search(t):
        raise TelegramError('That does not look like a bot token. It looks like 123456789:ABCdef... and comes from @BotFather.')
    me = call(t, 'getMe')
    updates = call(t, 'getUpdates', {'limit': 25, 'timeout': 0, 'allowed_updates': ['message']})
    if updates is None or updates is _UNDEF:
        _get(updates, 'filter')
    if not isinstance(updates, list):
        raise TypeError('updates.filter is not a function')

    def private(u):
        msg = _get(u, 'message')
        if not _t(msg):
            return False
        chat = _get(msg, 'chat')
        return _t(chat) and _get(chat, 'type') == 'private'
    msgs = [u for u in updates if private(u)]
    last = msgs[-1] if msgs else _UNDEF
    botName = _get(me, 'username')
    if not _t(botName):
        botName = _get(me, 'first_name')
    if not _t(botName):
        botName = 'your bot'
    chatName = ''
    if last is not _UNDEF:
        frm = _get(_get(last, 'message'), 'from')
        chatName = _get(frm, 'first_name') if _t(frm) else frm
        if not _t(chatName):
            chatName = _get(_get(_get(last, 'message'), 'chat'), 'first_name')
        if not _t(chatName):
            chatName = ''
    return _clean({
        'token': t,
        'botName': botName,
        'chatId': _get(_get(_get(last, 'message'), 'chat'), 'id') if last is not _UNDEF else None,
        'chatName': chatName,
    })


def send(token, chatId, text):
    return _out(call(token, 'sendMessage', _clean({'chat_id': chatId, 'text': _js_slice(_tpl(text), 0, 4000), 'disable_web_page_preview': True})))


def _form_escape(s):
    # Same escaping as Node's FormData (undici) for field names and file names.
    return s.replace('\n', '%0A').replace('\r', '%0D').replace('"', '%22')


def _form_value(s):
    # FormData turns lone surrogates into U+FFFD and line breaks into CRLF.
    s = _LONE_SURROGATE.sub('\ufffd', s)
    return re.sub(r'\r(?!\n)|(?<!\r)\n', '\r\n', s).encode('utf-8')


def _multipart(fields, file_field, file_name, file_type, file_bytes):
    """Multipart body laid out exactly like Node's FormData upload."""
    boundary = f'----formdata-undici-0{str(int(random.random() * 1e11)).rjust(11, "0")}'
    prefix = f'--{boundary}\r\nContent-Disposition: form-data'.encode('utf-8')
    parts = []
    for name, value in fields:
        parts.append(prefix + f'; name="{_form_escape(name)}"\r\n\r\n'.encode('utf-8') + _form_value(value) + b'\r\n')
    parts.append(prefix + f'; name="{_form_escape(file_field)}"; filename="{_form_escape(file_name)}"\r\n'
                 f'Content-Type: {file_type}\r\n\r\n'.encode('utf-8') + bytes(file_bytes) + b'\r\n')
    parts.append(f'--{boundary}--\r\n'.encode('utf-8'))
    return b''.join(parts), f'multipart/form-data; boundary={boundary}'


def _ascii_name(s):
    """String(filename).replace(/[^\\x20-\\x7e]/g, '_'), counted in UTF-16 units."""
    return ''.join(ch if 0x20 <= ord(ch) <= 0x7e else ('__' if ord(ch) > 0xFFFF else '_') for ch in s)


# Sends a file (your tailored resume PDF) with a caption. Uses a multipart upload; the token is never in an error message.
def sendDocument(token, chatId, buffer, filename, caption=''):
    fields = [('chat_id', _tpl(chatId))]
    if _truthy(caption):
        fields.append(('caption', _js_slice(util.js_str(caption), 0, 1000)))
    body, ctype = _multipart(fields, 'document', _ascii_name(_tpl(filename)), 'application/pdf', buffer)
    return _out(_request(f'{API()}/bot{_tpl(token)}/sendDocument', 60000, headers={'Content-Type': ctype}, body=body))


# "1. Power BI Developer - Tiger Analytics / Chennai | 2-4 yrs | LinkedIn | 83% match / link"
def formatJobs(title, jobs, footer=''):
    lines = [title]
    for i, j in enumerate(jobs[:8]):
        g = lambda k: j.get(k, _UNDEF)  # noqa: E731
        exp = g('experience')
        match = g('match')
        meta = _js_join([x for x in [g('location'), exp if _t(exp) and exp != 'Not stated' else '', g('source'),
                                     f'{util.js_str(match)}% match' if _is_num(match) else ''] if _t(x)], ' | ')
        company = g('company')
        link = g('link')
        lines += ['', f"{i + 1}. {'APPLY NOW: ' if _t(g('topPick')) else ''}{_tpl(g('title'))}"
                      f"{f' - {_tpl(company)}' if _t(company) else ''}", meta, None if link is _UNDEF else link]
    if len(jobs) > 8:
        lines += ['', f'+{len(jobs) - 8} more in Job Agent']
    if _truthy(footer):
        lines += ['', footer]
    kept = [l for i, l in enumerate(lines) if not (l == '' and i > 0 and lines[i - 1] == '')]
    return _js_slice(_js_join(kept, '\n'), 0, 4000)
