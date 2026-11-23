'use strict';
// Job Agent always opens in Google Chrome. Falls back to the default browser only if Chrome isn't installed.
const fs = require('fs');
const path = require('path');
const { spawn, execFile } = require('child_process');

const env = process.env;
const CHROME_PATHS = [
  env.CHROME_PATH,
  path.join(env.ProgramFiles || 'C:\\Program Files', 'Google\\Chrome\\Application\\chrome.exe'),
  path.join(env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Google\\Chrome\\Application\\chrome.exe'),
  path.join(env.LOCALAPPDATA || '', 'Google\\Chrome\\Application\\chrome.exe'),
].filter(Boolean);

let cached;
function findChrome() {
  if (cached !== undefined) return cached;
  cached = CHROME_PATHS.find((p) => { try { return fs.existsSync(p); } catch { return false; } }) || null;
  return cached;
}

// Opens a web address or an HTML file in Chrome. Returns true if Chrome was used.
function openInChrome(target) {
  const chrome = findChrome();
  if (!chrome) return false;
  try {
    // Arguments are passed directly, without a shell. A running Chrome opens it as a new tab.
    spawn(chrome, [target], { detached: true, stdio: 'ignore', windowsHide: false }).unref();
    return true;
  } catch {
    return false;
  }
}

// Windows notifications open "protocol" links with the default browser. A per-user "jobagent:" link
// that starts Chrome makes clicking a notification open Job Agent in Chrome too.
// It lives under HKEY_CURRENT_USER only (no admin rights); Windows Settings > Apps > Default apps lists it.
const PROTOCOL = 'jobagent';
let registered = null;
function registerChromeProtocol(appUrl) {
  if (process.platform !== 'win32') return Promise.resolve(false);
  const chrome = findChrome();
  if (!chrome) return Promise.resolve(false);
  const key = `HKCU\\Software\\Classes\\${PROTOCOL}`;
  const command = `"${chrome}" "${appUrl}"`;
  if (registered === command) return Promise.resolve(true);
  const reg = (args) => new Promise((resolve) => execFile('reg.exe', args, { windowsHide: true }, (err) => resolve(!err)));
  return Promise.all([
    reg(['add', key, '/ve', '/d', 'URL:Job Agent', '/f']),
    reg(['add', key, '/v', 'URL Protocol', '/d', '', '/f']),
    reg(['add', `${key}\\shell\\open\\command`, '/ve', '/d', command, '/f']),
  ]).then((r) => {
    const ok = r.every(Boolean);
    if (ok) registered = command;
    return ok;
  });
}

module.exports = { findChrome, openInChrome, registerChromeProtocol, PROTOCOL };
