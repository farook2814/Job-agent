'use strict';
/* Job Agent login page. Sends the password to the local server only; the server sets a login cookie. */
const $ = (s) => document.querySelector(s);

// Only go back to a page of this app ("/..."), never to another site.
function nextUrl() {
  const n = new URLSearchParams(location.search).get('next') || '/';
  return n.startsWith('/') && !n.startsWith('//') && !n.startsWith('/\\') ? n : '/';
}

let waitTimer = null;
function showWait(secs) {
  const btn = $('#btnLogin');
  clearInterval(waitTimer);
  let left = secs;
  btn.disabled = true;
  const tick = () => {
    if (left <= 0) { clearInterval(waitTimer); btn.disabled = false; btn.textContent = 'Log in'; return; }
    btn.textContent = `Try again in ${left}s`;
    left -= 1;
  };
  tick();
  waitTimer = setInterval(tick, 1000);
}

async function call(url, body) {
  const res = await fetch(url, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Job-Agent': '1' },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
  });
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, data };
}

(async () => {
  // Already logged in, or no password set: straight to the app.
  try {
    const s = await call('/api/auth/status');
    if (s.ok && (!s.data.passwordSet || s.data.loggedIn)) { location.replace(nextUrl()); return; }
  } catch { /* server not reachable: the form still shows */ }
})();

$('#btnShow').addEventListener('click', (e) => {
  const pw = $('#pw');
  const show = pw.type === 'password';
  pw.type = show ? 'text' : 'password';
  e.currentTarget.textContent = show ? 'Hide' : 'Show';
  e.currentTarget.setAttribute('aria-pressed', String(show));
  pw.focus();
});

$('#loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const msg = $('#msg');
  const pw = $('#pw').value;
  if (!pw) { msg.textContent = 'Enter your password.'; msg.className = 'login-msg error'; $('#pw').focus(); return; }
  const btn = $('#btnLogin');
  btn.disabled = true;
  btn.textContent = 'Checking...';
  msg.textContent = '';
  try {
    const r = await call('/api/auth/login', { password: pw });
    if (r.ok) { location.replace(nextUrl()); return; }
    msg.textContent = r.data.error || `Could not log in (${r.status}).`;
    msg.className = 'login-msg error';
    $('#pw').select();
    if (r.data.retryAfter) { showWait(r.data.retryAfter); return; }
  } catch {
    msg.textContent = 'Job Agent did not answer. Check that it is running on the PC and that your phone is on the same Wi-Fi.';
    msg.className = 'login-msg error';
  }
  btn.disabled = false;
  btn.textContent = 'Log in';
});
