'use strict';
// WhatsApp alerts from "FetchJob": your own free Meta app using the official WhatsApp Cloud API.
// Meta gives every app a free test number that can message up to 5 numbers you add and verify yourself.
// WhatsApp only lets a business start a chat with an approved "message template", so Job Agent creates one
// template (fetchjob_alert) in your account and fills in the jobs each time.
// The access token is stored only in notify.json on this computer and is never sent to the browser or put in
// error messages. What leaves your PC: the job titles, companies, locations and links in each alert, sent to Meta.
const API = () => String(process.env.JOB_AGENT_WHATSAPP_API || 'https://graph.facebook.com/v25.0').replace(/\/+$/, '');
const TEMPLATE = 'fetchjob_alert';
const TEMPLATE_LANG = 'en';
const TEMPLATE_BODY = 'FetchJob: {{1}}\n\n{{2}}\n\nOpen Job Agent on your PC to see every job and apply.';
const TEMPLATE_EXAMPLE = ['3 new jobs matching your resume', '1) QA Engineer - Example Labs (Chennai, 82% match) https://www.linkedin.com/jobs/view/123'];
const TOKEN_RE = /^EA[A-Za-z0-9]{40,}$/;
const ID_RE = /^\d{8,20}$/;

class WhatsAppError extends Error {}

// Meta error codes -> fixed sentences (never the raw text, which could echo what we sent).
function friendly(err, status) {
  const code = err && err.code;
  const sub = err && err.error_subcode;
  const msg = String((err && err.message) || '');
  if (code === 190 || status === 401) return 'Meta did not accept this access token, or it has expired. Temporary tokens last 24 hours: create a permanent System user token (step 4).';
  if (code === 131030) return 'Your WhatsApp number is not in the FetchJob app\'s allowed list. In Meta API Setup, open "To" > Manage phone number list, add your number and enter the code WhatsApp sends you.';
  if (code === 10 || code === 200 || code === 3 || (code >= 200 && code < 300)) return 'This token is missing a permission. Generate it again with whatsapp_business_messaging and whatsapp_business_management ticked.';
  if (code === 100 && (sub === 33 || /does not exist|Unsupported (get|post) request/i.test(msg))) return 'Meta cannot find this Phone number ID or WhatsApp Business Account ID. Copy both again from WhatsApp > API Setup.';
  if (code === 132001 || code === 132000 || code === 132015 || code === 132016) return 'Meta has not approved the FetchJob message yet (or paused it). Click "Check approval" in a few minutes.';
  if (code === 131026) return 'WhatsApp could not deliver to your number. Check the number has WhatsApp and includes the country code.';
  if (code === 133010) return 'The sending number is not registered with WhatsApp yet. Use the free test number from API Setup.';
  if (code === 131047) return 'WhatsApp needs a reply from you first. Send "hi" to FetchJob, then try again.';
  if (code === 4 || code === 80007 || code === 130429 || code === 131056 || status === 429) return 'Meta asked us to slow down. Try again in a few minutes.';
  if (code === 100) return 'Meta rejected the request (invalid parameter). Check the IDs and your number, then connect again.';
  return `WhatsApp error${code ? ` ${code}` : ''}${status ? ` (HTTP ${status})` : ''}. Check the details and try again.`;
}

async function call(token, method, path, body, timeoutMs = 20000) {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(`${API()}/${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: ac.signal,
    });
    let j = null;
    try { j = await r.json(); } catch { /* not JSON */ }
    if (!r.ok || !j || j.error) throw new WhatsAppError(friendly(j && j.error, r.ok ? 0 : r.status));
    return j;
  } catch (e) {
    if (e instanceof WhatsAppError) throw e;
    throw new WhatsAppError(e && e.name === 'AbortError' ? 'Meta did not answer in time. Check your internet connection.' : 'Could not reach WhatsApp (Meta). Check your internet connection.');
  } finally { clearTimeout(timer); }
}

// "+91 98765 43210" -> "919876543210". Needs the country code.
function normalizeNumber(input) {
  const raw = String(input || '').trim();
  let digits = raw.replace(/[^\d]/g, '');
  if (raw.startsWith('00')) digits = digits.slice(2);
  if (!digits) throw new WhatsAppError('Enter your WhatsApp number with the country code, for example +91 98765 43210.');
  if (digits.length === 10 && !raw.startsWith('+')) throw new WhatsAppError('Add your country code to the number, for example +91 98765 43210 for India.');
  if (digits.length < 8 || digits.length > 15) throw new WhatsAppError('That does not look like a phone number. Use the format +91 98765 43210.');
  return digits;
}

// Template parameters can't contain new lines, tabs or more than 4 spaces in a row.
const param = (s, max) => {
  const t = String(s || '').replace(/[\r\n\t]+/g, ' ').replace(/ {2,}/g, ' ').trim();
  return (t.length > max ? `${t.slice(0, max - 3)}...` : t) || '-';
};

async function templateStatus(token, wabaId) {
  const j = await call(token, 'GET', `${wabaId}/message_templates?name=${TEMPLATE}&fields=name,status,language,rejected_reason&limit=50`);
  const t = (j.data || []).find((x) => x.name === TEMPLATE && (!x.language || x.language === TEMPLATE_LANG));
  return t ? { status: String(t.status || 'PENDING').toUpperCase(), reason: t.rejected_reason && t.rejected_reason !== 'NONE' ? String(t.rejected_reason) : '' } : null;
}

// Creates the FetchJob message template once. Meta reviews it, usually within minutes.
async function ensureTemplate(token, wabaId) {
  const cur = await templateStatus(token, wabaId);
  if (cur) return cur;
  const j = await call(token, 'POST', `${wabaId}/message_templates`, {
    name: TEMPLATE, language: TEMPLATE_LANG, category: 'UTILITY',
    components: [{ type: 'BODY', text: TEMPLATE_BODY, example: { body_text: [TEMPLATE_EXAMPLE] } }],
  });
  return { status: String(j.status || 'PENDING').toUpperCase(), reason: '' };
}

// Checks the token and IDs, makes sure the FetchJob template exists, and remembers your number.
async function connect({ token, phoneNumberId, wabaId, to }) {
  const t = String(token || '').trim();
  if (!TOKEN_RE.test(t)) throw new WhatsAppError('That does not look like a Meta access token. It starts with "EA" and is very long. Copy it again (step 4).');
  const pid = String(phoneNumberId || '').trim();
  const wid = String(wabaId || '').trim();
  if (!ID_RE.test(pid)) throw new WhatsAppError('The Phone number ID is a long number shown under the "From" number in WhatsApp > API Setup.');
  if (!ID_RE.test(wid)) throw new WhatsAppError('The WhatsApp Business Account ID is a long number shown in WhatsApp > API Setup.');
  if (pid === wid) throw new WhatsAppError('The Phone number ID and the WhatsApp Business Account ID are two different numbers. Copy each one again.');
  const num = normalizeNumber(to);
  const info = await call(t, 'GET', `${pid}?fields=display_phone_number,verified_name`);
  const template = await ensureTemplate(t, wid);
  return {
    token: t, phoneNumberId: pid, wabaId: wid, to: num,
    fromNumber: String(info.display_phone_number || ''), fromName: String(info.verified_name || ''),
    template: { ...template, checkedAt: new Date().toISOString() },
  };
}

// One alert = the template with a headline and a single-line list of jobs.
async function sendAlert(cfg, headline, details) {
  return call(cfg.token, 'POST', `${cfg.phoneNumberId}/messages`, {
    messaging_product: 'whatsapp', recipient_type: 'individual', to: cfg.to, type: 'template',
    template: {
      name: TEMPLATE, language: { code: TEMPLATE_LANG },
      components: [{ type: 'body', parameters: [{ type: 'text', text: param(headline, 120) }, { type: 'text', text: param(details, 760) }] }],
    },
  });
}

// Meta's built-in sample message: proves the connection while FetchJob's own message is still being reviewed.
async function sendHello(cfg) {
  return call(cfg.token, 'POST', `${cfg.phoneNumberId}/messages`, {
    messaging_product: 'whatsapp', to: cfg.to, type: 'template', template: { name: 'hello_world', language: { code: 'en_US' } },
  });
}

// "1) Power BI Developer - Tiger Analytics (Chennai, 82% match) https://... 2) ..."
function formatJobs(jobs, max = 4) {
  const parts = jobs.slice(0, max).map((j, i) => {
    const city = String(j.location || '').split(',')[0].trim();
    const meta = [city, typeof j.match === 'number' ? `${j.match}% match` : ''].filter(Boolean).join(', ');
    return `${i + 1}) ${j.title}${j.company ? ` - ${j.company}` : ''}${meta ? ` (${meta})` : ''} ${j.link || ''}`.trim();
  });
  if (jobs.length > max) parts.push(`+${jobs.length - max} more in Job Agent.`);
  return parts.join('  ');
}

module.exports = { connect, ensureTemplate, templateStatus, sendAlert, sendHello, formatJobs, normalizeNumber, WhatsAppError, TEMPLATE, _test: { friendly, param } };
