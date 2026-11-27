"""Best-effort, dependency-free PDF text extraction for typical resumes
(Word / Google Docs / Canva exports). Handles Flate streams, ToUnicode CMaps,
Tj/TJ text operators and line breaks. Scanned (image-only) PDFs have no text to extract.

Strings are handled as JavaScript does: one character per UTF-16 unit (ToUnicode maps give UTF-16 units),
so lengths and offsets match the Node version. Surrogate pairs are joined only in the returned text."""
import re
import zlib

from .skills import _js_re, _js_trim, _JS_WS

MAX_STREAM = 20 * 1024 * 1024


def _inflate_sync_flush(buf, wbits):
    """zlib.inflate(Raw)Sync(buf, { finishFlush: Z_SYNC_FLUSH, maxOutputLength }): a truncated stream gives the
    data decoded so far; corrupt data or too much output raises."""
    d = zlib.decompressobj(wbits)
    out = d.decompress(buf, MAX_STREAM + 1)
    if len(out) > MAX_STREAM:
        raise ValueError('Cannot create a Buffer larger than the limit')
    return out


def inflate(buf):
    try:
        return _inflate_sync_flush(buf, 15)
    except Exception:
        pass  # fall through
    try:
        return _inflate_sync_flush(buf, -15)
    except Exception:
        return None


_RE_OBJ = _js_re(r'(\d+)\s+(\d+)\s+obj\b')
_RE_STREAM = _js_re(r'\bstream\r?\n')
_RE_STREAM_HEAD = _js_re(r'^stream\r?\n')
_RE_FLATE = _js_re(r'\/Filter\s*(\[\s*)?\/FlateDecode')
_RE_FILTER = _js_re(r'\/Filter')


# Parse "N 0 obj ... endobj" objects. Works on a latin1 string so offsets equal byte offsets.
def readObjects(buf):
    s = buf.decode('latin-1')
    objs = {}
    pos = 0
    while True:
        m = _RE_OBJ.search(s, pos)
        if not m:
            break
        start = m.end()
        end = s.find('endobj', start)
        if end < 0:
            break
        body = s[start:end]
        sm = _RE_STREAM.search(body)
        si = sm.start() if sm else -1
        dict_ = body
        data = None
        if si >= 0:
            dict_ = body[:si]
            ds = start + si + len(_RE_STREAM_HEAD.search(body[si:]).group(0))
            de = s.rfind('endstream', 0, end + len('endstream'))  # lastIndexOf('endstream', end)
            if de < ds:
                de = end
            raw = buf[ds:de]
            if raw and raw[-1] == 0x0a:
                raw = raw[:-1]
            if raw and raw[-1] == 0x0d:
                raw = raw[:-1]
            if _RE_FLATE.search(dict_):
                data = inflate(raw)
            elif not _RE_FILTER.search(dict_):
                data = raw
        objs[int(m.group(1))] = {'dict': dict_, 'data': data}
        pos = end  # re.lastIndex = end
    return objs


_RE_REF = _js_re(r'(\d+)\s+\d+\s+R')


def refs(s):
    return [int(x.group(1)) for x in _RE_REF.finditer(s or '')]


def utf16beHex(hex_):
    out = []
    i = 0
    while i + 3 < len(hex_):
        out.append(chr(int(hex_[i:i + 4], 16)))
        i += 4
    return ''.join(out)


_RE_CS = _js_re(r'begincodespacerange\s*<([0-9a-fA-F]+)>')
# [^] is the JavaScript spelling of [\s\S] (what _js_re accepts).
_RE_BFCHAR = _js_re(r'beginbfchar([^]*?)endbfchar')
_RE_BFCHAR_P = _js_re(r'<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]*)>')
_RE_BFRANGE = _js_re(r'beginbfrange([^]*?)endbfrange')
_RE_BFRANGE_P = _js_re(r'<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*(<([0-9a-fA-F]+)>|\[([^\]]*)\])')
_RE_HEX_ITEM = _js_re(r'<([0-9a-fA-F]*)>')


def parseCMap(text):
    map_ = {}
    bytes_ = 1
    cs = _RE_CS.search(text)
    if cs:
        n = len(cs.group(1))
        bytes_ = max(1, n // 2 if n % 2 == 0 else n / 2)
    for block in _RE_BFCHAR.finditer(text):
        for p in _RE_BFCHAR_P.finditer(block.group(1)):
            map_[int(p.group(1), 16)] = utf16beHex(p.group(2))
    for block in _RE_BFRANGE.finditer(text):
        for p in _RE_BFRANGE_P.finditer(block.group(1)):
            lo = int(p.group(1), 16)
            hi = int(p.group(2), 16)
            if hi - lo > 65535:
                continue
            if p.group(4) is not None:
                base = int(p.group(4), 16)
                width = len(p.group(4))
                for c in range(lo, hi + 1):
                    # Increment the last UTF-16 unit of the destination.
                    hx = format(base + (c - lo), 'x').rjust(width, '0')
                    map_[c] = utf16beHex(hx)
            else:
                lst = [x.group(1) for x in _RE_HEX_ITEM.finditer(p.group(5))]
                for i, h in enumerate(lst):
                    map_[lo + i] = utf16beHex(h)
    return {'map': map_, 'bytes': bytes_}


_WS = frozenset(_JS_WS)
_DELIM = frozenset(_JS_WS + '/[]()<>{}%')
_ESC = {'n': '\n', 'r': '\r', 't': '\t', 'b': '\b', 'f': '\f', '(': '(', ')': ')', '\\': '\\'}
_RE_HEX2 = re.compile(r'[0-9a-fA-F]+')
_RE_NUM = re.compile(r'[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)')


def _from_hex2(t):
    """String.fromCharCode(parseInt(t, 16)) for a 2-character string."""
    sign = 1
    if t[:1] in ('+', '-'):
        sign = -1 if t[0] == '-' else 1
        t = t[1:]
    if t[:2] in ('0x', '0X'):
        t = t[2:]
    m = _RE_HEX2.match(t)
    if not m:
        return '\0'  # NaN -> 0
    return chr((sign * int(m.group(0), 16)) & 0xFFFF)


def _parse_num(t):
    """parseFloat(t) || 0"""
    m = _RE_NUM.match(t)
    if not m:
        return 0
    f = float(m.group(0))
    if f == 0:
        return 0
    return int(f) if f == int(f) and abs(f) < 1e15 else f


# Tokeniser for content streams.
def tokens(s):
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c in _WS:
            i += 1
            continue
        if c == '%':
            while i < n and s[i] != '\n' and s[i] != '\r':
                i += 1
            continue
        if c == '(':
            depth = 1
            out = []
            i += 1
            while i < n and depth > 0:
                ch = s[i]
                if ch == '\\':
                    nx = s[i + 1] if i + 1 < n else None
                    esc = _ESC.get(nx)
                    if esc is not None:
                        out.append(esc)
                        i += 2
                        continue
                    if nx is not None and nx in '01234567':
                        j = i + 1
                        while j < n and j < i + 4 and s[j] in '01234567':
                            j += 1
                        oct_ = s[i + 1:j]
                        out.append(chr(int(oct_, 8)))
                        i += 1 + len(oct_)
                        continue
                    if nx == '\r' or nx == '\n':
                        i += 3 if nx == '\r' and i + 2 < n and s[i + 2] == '\n' else 2
                        continue
                    i += 1
                    continue
                if ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                    if not depth:
                        i += 1
                        break
                out.append(ch)
                i += 1
            yield {'t': 'str', 'v': ''.join(out)}
            continue
        if c == '<' and i + 1 < n and s[i + 1] == '<':
            yield {'t': 'op', 'v': '<<'}
            i += 2
            continue
        if c == '>' and i + 1 < n and s[i + 1] == '>':
            yield {'t': 'op', 'v': '>>'}
            i += 2
            continue
        if c == '<':
            end = s.find('>', i)
            hx = ''.join(ch for ch in s[i + 1:n if end < 0 else end] if ch not in _WS)
            out = []
            for k in range(0, len(hx), 2):
                out.append(_from_hex2(hx[k:k + 2].ljust(2, '0')))
            yield {'t': 'str', 'v': ''.join(out)}
            i = n if end < 0 else end + 1
            continue
        if c == '[' or c == ']':
            yield {'t': c}
            i += 1
            continue
        if c == '/':
            j = i + 1
            while j < n and s[j] not in _DELIM:
                j += 1
            yield {'t': 'name', 'v': s[i + 1:j]}
            i = j
            continue
        if c in '0123456789.+-':
            j = i + 1
            while j < n and s[j] in '0123456789.':
                j += 1
            yield {'t': 'num', 'v': _parse_num(s[i:j])}
            i = j
            continue
        j = i
        while j < n and s[j] not in _DELIM:
            j += 1
        if j == i:
            j = i + 1
        yield {'t': 'op', 'v': s[i:j]}
        i = j


def _i32(x):
    x &= 0xFFFFFFFF
    return x - 0x100000000 if x >= 0x80000000 else x


_RE_PLAIN = re.compile('[^\x20-\x7e\xa0-\xff\t]')


def decode(s, font):
    if not font or not font.get('cmap'):
        return _RE_PLAIN.sub('', s)
    map_ = font['cmap']['map']
    bytes_ = font['cmap']['bytes']
    out = []
    n = len(s)
    i = 0
    while i + bytes_ <= n:
        code = 0
        b = 0
        while b < bytes_:
            k = int(i + b)
            code = _i32((code << 8) | (ord(s[k]) if k < n else 0))
            b += 1
        u = map_.get(code)
        out.append(u if u is not None else (s[int(i)] if bytes_ == 1 else ''))
        i += bytes_
    return ''.join(out)


def _ends_ws(line):
    return bool(line) and line[-1] in _WS


_RE_WS_RUN = _js_re(r'\s+')


def extractContent(content, fonts, lines):
    st = {'font': None, 'line': '', 'lastY': None}
    stack = []

    def flush():
        if _js_trim(st['line']):
            lines.append(_js_trim(_RE_WS_RUN.sub(' ', st['line'])))
        st['line'] = ''

    def newY(y):
        if st['lastY'] is not None and abs(y - st['lastY']) > 1.5:
            flush()
        elif st['line'] and not _ends_ws(st['line']):
            st['line'] += ' '
        st['lastY'] = y

    arr = None
    for tk in tokens(content):
        if tk['t'] == '[':
            arr = []
            continue
        if tk['t'] == ']':
            stack.append({'t': 'arr', 'v': arr if arr is not None else []})
            arr = None
            continue
        if arr is not None:
            arr.append(tk)
            continue
        if tk['t'] != 'op':
            stack.append(tk)
            continue
        op = tk['v']
        nums = [x['v'] for x in stack if x['t'] == 'num']
        if op == 'Tf':
            nm = next((x for x in stack if x['t'] == 'name'), None)
            st['font'] = (fonts.get(nm['v']) or None) if nm else None
        elif op in ('Tj', "'", '"'):
            if op != 'Tj':
                flush()
            strs = [x for x in stack if x['t'] == 'str']
            if strs:
                st['line'] += decode(strs[-1]['v'], st['font'])
        elif op == 'TJ':
            a = next((x for x in stack if x['t'] == 'arr'), None)
            for el in (a['v'] if a else []):
                if el['t'] == 'str':
                    st['line'] += decode(el['v'], st['font'])
                elif el['t'] == 'num' and el['v'] < -180 and not _ends_ws(st['line']):
                    st['line'] += ' '
        elif op in ('Td', 'TD'):
            last2 = nums[-2:]
            tx = last2[0] if len(last2) > 0 else None
            ty = last2[1] if len(last2) > 1 else None
            if ty:
                newY((st['lastY'] if st['lastY'] is not None else 0) + ty)
            elif tx is not None and tx > 0 and st['line'] and not _ends_ws(st['line']):
                st['line'] += ' '
        elif op == 'Tm':
            newY(nums[5] if len(nums) > 5 else 0)
        elif op == 'T*':
            flush()
        elif op == 'ET':
            pass  # keep line open: next BT on the same baseline continues it
        stack.clear()
    flush()


_RE_ENCRYPT = _js_re(r'\/Encrypt\s')
_RE_TOUNICODE = _js_re(r'\/ToUnicode\s+(\d+)\s+\d+\s+R')
_RE_RESOURCES = _js_re(r'\/Resources\s*(<<[^]*?>>\s*>>|\d+\s+\d+\s+R)')
_RE_ONLY_REF = _js_re(r'^\d+\s+\d+\s+R$')
_RE_FONT = _js_re(r'\/Font\s*(<<[^>]*>>|\d+\s+\d+\s+R)')
_RE_FONT_ENTRY = _js_re(r'\/([^\s/<>[\]]+)\s+(\d+)\s+\d+\s+R')
_RE_TYPE_PAGES = _js_re(r'\/Type\s*\/Pages\b')
_RE_TYPE_PAGE = _js_re(r'\/Type\s*\/Page\b')
_RE_KIDS = _js_re(r'\/Kids\s*\[([^\]]*)\]')
_RE_CATALOG = _js_re(r'\/Type\s*\/Catalog\b')
_RE_PAGES_REF = _js_re(r'\/Pages\s+\d+\s+\d+\s+R')
_RE_CONTENTS = _js_re(r'\/Contents\s*(\[[^\]]*\]|\d+\s+\d+\s+R)')
_RE_CTRL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')
_RE_WS_ANY = _js_re(r'\s')


def extractPdfText(buf):
    buf = bytes(buf)
    head = buf[:1024].decode('latin-1')
    if '%PDF-' not in head:
        raise Exception('Not a PDF file')
    all_ = buf.decode('latin-1')
    if _RE_ENCRYPT.search(all_):
        raise Exception('This PDF is password-protected or encrypted')

    objs = readObjects(buf)

    def dictOf(num):
        return (objs.get(num) or {}).get('dict') or ''

    # Font resource name -> font object (with ToUnicode CMap when present).
    fontCache = {}

    def fontObj(num):
        if num in fontCache:
            return fontCache[num]
        d = dictOf(num)
        cmap = None
        tu = _RE_TOUNICODE.search(d)
        if tu:
            o = objs.get(int(tu.group(1)))
            if o and o['data'] is not None:
                cmap = parseCMap(o['data'].decode('latin-1'))
        f = {'cmap': cmap}
        fontCache[num] = f
        return f

    def fontsFor(pageDict):
        fonts = {}
        res = _RE_RESOURCES.search(pageDict)
        resDict = res.group(1) if res else ''
        if _RE_ONLY_REF.search(_js_trim(resDict)):
            resDict = dictOf(refs(resDict)[0])
        fm = _RE_FONT.search(resDict)
        fontPart = (fm.group(1) if fm else None) or ''
        if _RE_ONLY_REF.search(_js_trim(fontPart)):
            fontPart = dictOf(refs(fontPart)[0])
        for m in _RE_FONT_ENTRY.finditer(fontPart):
            fonts[m.group(1)] = fontObj(int(m.group(2)))
        return fonts

    # Pages in document order via the page tree; fall back to object order.
    pages = []

    def visit(num, inherited, depth=0):
        if depth > 20:
            return
        d = dictOf(num)
        res = d if '/Resources' in d else inherited
        if _RE_TYPE_PAGES.search(d):
            km = _RE_KIDS.search(d)
            for k in refs(km.group(1) if km else None):
                visit(k, res, depth + 1)
        elif _RE_TYPE_PAGE.search(d):
            pages.append({'num': num, 'dict': d, 'resDict': res})

    catalog = next(((num, o) for num, o in objs.items() if _RE_CATALOG.search(o['dict'])), None)
    rootPages = None
    if catalog:
        pm = _RE_PAGES_REF.search(catalog[1]['dict'])
        r = refs(pm.group(0) if pm else '')
        rootPages = r[0] if r else None
    if rootPages:
        visit(rootPages, '')
    if not pages:
        for num, o in objs.items():
            if _RE_TYPE_PAGE.search(o['dict']):
                pages.append({'num': num, 'dict': o['dict'], 'resDict': o['dict']})

    lines = []
    for pg in pages:
        fonts = fontsFor(pg['dict'] if '/Resources' in pg['dict'] else pg['resDict'])
        c = _RE_CONTENTS.search(pg['dict'])
        for r in refs(c.group(1) if c else ''):
            o = objs.get(r)
            if o and o['data'] is not None:
                extractContent(o['data'].decode('latin-1'), fonts, lines)
    text = _js_trim(_RE_CTRL.sub('', '\n'.join(lines).replace('\u00a0', ' ')))
    if len(_RE_WS_ANY.sub('', text)) < 30:
        raise Exception('No readable text found (the PDF may be a scanned image)')
    # Join UTF-16 surrogate pairs into real characters (lone halves stay as they are, like in JavaScript).
    return text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'surrogatepass')
