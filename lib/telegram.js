'use strict';
// Phone alerts through a Telegram bot that YOU create (free, takes about a minute with @BotFather).
// Job Agent sends messages to your own chat with that bot. The bot token is stored only in notify.json on this
// computer and is never sent to the browser or written to logs or error messages.
// What leaves your PC: the job titles, companies and links in each alert, sent to Telegram's servers.
const API = () => String(process.env.JOB_AGENT_TELEGRAM_API || 'https://api.telegram.org').replace(/\/+$/, '');
const TOKEN_RE = /^\d{6,12}:[A-Za-z0-9_-]{30,}$/;

class TelegramError extends Error {}

function friendly(desc, status) {
  const d = String(desc || '');
  if (status === 401 || status === 404 || /unauthorized|not found/i.test(d) && !/chat/i.test(d)) return 'Telegram did not accept this bot token. Copy it again from @BotFather.';
  if (/chat not found/i.test(d)) return 'Telegram cannot find your chat. Open your bot, press Start, then connect again.';
  if (/blocked by the user|bot was blocked/i.test(d)) return 'You blocked the bot in Telegram. Unblock it, then try again.';
  if (status === 409 || /webhook/i.test(d)) return 'This bot already has a webhook set. Create a new bot with @BotFather for Job Agent.';
  if (status === 429) return 'Telegram asked us to slow down. Try again in a minute.';
  return `Telegram error: ${d.slice(0, 120) || status}`;
}

// Never put the token in a message. Failures are reduced to fixed, friendly sentences.
async function call(token, method, body, timeoutMs = 15000) {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(`${API()}/bot${token}/${method}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}), signal: ac.signal,
    });
    let j = null;
    try { j = await r.json(); } catch { /* not JSON */ }
    if (!r.ok || !j || !j.ok) throw new TelegramError(friendly(j && j.description, r.status));
    return j.result;
  } catch (e) {
    if (e instanceof TelegramError) throw e;
    throw new TelegramError(e && e.name === 'AbortError' ? 'Telegram did not answer in time. Check your internet connection.' : 'Could not reach Telegram. Check your internet connection.');
  } finally { clearTimeout(timer); }
}

// Checks the token, then looks for the chat you started with the bot (you press Start once).
async function connect(token) {
  const t = String(token || '').trim();
  if (!TOKEN_RE.test(t)) throw new TelegramError('That does not look like a bot token. It looks like 123456789:ABCdef... and comes from @BotFather.');
  const me = await call(t, 'getMe');
  const updates = await call(t, 'getUpdates', { limit: 25, timeout: 0, allowed_updates: ['message'] });
  const msgs = updates.filter((u) => u.message && u.message.chat && u.message.chat.type === 'private');
  const last = msgs[msgs.length - 1];
  return {
    token: t,
    botName: me.username || me.first_name || 'your bot',
    chatId: last ? last.message.chat.id : null,
    chatName: last ? (last.message.from && last.message.from.first_name) || last.message.chat.first_name || '' : '',
  };
}

async function send(token, chatId, text) {
  return call(token, 'sendMessage', { chat_id: chatId, text: String(text).slice(0, 4000), disable_web_page_preview: true });
}

// Sends a file (your tailored resume PDF) with a caption. Uses a multipart upload; the token is never in an error message.
async function sendDocument(token, chatId, buffer, filename, caption = '') {
  const form = new FormData();
  form.append('chat_id', String(chatId));
  if (caption) form.append('caption', String(caption).slice(0, 1000));
  form.append('document', new Blob([buffer], { type: 'application/pdf' }), String(filename).replace(/[^\x20-\x7e]/g, '_'));
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), 60000);
  try {
    const r = await fetch(`${API()}/bot${token}/sendDocument`, { method: 'POST', body: form, signal: ac.signal });
    let j = null;
    try { j = await r.json(); } catch { /* not JSON */ }
    if (!r.ok || !j || !j.ok) throw new TelegramError(friendly(j && j.description, r.status));
    return j.result;
  } catch (e) {
    if (e instanceof TelegramError) throw e;
    throw new TelegramError(e && e.name === 'AbortError' ? 'Telegram did not answer in time. Check your internet connection.' : 'Could not reach Telegram. Check your internet connection.');
  } finally { clearTimeout(timer); }
}

// "1. Power BI Developer - Tiger Analytics / Chennai | 2-4 yrs | LinkedIn | 83% match / link"
function formatJobs(title, jobs, footer = '') {
  const lines = [title];
  jobs.slice(0, 8).forEach((j, i) => {
    const meta = [j.location, j.experience && j.experience !== 'Not stated' ? j.experience : '', j.source, typeof j.match === 'number' ? `${j.match}% match` : ''].filter(Boolean).join(' | ');
    lines.push('', `${i + 1}. ${j.topPick ? 'APPLY NOW: ' : ''}${j.title}${j.company ? ` - ${j.company}` : ''}`, meta, j.link);
  });
  if (jobs.length > 8) lines.push('', `+${jobs.length - 8} more in Job Agent`);
  if (footer) lines.push('', footer);
  return lines.filter((l, i, a) => !(l === '' && a[i - 1] === '')).join('\n').slice(0, 4000);
}

module.exports = { connect, send, sendDocument, formatJobs, TelegramError, TOKEN_RE };
