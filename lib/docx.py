"""Minimal, dependency-free text extraction from .docx files.
A .docx is a zip archive; the body text lives in word/document.xml.
The zip is read by hand (like the Node version) so the same files fail with the same messages."""
import re
import struct
import zlib

from .skills import _js_trim

MAX_XML = 20 * 1024 * 1024  # guard against zip bombs


def _range_error(offset, last):
    """Node's ERR_OUT_OF_RANGE message for buf.readUInt16LE/readUInt32LE outside the buffer."""
    r = str(offset)
    if abs(offset) > 2 ** 32:  # Node adds _ separators to big integers
        parts = []
        while len(r) > 3:
            parts.insert(0, r[-3:])
            r = r[:-3]
        r = '_'.join([r] + parts)
    return Exception(f'The value of "offset" is out of range. It must be >= 0 and <= {last}. Received {r}')


def _u16(buf, off):
    if off < 0 or off + 2 > len(buf):
        raise _range_error(off, len(buf) - 2)
    return struct.unpack_from('<H', buf, off)[0]


def _u32(buf, off):
    if off < 0 or off + 4 > len(buf):
        raise _range_error(off, len(buf) - 4)
    return struct.unpack_from('<I', buf, off)[0]


def _inflate_raw(data):
    """zlib.inflateRawSync(data, { maxOutputLength: MAX_XML }) with Node's error messages."""
    d = zlib.decompressobj(-15)
    try:
        out = d.decompress(data, MAX_XML + 1)
    except zlib.error as e:
        msg = str(e)
        raise Exception(msg.split(': ', 1)[1] if ': ' in msg else msg) from None
    if len(out) > MAX_XML:
        raise Exception(f'Cannot create a Buffer larger than {MAX_XML} bytes')
    if not d.eof:
        raise Exception('unexpected end of file')
    return out


def extractDocxText(buf):
    buf = bytes(buf)
    if len(buf) < 22 or _u32(buf, 0) != 0x04034b50:
        raise Exception('Not a valid .docx file')

    # Locate the End Of Central Directory record (scan back over a possible comment).
    eocd = -1
    for i in range(len(buf) - 22, max(0, len(buf) - 65557) - 1, -1):
        if _u32(buf, i) == 0x06054b50:
            eocd = i
            break
    if eocd < 0:
        raise Exception('Not a valid .docx file (zip directory missing)')

    count = _u16(buf, eocd + 10)
    off = _u32(buf, eocd + 16)
    n = 0
    while n < count and off + 46 <= len(buf):
        if _u32(buf, off) != 0x02014b50:
            break
        method = _u16(buf, off + 10)
        csize = _u32(buf, off + 20)
        nameLen = _u16(buf, off + 28)
        extraLen = _u16(buf, off + 30)
        commentLen = _u16(buf, off + 32)
        localOff = _u32(buf, off + 42)
        # Some zip writers (e.g. older .NET) store paths with backslashes.
        name = buf[off + 46:off + 46 + nameLen].decode('utf-8', 'replace').replace('\\', '/')

        if name == 'word/document.xml':
            start = localOff + 30 + _u16(buf, localOff + 26) + _u16(buf, localOff + 28)
            data = buf[start:start + csize]
            if method == 8:
                xml = _inflate_raw(data)
            elif method == 0:
                xml = data
            else:
                raise Exception('Unsupported .docx compression')
            return xmlToText(xml.decode('utf-8', 'replace'))
        off += 46 + nameLen + extraLen + commentLen
        n += 1
    raise Exception('No document text found in this .docx')


def xmlToText(xml):
    xml = xml.replace('<w:tab/>', '\t')
    xml = re.sub(r'<w:br[^>]*/>', '\n', xml)
    xml = xml.replace('</w:p>', '\n')
    xml = re.sub(r'<[^>]+>', '', xml)
    xml = xml.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'").replace('&amp;', '&')
    xml = re.sub(r'[ \t]+\n', '\n', xml)
    xml = re.sub(r'\n{3,}', '\n\n', xml)
    return _js_trim(xml)
