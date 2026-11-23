'use strict';
// Minimal, dependency-free text extraction from .docx files.
// A .docx is a zip archive; the body text lives in word/document.xml.
const zlib = require('zlib');

const MAX_XML = 20 * 1024 * 1024; // guard against zip bombs

function extractDocxText(buf) {
  if (buf.length < 22 || buf.readUInt32LE(0) !== 0x04034b50) throw new Error('Not a valid .docx file');

  // Locate the End Of Central Directory record (scan back over a possible comment).
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('Not a valid .docx file (zip directory missing)');

  const count = buf.readUInt16LE(eocd + 10);
  let off = buf.readUInt32LE(eocd + 16);
  for (let n = 0; n < count && off + 46 <= buf.length; n++) {
    if (buf.readUInt32LE(off) !== 0x02014b50) break;
    const method = buf.readUInt16LE(off + 10);
    const csize = buf.readUInt32LE(off + 20);
    const nameLen = buf.readUInt16LE(off + 28);
    const extraLen = buf.readUInt16LE(off + 30);
    const commentLen = buf.readUInt16LE(off + 32);
    const localOff = buf.readUInt32LE(off + 42);
    // Some zip writers (e.g. older .NET) store paths with backslashes.
    const name = buf.toString('utf8', off + 46, off + 46 + nameLen).replace(/\\/g, '/');

    if (name === 'word/document.xml') {
      const start = localOff + 30 + buf.readUInt16LE(localOff + 26) + buf.readUInt16LE(localOff + 28);
      const data = buf.subarray(start, start + csize);
      let xml;
      if (method === 8) xml = zlib.inflateRawSync(data, { maxOutputLength: MAX_XML });
      else if (method === 0) xml = data;
      else throw new Error('Unsupported .docx compression');
      return xmlToText(xml.toString('utf8'));
    }
    off += 46 + nameLen + extraLen + commentLen;
  }
  throw new Error('No document text found in this .docx');
}

function xmlToText(xml) {
  return xml
    .replace(/<w:tab\/>/g, '\t')
    .replace(/<w:br[^>]*\/>/g, '\n')
    .replace(/<\/w:p>/g, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, '&')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

module.exports = { extractDocxText };
