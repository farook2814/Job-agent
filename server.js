#!/usr/bin/env node
'use strict';
// Local web app for the Job Application Agent. Runs only on this computer (127.0.0.1).
const http = require('http');
const fs = require('fs');
const path = require('path');
const core = require('./lib/core');
const { openTarget } = require('./lib/util');
const { SKILLS } = require('./lib/skills');
const alerts = require('./lib/alerts');
const feed = require('./lib/feed');
const LOC = require('./lib/locations');
const { quickMatch, topPick } = require('./lib/score');
const FIELDS = require('./lib/fields');
const notify = require('./lib/notify');

feed.onUpdate(notify.onFeedUpdate);
// Tells you (Windows notification + phone) when searching has quietly stopped working, and when it recovers.
// Waits until a check has finished since this app started, so a PC that was off for days doesn't raise a false alarm.
async function watchHealth() {
  await notify.resolvePhoneChat();
  const last = feed.getLastRun();
  // No alarm while offline or while the after-wake check hasn't finished: that's not the sites failing.
  if (feed.isRunning() || !last || last.offline || feed.isOffline()) return;
  // Only judge after a check that finished recently. After sleep the last check is old, so wait for the catch-up.
  const hours = notify.intervalMinutes() / 60;
  if (Date.now() - new Date(last.finishedAt) > Math.max(2 * hours, 2) * 3600e3) return;
  const h = feed.getHealth(hours);
  if (h.stalled) {
    await notify.sendSystemAlert('stalled', 'Job Agent cannot find new jobs', [
      `${h.text}.`,
      'Check your internet connection. Open Job Agent for the status of each job site.',
    ]);
  } else {
    await notify.clearSystemAlert('stalled', 'Job Agent is searching again', ['New jobs are being checked normally.']);
  }
  // A single site that has stopped returning jobs (probably changed its page layout).
  for (const s of h.sources) {
    if (s.status === 'bad') await notify.sendSystemAlert(`source-${s.key}`, `${s.name} may have stopped working`, [s.text], 24);
    else await notify.clearSystemAlert(`source-${s.key}`);
  }
}

let prefSearchTimer = null;
const prefKey = (p) => JSON.stringify([(p.targetRoles || []).slice(0, 3), LOC.preferredLocations(p), p.careerFields || []]);
// New job titles, locations or career field: search for them (after a short pause, so edits can finish).
// A resume was uploaded / re-applied / undone: the job list starts empty and is searched again for this resume only.
function searchForNewResume() {
  feed.clearForNewResume();
  if (process.argv.includes('--no-feed') || !feed.hasResume(core.loadProfile())) return false;
  clearTimeout(prefSearchTimer);
  prefSearchTimer = setTimeout(() => feed.refresh({ queueIfBusy: true }), 1500);
  return true;
}
function searchIfPrefsChanged(before, delay = 3000) {
  if (process.argv.includes('--no-feed') || prefKey(before) === prefKey(core.loadProfile())) return false;
  clearTimeout(prefSearchTimer);
  prefSearchTimer = setTimeout(() => feed.refresh({ queueIfBusy: true }), delay);
  return true;
}
const { normalizeLink } = require('./lib/util');

// Follow-up reminder: once a day (9:00-20:00), when applications are 5+ days old with no follow-up yet.
async function remindFollowUps() {
  const h = new Date().getHours();
  if (h < 9 || h >= 20) return;
  const due = core.followUpsDue();
  if (!due.length) { await notify.clearSystemAlert('followups'); return; }
  const list = due.slice(0, 5).map((x) => `${x.company} - ${x.title} (applied ${x.days} days ago)`);
  await notify.sendSystemAlert('followups', `Follow up on ${due.length} application${due.length > 1 ? 's' : ''}`, [
    ...list, ...(due.length > 5 ? [`+${due.length - 5} more`] : []),
    'Open Job Agent > My Applications: each job has a follow-up message ready to copy.',
  ], 20);
}

// Optional "--tab=alerts" opens the app on a specific tab (used by the daily reminder).
const tabArg = (process.argv.find((a) => a.startsWith('--tab=')) || '').slice(6);
// A query string (not #hash) survives being opened through Windows shell handlers.
const START_PATH = ['jobs', 'add', 'tracker', 'profile', 'alerts'].includes(tabArg) ? `/?tab=${tabArg}` : '';

const HOST = '127.0.0.1';
// Own variable name, so a generic PORT set by other tools never moves the app off 4321.
const PORT = Number(process.env.JOB_AGENT_PORT) || 4321;
const PUBLIC = path.join(__dirname, 'public');
const MAX_BODY = 1024 * 1024; // 1 MB
const ID_RE = /^J\d{3,}$/i;

const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml' };

function send(res, status, body, type = 'application/json; charset=utf-8') {
  const data = typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body);
  res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
  res.end(data);
}

function readBody(req, limit = MAX_BODY) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on('data', (c) => {
      size += c.length;
      if (size > limit) { reject(new core.AppError('Request too large', 413)); req.destroy(); return; }
      chunks.push(c);
    });
    req.on('end', () => {
      if (!chunks.length) return resolve({});
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); } catch { reject(new core.AppError('Invalid JSON')); }
    });
    req.on('error', reject);
  });
}

function serveStatic(res, file) {
  // Prevent path traversal: resolved file must live inside /public.
  const full = path.resolve(PUBLIC, '.' + file);
  if (!full.startsWith(PUBLIC + path.sep) || !fs.existsSync(full) || fs.statSync(full).isDirectory()) return send(res, 404, 'Not found', 'text/plain');
  send(res, 200, fs.readFileSync(full), MIME[path.extname(full)] || 'application/octet-stream');
}

async function handleApi(req, res, url) {
  const parts = url.pathname.split('/').filter(Boolean); // ['api', ...]
  const m = req.method;

  // Blocks other websites from silently calling this local API (custom header forces a CORS preflight we never allow).
  if (m !== 'GET' && req.headers['x-job-agent'] !== '1') throw new core.AppError('Forbidden', 403);

  if (parts[1] === 'jobs' && parts.length === 2) {
    if (m === 'GET') {
      const due = new Map(core.followUpsDue().map((x) => [x.id, x.days]));
      const prepared = require('./lib/prepare').load();
      return send(res, 200, { jobs: core.listJobs().map((r) => ({ ...r, followUpDays: due.has(r.ID) ? due.get(r.ID) : null, prepared: !!prepared[r.ID] && r.Status === 'Ready' })), statuses: core.STATUSES });
    }
    if (m === 'POST') return send(res, 201, core.addJob(await readBody(req)));
  }
  if (parts[1] === 'preview' && m === 'POST') return send(res, 200, core.previewJob(await readBody(req)));
  if (parts[1] === 'skills' && m === 'GET') {
    return send(res, 200, { skills: SKILLS.map(({ key, label, group }) => ({ key, label, group })) });
  }
  if (parts[1] === 'rebuild' && m === 'POST') return send(res, 200, { rebuilt: core.rebuildAll() });

  // ---- Recent jobs feed (home page)
  if (parts[1] === 'feed') {
    if (parts.length === 2 && m === 'GET') {
      const f = feed.getFeed({ intervalHours: notify.intervalMinutes() / 60 });
      // Jobs you've already applied to (by link) count as read and carry their status.
      const byLink = new Map(core.listJobs().map((r) => [normalizeLink(r['Application Link']), r]));
      const me = core.loadProfile();
      const brief = (j) => {
        const match = quickMatch(j, me);
        return { id: j.id, title: j.title, company: j.company, location: j.location, experience: j.experience, source: j.source, site: j.site, region: j.region, locKey: j.locKey, posted: j.posted, link: j.link, firstSeen: j.firstSeen, match, ...topPick(j, match, me) };
      };
      // Every job from your searches is shown. Jobs that may not fit (other field, too senior, more experience)
      // carry the reason in fitReason, so you can judge them yourself. Top picks are only jobs that fit.
      const row = (j, fitReason) => {
        const r = byLink.get(normalizeLink(j.link));
        const b = brief(j);
        return { ...b, topPick: b.topPick && !fitReason, fitReason, pinned: !!j.pinned, unread: !!j.unread && !r, trackedId: r ? r.ID : null, status: r ? r.Status : null };
      };
      const age = (x) => (x.ageHours === null || x.ageHours === undefined ? 1e9 : x.ageHours);
      // Only jobs related to your resume: other career fields (for example testing jobs after you upload a
      // Data Analyst resume) are left out. Related jobs that are senior or ask for more experience stay, with a note.
      const related = f.hidden.filter((j) => j.pinned || !feed.offField(j, me));
      f.offFieldCount = f.hidden.length - related.length;
      f.jobs = [...f.jobs.map((j) => row(j, '')), ...related.map((j) => row(j, j.hiddenReason || ''))].sort((a, b) => age(a) - age(b));
      f.notFitCount = f.jobs.filter((j) => j.fitReason).length;
      f.hidden = [];
      f.hiddenCount = 0;
      f.locations = LOC.publicList();
      f.preferred = LOC.preferredLocations(me);
      return send(res, 200, f);
    }
    if (parts[2] === 'refresh' && m === 'POST') return send(res, 202, await feed.refresh({ manual: true }));
    // Mark jobs as read: { ids: [...] } or { all: true }.
    if (parts[2] === 'seen' && m === 'POST') {
      const b = await readBody(req);
      return send(res, 200, feed.markSeen({ ids: Array.isArray(b.ids) ? b.ids.slice(0, 500) : [], all: !!b.all }));
    }
    // "Show in my list" for a job your filters hid.
    if (parts[2] === 'pin' && m === 'POST') {
      const b = await readBody(req);
      if (!feed.pinJob(String(b.id || ''))) throw new core.AppError('That job is no longer in the list', 404);
      return send(res, 200, { ok: true });
    }
    if (parts[2] === 'apply' && m === 'POST') {
      const b = await readBody(req);
      const j = feed.findFeedJob(String(b.id || ''));
      if (!j) throw new core.AppError('This job is no longer in the list. Refresh and try again.', 404);
      let id;
      try { id = core.addJob(feed.trackerInput(j)).record.ID; } catch (e) {
        if (!e.duplicateId) throw e;
        id = e.duplicateId; // already tracked: reuse its tailored resume and email
      }
      feed.markSeen({ ids: [j.id] });
      return send(res, 200, { ...core.markApplied(id, !!b.force), id });
    }
  }

  // ---- New-job notifications
  if (parts[1] === 'notify') {
    if (parts.length === 2 && m === 'GET') return send(res, 200, notify.getState());
    if (parts.length === 2 && m === 'PUT') return send(res, 200, notify.updateSettings(await readBody(req)));
    if (parts[2] === 'test' && m === 'POST') return send(res, 200, await notify.sendTest());
    if (parts[2] === 'read' && m === 'POST') return send(res, 200, notify.markRead());
    if (parts[2] === 'startup' && m === 'POST') return send(res, 200, notify.setStartup(!!(await readBody(req)).enabled));
    // Phone alerts (Telegram). The bot token is accepted here but never returned.
    if (parts[2] === 'phone') {
      if (parts[3] === 'connect' && m === 'POST') return send(res, 200, await notify.connectPhone((await readBody(req)).token));
      if (parts[3] === 'test' && m === 'POST') return send(res, 200, await notify.sendPhoneTest());
      if (parts.length === 3 && m === 'DELETE') return send(res, 200, notify.disconnectPhone());
    }
    // WhatsApp alerts (FetchJob). The access token is accepted here but never returned.
    if (parts[2] === 'whatsapp') {
      if (parts[3] === 'connect' && m === 'POST') {
        const b = await readBody(req);
        return send(res, 200, await notify.connectWhatsApp({ token: b.token, phoneNumberId: b.phoneNumberId, wabaId: b.wabaId, to: b.to }));
      }
      if (parts[3] === 'test' && m === 'POST') return send(res, 200, await notify.sendWhatsAppTest());
      if (parts.length === 3 && m === 'DELETE') return send(res, 200, notify.disconnectWhatsApp());
    }
  }

  // ---- Job alerts & portal profiles
  if (parts[1] === 'alerts') {
    if (parts.length === 2 && m === 'GET') return send(res, 200, { ...alerts.getAll(), reminder: await alerts.reminderStatus() });
    if (parts.length === 2 && m === 'POST') return send(res, 201, alerts.createAlert(await readBody(req)));
    if (parts[2] === 'recommended' && m === 'POST') return send(res, 200, alerts.createRecommended());
    const aid = parts[2];
    if (aid && !/^A[a-z0-9]{4,24}$/.test(aid)) throw new core.AppError('Invalid alert ID');
    if (aid && parts.length === 3 && m === 'PUT') return send(res, 200, alerts.updateAlert(aid, await readBody(req)));
    if (aid && parts.length === 3 && m === 'DELETE') return send(res, 200, alerts.deleteAlert(aid));
    if (aid && parts[3] === 'checked' && m === 'POST') return send(res, 200, alerts.markChecked(aid));
    if (aid && parts[3] === 'setup' && m === 'POST') {
      const b = await readBody(req);
      return send(res, 200, alerts.markSetUp(aid, b.portal, b.done));
    }
  }
  if (parts[1] === 'portal-profiles' && m === 'PUT') return send(res, 200, alerts.savePortalProfiles(await readBody(req)));
  if (parts[1] === 'checklist' && m === 'POST') {
    const b = await readBody(req);
    return send(res, 200, alerts.setChecklist(b.key, b.done));
  }
  if (parts[1] === 'reminder') {
    if (m === 'POST') return send(res, 200, await alerts.scheduleReminder((await readBody(req)).time));
    if (m === 'DELETE') return send(res, 200, await alerts.removeReminder());
  }

  if (parts[1] === 'resume') {
    // base64 inflates size by ~4/3, so allow 8 MB for a 5 MB file.
    if (parts[2] === 'upload' && m === 'POST') {
      const r = core.saveResumeFile(await readBody(req, 8 * 1024 * 1024));
      r.searching = searchForNewResume();
      return send(res, 200, r);
    }
    if (parts[2] === 'file' && m === 'DELETE') { const r = core.deleteResumeFile(); feed.clearForNewResume(); return send(res, 200, r); }
    if (parts[2] === 'extract' && m === 'POST') return send(res, 200, core.extractStoredResume());
    if (parts[2] === 'apply' && m === 'POST') {
      const before = core.loadProfile();
      const text = before.resumeText || core.extractStoredResume().text;
      const r = core.applyResumeToProfile(text);
      r.searching = feed.searchKey(before) !== feed.searchKey(core.loadProfile()) ? searchForNewResume() : false;
      return send(res, 200, r);
    }
    if (parts[2] === 'undo' && m === 'POST') {
      const r = core.undoResumeApply();
      r.searching = searchForNewResume();
      return send(res, 200, r);
    }
    if (parts[2] === 'parse' && m === 'POST') {
      const b = await readBody(req);
      return send(res, 200, core.parseResumeForProfile(b.text));
    }
    if (parts[2] === 'scan' && m === 'POST') {
      const b = await readBody(req);
      return send(res, 200, core.scanResumeText(b.text));
    }
  }

  if (parts[1] === 'profile' && parts.length === 2) {
    if (m === 'GET') {
      const profile = core.loadProfile();
      return send(res, 200, { profile, placeholders: core.profilePlaceholders(profile), fields: FIELDS.FIELDS.map(({ key, label, titles }) => ({ key, label, titles })), locations: LOC.publicList(), groups: LOC.GROUPS, preferredLocations: LOC.preferredLocations(profile) });
    }
    if (m === 'PUT') {
      const before = core.loadProfile();
      const next = await readBody(req);
      // Keep locations valid and derive the regions used in resumes and match scores.
      if (Array.isArray(next.preferredLocations)) {
        next.preferredLocations = [...new Set(next.preferredLocations.filter((k) => LOC.BY_KEY[k]))];
        if (next.preferredLocations.length) next.preferredRegions = LOC.regionsOf(next.preferredLocations);
      }
      if (Array.isArray(next.careerFields)) next.careerFields = [...new Set(next.careerFields.filter((k) => FIELDS.BY_KEY[k]))];
      if (Array.isArray(next.keywords)) next.keywords = [...new Map(next.keywords.map((s) => String(s).trim().slice(0, 40)).filter(Boolean).map((k) => [k.toLowerCase(), k])).values()].slice(0, 100);
      if (Array.isArray(next.targetRoles)) next.targetRoles = next.targetRoles.map((s) => String(s).trim().slice(0, 80)).filter(Boolean).slice(0, 10);
      // Skill levels follow your Skills list and experience (and the resume itself); there's no form for them.
      next.resumeText = before.resumeText;
      next.skills = core.deriveSkillLevels(next);
      core.saveProfile(next);
      // New job titles, locations or field: search again once you've stopped editing (20 s).
      const searching = searchIfPrefsChanged(before, 20000);
      return send(res, 200, { ok: true, rebuilt: core.rebuildAll(), searching });
    }
  }

  if (parts[1] === 'jobs' && parts[2]) {
    const id = parts[2];
    if (!ID_RE.test(id)) throw new core.AppError('Invalid job ID');
    const action = parts[3];
    if (!action && m === 'GET') return send(res, 200, core.getJobDetails(id));
    if (!action && m === 'DELETE') return send(res, 200, core.deleteJob(id));
    if (action === 'status' && m === 'POST') {
      const b = await readBody(req);
      return send(res, 200, core.setStatus(id, b.status, b.note));
    }
    if (action === 'apply' && m === 'POST') {
      const b = await readBody(req);
      return send(res, 200, core.markApplied(id, !!b.force));
    }
    if (action === 'prep' && m === 'POST') return send(res, 200, core.generatePrep(id));
    // Follow-up done (or undo): { done: true|false }
    if (action === 'followup' && m === 'POST') return send(res, 200, core.markFollowedUp(id, (await readBody(req)).done !== false));
  }
  throw new core.AppError('Not found', 404);
}

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, `http://${HOST}:${PORT}`);
    if (url.pathname.startsWith('/api/')) return await handleApi(req, res, url);

    if (url.pathname === '/resume/base' && req.method === 'GET') return send(res, 200, core.baseResumeHtml(), MIME['.html']);
    if (url.pathname === '/resume-file' && req.method === 'GET') {
      const f = core.resumeFileInfo();
      const ascii = f.name.replace(/[^\x20-\x7e]/g, '_').replace(/"/g, '');
      const disp = url.searchParams.get('view') === '1' ? 'inline' : 'attachment';
      res.writeHead(200, { 'Content-Type': f.mime, 'Content-Disposition': `${disp}; filename="${ascii}"`, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
      return res.end(fs.readFileSync(f.path));
    }
    // Tailored resume as a PDF: /resume/J001.pdf downloads it, ?view=1 opens it in the browser.
    const pdfMatch = url.pathname.match(/^\/resume\/(J\d{3,})\.pdf$/i);
    if (pdfMatch && req.method === 'GET') {
      const file = await core.ensureResumePdf(pdfMatch[1].toUpperCase());
      const ascii = core.resumePdfName(pdfMatch[1].toUpperCase()).replace(/[^\x20-\x7e]/g, '_').replace(/"/g, '');
      const disp = url.searchParams.get('view') === '1' ? 'inline' : 'attachment';
      res.writeHead(200, { 'Content-Type': 'application/pdf', 'Content-Disposition': `${disp}; filename="${ascii}"`, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
      return res.end(fs.readFileSync(file));
    }
    const resume = url.pathname.match(/^\/resume\/(J\d{3,})$/i);
    if (resume && req.method === 'GET') return send(res, 200, fs.readFileSync(core.resumeHtmlPath(resume[1])), MIME['.html']);
    if (url.pathname === '/search' && req.method === 'GET') return send(res, 200, fs.readFileSync(core.writeSearchPage()), MIME['.html']);

    if (req.method !== 'GET') return send(res, 405, 'Method not allowed', 'text/plain');
    return serveStatic(res, url.pathname === '/' ? '/index.html' : url.pathname);
  } catch (e) {
    const status = e.status || 500;
    if (status === 500) console.error(e);
    const { message, status: _s, ...extra } = e;
    send(res, status, { error: status === 500 ? `Unexpected error: ${e.message}` : message, ...extra });
  }
});

core.ensureDirs();
server.on('error', (e) => {
  if (e.code === 'EADDRINUSE') {
    console.log(`Job Agent is already running. Opening http://${HOST}:${PORT}`);
    openTarget(`http://${HOST}:${PORT}${START_PATH}`);
    setTimeout(() => process.exit(0), 500);
  } else {
    console.error(e);
    process.exit(1);
  }
});
server.listen(PORT, HOST, () => {
  const url = `http://${HOST}:${PORT}`;
  console.log(`Job Agent running at ${url}`);
  console.log('Keep this window open while you use the app. Close it (or press Ctrl+C) to stop.');
  if (!process.argv.includes('--no-open')) openTarget(url + START_PATH);
  // Keep the recent-jobs list fresh and notify about new jobs.
  // Checks every minute whether the list is older than your chosen interval (Notifications > Check every).
  if (!process.argv.includes('--no-feed')) {
    const due = () => feed.isStale(notify.scheduleMinutes() / 60);
    if (due()) feed.refresh();

    // Every 30 s: run a check when one is due, and notice when the PC was asleep or suspended
    // (the clock jumped). After waking, wait 20 s for the network, then catch up straight away.
    let lastTick = Date.now();
    let lastHealthCheck = 0;
    setInterval(() => {
      const now = Date.now();
      const gap = now - lastTick;
      lastTick = now;
      if (gap > 3 * 60e3) {
        // Always a fresh check after waking (a check cut off by sleep may have just "finished" with old data).
        // The check itself waits until the internet is back (Wi-Fi / VPN can take a minute after waking).
        console.log(`Woke up after ${Math.round(gap / 60000)} min. Catching up on new jobs in 20 seconds.`);
        feed.markWake();
        setTimeout(() => feed.refresh({ queueIfBusy: true }), 20e3).unref();
        return;
      }
      if (due()) feed.refresh();
      if (now - lastHealthCheck > 5 * 60e3) {
        lastHealthCheck = now;
        watchHealth().catch((e) => console.error('health check failed:', e.message));
        remindFollowUps().catch((e) => console.error('follow-up reminder failed:', e.message));
      }
    }, 30e3).unref();
  }
});
