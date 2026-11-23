#!/usr/bin/env node
'use strict';
// Builds dist/JobAgent.zip: a ready-to-run copy of Job Agent for someone else.
// Includes the app code and a bundled Node.js runtime. Never includes your personal data
// (profile, resume, tracker, generated documents, alerts, notification history, job lists).
//
//   node tools/make-share-package.js
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const DIST = path.join(ROOT, 'dist');
const OUT = path.join(DIST, 'JobAgent');
const ZIP = path.join(DIST, 'JobAgent.zip');

// Allow-list: only these are copied. Everything else (your data) stays behind.
const INCLUDE = [
  'agent.js', 'server.js', 'package.json', 'Start Job Agent.bat', 'Start Job Agent (background).vbs', 'Stop Job Agent.bat',
  'profile.template.json', 'README.md',
  'lib', 'public', 'jobs/TEMPLATE.txt',
];

function copy(rel) {
  const src = path.join(ROOT, rel);
  const dst = path.join(OUT, rel);
  if (!fs.existsSync(src)) throw new Error(`Missing ${rel}`);
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  fs.cpSync(src, dst, { recursive: true, filter: (p) => !/(^|[\\/])zz[^\\/]*\.html$/.test(p) }); // skip temporary test pages
}

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out); else out.push(p);
  }
  return out;
}

function main() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.rmSync(ZIP, { force: true });
  fs.mkdirSync(OUT, { recursive: true });

  for (const rel of INCLUDE) copy(rel);
  fs.mkdirSync(path.join(OUT, 'jobs', 'inbox'), { recursive: true });

  // Bundled runtime, so the other person doesn't need to install Node.js.
  fs.mkdirSync(path.join(OUT, 'runtime'), { recursive: true });
  fs.copyFileSync(process.execPath, path.join(OUT, 'runtime', 'node.exe'));
  fs.writeFileSync(path.join(OUT, 'runtime', 'ABOUT.txt'),
    `Node.js ${process.version} (MIT licence, https://nodejs.org) is bundled so Job Agent runs without installing anything.\r\n`);

  fs.copyFileSync(path.join(ROOT, 'tools', 'HOW TO USE.txt'), path.join(OUT, 'HOW TO USE.txt'));

  // Safety check: refuse to build if any of the current user's personal details ended up in the package.
  const secrets = [];
  try {
    const p = JSON.parse(fs.readFileSync(path.join(ROOT, 'profile.json'), 'utf8'));
    const c = p.contact || {};
    secrets.push(c.name, c.email, c.phone, c.linkedin, c.github, p.resumeFile && p.resumeFile.name);
    if (c.phone) secrets.push(c.phone.replace(/\D/g, '').slice(-10));
  } catch { /* no profile on this machine */ }
  const needles = secrets.filter((s) => s && String(s).trim().length >= 5).map((s) => String(s).toLowerCase());
  const forbiddenFiles = ['profile.json', 'tracker.csv', 'feed.json', 'notify.json', 'alerts.json'];
  const problems = [];
  for (const f of walk(OUT)) {
    const rel = path.relative(OUT, f);
    if (forbiddenFiles.includes(path.basename(f)) || /^(resume|output)[\\/]/.test(rel) || /^jobs[\\/]processed/.test(rel)) problems.push(`personal file included: ${rel}`);
    if (f.endsWith('node.exe')) continue;
    const text = fs.readFileSync(f, 'utf8').toLowerCase();
    for (const n of needles) if (text.includes(n)) problems.push(`"${n}" found in ${rel}`);
  }
  if (problems.length) {
    fs.rmSync(OUT, { recursive: true, force: true });
    console.error('STOPPED: personal data would have been shared:\n - ' + problems.join('\n - '));
    process.exit(1);
  }

  // Zip with Windows' built-in tools (paths passed as arguments, not interpolated).
  execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
    "$ProgressPreference='SilentlyContinue'; Compress-Archive -LiteralPath $env:JA_SRC -DestinationPath $env:JA_ZIP -CompressionLevel Optimal"],
  { stdio: 'inherit', env: { ...process.env, JA_SRC: OUT, JA_ZIP: ZIP } });

  const files = walk(OUT).length;
  const mb = (fs.statSync(ZIP).size / 1048576).toFixed(1);
  console.log(`Built ${ZIP}\n  ${files} files, ${mb} MB. Checked: no personal data inside.`);
}

main();
