'use strict';
// Best-effort, dependency-free PDF text extraction for typical resumes
// (Word / Google Docs / Canva exports). Handles Flate streams, ToUnicode CMaps,
// Tj/TJ text operators and line breaks. Scanned (image-only) PDFs have no text to extract.
const zlib = require('zlib');

const MAX_STREAM = 20 * 1024 * 1024;

function inflate(buf) {
  try { return zlib.inflateSync(buf, { finishFlush: zlib.constants.Z_SYNC_FLUSH, maxOutputLength: MAX_STREAM }); } catch { /* fall through */ }
  try { return zlib.inflateRawSync(buf, { finishFlush: zlib.constants.Z_SYNC_FLUSH, maxOutputLength: MAX_STREAM }); } catch { return null; }
}

// Parse "N 0 obj ... endobj" objects. Works on a latin1 string so offsets equal byte offsets.
function readObjects(buf) {
  const s = buf.toString('latin1');
  const objs = new Map();
  const re = /(\d+)\s+(\d+)\s+obj\b/g;
  let m;
  while ((m = re.exec(s))) {
    const start = m.index + m[0].length;
    const end = s.indexOf('endobj', start);
    if (end < 0) break;
    const body = s.slice(start, end);
    const si = body.search(/\bstream\r?\n/);
    let dict = body;
    let data = null;
    if (si >= 0) {
      dict = body.slice(0, si);
      const ds = start + si + body.slice(si).match(/^stream\r?\n/)[0].length;
      let de = s.lastIndexOf('endstream', end);
      if (de < ds) de = end;
      let raw = buf.subarray(ds, de);
      if (raw.length && raw[raw.length - 1] === 0x0a) raw = raw.subarray(0, raw.length - 1);
      if (raw.length && raw[raw.length - 1] === 0x0d) raw = raw.subarray(0, raw.length - 1);
      if (/\/Filter\s*(\[\s*)?\/FlateDecode/.test(dict)) data = inflate(raw);
      else if (!/\/Filter/.test(dict)) data = raw;
    }
    objs.set(Number(m[1]), { dict, data });
    re.lastIndex = end;
  }
  return objs;
}

const refs = (str) => [...String(str || '').matchAll(/(\d+)\s+\d+\s+R/g)].map((x) => Number(x[1]));

function utf16beHex(hex) {
  let out = '';
  for (let i = 0; i + 3 < hex.length; i += 4) out += String.fromCharCode(parseInt(hex.slice(i, i + 4), 16));
  return out;
}

function parseCMap(text) {
  const map = new Map();
  let bytes = 1;
  const cs = text.match(/begincodespacerange\s*<([0-9a-fA-F]+)>/);
  if (cs) bytes = Math.max(1, cs[1].length / 2);
  for (const block of text.matchAll(/beginbfchar([\s\S]*?)endbfchar/g)) {
    for (const p of block[1].matchAll(/<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]*)>/g)) map.set(parseInt(p[1], 16), utf16beHex(p[2]));
  }
  for (const block of text.matchAll(/beginbfrange([\s\S]*?)endbfrange/g)) {
    for (const p of block[1].matchAll(/<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*(<([0-9a-fA-F]+)>|\[([^\]]*)\])/g)) {
      const lo = parseInt(p[1], 16);
      const hi = parseInt(p[2], 16);
      if (hi - lo > 65535) continue;
      if (p[4] !== undefined) {
        const base = parseInt(p[4], 16);
        const width = p[4].length;
        for (let c = lo; c <= hi; c++) {
          // Increment the last UTF-16 unit of the destination.
          const hex = (base + (c - lo)).toString(16).padStart(width, '0');
          map.set(c, utf16beHex(hex));
        }
      } else {
        const list = [...p[5].matchAll(/<([0-9a-fA-F]*)>/g)].map((x) => x[1]);
        list.forEach((h, i) => map.set(lo + i, utf16beHex(h)));
      }
    }
  }
  return { map, bytes };
}

// Tokeniser for content streams.
function* tokens(s) {
  let i = 0;
  const n = s.length;
  while (i < n) {
    const c = s[i];
    if (/\s/.test(c)) { i++; continue; }
    if (c === '%') { while (i < n && s[i] !== '\n' && s[i] !== '\r') i++; continue; }
    if (c === '(') {
      let depth = 1;
      let out = '';
      i++;
      while (i < n && depth > 0) {
        const ch = s[i];
        if (ch === '\\') {
          const nx = s[i + 1];
          const esc = { n: '\n', r: '\r', t: '\t', b: '\b', f: '\f', '(': '(', ')': ')', '\\': '\\' }[nx];
          if (esc !== undefined) { out += esc; i += 2; continue; }
          if (/[0-7]/.test(nx)) {
            const oct = s.slice(i + 1, i + 4).match(/^[0-7]{1,3}/)[0];
            out += String.fromCharCode(parseInt(oct, 8));
            i += 1 + oct.length;
            continue;
          }
          if (nx === '\r' || nx === '\n') { i += nx === '\r' && s[i + 2] === '\n' ? 3 : 2; continue; }
          i++;
          continue;
        }
        if (ch === '(') depth++;
        else if (ch === ')') { depth--; if (!depth) { i++; break; } }
        out += ch;
        i++;
      }
      yield { t: 'str', v: out };
      continue;
    }
    if (c === '<' && s[i + 1] === '<') { yield { t: 'op', v: '<<' }; i += 2; continue; }
    if (c === '>' && s[i + 1] === '>') { yield { t: 'op', v: '>>' }; i += 2; continue; }
    if (c === '<') {
      const end = s.indexOf('>', i);
      const hex = s.slice(i + 1, end < 0 ? n : end).replace(/\s+/g, '');
      let out = '';
      for (let k = 0; k < hex.length; k += 2) out += String.fromCharCode(parseInt(hex.slice(k, k + 2).padEnd(2, '0'), 16));
      yield { t: 'str', v: out };
      i = end < 0 ? n : end + 1;
      continue;
    }
    if (c === '[' || c === ']') { yield { t: c }; i++; continue; }
    if (c === '/') {
      let j = i + 1;
      while (j < n && !/[\s/[\]()<>{}%]/.test(s[j])) j++;
      yield { t: 'name', v: s.slice(i + 1, j) };
      i = j;
      continue;
    }
    if (/[\d.+-]/.test(c)) {
      let j = i + 1;
      while (j < n && /[\d.]/.test(s[j])) j++;
      yield { t: 'num', v: parseFloat(s.slice(i, j)) || 0 };
      i = j;
      continue;
    }
    let j = i;
    while (j < n && !/[\s/[\]()<>{}%]/.test(s[j])) j++;
    if (j === i) j = i + 1;
    yield { t: 'op', v: s.slice(i, j) };
    i = j;
  }
}

function decode(str, font) {
  if (!font || !font.cmap) return str.replace(/[^\x20-\x7e\xa0-\xff\t]/g, '');
  const { map, bytes } = font.cmap;
  let out = '';
  for (let i = 0; i + bytes <= str.length; i += bytes) {
    let code = 0;
    for (let b = 0; b < bytes; b++) code = (code << 8) | str.charCodeAt(i + b);
    const u = map.get(code);
    out += u !== undefined ? u : (bytes === 1 ? str[i] : '');
  }
  return out;
}

function extractContent(content, fonts, lines) {
  let font = null;
  let line = '';
  let lastY = null;
  const stack = [];
  const flush = () => { if (line.trim()) lines.push(line.replace(/\s+/g, ' ').trim()); line = ''; };
  const newY = (y) => {
    if (lastY !== null && Math.abs(y - lastY) > 1.5) flush();
    else if (line && !/\s$/.test(line)) line += ' ';
    lastY = y;
  };
  let arr = null;
  for (const tk of tokens(content)) {
    if (tk.t === '[') { arr = []; continue; }
    if (tk.t === ']') { stack.push({ t: 'arr', v: arr || [] }); arr = null; continue; }
    if (arr) { arr.push(tk); continue; }
    if (tk.t !== 'op') { stack.push(tk); continue; }
    const op = tk.v;
    const nums = stack.filter((x) => x.t === 'num').map((x) => x.v);
    if (op === 'Tf') {
      const nm = stack.find((x) => x.t === 'name');
      font = nm ? fonts.get(nm.v) || null : null;
    } else if (op === 'Tj' || op === "'" || op === '"') {
      if (op !== 'Tj') flush();
      const st = stack.filter((x) => x.t === 'str').pop();
      if (st) line += decode(st.v, font);
    } else if (op === 'TJ') {
      const a = stack.find((x) => x.t === 'arr');
      for (const el of (a ? a.v : [])) {
        if (el.t === 'str') line += decode(el.v, font);
        else if (el.t === 'num' && el.v < -180 && !/\s$/.test(line)) line += ' ';
      }
    } else if (op === 'Td' || op === 'TD') {
      const [tx, ty] = nums.slice(-2);
      if (ty) newY((lastY ?? 0) + ty);
      else if (tx > 0 && line && !/\s$/.test(line)) line += ' ';
    } else if (op === 'Tm') {
      newY(nums[5] ?? 0);
    } else if (op === 'T*') {
      flush();
    } else if (op === 'ET') {
      // keep line open: next BT on the same baseline continues it
    }
    stack.length = 0;
  }
  flush();
}

function extractPdfText(buf) {
  const head = buf.subarray(0, 1024).toString('latin1');
  if (!head.includes('%PDF-')) throw new Error('Not a PDF file');
  const all = buf.toString('latin1');
  if (/\/Encrypt\s/.test(all)) throw new Error('This PDF is password-protected or encrypted');
  if (/\/Type\s*\/ObjStm/.test(all) && !/\bBT\b/.test(all)) { /* may still work via streams below */ }

  const objs = readObjects(buf);
  const dictOf = (num) => (objs.get(num) || {}).dict || '';

  // Font resource name -> font object (with ToUnicode CMap when present).
  const fontCache = new Map();
  const fontObj = (num) => {
    if (fontCache.has(num)) return fontCache.get(num);
    const d = dictOf(num);
    let cmap = null;
    const tu = d.match(/\/ToUnicode\s+(\d+)\s+\d+\s+R/);
    if (tu) {
      const o = objs.get(Number(tu[1]));
      if (o && o.data) cmap = parseCMap(o.data.toString('latin1'));
    }
    const f = { cmap };
    fontCache.set(num, f);
    return f;
  };
  const fontsFor = (pageDict) => {
    const fonts = new Map();
    let res = pageDict.match(/\/Resources\s*(<<[\s\S]*?>>\s*>>|\d+\s+\d+\s+R)/);
    let resDict = res ? res[1] : '';
    if (/^\d+\s+\d+\s+R$/.test(resDict.trim())) resDict = dictOf(refs(resDict)[0]);
    let fontPart = (resDict.match(/\/Font\s*(<<[^>]*>>|\d+\s+\d+\s+R)/) || [])[1] || '';
    if (/^\d+\s+\d+\s+R$/.test(fontPart.trim())) fontPart = dictOf(refs(fontPart)[0]);
    for (const m of fontPart.matchAll(/\/([^\s/<>[\]]+)\s+(\d+)\s+\d+\s+R/g)) fonts.set(m[1], fontObj(Number(m[2])));
    return fonts;
  };

  // Pages in document order via the page tree; fall back to object order.
  const pages = [];
  const visit = (num, inherited, depth = 0) => {
    if (depth > 20) return;
    const d = dictOf(num);
    const res = d.includes('/Resources') ? d : inherited;
    if (/\/Type\s*\/Pages\b/.test(d)) {
      const kids = (d.match(/\/Kids\s*\[([^\]]*)\]/) || [])[1];
      refs(kids).forEach((k) => visit(k, res, depth + 1));
    } else if (/\/Type\s*\/Page\b/.test(d)) pages.push({ num, dict: d, resDict: res });
  };
  const catalog = [...objs.entries()].find(([, o]) => /\/Type\s*\/Catalog\b/.test(o.dict));
  const rootPages = catalog && refs((catalog[1].dict.match(/\/Pages\s+\d+\s+\d+\s+R/) || [''])[0])[0];
  if (rootPages) visit(rootPages, '');
  if (!pages.length) for (const [num, o] of objs) if (/\/Type\s*\/Page\b/.test(o.dict)) pages.push({ num, dict: o.dict, resDict: o.dict });

  const lines = [];
  for (const pg of pages) {
    const fonts = fontsFor(pg.dict.includes('/Resources') ? pg.dict : pg.resDict);
    const c = pg.dict.match(/\/Contents\s*(\[[^\]]*\]|\d+\s+\d+\s+R)/);
    for (const r of refs(c ? c[1] : '')) {
      const o = objs.get(r);
      if (o && o.data) extractContent(o.data.toString('latin1'), fonts, lines);
    }
  }
  const text = lines.join('\n').replace(/\u00a0/g, ' ').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '').trim();
  if (text.replace(/\s/g, '').length < 30) throw new Error('No readable text found (the PDF may be a scanned image)');
  return text;
}

module.exports = { extractPdfText };
