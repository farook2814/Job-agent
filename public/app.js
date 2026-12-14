'use strict';
/* Job Agent - browser UI. Talks to the local server (server.py) only. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const state = { jobs: [], statuses: [], current: null, sub: 'overview', profile: null, skills: [], placeholders: [] };
const INACTIVE = ['Skipped', 'Excluded', 'Withdrawn'];
const APPLIED_STATUSES = ['Applied', 'Shortlisted', 'Interview', 'Offer', 'Rejected', 'Withdrawn'];

// ---------------------------------------------------------------- API
async function api(url, { method = 'GET', body } = {}) {
  const res = await fetch(url, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Job-Agent': '1' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  // Logged out (or the login expired): go to the login page, then come back here.
  if (res.status === 401 && data.login && !location.pathname.startsWith('/login')) {
    location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
  }
  if (!res.ok) {
    const err = new Error(data.error || `Request failed (${res.status})`);
    Object.assign(err, data, { httpStatus: res.status });
    throw err;
  }
  return data;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = `toast${isError ? ' error' : ''}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 7000 : 3500);
}

async function busy(btn, fn) {
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Working...';
  try { return await fn(); } finally { btn.disabled = false; btn.textContent = old; }
}

async function copyText(text, label = 'Copied') {
  try {
    await navigator.clipboard.writeText(text);
    toast(`${label} to clipboard`);
    return true;
  } catch {
    toast('Could not copy automatically. Select the text and press Ctrl+C.', true);
    return false;
  }
}

// ---------------------------------------------------------------- Tabs
function showTab(name) {
  for (const t of $$('.tabs [role="tab"]')) {
    const on = t.id === `tab-${name}`;
    t.setAttribute('aria-selected', on);
    t.tabIndex = on ? 0 : -1;
    $(`#${t.getAttribute('aria-controls')}`).hidden = !on;
  }
  if (name === 'tracker') renderTracker();
  if (name === 'profile') loadProfile();
  if (name === 'alerts') loadAlerts();
  if (name === 'jobs') loadFeed();
}

function wireTablist(list, onSelect) {
  const tabs = $$('[role="tab"]', list);
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => onSelect(t));
    t.addEventListener('keydown', (e) => {
      const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!d) return;
      const next = tabs[(i + d + tabs.length) % tabs.length];
      next.focus();
      onSelect(next);
    });
  });
}

// ---------------------------------------------------------------- Score rendering
function band(total, status) {
  if (status === 'Excluded' || total < 45) return 'low';
  if (total >= 75) return 'strong';
  if (total >= 60) return 'good';
  return 'stretch';
}

function chips(items, cls) {
  return `<div class="chips">${items.map((i) => `<span class="chip ${cls}">${esc(i.label)}${i.must ? ' &middot; must' : i.nice ? ' &middot; nice' : ''}${i.covered ? ' &middot; alt. known' : ''}</span>`).join('')}</div>`;
}

function renderAnalysis(a, { duplicate } = {}) {
  const b = band(a.total, a.status);
  const hasKw = a.breakdown.keywords !== null && a.breakdown.keywords !== undefined;
  const bars = [
    ...(hasKw ? [['Skills (40%)', a.breakdown.skills], ['Your keywords (10%)', a.breakdown.keywords]] : [['Skills (50%)', a.breakdown.skills]]),
    ['Experience (20%)', a.breakdown.experience], ['Role (10%)', a.breakdown.role],
    ['Location (10%)', a.breakdown.location], ['Salary (10%)', a.breakdown.salary],
  ];
  const penalties = [];
  if (a.breakdown.mustPenalty) penalties.push(`-${a.breakdown.mustPenalty} missing must-have skills`);
  if (a.breakdown.noticePenalty) penalties.push(`-${a.breakdown.noticePenalty} immediate joiners preferred`);
  const flagCls = (f) => (/no relocation/i.test(f) ? 'good' : '');
  return `
    ${duplicate ? `<p class="dup">Already in your tracker as <strong>${esc(duplicate.id)}</strong> (${esc(duplicate.status)}). Saving again will be blocked. <button class="btn small secondary" data-open="${esc(duplicate.id)}">Open ${esc(duplicate.id)}</button></p>` : ''}
    <div class="score-head">
      <div class="ring v-${b}" style="--v:${a.total}" role="img" aria-label="Match score ${a.total} out of 100"><span>${a.total}</span></div>
      <div>
        <p class="verdict v-${b}">${esc(a.verdict)}</p>
        <p class="muted">Experience asked: ${esc(a.experience || 'not stated')}<br>Salary: ${esc(a.salary || 'not stated')} &middot; Region: ${esc(a.region)}</p>
      </div>
    </div>
    ${a.reasons.length ? `<ul class="flags">${a.reasons.map((r) => `<li class="bad">Excluded: ${esc(r)}</li>`).join('')}</ul>` : ''}
    <div class="bars">${bars.map(([l, v]) => `<span>${l}</span><span class="bar"><i style="width:${v}%"></i></span><span>${v}</span>`).join('')}</div>
    ${penalties.length ? `<p class="muted">Penalties: ${penalties.map(esc).join(', ')}</p>` : ''}
    ${a.flags.length ? `<ul class="flags">${a.flags.map((f) => `<li class="${flagCls(f)}">${esc(f)}</li>`).join('')}</ul>` : ''}
    ${a.matched.length ? `<p class="section-label">Skills you match</p>${chips(a.matched, 'ok')}` : ''}
    ${hasKw ? `<p class="section-label">Your keywords found in this job (${a.keywordsMatched.length} of ${a.keywordsTotal})</p>${a.keywordsMatched.length ? chips(a.keywordsMatched.map((k) => ({ label: k })), 'ok') : '<p class="muted">None of your keywords appear in this description.</p>'}` : '<p class="muted">Tip: add <strong>Keywords</strong> on the Profile tab (or upload your resume) so they count towards matching.</p>'}
    ${a.working.length ? `<p class="section-label">Working knowledge, so be ready to explain your level</p>${chips(a.working, 'mid')}` : ''}
    ${a.missingMust.length ? `<p class="section-label">Missing must-haves</p>${chips(a.missingMust, 'bad')}` : ''}
    ${a.missingOther.length ? `<p class="section-label">Other gaps / covered by alternatives</p>${chips(a.missingOther, 'soft')}` : ''}
    <p class="muted">Missing skills are never added to your resume. If you actually have one, update it on the Profile tab.</p>`;
}

// ---------------------------------------------------------------- Tracker
async function loadJobs() {
  const r = await api('/api/jobs');
  state.jobs = r.jobs;
  state.statuses = r.statuses;
  $('#trackerCount').textContent = r.jobs.filter((j) => !INACTIVE.includes(j.Status)).length;
  const sel = $('#fStatus');
  if (sel.options.length === 1) for (const s of r.statuses) sel.add(new Option(s, s));
  renderTracker();
  renderKpis();
}

function renderTracker() {
  const q = $('#fSearch').value.trim().toLowerCase();
  const st = $('#fStatus').value;
  const all = $('#fAll').checked;
  const card = TRACKER_CARDS.find((x) => x.key === state.trackerCard);
  const rows = state.jobs
    .filter((j) => (card ? card.test(j) : st ? j.Status === st : all || !INACTIVE.includes(j.Status)))
    .filter((j) => !q || `${j.Company} ${j['Job Title']} ${j.Location} ${j.ID}`.toLowerCase().includes(q))
    .sort((a, b) => Number(b['Match Score']) - Number(a['Match Score']) || a.ID.localeCompare(b.ID));

  $('#jobsTable tbody').innerHTML = rows.map((j) => {
    const b = band(Number(j['Match Score']), j.Status);
    return `<tr data-id="${esc(j.ID)}" tabindex="0" aria-label="${esc(`${j.ID} ${j.Company} ${j['Job Title']}`)}">
      <td>${esc(j.ID)}</td>
      <td><span class="pill s-${b}">${esc(j['Match Score'])}</span></td>
      <td>${esc(j.Company)}</td>
      <td>${esc(j['Job Title'])}</td>
      <td>${esc(j.Location)}</td>
      <td>${esc(j['Experience Required'])}</td>
      <td>${esc(j['Salary Range'])}</td>
      <td><span class="status st-${esc(j.Status)}">${esc(j.Status)}</span>${j.prepared ? '<span class="prep-tag" title="Job Agent prepared this application (tailored resume PDF, email and notes). Open it, submit on the job site, then mark it Applied.">Prepared</span>' : ''}${j.followUpDays !== null && j.followUpDays !== undefined ? `<span class="fu-tag" title="Applied ${j.followUpDays} days ago with no reply. Open the job > Email tab for a follow-up message.">Follow up</span>` : ''}</td>
      <td>${esc(j['Application Date'] || '-')}</td>
      <td><button class="btn small secondary" data-open="${esc(j.ID)}">Open</button></td>
    </tr>`;
  }).join('');
  $('#noJobs').hidden = rows.length > 0;
  if (!rows.length && state.jobs.length) $('#noJobs').textContent = card ? `No applications are "${card.label}" right now.` : 'No jobs match these filters.';

  // Summary cards double as filters: click one to show only those applications, click it again to show all.
  const n = (f) => state.jobs.filter(f).length;
  $('#stats').innerHTML = TRACKER_CARDS
    .filter((x) => x.key !== 'followup' || n(x.test))
    .map((x) => {
      const on = state.trackerCard === x.key;
      return `<button type="button" class="stat stat-btn${x.key === 'followup' ? ' stat-due' : ''}${on ? ' on' : ''}" data-card="${x.key}" aria-pressed="${on}" title="${on ? 'Show all applications' : `Show only: ${esc(x.label)}`}"><b>${n(x.test)}</b> ${esc(x.label)}</button>`;
    }).join('')
    + (card ? '<button type="button" class="btn ghost small" data-card="">Show all</button>' : '');
  $('#trackerFilterNote').hidden = !card;
  $('#trackerFilterNote').textContent = card ? `Showing ${rows.length} "${card.label}" application${rows.length === 1 ? '' : 's'}${q ? ' matching your search' : ''}. ${card.hint}` : '';
}

// The summary cards on My Applications and what each one shows.
const hasFollowUp = (j) => j.followUpDays !== null && j.followUpDays !== undefined;
const TRACKER_CARDS = [
  { key: 'ready', label: 'Ready', test: (j) => j.Status === 'Ready', hint: 'Prepared, not submitted yet: open one, submit on the job site, then mark it Applied.' },
  { key: 'applied', label: 'Applied', test: (j) => j.Status === 'Applied', hint: 'Submitted and waiting for a reply.' },
  { key: 'interviewing', label: 'Interviewing', test: (j) => ['Shortlisted', 'Interview'].includes(j.Status), hint: 'Shortlisted or interviewing: open one for its interview prep.' },
  { key: 'offers', label: 'Offers', test: (j) => j.Status === 'Offer', hint: 'Jobs that made you an offer.' },
  { key: 'followup', label: 'Follow-ups due', test: hasFollowUp, hint: 'Applied 5+ days ago with no reply: open one > Email tab for a follow-up message.' },
];
function setTrackerCard(key) {
  state.trackerCard = key && state.trackerCard !== key ? key : '';
  if (state.trackerCard) { $('#fStatus').value = ''; } // the card replaces the status dropdown
  renderTracker();
}

// ---------------------------------------------------------------- Job dialog
async function openJob(id) {
  try {
    state.current = await api(`/api/jobs/${encodeURIComponent(id)}`);
  } catch (e) { toast(e.message, true); return; }
  const { record } = state.current;
  $('#dlgTitle').textContent = `${record.ID} - ${record['Job Title']}`;
  $('#dlgSub').textContent = `${record.Company} · ${record.Location} · ${record.Status}${record['Application Date'] ? ` · applied ${record['Application Date']}` : ''}`;
  const sel = $('#dlgStatus');
  sel.innerHTML = state.statuses.map((s) => `<option${s === record.Status ? ' selected' : ''}>${esc(s)}</option>`).join('');
  $('#dlgNote').value = '';
  $('#dlgApply').hidden = record.Status === 'Excluded';
  const dlg = $('#jobDialog');
  if (!dlg.open) dlg.showModal();
  selectSub(state.sub || 'overview');
}

function selectSub(name) {
  state.sub = name;
  for (const b of $$('.subtabs [role="tab"]')) {
    const on = b.dataset.sub === name;
    b.setAttribute('aria-selected', on);
    b.tabIndex = on ? 0 : -1;
  }
  const d = state.current;
  const r = d.record;
  const body = $('#dlgBody');
  if (name === 'overview') {
    body.innerHTML = `${renderAnalysis(d.analysis)}
      <p class="section-label">Details</p>
      <p>Link: ${r['Application Link'] ? `<a href="${esc(r['Application Link'])}" target="_blank" rel="noopener">${esc(r['Application Link'])}</a>` : 'not provided'}<br>
      Source: ${esc(r.Source || '-')} &middot; Posted: ${esc(r.Posted || '-')}<br>
      Recruiter: ${esc(r['Recruiter Contact'] || '-')}<br>
      Notes: ${esc(r.Notes || '-')}</p>`;
  } else if (name === 'email') {
    if (!d.email) { body.innerHTML = '<p class="muted">No email for excluded jobs.</p>'; return; }
    const emailMatch = (r['Recruiter Contact'] || '').match(/[\w.+-]+@[\w-]+\.[\w.-]+/);
    const [subjLine, ...rest] = d.email.split('\n');
    const subject = subjLine.replace(/^Subject:\s*/, '');
    const text = rest.join('\n').trim();
    body.innerHTML = `
      <div class="actions" style="margin-top:0">
        <button class="btn primary" id="cpEmail">Copy email</button>
        <button class="btn secondary" id="cpSubject">Copy subject</button>
        ${emailMatch ? `<a class="btn secondary" href="mailto:${esc(emailMatch[0])}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(text)}">Open in mail app</a>` : ''}
      </div>
      <p class="section-label">Subject</p><pre class="plain">${esc(subject)}</pre>
      <p class="section-label">Body</p><pre class="plain">${esc(text)}</pre>
      <p class="muted">Attach the PDF resume. Keep the email short. Recruiters skim it in about 10 seconds.</p>
      ${outreachHtml(d)}`;
    $('#cpEmail').onclick = () => copyText(text, 'Email copied');
    $('#cpSubject').onclick = () => copyText(subject, 'Subject copied');
    wireOutreach(d);
  } else if (name === 'resume') {
    if (!d.hasResume) { body.innerHTML = '<p class="muted">No resume is generated for excluded jobs.</p>'; return; }
    body.innerHTML = `
      <div class="actions" style="margin-top:0">
        <a class="btn primary" href="/resume/${esc(r.ID)}.pdf" download>Download resume PDF</a>
        <a class="btn secondary" href="/resume/${esc(r.ID)}" target="_blank" rel="noopener">Preview</a>
        <button class="btn secondary" id="cpResume">Copy plain text</button>
      </div>
      <p class="muted">This resume is written for this job's description: your matching skills first, the experience that fits it ranked on top. Upload the PDF on the application page. Plain text works for portal forms that ask you to paste your resume.</p>
      <iframe class="resume-frame" title="Tailored resume preview" src="/resume/${esc(r.ID)}"></iframe>`;
    $('#cpResume').onclick = () => copyText(d.resumeText, 'Resume text copied');
  } else if (name === 'prep') {
    body.innerHTML = d.prep
      ? `<div class="actions" style="margin-top:0"><button class="btn secondary" id="genPrep">Regenerate</button></div><div class="md">${md(d.prep)}</div>`
      : `<p>Interview prep is generated automatically when you set the status to Shortlisted or Interview. You can also generate it now.</p>
         <button class="btn primary" id="genPrep">Generate interview prep</button>`;
    $('#genPrep').onclick = (e) => busy(e.target, async () => {
      try {
        const p = await api(`/api/jobs/${r.ID}/prep`, { method: 'POST' });
        d.prep = p.markdown;
        selectSub('prep');
      } catch (err) { toast(err.message, true); }
    });
  } else if (name === 'jd') {
    body.innerHTML = `<pre class="plain">${esc(d.job.description)}</pre>`;
  }
}

async function updateStatus() {
  const r = state.current.record;
  await busy($('#dlgUpdate'), async () => {
    try {
      const res = await api(`/api/jobs/${r.ID}/status`, { method: 'POST', body: { status: $('#dlgStatus').value, note: $('#dlgNote').value } });
      toast(`${r.ID} set to ${res.record.Status}${res.prep ? '. Interview prep is ready.' : ''}`);
      await loadJobs();
      state.sub = res.prep ? 'prep' : state.sub;
      await openJob(r.ID);
    } catch (e) { toast(e.message, true); }
  });
}

// Apply: server checks duplicates / exclusions / placeholders first, then a dialog
// lets the user open the resume and portal (opened by a click, so pop-up blockers allow it).
// ---------------------------------------------------------------- Recent jobs (home)
state.feed = null;
let feedPoll = null;

// "NEW" tags come from the server's unread state (jobs you haven't opened, applied to or marked as seen).
state.knownFeed = null;

async function loadFeed() {
  try { state.feed = await api('/api/feed'); } catch (e) { $('#feedStatus').textContent = e.message; return; }
  const st = $('#searchedTitles');
  const titles = (state.feed.plan && state.feed.plan.titles) || [];
  if (st) st.textContent = titles.length ? `Searched now: ${titles.join(', ')}` : '';
  // Detect a finished check (manual or scheduled) since the last time this page looked.
  const run = state.feed.lastRun;
  const runAt = run ? run.finishedAt : null;
  const firstLook = state.lastRunSeen === undefined;
  const finished = !firstLook && !state.feed.running && runAt && runAt !== state.lastRunSeen;
  if (!state.feed.running) state.lastRunSeen = runAt;
  if (finished) state.flashIds = new Set(run.newIds || []);
  renderFeed();
  if (finished) onCheckFinished(run);
  else if (firstLook && runAt) showLastCheck(run);
  clearTimeout(feedPoll);
  if (state.feed.running) feedPoll = setTimeout(loadFeed, 3000); // live progress while collecting
}

// ---- Home page filters
const FILTER_IDS = ['fTitle', 'fLocation', 'fExp', 'feedSource', 'fNoExp', 'feedHideApplied', 'fSort', 'fUnread', 'fTop', 'fFit'];

// Resume match cell: % plus why (skills and keywords from your resume found in the posting).
function matchCell(m) {
  if (!m) return '<span class="m-none" title="The posting text is too short to compare with your resume. Open it to check.">Not enough info</span>';
  const cls = m.pct >= 70 ? 'm-high' : m.pct >= 45 ? 'm-mid' : 'm-low';
  const why = [...m.have, ...m.keywords.filter((k) => !m.have.some((h) => h.toLowerCase().includes(k.toLowerCase())))];
  const tip = `${why.length ? `Matches your resume: ${why.join(', ')}` : 'Few of your skills are mentioned'}${m.missing.length ? `\nMissing must-haves: ${m.missing.join(', ')}` : ''}${m.thin ? '\n(Estimate from a short job card. Open the job for the full description.)' : ''}`;
  return `<span class="match-pill ${cls}" title="${esc(tip)}">${m.thin ? '~' : ''}${esc(m.pct)}%</span>`
    + (why.length ? `<div class="match-why">${esc(why.slice(0, 3).join(', '))}${why.length > 3 ? ` +${why.length - 3}` : ''}</div>` : '');
}

// "2-6 yrs" -> [2, 6], "3+ yrs" -> [3, 99], "0 yrs" -> [0, 0], "Not stated" -> null
function expRange(s) {
  const t = String(s || '');
  let m = t.match(/(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)/);
  if (m) return [Number(m[1]), Number(m[2])];
  m = t.match(/(\d+(?:\.\d+)?)\s*\+/);
  if (m) return [Number(m[1]), 99];
  m = t.match(/(\d+(?:\.\d+)?)/);
  return m ? [Number(m[1]), Number(m[1])] : null;
}

// Same rule as notifications: by region, by the location a job was searched in, or by its location text.
const locRegexCache = {};
function locationMatches(job, choice) {
  if (!choice) return true;
  if (choice.startsWith('region:')) return job.region === choice.slice(7);
  if (job.locKey === choice) return true;
  const l = ((state.feed && state.feed.locations) || []).find((x) => x.key === choice);
  if (!l) return false;
  locRegexCache[choice] = locRegexCache[choice] || new RegExp(l.re, 'i');
  return locRegexCache[choice].test(job.location || '');
}

// Comma-separated alternatives; every word of one alternative must appear in the title.
function titleTerms(q) {
  return q.toLowerCase().split(',').map((t) => t.trim().split(/\s+/).filter(Boolean)).filter((w) => w.length);
}
function titleMatches(title, terms) {
  if (!terms.length) return true;
  const t = title.toLowerCase();
  return terms.some((words) => words.every((w) => t.includes(w)));
}
function highlight(title, terms) {
  const words = [...new Set(terms.flat())].filter((w) => w.length > 1).sort((a, b) => b.length - a.length);
  if (!words.length) return esc(title);
  const re = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
  return esc(title).replace(re, '<mark>$1</mark>'); // safe: escaping never creates letters/digits
}

// Location dropdown: each region you search (India, UAE, UK, Europe, Remote), then its places, with job counts.
function fillLocationOptions(jobs) {
  const sel = $('#fLocation');
  let cur = sel.value || localStorage.getItem('feed:fLocation') || '';
  const locs = (state.feed && state.feed.locations) || [];
  const legacy = locs.find((l) => l.label === cur); // older saved choice like "Chennai"
  if (legacy) cur = legacy.key;
  const count = (choice) => jobs.filter((j) => locationMatches(j, choice)).length;
  const groups = ['India', 'Remote', 'UAE', 'UK', 'Europe'];
  let html = `<option value="">All locations (${jobs.length})</option>`;
  for (const g of groups) {
    const n = count(`region:${g}`);
    const places = locs.filter((l) => l.group === g && !/anywhere/.test(l.label)).map((l) => [l, count(l.key)]).filter(([, c]) => c).sort((a, b) => b[1] - a[1]);
    if (!n && !places.length) continue;
    html += `<optgroup label="${esc(GROUP_LABEL[g] || g)}"><option value="region:${g}">${esc(GROUP_LABEL[g] || g)} - all (${n})</option>`
      + places.map(([l, c]) => `<option value="${esc(l.key)}">${esc(l.label)} (${c})</option>`).join('') + '</optgroup>';
  }
  if (cur && !html.includes(`value="${cur}"`)) html += `<option value="${esc(cur)}">${esc(cur.replace('region:', ''))} (0)</option>`;
  sel.innerHTML = html;
  sel.value = cur;
}

function saveFilters() {
  for (const id of FILTER_IDS) {
    const el = $(`#${id}`);
    localStorage.setItem(`feed:${id}`, el.type === 'checkbox' ? String(el.checked) : el.value);
  }
}
function restoreFilters() {
  for (const id of FILTER_IDS) {
    const v = localStorage.getItem(`feed:${id}`);
    if (v === null) continue;
    const el = $(`#${id}`);
    if (el.type === 'checkbox') el.checked = v === 'true';
    else if (el.tagName !== 'SELECT' || [...el.options].some((o) => o.value === v)) el.value = v;
  }
}
function clearFilters() {
  $('#fTitle').value = '';
  $('#fLocation').value = '';
  $('#fExp').value = '';
  $('#feedSource').value = '';
  $('#fNoExp').checked = true;
  $('#feedHideApplied').checked = true;
  $('#fUnread').checked = false;
  $('#fTop').checked = false;
  $('#fFit').checked = false;
  saveFilters();
  renderFeed();
  $('#fTitle').focus();
}

function renderFeed() {
  const f = state.feed;
  if (!f) return;
  const src = $('#feedSource').value;
  const hideApplied = $('#feedHideApplied').checked;
  const isDone = (j) => j.status && !['Ready', 'Skipped', 'Excluded'].includes(j.status);
  // Counts in the Location list match what can actually be shown.
  fillLocationOptions(f.jobs.filter((j) => (!src || j.source === src) && !(hideApplied && isDone(j))));
  const terms = titleTerms($('#fTitle').value);
  const loc = $('#fLocation').value;
  const expSel = $('#fExp').value;
  const includeNoExp = $('#fNoExp').checked;
  const done = (j) => j.status && !['Ready', 'Skipped', 'Excluded'].includes(j.status);
  const expOk = (j) => {
    const r = expRange(j.experience);
    if (!r) return includeNoExp;
    if (expSel === '') return true;
    const n = Number(expSel);
    return r[0] <= n && n <= r[1];
  };
  const unreadOnly = $('#fUnread').checked;
  const topOnly = $('#fTop').checked;
  const fitOnly = $('#fFit').checked;
  const rows = f.jobs.filter((j) => (!src || j.source === src)
    && !(hideApplied && done(j))
    && (!unreadOnly || j.unread)
    && (!topOnly || j.topPick)
    && (!fitOnly || !j.fitReason)
    && titleMatches(j.title || '', terms)
    && locationMatches(j, loc)
    && expOk(j));
  // Jobs arrive newest first. "Best match" puts the highest resume match on top (unknown last).
  // "Apply first": top picks (fresh + 60%+ match + experience fits) first, then by match, then newest.
  const pct = (j) => (j.match ? j.match.pct : -1);
  const sort = $('#fSort').value;
  if (sort === 'match') rows.sort((a, b) => pct(b) - pct(a));
  else if (sort === 'apply') rows.sort((a, b) => (b.topPick ? 1 : 0) - (a.topPick ? 1 : 0) || pct(b) - pct(a));
  const picks = f.jobs.filter((j) => j.topPick && !done(j));
  const tn = $('#topNote');
  tn.hidden = !picks.length;
  tn.innerHTML = picks.length ? `<strong>${picks.length} top pick${picks.length > 1 ? 's' : ''} to apply to now</strong>: posted in the last 12 hours, 60%+ resume match, experience close to yours. Recruiters look hardest at the first applicants, so start with these.` : '';
  const active = [terms.length, loc, expSel, src, !includeNoExp, !hideApplied, unreadOnly, topOnly, fitOnly].filter(Boolean).length;
  // The "Sort & show" button says which order is on, and how many of its "Show" options differ from the defaults.
  $('#sortNow').textContent = { apply: 'Apply first', new: 'Newest first', match: 'Best match first' }[sort] || '';
  const menuOn = [!includeNoExp, !hideApplied, unreadOnly, fitOnly].filter(Boolean).length;
  const badge = $('#sortBadge');
  badge.hidden = !menuOn;
  badge.textContent = menuOn;
  badge.title = `${menuOn} "Show" option${menuOn === 1 ? '' : 's'} changed`;
  $('#feedShown').textContent = `Showing ${rows.length} of ${f.jobs.length}${active ? ` · ${active} filter${active > 1 ? 's' : ''} on` : ''}`;
  $('#btnClearFilters').hidden = !active;

  const updated = f.updated ? new Date(f.updated).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : null;
  $('#feedStatus').textContent = f.needsResume ? 'No resume uploaded yet. Jobs are found only for your uploaded resume.'
    : f.running ? `${f.progress || 'Collecting jobs...'} This takes 1-3 minutes.`
    : f.searchingForResume && !f.jobs.length ? 'New resume: searching jobs for it now.'
    : `${f.jobs.length} jobs posted in the last 24 hours${updated ? ` · updated ${updated}` : ''} · checks every ${intervalLabel((state.notify && state.notify.settings.intervalMinutes) || 60)}`
      + (f.notFitCount ? ` · ${f.notFitCount} marked "may not fit"` : '')
      + (f.errors && f.errors.length ? ` · ${f.errors.length} search problem${f.errors.length > 1 ? 's' : ''}` : '');
  $('#feedStatus').title = (f.errors || []).join('\n');
  const rb = $('#btnFeedRefresh');
  rb.disabled = !!f.running;
  rb.setAttribute('aria-busy', f.running ? 'true' : 'false');
  $('#refreshLabel').textContent = f.running ? 'Checking for new jobs...' : 'Refresh jobs';
  if (f.running) { const r = $('#refreshResult'); r.className = 'refresh-result'; r.textContent = f.progress || 'Checking LinkedIn and Naukri...'; }
  updateUnreadBadge();
  renderKpis();
  renderHealth(f.health);

  $('#feedTable tbody').innerHTML = rows.map((j) => `<tr data-fid="${esc(j.id)}" class="${state.flashIds && state.flashIds.has(j.id) ? 'flash ' : ''}${j.unread ? 'unread' : ''}">
    <td><div class="ft-title">${highlight(j.title, terms)}${j.topPick && !done(j) ? '<span class="top-tag" title="Posted in the last 12 hours, 60%+ resume match, experience close to yours">APPLY NOW</span>' : ''}${j.unread ? '<span class="new-tag">NEW</span>' : ''}</div><div class="ft-sub">${esc([j.company, j.location].filter(Boolean).join(' · '))}</div>${j.fitReason ? `<div class="fit-tag">May not fit: ${esc(j.fitReason)}</div>` : ''}</td>
    <td class="nowrap">${esc(j.experience || 'Not stated')}</td>
    <td>${matchCell(j.match)}</td>
    <td class="nowrap"><span class="src src-${esc(j.source.toLowerCase())}">${esc(j.source)}</span>${j.site && !/^(www\.)?(linkedin|naukri)\.com$/.test(j.site) ? `<div class="ft-site">${esc(j.site)}</div>` : ''}<div class="ft-sub">${esc(j.posted || '')}</div></td>
    <td class="nowrap">
      <a class="btn small secondary" href="${esc(j.link)}" target="_blank" rel="noopener" data-seen="${esc(j.id)}" aria-label="Open ${esc(j.title)} on ${esc(j.source)}">Open job</a>
      ${done(j) ? `<button type="button" class="btn small ghost" data-open="${esc(j.trackedId)}">${esc(j.status)}</button>`
        : `<button type="button" class="btn small primary" data-feed-apply="${esc(j.id)}" aria-label="Apply to ${esc(j.title)}">Apply</button>`}
    </td></tr>`).join('');

  const empty = $('#feedEmpty');
  empty.hidden = rows.length > 0;
  empty.textContent = f.needsResume ? 'Upload your resume on the Profile tab: Job Agent then finds recent jobs that match it.'
    : (f.running || f.searchingForResume) && !f.jobs.length ? 'Finding jobs for your resume on LinkedIn and Naukri... This takes 1-3 minutes.'
      : f.jobs.length ? 'No jobs match these filters.' : 'No recent jobs for your resume yet. Click Refresh jobs.';
}

// ---- "Today at a glance" cards on the home page.
function renderKpis() {
  const f = state.feed;
  if (!f || !$('#kpis')) return;
  const isDone = (j) => j.status && !['Ready', 'Skipped', 'Excluded'].includes(j.status);
  const jobs = state.jobs || [];
  $('#kpiTopV').textContent = f.jobs.filter((j) => j.topPick && !isDone(j)).length;
  const unread = f.jobs.filter((j) => j.unread).length;
  $('#kpiNewV').textContent = unread;
  $('#kpiNewS').textContent = `of ${f.jobs.length} posted in 24 h`;
  $('#kpiPrepV').textContent = jobs.filter((j) => j.prepared).length;
  $('#kpiFuV').textContent = jobs.filter((j) => j.followUpDays !== null && j.followUpDays !== undefined).length;
}

// ---- Unread inbox: bold + "NEW" until you open, apply to, or "Mark all as seen".
function updateUnreadBadge() {
  const f = state.feed;
  if (!f) return;
  const n = f.jobs.filter((j) => j.unread).length;
  const c = $('#feedCount');
  c.textContent = n > 99 ? '99+' : n;
  c.hidden = !n;
  c.title = `${n} job${n === 1 ? '' : 's'} you haven't looked at yet`;
}

function markSeenLocal(ids) {
  const set = new Set(ids);
  for (const j of state.feed.jobs) if (set.has(j.id)) j.unread = false;
  for (const id of ids) {
    const tr = $(`#feedTable tr[data-fid="${CSS.escape(id)}"]`);
    if (!tr) continue;
    tr.classList.remove('unread');
    const tag = tr.querySelector('.new-tag');
    if (tag) tag.remove();
  }
  updateUnreadBadge();
}
function markSeen(ids) {
  if (!state.feed || !ids.length) return;
  markSeenLocal(ids); // instantly; the server copy is saved in the background
  api('/api/feed/seen', { method: 'POST', body: { ids } }).catch(() => {});
}
async function markAllSeen() {
  try {
    await api('/api/feed/seen', { method: 'POST', body: { all: true, ids: state.feed.jobs.map((j) => j.id) } });
    state.feed.jobs.forEach((j) => { j.unread = false; });
    renderFeed();
    toast('All jobs marked as seen');
  } catch (e) { toast(e.message, true); }
}

// ---- Status of each job site, and a banner when nothing has worked for a while.
function renderHealth(h) {
  const strip = $('#healthStrip');
  const banner = $('#stallBanner');
  if (!h || !h.sources || !h.sources.length) { strip.hidden = true; banner.hidden = true; return; }
  const word = { ok: 'working', idle: 'not searched yet', warn: 'warning', bad: 'problem' };
  const problems = h.sources.filter((s) => s.status === 'warn' || s.status === 'bad');
  strip.innerHTML = '<span class="hlabel">Job sites:</span>'
    + h.sources.map((s) => `<span class="hchip h-${esc(s.status)}" tabindex="0" title="${esc(s.text)}"><i class="dot" aria-hidden="true"></i>${esc(s.name)}<span class="sr-only"> ${esc(word[s.status] || '')}: ${esc(s.text)}</span></span>`).join('')
    + (problems.length ? `<ul class="health-problems">${problems.map((s) => `<li class="${s.status === 'bad' ? 'bad' : ''}"><strong>${esc(s.name)}:</strong> ${esc(s.text)}</li>`).join('')}</ul>` : '');
  strip.hidden = false;
  if (h.stalled) {
    banner.innerHTML = `${esc(h.text)}. <span>Check your internet connection, then click Refresh jobs. Job Agent keeps retrying by itself.</span>`;
    banner.hidden = false;
  } else banner.hidden = true;
}

// One click: adds the job to My Applications, builds the resume + email from your profile,
// copies the email and shows the links. You submit on the portal.
async function applyFeed(id, force = false) {
  try {
    const res = await api('/api/feed/apply', { method: 'POST', body: { id, force } });
    const text = res.email ? res.email.split('\n').slice(1).join('\n').trim() : '';
    if (text) await copyText(text, 'Application email copied');
    showApplyDialog(res);
    loadFeed();
    loadJobs().catch(() => {});
  } catch (e) {
    if (e.canForce && !force) {
      if (confirm(`${e.message}\n\nApply anyway?`)) return applyFeed(id, true);
      return;
    }
    toast(e.message, true);
  }
}

function showApplyDialog(res) {
  const rec = res.record;
  const p = state.profile;
  $('#applyTitle').textContent = `Apply: ${rec['Job Title']} at ${rec.Company}`;
  $('#apResume').onclick = () => window.open(`/resume/${rec.ID}`, '_blank', 'noopener');
  $('#apPdf').href = `/resume/${encodeURIComponent(rec.ID)}.pdf`;
  const text = res.email ? res.email.split('\n').slice(1).join('\n').trim() : '';
  $('#apEmail').disabled = !text;
  $('#apEmail').onclick = () => copyText(text, 'Email copied');
  $('#apLink').disabled = !rec['Application Link'];
  $('#apLink').onclick = () => window.open(rec['Application Link'], '_blank', 'noopener');
  $('#apProfile').textContent = p
    ? `From your profile: ${p.contact.name} · ${p.contact.email} · ${p.contact.phone} · notice ${p.noticePeriod}. The resume and email are tailored to this job.`
    : 'The resume and email are built from your profile and tailored to this job.';
  $('#apNote').textContent = `Marked as Applied on ${rec['Application Date']}. If you don't submit, change the status in My Applications.${rec['Recruiter Contact'] ? ` Recruiter: ${rec['Recruiter Contact']}.` : ''} Job Agent reminds you to follow up in 5 days, with a message ready to copy.`;
  fillOutreach(res.outreach);
  $('#applyDialog').showModal();
}

// Job dialog > Email tab: LinkedIn notes and the follow-up message.
function outreachHtml(d) {
  const o = d.outreach;
  if (!o || !o.notes) return '';
  const n = o.notes;
  const f = o.followUp || {};
  const applied = APPLIED_STATUSES.includes(d.record.Status);
  const fuState = f.doneAt ? `Followed up on ${new Date(f.doneAt).toLocaleDateString()}.`
    : f.due ? `<strong>Follow-up due:</strong> applied ${f.days} days ago and no reply yet.`
      : applied && d.record.Status === 'Applied' && f.days !== null ? `Applied ${f.days} day${f.days === 1 ? '' : 's'} ago. Follow up after 5 days if there's no reply.` : '';
  return `
    <p class="section-label">Reach a person on LinkedIn</p>
    <p class="muted small" style="margin-top:0">Click Connect, then Add a note, and paste. Referrals from people at the company get interviews far more often than the portal alone.</p>
    <div class="actions" style="margin-top:0">
      <a class="btn secondary small" href="${esc(n.findRecruiter)}" target="_blank" rel="noopener">Find the recruiter</a>
      <button class="btn ghost small" id="cpRecruiter" type="button">Copy recruiter note</button>
      <a class="btn secondary small" href="${esc(n.findReferral)}" target="_blank" rel="noopener">Find people who work there</a>
      <button class="btn ghost small" id="cpReferral" type="button">Copy referral request</button>
    </div>
    <pre class="plain">${esc(n.recruiterNote)}</pre>
    <pre class="plain">${esc(n.referralNote)}</pre>
    ${applied ? `<p class="section-label">Follow-up (after 5-7 days)</p>
    <p class="small" style="margin-top:0">${fuState}</p>
    <div class="actions" style="margin-top:0">
      <button class="btn secondary small" id="cpFollowUp" type="button">Copy follow-up message</button>
      <button class="btn ghost small" id="btnFollowedUp" type="button">${f.doneAt ? 'Undo "followed up"' : 'Mark as followed up'}</button>
    </div>
    <pre class="plain">${esc(n.followUp)}</pre>` : ''}`;
}
function wireOutreach(d) {
  const n = d.outreach && d.outreach.notes;
  if (!n) return;
  const on = (id, fn) => { const el = $(`#${id}`); if (el) el.onclick = fn; };
  on('cpRecruiter', () => copyText(n.recruiterNote, 'Recruiter note copied'));
  on('cpReferral', () => copyText(n.referralNote, 'Referral request copied'));
  on('cpFollowUp', () => copyText(n.followUp, 'Follow-up message copied'));
  on('btnFollowedUp', async () => {
    try {
      await api(`/api/jobs/${encodeURIComponent(d.record.ID)}/followup`, { method: 'POST', body: { done: !d.outreach.followUp.doneAt } });
      await openJob(d.record.ID);
      selectSub('email');
      loadJobs().catch(() => {});
    } catch (e) { toast(e.message, true); }
  });
}

// "What your resume leads with" + "Reach a person" (recruiter / referral notes and LinkedIn searches).
function fillOutreach(o) {
  const t = o && o.tailoring;
  const box = $('#apTailor');
  box.hidden = !t || (!t.first.length && !t.notClaimed.length);
  if (t) {
    box.innerHTML = (t.first.length ? `<p><strong>Your resume for this job leads with:</strong> ${t.first.map(esc).join(', ')} (the skills and keywords this job asks for that you have).</p>` : '')
      + (t.notClaimed.length ? `<p><strong>Not claimed:</strong> ${t.notClaimed.map(esc).join(', ')}. The job mentions these, but you marked them None, so they're not on your resume. If asked, say honestly that you're learning them.</p>` : '');
  }
  const n = o && o.notes;
  $('#apReach').hidden = !n;
  if (!n) return;
  $('#apFindRecruiter').href = n.findRecruiter;
  $('#apFindReferral').href = n.findReferral;
  $('#apCopyRecruiter').onclick = () => copyText(n.recruiterNote, 'Recruiter note copied');
  $('#apCopyReferral').onclick = () => copyText(n.referralNote, 'Referral request copied');
}

async function applyJob(id, force = false) {
  try {
    const res = await api(`/api/jobs/${encodeURIComponent(id)}/apply`, { method: 'POST', body: { force } });
    const rec = res.record;
    const dlg = $('#applyDialog');
    $('#applyTitle').textContent = `Apply: ${rec['Job Title']} at ${rec.Company}`;
    $('#apResume').onclick = () => window.open(`/resume/${rec.ID}`, '_blank', 'noopener');
    $('#apPdf').href = `/resume/${encodeURIComponent(rec.ID)}.pdf`;
    const text = res.email ? res.email.split('\n').slice(1).join('\n').trim() : '';
    $('#apEmail').disabled = !text;
    $('#apEmail').onclick = () => copyText(text, 'Email copied');
    $('#apLink').disabled = !rec['Application Link'];
    $('#apLink').onclick = () => window.open(rec['Application Link'], '_blank', 'noopener');
    $('#apNote').textContent = `Marked as Applied on ${rec['Application Date']}. If you don't submit, change the status back to Ready.${rec['Recruiter Contact'] ? ` Recruiter: ${rec['Recruiter Contact']}.` : ''} Job Agent reminds you to follow up in 5 days, with a message ready to copy.`;
    fillOutreach(res.outreach);
    dlg.showModal();
    await loadJobs();
    if ($('#jobDialog').open) await openJob(rec.ID);
  } catch (e) {
    if (e.canForce && !force) {
      if (confirm(`${e.message}\n\nApply anyway?`)) return applyJob(id, true);
      return;
    }
    toast(e.message, true);
  }
}

async function deleteCurrent() {
  const r = state.current.record;
  if (!confirm(`Delete ${r.ID} (${r.Company} - ${r['Job Title']}) and its generated files? This cannot be undone.`)) return;
  try {
    await api(`/api/jobs/${r.ID}`, { method: 'DELETE' });
    $('#jobDialog').close();
    toast(`${r.ID} deleted`);
    await loadJobs();
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- Profile
const getPath = (o, p) => p.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
function setPath(o, p, val) {
  const ks = p.split('.');
  let cur = o;
  ks.slice(0, -1).forEach((k, i) => {
    if (cur[k] == null) cur[k] = /^\d+$/.test(ks[i + 1]) ? [] : {};
    cur = cur[k];
  });
  cur[ks[ks.length - 1]] = val;
}
const isPh = (v) => typeof v === 'string' && v.includes('FILL_ME');

async function loadProfile() {
  try {
    const [p, s] = await Promise.all([api('/api/profile'), state.skills.length ? { skills: state.skills } : api('/api/skills')]);
    state.profile = p.profile;
    state.skills = s.skills;
    state.placeholders = p.placeholders;
    state.profileMeta = { locations: p.locations, groups: p.groups, preferred: p.preferredLocations, fields: p.fields };
  } catch (e) { toast(e.message, true); return; }
  const prof = state.profile;

  for (const el of $$('#profileForm [data-path]')) {
    const v = getPath(prof, el.dataset.path);
    if (isPh(v)) { el.value = ''; el.placeholder = v.replace(/FILL_ME\s*/g, '').replace(/@example\.com/, 'you@example.com') || 'Required'; }
    else el.value = v ?? '';
  }
  for (const el of $$('#profileForm [data-list]')) el.value = (prof[el.dataset.list] || []).join('\n');

  const bullets = (prof.experience[0] && prof.experience[0].bullets) || [];
  $('#experienceBox').value = joinExperience(bullets.map((b) => b.text));
  updateExpCount();

  renderPrefLocations(state.profileMeta);
  renderCareerFields(state.profileMeta.fields, prof.careerFields);
  $('#keywordsBox').value = (prof.keywords || []).join(', ');
  updateKeywordsNote();
  renderResumeFile(prof.resumeFile);
  updatePlaceholderUi();
}

// ---------------------------------------------------------------- Keywords (profile)
function splitKeywords(text) {
  const out = [];
  for (const k of String(text || '').split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean)) {
    if (!out.some((x) => x.toLowerCase() === k.toLowerCase())) out.push(k.slice(0, 40));
  }
  return out.slice(0, 100);
}
// Adds skills to the Skills list (if not there yet) and saves. Returns how many were added.
function addToSkillsList(labels) {
  const list = splitKeywords($('#keywordsBox').value);
  let n = 0;
  for (const l of labels) if (!list.some((k) => k.toLowerCase() === String(l).toLowerCase())) { list.push(l); n++; }
  $('#keywordsBox').value = list.join(', ');
  updateKeywordsNote();
  if (n) scheduleSave(100);
  return n;
}
function updateKeywordsNote() {
  const kw = splitKeywords($('#keywordsBox').value);
  const fromResume = new Set(((state.profile && state.profile.resumeKeywords) || []).map((k) => k.toLowerCase()));
  const r = kw.filter((k) => fromResume.has(k.toLowerCase())).length;
  // Chips: skills from the resume look different from ones you added; × removes one.
  const chipsEl = $('#skillChips');
  if (chipsEl) chipsEl.innerHTML = kw.map((k) => `<span class="skill-chip${fromResume.has(k.toLowerCase()) ? '' : ' own'}">${esc(k)}<button type="button" class="chip-x" data-rm-skill="${esc(k)}" aria-label="Remove ${esc(k)}">&times;</button></span>`).join('');
  $('#keywordsNote').textContent = kw.length
    ? `${kw.length} skill${kw.length > 1 ? 's' : ''}${r ? ` (${r} from your resume${kw.length - r ? `, ${kw.length - r} added by you` : ''})` : ''}. Job matching, tailored resumes and emails use exactly these.`
    : 'No skills yet. Upload your resume and they are filled in automatically, or type some in.';
}

// What "upload resume" changed in the profile, with Undo.
function renderApplySummary(a, fileName) {
  const box = $('#applySummary');
  if (!a) { box.hidden = true; return; }
  const fmt = (v) => esc(String(v ?? '').slice(0, 60));
  const rows = a.changes.map((c) => `<li><strong>${esc(c.label)}:</strong> ${c.from !== undefined && String(c.from) ? `<span class="from">${fmt(c.from)}</span>` : ''}${fmt(c.to)}</li>`);
  if (a.skillsAdded.length) rows.push(`<li><strong>Skills set to Strong (on your resume):</strong> ${esc(a.skillsAdded.join(', '))}</li>`);
  if (a.skillsRemoved.length) rows.push(`<li><strong>Skills set to None (not on this resume):</strong> ${esc(a.skillsRemoved.join(', '))}</li>`);
  rows.push(`<li><strong>Keywords:</strong> ${a.keywords} from your resume${a.ownKeywords ? ` + ${a.ownKeywords} you added` : ''}</li>`);
  box.innerHTML = `<h4>Profile updated from ${esc(fileName || 'your resume')}</h4>
    <ul>${rows.join('') || '<li>Your profile already matched this resume.</li>'}</ul>
    ${(a.notes || []).length ? `<p class="muted small" style="margin:0 0 8px">${a.notes.map(esc).join(' ')}</p>` : ''}
    <p class="muted small" style="margin:0 0 8px">Re-scored ${a.rebuilt} saved application${a.rebuilt === 1 ? '' : 's'}. Match % on Recent Jobs now uses this resume. Recent Jobs is searching for your new job titles now. Check the fields below. Notice period and salary were not changed.</p>
    <button type="button" class="btn small ghost danger" id="btnUndoApply">Undo, restore my previous profile</button>`;
  box.hidden = false;
  $('#btnUndoApply').onclick = (e) => busy(e.target, async () => {
    try {
      await api('/api/resume/undo', { method: 'POST' });
      box.hidden = true;
      toast('Previous profile restored');
      await afterProfileChangedOnServer();
    } catch (err) { toast(err.message, true); }
  });
}

// The server changed the profile (resume applied / undo): reload the form and everything that depends on it.
async function afterProfileChangedOnServer() {
  clearTimeout(saveTimer); saveTimer = null; // don't let a pending autosave overwrite the new data
  await loadProfile();
  setSaveState('All changes saved', 'ok');
  loadJobs().catch(() => {});
  loadFeed();
}

// ---------------------------------------------------------------- Preferred locations (profile)
const GROUP_LABEL = { India: 'India', Remote: 'Remote', UAE: 'UAE', UK: 'United Kingdom', Europe: 'Europe', Indonesia: 'Indonesia' };

// Career field chips (profile): which kinds of jobs to suggest.
function renderCareerFields(fields, chosen) {
  const set = new Set(chosen || []);
  $('#careerFields').innerHTML = (fields || []).map((f) => `<label class="loc-chip"><input type="checkbox" data-field="${esc(f.key)}" ${set.has(f.key) ? 'checked' : ''}> ${esc(f.label)}</label>`).join('');
}
function suggestTitlesFromFields() {
  const fields = (state.profileMeta && state.profileMeta.fields) || [];
  const picked = $$('#careerFields input[data-field]:checked').map((c) => fields.find((f) => f.key === c.dataset.field)).filter(Boolean);
  if (!picked.length) { toast('Tick at least one career field first', true); return; }
  const box = $('#profileForm [data-list="targetRoles"]');
  const cur = box.value.split('\n').map((s) => s.trim()).filter(Boolean);
  const add = picked.flatMap((f) => f.titles.slice(0, 3)).filter((t) => !cur.some((c) => c.toLowerCase() === t.toLowerCase()));
  box.value = [...cur, ...add].join('\n');
  toast(add.length ? `Added ${add.length} job title(s). Titles near the top of the list are searched first.` : 'Those titles are already in your list');
  scheduleSave(300);
}

function renderPrefLocations(meta) {
  if (!meta || !meta.locations) return;
  const chosen = new Set(meta.preferred || []);
  $('#prefLocs').innerHTML = meta.groups.map((g) => {
    const items = meta.locations.filter((l) => l.group === g);
    const boards = [...new Set(items.flatMap((l) => l.boards))].join(', ');
    return `<div class="loc-group" role="group" aria-label="${esc(GROUP_LABEL[g] || g)}">
      <div class="loc-group-head">${esc(GROUP_LABEL[g] || g)} <span class="boards">· ${esc(boards)}</span></div>
      <div class="loc-items">${items.map((l) => `<label class="loc-chip${/anywhere/.test(l.label) ? ' any' : ''}">
        <input type="checkbox" data-loc="${esc(l.key)}" ${chosen.has(l.key) ? 'checked' : ''}> ${esc(l.label)}</label>`).join('')}</div></div>`;
  }).join('');
  updatePrefLocNote();
}

function updatePrefLocNote() {
  const keys = $$('#prefLocs input[data-loc]:checked').map((c) => c.dataset.loc);
  const meta = state.profileMeta;
  const groups = [...new Set(keys.map((k) => (meta.locations.find((l) => l.key === k) || {}).group))];
  $('#prefLocsNote').textContent = !keys.length
    ? 'Tick at least one location.'
    : `${keys.length} location${keys.length > 1 ? 's' : ''} in ${groups.map((g) => GROUP_LABEL[g] || g).join(', ')}. `
      + `${groups.some((g) => g === 'UK' || g === 'Europe') ? 'Naukri has no UK or European jobs, so those come from LinkedIn. ' : ''}`
      + 'With many locations, each check covers some of them and the rest follow on the next checks.';
}

// ---------------------------------------------------------------- Resume section
function renderResumeFile(rf) {
  const box = $('#resumeFileInfo');
  if (!rf) { box.innerHTML = '<span class="muted">No resume uploaded yet.</span>'; return; }
  box.innerHTML = `<span class="name">${esc(rf.name)}</span>
    <span class="muted" style="margin:0">${Math.max(1, Math.round(rf.size / 1024))} KB &middot; uploaded ${esc(rf.uploaded)}</span>
    <a class="btn small secondary" href="/resume-file?view=1" target="_blank" rel="noopener">View</a>
    <a class="btn small secondary" href="/resume-file">Download</a>
    <button type="button" class="btn small ghost danger" id="btnRemoveResume">Remove</button>`;
  $('#btnRemoveResume').onclick = async () => {
    if (!confirm(`Remove ${rf.name} from the app? Your generated resumes are not affected.`)) return;
    try {
      await api('/api/resume/file', { method: 'DELETE' });
      delete state.profile.resumeFile;
      delete state.profile.resumeText;
      $('#scanResult').innerHTML = '';
      renderResumeFile(null);
      toast('Resume file removed');
    } catch (e) { toast(e.message, true); }
  };
}

function readFileBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] || '');
    r.onerror = () => reject(new Error('Could not read the file'));
    r.readAsDataURL(file);
  });
}

async function uploadResume(file) {
  if (!file) return;
  if (!/\.(pdf|docx|txt)$/i.test(file.name)) { toast('Upload a .pdf, .docx or .txt file', true); return; }
  if (file.size > 5 * 1024 * 1024) { toast('File is larger than 5 MB', true); return; }
  const note = $('#uploadNote');
  note.textContent = `Uploading and reading ${file.name}...`;
  clearTimeout(saveTimer); saveTimer = null;
  try {
    const r = await api('/api/resume/upload', { method: 'POST', body: { name: file.name, data: await readFileBase64(file) } });
    $('#scanResult').innerHTML = '';
    if (r.applied) {
      // The server already filled the profile from the resume: reload the form and show what changed.
      await afterProfileChangedOnServer();
      renderApplySummary(r.applied, r.resumeFile.name);
      if (r.searching) setTimeout(loadFeed, 4000); // new titles: show the search progress on Recent Jobs
      note.textContent = `Read ${r.text.split(/\s+/).filter(Boolean).length} words from ${r.resumeFile.name}.`;
      toast('Resume uploaded and your profile filled from it');
      $('#applySummary').scrollIntoView({ behavior: 'smooth', block: 'center' });
    } else {
      state.profile.resumeFile = r.resumeFile;
      renderResumeFile(r.resumeFile);
      note.textContent = r.note || 'Saved, but no text could be read from this file.';
      toast('Resume saved, but its text could not be read. Try a DOCX or a text-based PDF.', true);
    }
  } catch (e) {
    note.textContent = '';
    toast(e.message, true);
  } finally {
    $('#resumeUpload').value = '';
  }
}

// ---------------------------------------------------------------- Auto-fill from resume
const norm = (s) => String(s ?? '').trim().toLowerCase().replace(/\s+/g, ' ');

// Resume text is kept in the background; read it from the uploaded file if it isn't loaded yet.
async function resumeText() {
  const cur = (state.profile && state.profile.resumeText) || '';
  if (cur.trim().length >= 50) return cur;
  if (!state.profile || !state.profile.resumeFile) throw new Error('Upload your resume first (PDF, DOCX or TXT)');
  const r = await api('/api/resume/extract', { method: 'POST' });
  state.profile.resumeText = r.text;
  return r.text;
}

async function autofill() {
  await busy($('#btnAutofill'), async () => {
    try {
      const text = await resumeText();
      openFillDialog(await api('/api/resume/parse', { method: 'POST', body: { text } }));
    } catch (e) { toast(e.message, true); }
  });
}

function openFillDialog(p) {
  state.fill = p;
  const body = $('#fillBody');
  const formVal = (path) => { const el = $(`#profileForm [data-path="${path}"]`); return el ? el.value.trim() : ''; };
  const level = (k) => (state.profile && state.profile.skills && state.profile.skills[k]) || 'none';
  let html = '';

  if (p.notes.length) html += `<ul class="notes">${p.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>`;
  html += `<p class="muted">Sections found: ${esc(p.sectionsFound.join(', ') || 'none')}</p>`;

  // Simple fields - only show values that differ from the form.
  const rows = p.fields.filter((f) => norm(f.value) !== norm(formVal(f.path)));
  html += '<h3 class="fill-section">Details</h3>';
  html += rows.length
    ? `<table class="fill-table"><thead><tr><th><span class="sr-only">Use</span></th><th>Field</th><th>From your resume</th><th>Currently in profile</th></tr></thead><tbody>
      ${rows.map((f, i) => {
        const cur = formVal(f.path);
        return `<tr><td><input type="checkbox" id="ff${i}" data-field="${esc(f.path)}" ${cur ? '' : 'checked'} aria-label="Use ${esc(f.label)}"></td>
          <td><label for="ff${i}">${esc(f.label)}</label></td>
          <td><input data-field-val="${esc(f.path)}" value="${esc(f.value)}" aria-label="${esc(f.label)} from resume"></td>
          <td class="cur ${cur ? '' : 'empty'}">${cur ? esc(cur) : 'empty'}</td></tr>`;
      }).join('')}</tbody></table>`
    : '<p class="muted">All the details found on your resume already match your profile.</p>';

  // Experience paragraph.
  const curPoints = splitExperience($('#experienceBox').value);
  const sameText = (a, b) => norm(a).replace(/\.$/, '') === norm(b).replace(/\.$/, '');
  const newPoints = p.bullets.filter((b) => !curPoints.some((c) => sameText(c, b.text)));
  if (p.bullets.length) {
    const def = p.bullets.length >= 2 ? 'replace' : 'add';
    html += `<h3 class="fill-section">Experience (${p.bullets.length} points found)</h3>
      <p class="exp-preview">${esc(joinExperience(p.bullets.map((b) => b.text)))}</p>
      <div class="radio-row" role="radiogroup" aria-label="Experience">
        <label><input type="radio" name="fillBullets" value="replace" ${def === 'replace' ? 'checked' : ''}> Replace my current experience text</label>
        <label><input type="radio" name="fillBullets" value="add" ${def === 'add' ? 'checked' : ''} ${newPoints.length ? '' : 'disabled'}> Add ${newPoints.length} new point(s) to it</label>
        <label><input type="radio" name="fillBullets" value="keep"> Keep my current text</label>
      </div>`;
  }

  // Lists: achievements & certifications (merged, duplicates skipped).
  for (const [key, label] of [['achievements', 'Achievements'], ['certifications', 'Certifications']]) {
    const cur = $(`#profileForm [data-list="${key}"]`).value.split('\n').map(norm).filter(Boolean);
    const add = p[key].filter((x) => !cur.includes(norm(x)));
    if (!add.length) continue;
    html += `<h3 class="fill-section">${label}</h3>
      <label class="inline check"><input type="checkbox" data-list-add="${key}" checked> Add ${add.length} item(s) from your resume (duplicates skipped)</label>
      <ul class="fill-list">${add.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`;
  }

  // Skills on the resume that the profile marks as None.
  const newSkills = p.skills.filter((s) => level(s.key) === 'none');
  if (newSkills.length) {
    html += `<h3 class="fill-section">Skills on your resume, marked None in your profile</h3>
      <p class="muted">Choose the level that's true for you.</p>
      <div class="fill-skills">${newSkills.map((s) => `<label><span><input type="checkbox" data-skill-on="${esc(s.key)}" checked> ${esc(s.label)}</span>
        <select data-skill-lv="${esc(s.key)}" aria-label="${esc(s.label)} level"><option value="working" selected>Working</option><option value="strong">Strong</option></select></label>`).join('')}</div>`;
  }

  body.innerHTML = html;
  $('#fillDialog').showModal();
}

function applyFill() {
  let n = 0;
  for (const cb of $$('#fillBody [data-field]:checked')) {
    const path = cb.dataset.field;
    const val = $(`#fillBody [data-field-val="${path}"]`).value.trim();
    const el = $(`#profileForm [data-path="${path}"]`);
    if (el && val) { el.value = val; n++; }
  }

  const mode = ($('#fillBody input[name="fillBullets"]:checked') || {}).value;
  if (mode === 'replace' || mode === 'add') {
    const box = $('#experienceBox');
    const cur = mode === 'replace' ? [] : splitExperience(box.value);
    const same = (a, b) => norm(a).replace(/\.$/, '') === norm(b).replace(/\.$/, '');
    for (const b of state.fill.bullets) {
      if (cur.some((c) => same(c, b.text))) continue;
      cur.push(b.text);
      n++;
    }
    box.value = joinExperience(cur);
    updateExpCount();
  }

  for (const cb of $$('#fillBody [data-list-add]:checked')) {
    const key = cb.dataset.listAdd;
    const ta = $(`#profileForm [data-list="${key}"]`);
    const lines = ta.value.split('\n').map((s) => s.trim()).filter(Boolean);
    for (const x of state.fill[key]) if (!lines.some((l) => norm(l) === norm(x))) { lines.push(x); n++; }
    ta.value = lines.join('\n');
  }

  const addSkills = [];
  for (const cb of $$('#fillBody [data-skill-on]:checked')) {
    const sk = state.skills.find((s) => s.key === cb.dataset.skillOn);
    if (sk) addSkills.push(sk.label);
  }
  if (addSkills.length) { n += addToSkillsList(addSkills); }

  $('#fillDialog').close();
  toast(n ? `Filled ${n} item(s) and saved to your profile.` : 'Nothing selected');
  if (n) scheduleSave(100);
  if (n) $('#profileForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function scanResume() {
  await busy($('#btnScan'), async () => {
    try {
      const text = await resumeText();
      renderScan(await api('/api/resume/scan', { method: 'POST', body: { text } }));
    } catch (e) { toast(e.message, true); }
  });
}

// Compares the scan with the skills in your profile.
function renderScan(scan) {
  const level = (k) => (state.profile && state.profile.skills && state.profile.skills[k]) || 'none';
  const foundKeys = new Set(scan.found.map((f) => f.key));
  const notInProfile = scan.found.filter((f) => level(f.key) === 'none');
  const notOnResume = state.skills.filter((s) => level(s.key) === 'strong' && !foundKeys.has(s.key));

  const fields = [['name', 'contact.name', 'Name'], ['email', 'contact.email', 'Email'], ['phone', 'contact.phone', 'Phone'], ['linkedin', 'contact.linkedin', 'LinkedIn'], ['github', 'contact.github', 'GitHub']];
  const contactRows = fields
    .filter(([k, p]) => scan.contact[k] && $(`[data-path="${p}"]`).value.trim() !== scan.contact[k])
    .map(([k, p, label]) => `<li>${label}: <strong>${esc(scan.contact[k])}</strong> <button type="button" class="btn small secondary" data-fill="${p}" data-val="${esc(scan.contact[k])}">Use</button></li>`);

  $('#scanResult').innerHTML = `<div class="scan">
    <p class="section-label">Scan result (${scan.words} words, ${scan.found.length} skills recognised)</p>
    ${contactRows.length ? `<p>Contact details found on your resume that differ from your profile:</p><ul>${contactRows.join('')}</ul>` : '<p class="muted">Contact details match your profile (or none were found).</p>'}
    ${notInProfile.length ? `<p class="section-label">On your resume, but not in your Skills list</p>
      <p class="muted">Add them if you've really used them, so jobs that need them score higher.</p>
      <div class="chips">${notInProfile.map((s) => `<label class="chip mid"><input type="checkbox" value="${esc(s.key)}" checked>${esc(s.label)}</label>`).join('')}</div>
      <button type="button" class="btn small secondary" id="btnSetWorking">Add selected to my skills</button>` : ''}
    ${notOnResume.length ? `<p class="section-label">In your skills, but not on your resume</p>
      <p class="muted">Recruiters and ATS only see what's written down. Add these to your real resume if they're true, or remove them from your Skills list.</p>
      ${chips(notOnResume.map((s) => ({ label: s.label })), 'soft')}` : ''}
    ${!notInProfile.length && !notOnResume.length ? '<p class="chip ok" style="display:inline-block">Your resume and profile skills are consistent.</p>' : ''}
  </div>`;

  for (const b of $$('#scanResult [data-fill]')) {
    b.onclick = () => { $(`[data-path="${b.dataset.fill}"]`).value = b.dataset.val; b.disabled = true; b.textContent = 'Filled'; toast('Filled in and saved.'); scheduleSave(100); };
  }
  const setW = $('#btnSetWorking');
  if (setW) setW.onclick = () => {
    const keys = $$('#scanResult input[type="checkbox"]:checked').map((c) => c.value);
    const labels = keys.map((k) => (state.skills.find((s) => s.key === k) || {}).label).filter(Boolean);
    const added = addToSkillsList(labels);
    toast(`${added} skill(s) added to your Skills list and saved.`);
  };
}

// Experience is edited as one paragraph and stored as separate points (one per sentence or line),
// so each tailored resume can put the most relevant points first.
const ABBREV_BEFORE = /(?:\b(?:e\.g|i\.e|etc|vs|approx|incl|no|sr|jr|mr|ms|dr)\.|\b[A-Z]\.)$/i;
function splitExperience(text) {
  const out = [];
  for (const line of String(text || '').split(/\n+/)) {
    let buf = '';
    for (const part of line.split(/(?<=[.!?])\s+(?=[A-Z0-9(])/)) {
      buf = buf ? `${buf} ${part}` : part;
      if (!ABBREV_BEFORE.test(buf)) { out.push(buf); buf = ''; } // don't split after "e.g." or initials
    }
    if (buf) out.push(buf);
  }
  return out.map((s) => s.trim().replace(/^[-•*●▪]\s*/, '')).filter((s) => s.length >= 3);
}
function joinExperience(points) {
  return points.map((t) => t.trim()).filter(Boolean).map((t) => (/[.!?]$/.test(t) ? t : `${t}.`)).join(' ');
}
function updateExpCount() {
  const n = splitExperience($('#experienceBox').value).length;
  $('#expCount').textContent = n ? `${n} point${n === 1 ? '' : 's'} will appear on your resumes.` : 'Add a few sentences about your work.';
}

function updatePlaceholderUi() {
  const n = state.placeholders.length;
  $('#profileWarn').hidden = !n;
  const note = $('#placeholderNote');
  note.hidden = !n;
  note.textContent = n ? `Fill in the empty required fields (${n} left). Applying is blocked until your contact details are real.` : '';
  const banner = $('#banner');
  banner.hidden = !n;
  banner.innerHTML = n ? 'Your profile still has placeholder details. <button class="btn small secondary" id="goProfile">Complete profile</button>' : '';
  if (n) $('#goProfile').onclick = () => showTab('profile');
}

// Builds the profile from the form. Returns { prof, missing } and never blocks saving,
// so partial edits are kept; missing required fields are only reported.
function collectProfile() {
  const prof = structuredClone(state.profile);
  const missing = [];
  for (const el of $$('#profileForm [data-path]')) {
    let v = el.value.trim();
    if (el.type === 'number') v = v === '' ? 0 : Number(v);
    if (el.required && !v) missing.push(el.closest('label').firstChild.textContent.trim());
    setPath(prof, el.dataset.path, v);
  }
  if (!prof.experience[0].start) missing.push('Start date');
  // Keep the resume's job heading in sync with the "Current role" fields.
  prof.experience[0].company = prof.currentCompany || prof.experience[0].company;
  prof.experience[0].role = prof.currentRole || prof.experience[0].role;
  prof.experience[0].location = prof.location || prof.experience[0].location;

  for (const el of $$('#profileForm [data-list]')) prof[el.dataset.list] = el.value.split('\n').map((s) => s.trim()).filter(Boolean);
  const old = (state.profile.experience[0].bullets) || [];
  const points = splitExperience($('#experienceBox').value);
  if (points.length) {
    // Keep existing skill tags for unchanged sentences; the server re-tags everything on save.
    prof.experience[0].bullets = points.map((text) => {
      const prev = old.find((b) => norm(b.text).replace(/\.$/, '') === norm(text).replace(/\.$/, ''));
      return { text, tags: prev ? prev.tags : [] };
    });
  } else missing.push('Experience');
  if (!prof.education[0] || !prof.education[0].degree) prof.education = [];
  prof.keywords = splitKeywords($('#keywordsBox').value);
  if ($('#careerFields').children.length) prof.careerFields = $$('#careerFields input[data-field]:checked').map((c) => c.dataset.field);
  const locs = $$('#prefLocs input[data-loc]:checked').map((c) => c.dataset.loc);
  if (locs.length) prof.preferredLocations = locs;
  else if ($('#prefLocs').children.length) missing.push('Preferred locations');
  if (!(prof.targetRoles || []).length) missing.push('Preferred job titles');
  return { prof, missing };
}

let saveTimer = null;
let saving = Promise.resolve();
function setSaveState(text, cls = '') {
  const el = $('#saveState');
  el.textContent = text;
  el.className = `save-state ${cls}`;
}

// Called on every edit: waits until typing pauses, then saves.
function scheduleSave(delay = 1200) {
  if (!state.profile) return;
  clearTimeout(saveTimer);
  setSaveState('Saving...', 'pending');
  saveTimer = setTimeout(() => { saveTimer = null; saving = saving.then(saveProfileNow); }, delay);
}

async function saveProfileNow() {
  const { prof, missing } = collectProfile();
  try {
    const r = await api('/api/profile', { method: 'PUT', body: prof });
    state.profile = prof;
    const p = await api('/api/profile');
    state.placeholders = p.placeholders;
    updatePlaceholderUi();
    const t = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    setSaveState(missing.length ? `Saved ${t}. Still needed: ${missing.join(', ')}` : `All changes saved ${t}`, missing.length ? 'warn' : 'ok');
    if (r.rebuilt) loadJobs().catch(() => {});
    if (r.searching) {
      if (state.profileMeta) state.profileMeta.preferred = prof.preferredLocations || state.profileMeta.preferred;
      clearTimeout(state.prefFeedTimer);
      if (!state.prefToastAt || Date.now() - state.prefToastAt > 30000) {
        toast('Preferences saved. Recent Jobs will search your new job titles and locations in about 20 seconds.');
        state.prefToastAt = Date.now();
      }
      state.prefFeedTimer = setTimeout(loadFeed, 22000);
    }
  } catch (e) {
    setSaveState(`Not saved: ${e.message}`, 'bad');
  }
}

// Kept for the form's submit event (e.g. pressing Enter in a field).
function saveProfile(ev) {
  if (ev) ev.preventDefault();
  clearTimeout(saveTimer);
  saving = saving.then(saveProfileNow);
  return saving;
}

// ---------------------------------------------------------------- Job alerts
state.alertData = null;

async function loadAlerts() {
  try { state.alertData = await api('/api/alerts'); } catch (e) { toast(e.message, true); return; }
  renderAlerts();
}

// Daily: due once the reminder time has passed and it hasn't been checked since. Weekly: 7 days since last check.
function isDue(a, now = new Date()) {
  if (!a.active) return false;
  const last = a.lastChecked ? new Date(a.lastChecked) : null;
  const [h, m] = (a.time || '09:00').split(':').map(Number);
  const todayAt = new Date(now);
  todayAt.setHours(h, m, 0, 0);
  if (a.frequency === 'weekly') return !last || (now - last >= 7 * 864e5 - 36e5 && now >= todayAt);
  return now >= todayAt && (!last || last < todayAt);
}

function updateDueBadge() {
  const due = state.alertData ? state.alertData.alerts.filter((a) => isDue(a)) : [];
  const b = $('#alertsDue');
  b.textContent = due.length;
  b.hidden = !due.length;
  b.title = `${due.length} alert(s) due`;
  return due;
}

function relTime(iso) {
  if (!iso) return 'never';
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h} h ago`;
  return `${Math.round(h / 24)} day(s) ago`;
}

function renderAlerts() {
  const d = state.alertData;
  if (!d) return;
  const P = d.portals;

  // Portal checkboxes in the form (built once).
  if (!$('#portalPicks').children.length) {
    const defaults = ['linkedin', 'naukri', 'indeed', 'foundit'];
    $('#portalPicks').innerHTML = Object.entries(P).map(([k, p]) =>
      `<label><input type="checkbox" name="portals" value="${esc(k)}" ${defaults.includes(k) ? 'checked' : ''}> ${esc(p.name)} <span class="muted small" style="margin:0">(${esc(p.regions.join('/'))})</span></label>`).join('');
  }

  // Due today.
  const due = updateDueBadge();
  $('#dueList').innerHTML = !d.alerts.length
    ? '<p class="muted">No alerts yet. Create one, or click <strong>Add recommended alerts</strong>.</p>'
    : due.length
      ? due.map((a) => `<div class="due-item"><div><strong>${esc(a.name)}</strong><br><span class="muted small" style="margin:0">Last checked ${esc(relTime(a.lastChecked))}</span></div>
          <div class="links">${Object.entries(a.links).map(([k, url]) => `<a class="btn small secondary" href="${esc(url)}" target="_blank" rel="noopener" data-check="${esc(a.id)}">${esc(P[k].name)}</a>`).join('')}
          <button type="button" class="btn small primary" data-mark="${esc(a.id)}">Done</button></div></div>`).join('')
      : '<p class="all-done">All caught up. No alerts are due right now.</p>';

  // Alert list.
  $('#alertCount').textContent = d.alerts.length ? `${d.alerts.length} alert(s)` : '';
  $('#alertList').innerHTML = d.alerts.length ? d.alerts.map((a) => {
    const rows = Object.entries(a.links).map(([k, url]) => {
      const done = a.setUp && a.setUp[k];
      return `<div class="portal-row">
        <strong>${esc(P[k].name)}</strong>
        <a class="btn small secondary" href="${esc(url)}" target="_blank" rel="noopener" data-check="${esc(a.id)}">Open last 24h</a>
        <label><input type="checkbox" data-setup="${esc(a.id)}" data-portal="${esc(k)}" ${done ? 'checked' : ''}> Alert created on ${esc(P[k].name)}</label>
        <span class="setup-hint">${done ? '<span class="tag-ok">You will get notifications from this portal</span>' : `How: ${esc(P[k].setup)}`}</span>
      </div>`;
    }).join('');
    const skipped = a.portals.filter((k) => !a.links[k]).map((k) => P[k].name);
    return `<article class="alert-card${a.active ? '' : ' paused'}">
      <div class="alert-head">
        <div>
          <h3>${esc(a.name)} ${isDue(a) ? '<span class="status st-Shortlisted">Due</span>' : ''} ${a.active ? '' : '<span class="status">Paused</span>'}</h3>
          <p class="muted">"${esc(a.keywords)}" &middot; ${esc(a.location || 'Any location')} (${esc(a.region)}) &middot; ${esc(a.experience)} yrs &middot; ${esc(a.frequency)} at ${esc(a.time)} &middot; last checked ${esc(relTime(a.lastChecked))}</p>
          ${skipped.length ? `<p class="muted small">Skipped for this location: ${esc(skipped.join(', '))}</p>` : ''}
        </div>
        <div class="alert-actions">
          <button type="button" class="btn small primary" data-mark="${esc(a.id)}">Mark checked</button>
          <button type="button" class="btn small ghost" data-edit="${esc(a.id)}">Edit</button>
          <button type="button" class="btn small ghost" data-toggle="${esc(a.id)}">${a.active ? 'Pause' : 'Resume'}</button>
          <button type="button" class="btn small ghost danger" data-del="${esc(a.id)}">Delete</button>
        </div>
      </div>
      <div class="portal-rows">${rows || '<p class="muted">No selected portal covers this location.</p>'}</div>
    </article>`;
  }).join('') : '<p class="muted">No alerts yet.</p>';

  // Portal profiles.
  if (!$('#portalProfiles').children.length || state.portalsDirty === false) {
    $('#portalProfiles').innerHTML = Object.entries(P).map(([k, p]) => {
      const v = d.profiles[k] || '';
      const href = v ? (/^https?:\/\//i.test(v) ? v : `https://${v}`) : '';
      return `<div class="row"><label>${esc(p.name)} profile <input data-portal-url="${esc(k)}" value="${esc(v)}" placeholder="${esc(p.profileHint)}" autocomplete="off"></label>
        ${href ? `<a class="btn small secondary" href="${esc(href)}" target="_blank" rel="noopener" aria-label="Open ${esc(p.name)} profile">Open</a>` : ''}</div>`;
    }).join('');
    state.portalsDirty = false;
  }
  const titles = { linkedin: 'LinkedIn profile checklist', naukri: 'Naukri profile checklist', gulf: 'UAE portals checklist' };
  $('#checklists').innerHTML = Object.entries(d.checklistItems).map(([g, items]) => {
    const doneN = items.filter((_, i) => d.checklist[`${g}.${i}`]).length;
    return `<section><h3>${esc(titles[g] || g)}</h3><p class="progress">${doneN} of ${items.length} done</p>
      ${items.map((t, i) => `<label><input type="checkbox" data-chk="${g}.${i}" ${d.checklist[`${g}.${i}`] ? 'checked' : ''}> <span>${esc(t)}</span></label>`).join('')}</section>`;
  }).join('');
  $('#portalProfiles').oninput = () => { state.portalsDirty = true; };

  renderNotifUi();
}

// form.id / form.name are the form's own attributes, so always go through form.elements.
const af = (n) => $('#alertForm').elements.namedItem(n);

function alertFormData() {
  return {
    id: af('id').value,
    name: af('name').value, keywords: af('keywords').value, location: af('location').value,
    experience: af('experience').value, frequency: af('frequency').value, time: af('time').value,
    portals: $$('#portalPicks input:checked').map((c) => c.value),
  };
}

function resetAlertForm() {
  $('#alertForm').reset();
  af('id').value = '';
  $('#alertFormTitle').textContent = 'Create a job alert';
  $('#btnSaveAlert').textContent = 'Create alert';
  $('#btnCancelEdit').hidden = true;
  const defaults = ['linkedin', 'naukri', 'indeed', 'foundit'];
  $$('#portalPicks input').forEach((c) => { c.checked = defaults.includes(c.value); });
}

async function saveAlert(ev) {
  ev.preventDefault();
  const body = alertFormData();
  if (!body.keywords.trim()) { toast('Enter keywords, e.g. a job title like "Data Analyst"', true); return; }
  if (!body.portals.length) { toast('Choose at least one portal', true); return; }
  await busy($('#btnSaveAlert'), async () => {
    try {
      if (body.id) await api(`/api/alerts/${encodeURIComponent(body.id)}`, { method: 'PUT', body });
      else await api('/api/alerts', { method: 'POST', body });
      toast(body.id ? 'Alert updated' : 'Alert created. Now set it up on each portal below.');
      resetAlertForm();
      await loadAlerts();
    } catch (e) { toast(e.message, true); }
  });
}

function editAlert(id) {
  const a = state.alertData.alerts.find((x) => x.id === id);
  if (!a) return;
  af('id').value = a.id;
  af('name').value = a.name; af('keywords').value = a.keywords; af('location').value = a.location;
  af('experience').value = a.experience; af('frequency').value = a.frequency; af('time').value = a.time;
  $$('#portalPicks input').forEach((c) => { c.checked = a.portals.includes(c.value); });
  $('#alertFormTitle').textContent = 'Edit alert';
  $('#btnSaveAlert').textContent = 'Save changes';
  $('#btnCancelEdit').hidden = false;
  $('#alertForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
  af('keywords').focus();
}

async function alertAction(fn, okMsg) {
  try { await fn(); if (okMsg) toast(okMsg); await loadAlerts(); } catch (e) { toast(e.message, true); }
}

// ---- Notifications
function renderNotifUi() {
  const btn = $('#btnNotif');
  const st = $('#notifStatus');
  if (!('Notification' in window)) { btn.hidden = true; st.textContent = 'This browser does not support desktop notifications.'; }
  else if (Notification.permission === 'granted') { btn.hidden = true; st.textContent = 'On. You will get a pop-up when an alert is due while Job Agent is open.'; }
  else if (Notification.permission === 'denied') { btn.hidden = true; st.textContent = 'Blocked in browser settings. Allow notifications for 127.0.0.1 to turn them on.'; }
  else btn.hidden = false;

  const r = state.alertData && state.alertData.reminder;
  const sched = state.alertData && state.alertData.schedule;
  const on = r && r.installed;
  $('#btnReminderOff').hidden = !on;
  $('#btnReminder').textContent = on ? 'Update time' : 'Turn on';
  if (sched && sched.time) $('#reminderTime').value = sched.time;
  $('#reminderStatus').textContent = r && !r.supported
    ? 'Only available on Windows.'
    : on ? `On. Job Agent opens on this tab every day at ${sched ? sched.time : $('#reminderTime').value}.` : 'Opens Job Agent on this tab every day, even if it\'s closed. Runs only for your Windows user.';
}

function notifyDue() {
  if (!state.alertData || !('Notification' in window) || Notification.permission !== 'granted') return;
  const today = new Date().toISOString().slice(0, 10);
  const fresh = updateDueBadge().filter((a) => localStorage.getItem(`notified:${a.id}`) !== today);
  if (!fresh.length) return;
  fresh.forEach((a) => localStorage.setItem(`notified:${a.id}`, today));
  const n = new Notification(`Job Agent: ${fresh.length} job alert${fresh.length > 1 ? 's' : ''} due`, {
    body: `${fresh.map((a) => a.name).slice(0, 4).join(', ')}. New postings from the last 24 hours are waiting.`,
    tag: 'job-agent-due',
  });
  n.onclick = () => { window.focus(); showTab('alerts'); n.close(); };
}

function wireAlerts() {
  $('#alertForm').addEventListener('submit', saveAlert);
  $('#btnCancelEdit').addEventListener('click', resetAlertForm);
  $('#btnRecommended').addEventListener('click', (e) => busy(e.target, () => alertAction(async () => {
    const r = await api('/api/alerts/recommended', { method: 'POST' });
    toast(r.added ? `Added ${r.added} recommended alert(s) based on your profile` : 'Recommended alerts are already added');
  })));

  $('#panel-alerts').addEventListener('click', (e) => {
    const t = e.target.closest('[data-mark],[data-edit],[data-toggle],[data-del],[data-check]');
    if (!t) return;
    if (t.dataset.check) { // opening a portal link counts as checking the alert
      api(`/api/alerts/${t.dataset.check}/checked`, { method: 'POST' }).then(() => setTimeout(loadAlerts, 500)).catch(() => {});
      return;
    }
    if (t.dataset.mark) return alertAction(() => api(`/api/alerts/${t.dataset.mark}/checked`, { method: 'POST' }), 'Marked as checked');
    if (t.dataset.edit) return editAlert(t.dataset.edit);
    if (t.dataset.toggle) {
      const a = state.alertData.alerts.find((x) => x.id === t.dataset.toggle);
      return alertAction(() => api(`/api/alerts/${a.id}`, { method: 'PUT', body: { active: !a.active } }), a.active ? 'Alert paused' : 'Alert resumed');
    }
    if (t.dataset.del) {
      const a = state.alertData.alerts.find((x) => x.id === t.dataset.del);
      if (confirm(`Delete the alert "${a.name}"? Alerts you created on the portals themselves are not affected.`)) {
        alertAction(() => api(`/api/alerts/${a.id}`, { method: 'DELETE' }), 'Alert deleted');
      }
    }
  });
  $('#panel-alerts').addEventListener('change', (e) => {
    const t = e.target;
    if (t.dataset.setup) alertAction(() => api(`/api/alerts/${t.dataset.setup}/setup`, { method: 'POST', body: { portal: t.dataset.portal, done: t.checked } }));
    if (t.dataset.chk) alertAction(() => api('/api/checklist', { method: 'POST', body: { key: t.dataset.chk, done: t.checked } }));
  });

  $('#btnSavePortals').addEventListener('click', (e) => busy(e.target, async () => {
    const body = Object.fromEntries($$('[data-portal-url]').map((i) => [i.dataset.portalUrl, i.value.trim()]));
    try {
      await api('/api/portal-profiles', { method: 'PUT', body });
      state.portalsDirty = false;
      $('#portalProfiles').innerHTML = '';
      toast('Profile links saved. Your LinkedIn link is also used on your resume.');
      await loadAlerts();
    } catch (err) { toast(err.message, true); }
  }));

  $('#btnNotif').addEventListener('click', async () => {
    try {
      const p = await Notification.requestPermission();
      renderNotifUi();
      if (p === 'granted') { new Notification('Job Agent notifications are on', { body: 'You will be told when a job alert is due.' }); notifyDue(); }
    } catch { toast('Could not enable notifications', true); }
  });
  $('#btnReminder').addEventListener('click', (e) => busy(e.target, () => alertAction(async () => {
    await api('/api/reminder', { method: 'POST', body: { time: $('#reminderTime').value } });
  }, `Daily reminder set for ${$('#reminderTime').value}`)));
  $('#btnReminderOff').addEventListener('click', (e) => busy(e.target, () => alertAction(() => api('/api/reminder', { method: 'DELETE' }), 'Daily reminder turned off')));

  // Background: keep the badge fresh and notify when alerts become due.
  setInterval(() => { updateDueBadge(); notifyDue(); }, 60 * 1000);
}

// ---------------------------------------------------------------- New-job notifications
state.notify = null;

async function loadNotify() {
  try { state.notify = await api('/api/notify'); } catch { return; }
  const n = state.notify;
  const c = $('#bellCount');
  c.textContent = n.unread > 99 ? '99+' : n.unread;
  c.hidden = !n.unread;
  $('#bellOff').hidden = n.settings.enabled;
  $('#btnBell').setAttribute('aria-label', n.settings.enabled ? `Notifications, ${n.unread} new job${n.unread === 1 ? '' : 's'}` : 'Notifications (off)');
}

function intervalLabel(m) { return m < 60 ? `${m} minutes` : m === 60 ? '1 hour' : `${m / 60} hours`; }

function notifySummary() {
  const n = state.notify;
  const s = n.settings;
  if (!s.enabled) return 'Notifications are off. Turn them on in Settings.';
  const how = [s.windows && 'Windows notification', s.browser && 'browser pop-up', s.phone.enabled && n.whatsapp && n.whatsapp.connected && 'WhatsApp (FetchJob)', n.phone && n.phone.connected && s.phone.enabled && 'phone (Telegram)'].filter(Boolean).join(' + ') || 'no channel selected';
  const where = (s.locations || []).length
    ? (n.locationOptions || []).filter((o) => s.locations.includes(o.value)).map((o) => o.label.replace(' - all', '')).join(', ')
    : 'all your locations';
  return `On · ${where} · checks every ${intervalLabel(s.intervalMinutes)} · ${how}${n.quietNow ? ' · quiet hours now' : ''}${n.pending ? ` · ${n.pending} waiting until quiet hours end` : ''}${n.startup ? ' · starts with Windows' : ''}`;
}

function renderNotifyRecent() {
  const n = state.notify;
  const lastRead = localStorage.getItem('notify:lastOpened') || '';
  $('#nRecent').innerHTML = n.history.length ? n.history.map((h) => `
    <article class="n-item${h.at > lastRead ? ' unread' : ''}">
      <h3>${esc(h.count)} new job${h.count > 1 ? 's' : ''}${h.at > lastRead ? '<span class="new-tag">NEW</span>' : ''}</h3>
      <p class="muted">${h.catchUp ? '<span class="tagline away">while you were away</span>' : ''}${h.phone === true ? '<span class="tagline phone">sent to your phone</span>' : h.phone === false ? '<span class="tagline">phone message failed</span>' : ''}${esc(new Date(h.at).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }))}${h.manual ? ' · from Refresh' : h.shown ? ' · Windows notification sent' : ' · not shown on Windows'}</p>
      <ul>${h.jobs.map((j) => `<li><a href="${esc(j.link)}" target="_blank" rel="noopener">${esc(j.title)}</a>
        <span class="muted">${esc([j.company, j.experience, j.source].filter(Boolean).join(' · '))}</span>
        <button type="button" class="btn small primary" data-feed-apply="${esc(j.id)}">Apply</button></li>`).join('')}
      ${h.count > h.jobs.length ? `<li class="muted">+${h.count - h.jobs.length} more on the home page</li>` : ''}</ul>
    </article>`).join('')
    : `<p class="muted">No notifications yet. When a check finds new jobs matching your settings, they appear here and as a Windows notification.</p>
       <p class="muted small">The first check after turning this on only records the current jobs. Anything posted after that is announced as new.</p>`;
}

function fillNotifySettings() {
  const f = $('#nSettings').elements;
  const s = state.notify.settings;
  f.namedItem('enabled').checked = s.enabled;
  f.namedItem('windows').checked = s.windows;
  f.namedItem('sound').checked = s.sound;
  f.namedItem('browser').checked = s.browser;
  f.namedItem('title').value = s.title;
  const chosen = new Set(s.locations || []);
  const opts = state.notify.locationOptions || [];
  $('#nLocations').innerHTML = opts.length
    ? opts.map((o) => `<label class="loc-chip${o.value.startsWith('region:') ? ' any' : ''}"><input type="checkbox" name="nloc" value="${esc(o.value)}" ${chosen.has(o.value) ? 'checked' : ''}> ${esc(o.label)}</label>`).join('')
    : '<span class="muted small">Pick your preferred locations on the Profile tab first.</span>';
  f.namedItem('experience').value = s.experience;
  $$('#nSettings input[name="src"]').forEach((c) => { c.checked = s.sources.includes(c.value); });
  f.namedItem('includeNoExp').checked = s.includeNoExp;
  const iv = f.namedItem('intervalMinutes');
  iv.innerHTML = state.notify.intervals.map((m) => `<option value="${m}">${intervalLabel(m)}</option>`).join('');
  iv.value = String(s.intervalMinutes);
  f.namedItem('prepEnabled').checked = s.autoPrepare.enabled;
  f.namedItem('prepPerDay').value = [5, 10, 20].includes(s.autoPrepare.perDay) ? String(s.autoPrepare.perDay) : '10';
  f.namedItem('quietEnabled').checked = s.quiet.enabled;
  f.namedItem('quietStart').value = s.quiet.start;
  f.namedItem('quietEnd').value = s.quiet.end;
  $('#nStartup').checked = state.notify.startup;
  fillPhone();
  $$('#nSettings fieldset').forEach((fs) => { fs.disabled = !s.enabled; });
}

// Telegram phone alerts: either "connected" (options, test, disconnect) or the 3-step setup.
function fillPhone() {
  const n = state.notify;
  const p = n.phone;
  const wa = n.whatsapp || { connected: false };
  const f = $('#nSettings').elements;
  $('#phoneOptions').hidden = !(p.connected || wa.connected);
  $('#phoneConnected').hidden = !p.connected;
  $('#phoneSetup').hidden = p.connected;
  $('#tgBadge').textContent = p.connected ? '(connected)' : '';
  if (p.connected && !wa.connected) $('#tgBox').open = true;
  fillWhatsApp();
  const sel = f.namedItem('phoneMin');
  sel.innerHTML = p.minMatches.map((m) => `<option value="${m}">${m ? `${m}% or more` : 'any match (send everything)'}</option>`).join('');
  sel.value = String(n.settings.phone.minMatch);
  f.namedItem('phoneEnabled').checked = n.settings.phone.enabled;
  $('#phoneWho').textContent = p.chatName || 'your Telegram chat';
  $('#phoneBot').textContent = p.botName || '';
  const err = $('#phoneError');
  err.hidden = !p.error;
  err.textContent = p.error ? `The last phone message failed: ${p.error}` : '';
  $('#phoneMsg').textContent = p.tokenSaved && !p.connected ? 'Token saved. Open your bot in Telegram, press Start, then click Connect again.' : '';
  $('#tgToken').placeholder = p.tokenSaved && !p.connected ? 'Token saved (leave empty to reuse it)' : '123456789:ABCdefGhI...';
  // Waiting for you to press Start in Telegram: look again every 5 s while this dialog is open.
  clearTimeout(state.tgWait);
  if (p.tokenSaved && !p.connected && $('#notifyDialog').open) {
    state.tgWait = setTimeout(async () => {
      try {
        await api('/api/notify/phone/connect', { method: 'POST', body: {} });
        await loadNotify();
        if (state.notify.phone.connected) toast('Telegram connected. A test message was sent to your phone.');
        fillPhone();
      } catch { fillPhone(); }
    }, 5000);
  }
}

// WhatsApp (FetchJob): connected view with approval status, or the setup steps + form.
function fillWhatsApp(editing = false) {
  const wa = (state.notify && state.notify.whatsapp) || { connected: false };
  const showSetup = !wa.connected || editing;
  $('#waConnected').hidden = showSetup;
  $('#waSetup').hidden = !showSetup;
  $('#btnWaCancel').hidden = !(wa.connected && editing);
  const status = wa.templateStatus || 'PENDING';
  $('#waBadge').textContent = !wa.connected ? '' : status === 'APPROVED' ? '(connected)' : status === 'REJECTED' ? '(message rejected)' : '(waiting for approval)';
  $('#waToShow').textContent = wa.to || '';
  $('#waFrom').textContent = [wa.fromName, wa.fromNumber].filter(Boolean).join(' ') || 'your FetchJob number';
  const t = $('#waTemplate');
  t.className = `small ${status === 'APPROVED' ? 'wa-status-ok' : status === 'REJECTED' ? 'wa-status-bad' : 'wa-status-wait'}`;
  t.textContent = status === 'APPROVED' ? 'The FetchJob alert message is approved. New jobs will arrive on WhatsApp.'
    : status === 'REJECTED' ? `Meta rejected the FetchJob alert message${wa.templateReason ? ` (${wa.templateReason})` : ''}. Disconnect and connect again to resubmit it.`
      : 'Meta is reviewing the FetchJob alert message (usually a few minutes). Alerts start once it is approved. "Send test message" already works now.';
  const err = $('#waError');
  err.hidden = !wa.error;
  err.textContent = wa.error ? `Last WhatsApp problem: ${wa.error}` : '';
  if (showSetup) {
    // Pre-fill what isn't secret, so changing only the number or the token is quick. The token is never shown.
    if (wa.to && !$('#waTo').value) $('#waTo').value = wa.to;
    if (wa.phoneNumberId && !$('#waPid').value) $('#waPid').value = wa.phoneNumberId;
    if (wa.wabaId && !$('#waWaba').value) $('#waWaba').value = wa.wabaId;
    $('#waToken').placeholder = wa.connected ? 'Saved (leave empty to keep it)' : 'EAAG...';
  }
}

let nSaveTimer;
function readNotifySettings() {
  const f = $('#nSettings').elements;
  return {
    enabled: f.namedItem('enabled').checked, windows: f.namedItem('windows').checked, sound: f.namedItem('sound').checked,
    browser: f.namedItem('browser').checked, title: f.namedItem('title').value.trim(), locations: $$('#nLocations input[name="nloc"]:checked').map((c) => c.value),
    experience: f.namedItem('experience').value, sources: $$('#nSettings input[name="src"]:checked').map((c) => c.value),
    includeNoExp: f.namedItem('includeNoExp').checked, intervalMinutes: Number(f.namedItem('intervalMinutes').value),
    phone: { enabled: f.namedItem('phoneEnabled').checked, minMatch: Number(f.namedItem('phoneMin').value) || 0 },
    autoPrepare: { enabled: f.namedItem('prepEnabled').checked, perDay: Number(f.namedItem('prepPerDay').value) || 10 },
    quiet: { enabled: f.namedItem('quietEnabled').checked, start: f.namedItem('quietStart').value, end: f.namedItem('quietEnd').value },
  };
}
function saveNotifySettings(delay = 600) {
  clearTimeout(nSaveTimer);
  $('#nSaveState').textContent = 'Saving...';
  nSaveTimer = setTimeout(async () => {
    const body = readNotifySettings();
    if (!body.sources.length) { $('#nSaveState').textContent = 'Not saved: choose at least one source.'; return; }
    try {
      state.notify = await api('/api/notify', { method: 'PUT', body });
      $('#nSaveState').textContent = `Saved ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.`;
      $('#notifySummary').textContent = notifySummary();
      $$('#nSettings fieldset').forEach((fs) => { fs.disabled = !body.enabled; });
      loadNotify();
    } catch (e) { $('#nSaveState').textContent = `Not saved: ${e.message}`; }
  }, delay);
}

function selectNotifyTab(name) {
  for (const b of $$('#notifyDialog [data-ntab]')) {
    const on = b.dataset.ntab === name;
    b.setAttribute('aria-selected', on);
    b.tabIndex = on ? 0 : -1;
  }
  $('#nRecent').hidden = name !== 'recent';
  $('#nSettings').hidden = name !== 'settings';
  $('#nAccess').hidden = name !== 'access';
  if (name === 'access') loadAuth().catch((e) => toast(e.message, true));
}

// ---- Settings > Login & phone: password, phone access over Wi-Fi, logged-in devices
async function loadAuth() {
  state.auth = await api('/api/auth/status');
  renderAccess();
}

function renderAccess() {
  const a = state.auth;
  const box = $('#nAccess');
  if (!a) return;
  const pwFields = (withCurrent) => `<div class="grid${withCurrent ? ' three' : ''}">
      ${withCurrent ? '<label>Current password <input type="password" id="accCur" autocomplete="current-password"></label>' : ''}
      <label>New password <input type="password" id="accNew" autocomplete="new-password"></label>
      <label>Repeat new password <input type="password" id="accNew2" autocomplete="new-password"></label>
    </div>`;
  const msg = '<p class="muted small" id="accMsg" role="status" aria-live="polite"></p>';
  if (!a.local) {
    box.innerHTML = `<fieldset><legend>Login</legend>
      <p style="margin-top:0">You're logged in on this device.</p>
      <p class="muted small">The password and phone access can only be changed on the PC where Job Agent runs.</p>
      <div class="actions"><button type="button" class="btn ghost" data-acc="logout">Log out</button></div></fieldset>`;
    return;
  }
  if (!a.passwordSet) {
    box.innerHTML = `<fieldset><legend>Password</legend>
      <p class="muted small" style="margin-top:0">No password yet, so only this PC can open Job Agent. Set one to use Job Agent on your phone.
        After that, every device logs in once and stays logged in for 30 days, this PC too.</p>
      ${pwFields(false)}
      <p class="muted small">At least ${esc(a.minLength)} characters. A short sentence is easy to remember and hard to guess. If you forget it, run <code>py agent.py reset-password</code> on this PC.</p>
      <div class="actions"><button type="button" class="btn primary" data-acc="set">Set password</button></div>${msg}</fieldset>`;
    return;
  }
  const urls = a.phoneUrls || [];
  const steps = urls.length ? `<p style="margin-bottom:4px">On your phone, open:</p>
      ${urls.map((u) => `<p class="acc-url"><code>${esc(u)}</code> <button type="button" class="btn ghost small" data-copy="${esc(u)}">Copy</button></p>`).join('')}
      <ol class="phone-steps">
        <li>Connect your phone to the same Wi-Fi as this PC.</li>
        <li>Open the address above in Chrome (Android) or Safari (iPhone), and log in with your password.</li>
        <li>Add it to your home screen: Chrome menu &#8942; &gt; <strong>Add to Home screen</strong>, or in Safari Share &gt; <strong>Add to Home Screen</strong>.</li>
      </ol>
      <p class="muted small">Phone can't open it? Windows Firewall may be blocking it. If Windows asked whether Python may use networks, it needs <strong>Private networks</strong> allowed. Company laptops and public Wi-Fi often block this completely.</p>` : '';
  box.innerHTML = `
    <fieldset><legend>Open Job Agent on my phone</legend>
      <label class="switch-row"><input type="checkbox" id="accPhone" ${a.phoneAccess ? 'checked' : ''}> <span><strong>Phone access over Wi-Fi</strong><br>
        <span class="muted small">Works while your phone is on the same Wi-Fi as this PC and Job Agent is running here. Every phone logs in with your password. Use it on your home Wi-Fi, not on public or office networks.</span></span></label>
      ${a.phoneAccess ? steps : ''}
      ${a.phoneError ? `<p class="small" role="alert" style="color:var(--bad)">${esc(a.phoneError)}</p>` : ''}
    </fieldset>
    <fieldset><legend>Logged-in devices</legend>
      <p class="muted small" style="margin-top:0">${esc(a.devices)} device${a.devices === 1 ? '' : 's'} logged in. Each stays logged in for 30 days.</p>
      <div class="actions">
        <button type="button" class="btn ghost small" data-acc="others">Log out other devices</button>
        <button type="button" class="btn ghost small" data-acc="logout">Log out here</button>
      </div>
    </fieldset>
    <fieldset><legend>Password</legend>
      ${pwFields(true)}
      <div class="actions">
        <button type="button" class="btn secondary small" data-acc="change">Change password</button>
        <button type="button" class="btn ghost small danger" data-acc="remove">Remove password</button>
      </div>
      <p class="muted small">Changing the password logs out every other device. Removing it needs only the current password, logs out every device and turns phone access off.</p>${msg}
    </fieldset>`;
}

async function accessAction(btn) {
  const act = btn.dataset.acc;
  const val = (id) => ($(id) ? $(id).value : '');
  const say = (text, bad = true) => { const m = $('#accMsg'); if (m) { m.textContent = text; m.style.color = bad ? 'var(--bad)' : ''; } else if (text) toast(text, bad); };
  if (act === 'set' || act === 'change') {
    const n1 = val('#accNew');
    if (act === 'change' && !val('#accCur')) { say('Enter your current password.'); return; }
    if (n1.length < state.auth.minLength) { say(`Use at least ${state.auth.minLength} characters for the new password.`); return; }
    if (n1 !== val('#accNew2')) { say("The two new passwords don't match."); return; }
    await busy(btn, async () => {
      try {
        state.auth = await api('/api/auth/password', { method: 'POST', body: { new: n1, current: act === 'change' ? val('#accCur') : undefined } });
        renderAccess();
        toast(act === 'set' ? 'Password set. You can now turn on phone access.' : 'Password changed. Other devices were logged out.');
      } catch (e) { say(e.message); }
    });
    return;
  }
  if (act === 'remove') {
    if (!val('#accCur')) { say('Enter your current password to remove it.'); return; }
    if (!confirm('Remove the password? Phone access turns off and only this PC can open Job Agent.')) return;
    await busy(btn, async () => {
      try {
        state.auth = await api('/api/auth/password', { method: 'DELETE', body: { current: val('#accCur') } });
        renderAccess();
        toast('Password removed. Only this PC can open Job Agent.');
      } catch (e) { say(e.message); }
    });
    return;
  }
  if (act === 'others') {
    await busy(btn, async () => {
      const r = await api('/api/auth/logout-others', { method: 'POST' });
      toast(r.loggedOut ? `Logged out ${r.loggedOut} other device${r.loggedOut === 1 ? '' : 's'}` : 'No other devices were logged in');
      await loadAuth();
    });
    return;
  }
  if (act === 'logout') {
    await api('/api/auth/logout', { method: 'POST' }).catch(() => {});
    location.href = '/login';
  }
}

async function openNotify(tab = 'recent') {
  await loadNotify();
  if (!state.notify) { toast('Could not load notifications', true); return; }
  $('#notifySummary').textContent = notifySummary();
  renderNotifyRecent();
  fillNotifySettings();
  selectNotifyTab(tab);
  $('#notifyDialog').showModal();
  // Opening the list marks everything as read.
  localStorage.setItem('notify:lastOpened', new Date().toISOString());
  api('/api/notify/read', { method: 'POST' }).then(loadNotify).catch(() => {});
}

// ---- Result of a check + pop-up under the bell
const hhmm = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

function showLastCheck(run) {
  const r = $('#refreshResult');
  r.className = 'refresh-result';
  r.textContent = `Last checked ${hhmm(run.finishedAt)}`;
}

function onCheckFinished(run) {
  const r = $('#refreshResult');
  const newJobs = state.feed.jobs.filter((j) => (run.newIds || []).includes(j.id));
  if (run.failed) {
    r.className = 'refresh-result bad';
    r.textContent = `Check failed: ${run.failed}`;
  } else if (newJobs.length) {
    r.className = 'refresh-result got';
    const away = run.gapMinutes >= 180 ? ` (after being away for ${Math.round(run.gapMinutes / 60)} h)` : '';
    r.textContent = `${newJobs.length} new job${newJobs.length > 1 ? 's' : ''} found at ${hhmm(run.finishedAt)}${away}`;
    showBellPop(newJobs);
    browserNotifyNewJobs(newJobs.filter(() => !run.manual)); // browser pop-up only for scheduled checks
  } else {
    r.className = 'refresh-result';
    r.textContent = run.firstRun
      ? `Checked at ${hhmm(run.finishedAt)}. Future new jobs will be announced.`
      : `No new jobs at ${hhmm(run.finishedAt)}${run.errors ? ' (a source had problems, see the status above)' : ''}`;
  }
  loadNotify();
}

let bellPopTimer;
function showBellPop(jobs) {
  const pop = $('#bellPop');
  $('#bpTitle').textContent = `${jobs.length} new job${jobs.length > 1 ? 's' : ''} found`;
  $('#bpList').innerHTML = jobs.slice(0, 6).map((j) => `<li>
      <div><div class="t">${esc(j.title)}</div><div class="s">${esc([j.company, j.experience, j.source].filter(Boolean).join(' · '))}</div></div>
      <div class="b"><a class="btn small secondary" href="${esc(j.link)}" target="_blank" rel="noopener">Open</a>
      <button type="button" class="btn small primary" data-feed-apply="${esc(j.id)}">Apply</button></div></li>`).join('')
    + (jobs.length > 6 ? `<li class="s">+${jobs.length - 6} more, see the home page</li>` : '');
  pop.hidden = false;
  const bell = $('#btnBell');
  bell.classList.remove('bell-ringing');
  void bell.offsetWidth; // restart the ring animation
  bell.classList.add('bell-ringing');
  armBellPopTimer();
}
// Hides itself after 25 s, but not while you're hovering or using it.
function armBellPopTimer() {
  clearTimeout(bellPopTimer);
  bellPopTimer = setTimeout(() => {
    const pop = $('#bellPop');
    if (pop.matches(':hover') || pop.contains(document.activeElement)) return armBellPopTimer();
    pop.hidden = true;
  }, 25000);
}
function hideBellPop() { clearTimeout(bellPopTimer); $('#bellPop').hidden = true; }

// Optional browser pop-up when the open tab sees new jobs arrive.
function browserNotifyNewJobs(newJobs) {
  const s = state.notify && state.notify.settings;
  if (!s || !s.enabled || !s.browser || !newJobs.length || !('Notification' in window) || Notification.permission !== 'granted') return;
  const n = new Notification(`${newJobs.length} new job${newJobs.length > 1 ? 's' : ''} matching your resume`, {
    body: newJobs.slice(0, 3).map((j) => `${j.title}${j.company ? ` - ${j.company}` : ''}`).join('\n'),
    tag: 'job-agent-new-jobs',
  });
  n.onclick = () => { window.focus(); showTab('jobs'); n.close(); };
}

function wireNotify() {
  $('#btnBell').addEventListener('click', () => { hideBellPop(); openNotify(); });
  $('#bpClose').addEventListener('click', hideBellPop);
  $('#bpAll').addEventListener('click', () => { hideBellPop(); openNotify(); });
  $('#bpShowNew').addEventListener('click', () => {
    hideBellPop();
    showTab('jobs');
    // Make sure the new jobs aren't hidden by filters, then jump to the first one.
    if (state.flashIds && ![...state.flashIds].some((id) => $(`#feedTable tr[data-fid="${CSS.escape(id)}"]`))) clearFilters();
    const first = $('#feedTable tr.flash');
    if (first) { first.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  });
  $('#bellPop').addEventListener('click', (e) => {
    const b = e.target.closest('[data-feed-apply]');
    if (b) busy(b, () => applyFeed(b.dataset.feedApply));
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#bellPop').hidden) hideBellPop(); });
  wireTablist($('#notifyDialog .subtabs'), (t) => selectNotifyTab(t.dataset.ntab));
  $$('#notifyDialog [data-close]').forEach((b) => { b.onclick = () => $('#notifyDialog').close(); });
  $('#nAccess').addEventListener('click', (e) => {
    const c = e.target.closest('[data-copy]');
    if (c) { copyText(c.dataset.copy, 'Address copied'); return; }
    const b = e.target.closest('[data-acc]');
    if (b) accessAction(b).catch((err) => toast(err.message, true));
  });
  $('#nAccess').addEventListener('change', async (e) => {
    if (e.target.id !== 'accPhone') return;
    const on = e.target.checked;
    e.target.disabled = true;
    try {
      state.auth = await api('/api/auth/phone', { method: 'POST', body: { enabled: on } });
      renderAccess();
      toast(on ? 'Phone access is on' : 'Phone access is off');
    } catch (err) {
      e.target.checked = !on;
      e.target.disabled = false;
      toast(err.message, true);
    }
  });
  $('#notifyDialog').addEventListener('click', (e) => {
    const b = e.target.closest('[data-feed-apply]');
    if (b) busy(b, () => applyFeed(b.dataset.feedApply));
  });

  const form = $('#nSettings');
  form.addEventListener('input', (e) => { if (e.target.name === 'title') saveNotifySettings(900); });
  form.addEventListener('change', async (e) => {
    if (e.target.id === 'nStartup' || e.target.id === 'tgToken' || e.target.classList.contains('wa-in')) return;
    if (e.target.name === 'browser' && e.target.checked && 'Notification' in window && Notification.permission !== 'granted') {
      const p = await Notification.requestPermission();
      if (p !== 'granted') { e.target.checked = false; toast('Chrome blocked notifications for this page. Allow them in the site settings to use browser pop-ups.', true); }
    }
    saveNotifySettings();
  });
  $('#nStartup').addEventListener('change', async (e) => {
    try {
      const r = await api('/api/notify/startup', { method: 'POST', body: { enabled: e.target.checked } });
      toast(r.startup ? 'Job Agent will start (minimized) when you log in to Windows' : 'Job Agent will no longer start with Windows');
      await loadNotify();
      $('#notifySummary').textContent = notifySummary();
    } catch (err) { e.target.checked = !e.target.checked; toast(err.message, true); }
  });
  // ---- Phone alerts (Telegram)
  $('#btnPhoneConnect').addEventListener('click', (e) => busy(e.target, async () => {
    const msg = $('#phoneMsg');
    msg.textContent = 'Connecting...';
    try {
      state.notify = await api('/api/notify/phone/connect', { method: 'POST', body: { token: $('#tgToken').value.trim() } });
      $('#tgToken').value = '';
      fillPhone();
      $('#notifySummary').textContent = notifySummary();
      if (state.notify.phone.connected) {
        await api('/api/notify/phone/test', { method: 'POST' }).catch(() => {});
        toast('Telegram connected. A test message was sent to your phone.');
      } else {
        msg.textContent = 'The token works, but no chat was found yet. Open your bot in Telegram, press Start, then click Connect again.';
      }
    } catch (err) { msg.textContent = err.message; toast(err.message, true); }
  }));
  $('#btnPhoneTest').addEventListener('click', (e) => busy(e.target, async () => {
    try { await api('/api/notify/phone/test', { method: 'POST' }); toast('Test message sent. Check Telegram on your phone.'); } catch (err) { toast(err.message, true); }
    await loadNotify(); fillPhone();
  }));
  $('#btnPhoneOff').addEventListener('click', async () => {
    if (!confirm('Disconnect Telegram? New jobs will no longer be sent to your phone. The bot token is removed from this PC.')) return;
    try {
      state.notify = await api('/api/notify/phone', { method: 'DELETE' });
      fillPhone();
      $('#notifySummary').textContent = notifySummary();
      toast('Telegram disconnected');
    } catch (err) { toast(err.message, true); }
  });

  // ---- WhatsApp alerts (FetchJob)
  const waAfter = () => { fillPhone(); $('#notifySummary').textContent = notifySummary(); };
  $('#btnWaConnect').addEventListener('click', (e) => busy(e.target, async () => {
    const msg = $('#waMsg');
    msg.textContent = 'Connecting to WhatsApp...';
    try {
      state.notify = await api('/api/notify/whatsapp/connect', { method: 'POST', body: {
        to: $('#waTo').value.trim(), token: $('#waToken').value.trim(), phoneNumberId: $('#waPid').value.trim(), wabaId: $('#waWaba').value.trim(),
      } });
      $('#waToken').value = '';
      msg.textContent = '';
      fillWhatsApp(false);
      waAfter();
      const r = await api('/api/notify/whatsapp/test', { method: 'POST' }).catch((err) => ({ error: err.message }));
      if (r.error) toast(`Connected, but the test message failed: ${r.error}`, true);
      else toast(r.hello ? 'Connected. Meta\'s sample "Hello World" message was sent to your WhatsApp. FetchJob alerts start once Meta approves the message.' : 'Connected. A test message was sent to your WhatsApp.');
      await loadNotify(); waAfter();
    } catch (err) { msg.textContent = err.message; toast(err.message, true); }
  }));
  $('#btnWaTest').addEventListener('click', (e) => busy(e.target, async () => {
    try {
      const r = await api('/api/notify/whatsapp/test', { method: 'POST' });
      toast(r.hello ? 'Sent Meta\'s sample "Hello World" message (FetchJob\'s message is still in review). Check WhatsApp.' : 'Test message sent. Check WhatsApp on your phone.');
    } catch (err) { toast(err.message, true); }
    await loadNotify(); waAfter();
  }));
  $('#btnWaCheck').addEventListener('click', (e) => busy(e.target, async () => {
    try {
      state.notify = await api('/api/notify/whatsapp/connect', { method: 'POST', body: {} });
      waAfter();
      const s = state.notify.whatsapp.templateStatus;
      toast(s === 'APPROVED' ? 'Approved. FetchJob alerts are on.' : s === 'REJECTED' ? 'Meta rejected the message. See the details.' : 'Still in review. Try again in a few minutes.', s === 'REJECTED');
    } catch (err) { toast(err.message, true); }
  }));
  $('#btnWaEdit').addEventListener('click', () => { fillWhatsApp(true); $('#waTo').focus(); });
  $('#btnWaCancel').addEventListener('click', () => { $('#waMsg').textContent = ''; fillWhatsApp(false); });
  $('#btnWaOff').addEventListener('click', async () => {
    if (!confirm('Disconnect WhatsApp? New jobs will no longer be sent to your WhatsApp. The access token is removed from this PC.')) return;
    try {
      state.notify = await api('/api/notify/whatsapp', { method: 'DELETE' });
      ['#waTo', '#waPid', '#waWaba', '#waToken'].forEach((s) => { $(s).value = ''; });
      waAfter();
      toast('WhatsApp disconnected');
    } catch (err) { toast(err.message, true); }
  });

  $('#btnTestNotify').addEventListener('click', (e) => busy(e.target, async () => {
    try { await api('/api/notify/test', { method: 'POST' }); toast('Test notification sent. Check the bottom-right corner of your screen.'); } catch (err) { toast(err.message, true); }
  }));
  $('#btnUseHomeFilters').addEventListener('click', () => {
    const f = form.elements;
    f.namedItem('title').value = $('#fTitle').value;
    const homeLoc = $('#fLocation').value;
    $$('#nLocations input[name="nloc"]').forEach((c) => { c.checked = !!homeLoc && c.value === homeLoc; });
    f.namedItem('experience').value = $('#fExp').value;
    f.namedItem('includeNoExp').checked = $('#fNoExp').checked;
    const src = $('#feedSource').value;
    $$('#nSettings input[name="src"]').forEach((c) => { c.checked = !src || c.value === src; });
    saveNotifySettings(0);
    toast('Copied your home page filters');
  });

  loadNotify();
  setInterval(loadNotify, 2 * 60 * 1000);
}

// ---------------------------------------------------------------- Minimal, safe markdown (input is escaped first)
function md(src) {
  const lines = src.replace(/\r/g, '').split('\n');
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  const out = [];
  let i = 0;
  const isBlock = (l) => /^(#{1,4}\s|```|\||\s*[-*]\s|\d+\.\s)/.test(l);
  while (i < lines.length) {
    const l = lines[i];
    let m;
    if (l.startsWith('```')) {
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].startsWith('```')) buf.push(lines[i++]);
      i++;
      out.push(`<pre><code>${esc(buf.join('\n'))}</code></pre>`);
    } else if ((m = l.match(/^(#{1,4})\s+(.*)/))) {
      const n = Math.min(6, m[1].length + 1);
      out.push(`<h${n}>${inline(m[2])}</h${n}>`);
      i++;
    } else if (l.startsWith('|')) {
      const rows = [];
      while (i < lines.length && lines[i].startsWith('|')) rows.push(lines[i++]);
      const cells = (r) => r.replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const body = rows.filter((r) => !/^\|[\s|:-]+\|$/.test(r));
      out.push(`<table>${body.map((r, k) => `<tr>${cells(r).map((c) => (k ? `<td>${inline(c)}</td>` : `<th>${inline(c)}</th>`)).join('')}</tr>`).join('')}</table>`);
    } else if (/^\s*[-*]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*]\s+/, ''));
      out.push(`<ul>${items.map((x) => `<li>${inline(x)}</li>`).join('')}</ul>`);
    } else if (/^\d+\.\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i])) items.push(lines[i++].replace(/^\d+\.\s+/, ''));
      out.push(`<ol>${items.map((x) => `<li>${inline(x)}</li>`).join('')}</ol>`);
    } else if (!l.trim()) {
      i++;
    } else {
      const para = [l];
      i++;
      while (i < lines.length && lines[i].trim() && !isBlock(lines[i])) para.push(lines[i++]);
      out.push(`<p>${inline(para.join(' '))}</p>`);
    }
  }
  return out.join('\n');
}

// ---------------------------------------------------------------- Wiring
function init() {
  wireTablist($('.tabs'), (t) => showTab(t.id.replace('tab-', '')));
  wireTablist($('.subtabs'), (t) => selectSub(t.dataset.sub));

  // Settings (top menu and home page): opens the settings for notifications, phone alerts and auto-prepare.
  $('#navSettings').addEventListener('click', () => openNotify('settings'));
  $('#btnHomeSettings').addEventListener('click', () => openNotify('settings'));

  $('#fSearch').addEventListener('input', renderTracker);
  $('#fStatus').addEventListener('change', () => { state.trackerCard = ''; renderTracker(); });
  $('#fAll').addEventListener('change', () => { state.trackerCard = ''; renderTracker(); });
  $('#stats').addEventListener('click', (e) => {
    const b = e.target.closest('[data-card]');
    if (b) setTrackerCard(b.dataset.card);
  });
  $('#btnRebuild').addEventListener('click', (e) => busy(e.target, async () => {
    try {
      const r = await api('/api/rebuild', { method: 'POST' });
      toast(`Re-scored ${r.rebuilt} job(s)`);
      await loadJobs();
    } catch (err) { toast(err.message, true); }
  }));

  // Row click / Enter opens a job; delegated buttons.
  document.addEventListener('click', (e) => {
    const open = e.target.closest('[data-open]');
    if (open) { e.preventDefault(); state.sub = 'overview'; return openJob(open.dataset.open); }
    const ap = e.target.closest('[data-apply]');
    if (ap) { e.preventDefault(); return applyJob(ap.dataset.apply); }
    const row = e.target.closest('#jobsTable tbody tr');
    if (row && !e.target.closest('button, a')) { state.sub = 'overview'; openJob(row.dataset.id); }
  });
  $('#jobsTable tbody').addEventListener('keydown', (e) => {
    const row = e.target.closest('tr');
    if (row && e.key === 'Enter') { state.sub = 'overview'; openJob(row.dataset.id); }
  });

  $('#dlgClose').onclick = () => $('#jobDialog').close();
  $('#dlgUpdate').onclick = updateStatus;
  $('#dlgApply').onclick = () => applyJob(state.current.record.ID);
  $('#dlgDelete').onclick = deleteCurrent;
  $$('#applyDialog [data-close]').forEach((b) => { b.onclick = () => $('#applyDialog').close(); });

  $('#profileForm').addEventListener('submit', saveProfile);
  // Autosave: any edit in the profile form (except the file picker) saves after a short pause.
  const onEdit = (e) => {
    if (e.target.dataset && e.target.dataset.loc) updatePrefLocNote();
    if (e.target.id !== 'resumeUpload' && e.target.closest('#profileForm') && !e.target.closest('#scanResult')) scheduleSave();
  };
  $('#profileForm').addEventListener('input', onEdit);
  $('#profileForm').addEventListener('change', onEdit);
  // Save immediately if the window is closed or hidden mid-edit.
  const flush = () => { if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; saveProfileNow(); } };
  window.addEventListener('pagehide', flush);
  document.addEventListener('visibilitychange', () => { if (document.hidden) flush(); });
  $('#resumeUpload').addEventListener('change', (e) => uploadResume(e.target.files[0]));
  $('#btnScan').addEventListener('click', scanResume);
  $('#btnAutofill').addEventListener('click', autofill);
  $('#btnReapply').addEventListener('click', (e) => busy(e.target, async () => {
    if (!state.profile || !state.profile.resumeFile) { toast('Upload your resume first', true); return; }
    if (!confirm('Fill your profile again from the uploaded resume? Details, experience, skills and keywords will follow the resume. You can undo afterwards.')) return;
    clearTimeout(saveTimer); saveTimer = null;
    try {
      const a = await api('/api/resume/apply', { method: 'POST' });
      await afterProfileChangedOnServer();
      renderApplySummary(a, state.profile.resumeFile && state.profile.resumeFile.name);
      if (a.searching) setTimeout(loadFeed, 4000);
      toast('Profile filled from your resume');
    } catch (err) { toast(err.message, true); }
  }));
  $('#keywordsBox').addEventListener('input', updateKeywordsNote);
  $('#btnSuggestTitles').addEventListener('click', suggestTitlesFromFields);
  $('#fillApply').addEventListener('click', applyFill);
  $('#fillAll').addEventListener('click', () => $$('#fillBody input[type="checkbox"]').forEach((c) => { c.checked = true; }));
  $('#fillNone').addEventListener('click', () => $$('#fillBody input[type="checkbox"]').forEach((c) => { c.checked = false; }));
  $$('#fillDialog [data-close]').forEach((b) => { b.onclick = () => $('#fillDialog').close(); });
  const drop = $('#fileDrop');
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('drag'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('drag'));
  drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('drag'); uploadResume(e.dataTransfer.files[0]); });
  $('#experienceBox').addEventListener('input', updateExpCount);
  // Add skills: button or Enter; several at once separated by commas.
  const addTyped = () => {
    const box = $('#skillAdd');
    const items = splitKeywords(box.value);
    if (!items.length) return;
    const n = addToSkillsList(items);
    box.value = '';
    toast(n ? `Added ${n} skill${n > 1 ? 's' : ''}` : 'Already in your skills');
  };
  $('#btnSkillAdd').addEventListener('click', addTyped);
  $('#skillAdd').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); addTyped(); } });
  // Skills chips: × removes a skill from the list (and saves).
  $('#skillChips').addEventListener('click', (e) => {
    const b = e.target.closest('[data-rm-skill]');
    if (!b) return;
    const list = splitKeywords($('#keywordsBox').value).filter((k) => k.toLowerCase() !== b.dataset.rmSkill.toLowerCase());
    $('#keywordsBox').value = list.join(', ');
    updateKeywordsNote();
    scheduleSave(300);
  });

  // Deep links: #tracker, #profile, #job=J002 or #job=J002&sub=prep
  wireAlerts();
  wireNotify();
  // Load alerts in the background so the "due" badge shows on every tab.
  api('/api/alerts').then((d) => { state.alertData = d; updateDueBadge(); notifyDue(); }).catch(() => {});

  loadJobs().then(() => {
    const h = decodeURIComponent(location.hash.slice(1)) || new URLSearchParams(location.search).get('tab') || '';
    showTab(['jobs', 'tracker', 'profile', 'alerts'].includes(h) ? h : 'jobs');
    if (h === 'settings') openNotify('settings');
    const jm = h.match(/^job=(J\d+)(?:&sub=(\w+))?$/i);
    if (jm) { showTab('tracker'); state.sub = jm[2] || 'overview'; openJob(jm[1]); }
  }).catch((e) => toast(e.message, true));
  api('/api/profile').then((p) => {
    if (!state.profile) state.profile = p.profile;
    state.placeholders = p.placeholders;
    updatePlaceholderUi();
    // First run on this computer: no name and no resume yet.
    if (!String(p.profile.contact.name || '').trim() && !p.profile.resumeFile && !localStorage.getItem('welcome:dismissed')) $('#welcomeDialog').showModal();
  }).catch(() => {});

  const closeWelcome = () => { localStorage.setItem('welcome:dismissed', '1'); $('#welcomeDialog').close(); };
  $$('#welcomeDialog [data-close]').forEach((b) => { b.onclick = closeWelcome; });
  $('#wManual').onclick = () => { closeWelcome(); showTab('profile'); };
  $('#wUpload').onclick = () => {
    closeWelcome();
    showTab('profile');
    // Opening the file picker straight from this click keeps it a user action, so the browser allows it.
    $('#resumeUpload').click();
  };

  // Home page: recent jobs.
  $('#btnFeedRefresh').addEventListener('click', async () => {
    const b = $('#btnFeedRefresh');
    b.disabled = true;
    b.setAttribute('aria-busy', 'true');
    $('#refreshLabel').textContent = 'Checking for new jobs...';
    hideBellPop();
    try { await api('/api/feed/refresh', { method: 'POST' }); } catch (e) { toast(e.message, true); }
    loadFeed(); // polls every 3 s until the check finishes, then shows the result
  });
  // The sort choice is a group of radio buttons in the "Sort & show" menu. Give the group a .value like the
  // <select> it replaced, so saving, restoring and rendering the filters treat it the same way.
  Object.defineProperty($('#fSort'), 'value', {
    get() { const r = this.querySelector('input:checked'); return r ? r.value : 'apply'; },
    set(v) { const r = [...this.querySelectorAll('input')].find((i) => i.value === v); if (r) r.checked = true; },
  });
  // Close the menu with Escape, by clicking elsewhere, or after picking a sort order (the "Show" ticks stay open).
  const sortMenu = $('#sortMenu');
  document.addEventListener('click', (e) => { if (sortMenu.open && !sortMenu.contains(e.target)) sortMenu.open = false; });
  sortMenu.addEventListener('keydown', (e) => { if (e.key === 'Escape') { sortMenu.open = false; sortMenu.querySelector('summary').focus(); } });
  $('#fSort').addEventListener('change', () => { sortMenu.open = false; });
  restoreFilters();
  // Once: switch to the new "Apply first" order (top picks on top); your later choice is kept.
  if (!localStorage.getItem('feed:sortV2')) { $('#fSort').value = 'apply'; localStorage.setItem('feed:sortV2', '1'); saveFilters(); }
  for (const id of FILTER_IDS) {
    $(`#${id}`).addEventListener(id === 'fTitle' ? 'input' : 'change', () => { saveFilters(); renderFeed(); });
  }
  $('#btnClearFilters').addEventListener('click', clearFilters);
  $('#btnMarkSeen').addEventListener('click', markAllSeen);
  // KPI cards: top picks / unread filter the list; the other two open My Applications.
  const kpiFilter = (id) => { for (const x of ['fTop', 'fUnread']) $(`#${x}`).checked = x === id && !$(`#${x}`).checked; saveFilters(); renderFeed(); $('#feedTable').scrollIntoView({ block: 'start' }); };
  $('#kpiTop').addEventListener('click', () => kpiFilter('fTop'));
  $('#kpiNew').addEventListener('click', () => kpiFilter('fUnread'));
  // Home cards open My Applications already filtered to those applications.
  $('#kpiPrep').addEventListener('click', () => { state.trackerCard = 'ready'; showTab('tracker'); });
  $('#kpiFu').addEventListener('click', () => { state.trackerCard = 'followup'; showTab('tracker'); });
  // Opening a job counts as having seen it (also middle-click).
  const seenClick = (e) => { const a = e.target.closest('a[data-seen]'); if (a) markSeen([a.dataset.seen]); };
  $('#feedTable').addEventListener('click', seenClick);
  $('#feedTable').addEventListener('auxclick', seenClick);
  $('#feedTable').addEventListener('click', (e) => {
    const b = e.target.closest('[data-feed-apply]');
    if (b) busy(b, () => applyFeed(b.dataset.feedApply));
  });
  // Scheduled checks run on the server. Ask it every 5 s (a tiny request) whether a check started or finished, and
  // reload the list only then: new jobs, NEW tags, the bell pop-up and counts show up right away. Also looks
  // straight away when you come back to this tab or window. Paused while the page is hidden.
  let watching = false;
  const watchFeed = async () => {
    if (document.hidden || watching || !state.feed) return;
    watching = true;
    try {
      const s = await api('/api/feed/status');
      const startedOrStopped = s.running !== !!state.feed.running;
      const newResult = !s.running && s.finishedAt && s.finishedAt !== state.lastRunSeen;
      if (startedOrStopped || newResult) await loadFeed();
    } catch { /* server busy or restarting: look again in 5 s */ } finally { watching = false; }
  };
  setInterval(watchFeed, 5000);
  document.addEventListener('visibilitychange', watchFeed);
  window.addEventListener('focus', watchFeed);
  // Safety net: a full reload every 2 minutes, in case a status answer was missed.
  setInterval(() => { if (!state.feed || !state.feed.running) loadFeed(); }, 2 * 60 * 1000);
  if ($('#panel-jobs').hidden) loadFeed();
}

init();
