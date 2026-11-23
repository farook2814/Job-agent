'use strict';
// Turns a tailored resume.html into resume.pdf with Chrome (or Edge) running hidden, in a throw-away profile.
// The resume page already hides its "tip" box when printing, and uses a single plain column that ATS systems read well.
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFile } = require('child_process');
const { pathToFileURL } = require('url');
const { findChrome } = require('./browser');

function findEdge() {
  const e = process.env;
  return [
    path.join(e.ProgramFiles || 'C:\\Program Files', 'Microsoft\\Edge\\Application\\msedge.exe'),
    path.join(e['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Microsoft\\Edge\\Application\\msedge.exe'),
  ].find((p) => { try { return fs.existsSync(p); } catch { return false; } }) || null;
}

const isPdf = (file) => {
  try { const fd = fs.openSync(file, 'r'); const b = Buffer.alloc(5); fs.readSync(fd, b, 0, 5, 0); fs.closeSync(fd); return b.toString() === '%PDF-'; } catch { return false; }
};

// One at a time: several Chrome windows at once make PDF output flaky.
let chain = Promise.resolve();
function render(htmlFile, pdfFile) {
  const run = () => new Promise((resolve, reject) => {
    const browser = findChrome() || findEdge();
    if (!browser) return reject(new Error('Chrome or Edge is needed to create the PDF resume'));
    const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ja-chrome-'));
    const tmp = `${pdfFile}.tmp`;
    try { fs.rmSync(tmp, { force: true }); } catch { /* none */ }
    const args = ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', `--user-data-dir=${profileDir}`,
      '--no-pdf-header-footer', `--print-to-pdf=${tmp}`, pathToFileURL(htmlFile).href];
    execFile(browser, args, { timeout: 60000, windowsHide: true }, (err) => {
      setTimeout(() => fs.rm(profileDir, { recursive: true, force: true }, () => {}), 2000);
      if (!isPdf(tmp)) { try { fs.rmSync(tmp, { force: true }); } catch { /* none */ } return reject(new Error(`Could not create the PDF resume${err ? ` (${String(err.message).split('\n')[0]})` : ''}`)); }
      try { fs.renameSync(tmp, pdfFile); } catch (e) { return reject(e); }
      resolve(pdfFile);
    });
  });
  const p = chain.then(run, run);
  chain = p.catch(() => {});
  return p;
}

module.exports = { render, isPdf };
