'use strict';

const $ = (sel) => document.querySelector(sel);

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const kid of kids) if (kid) node.append(kid);
  return node;
}

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : '');
const linkOf = (job) => (job.input.match(/https?:\/\/[^\s]+/) || [job.input])[0];
const shorten = (s, n) => (s.length > n ? '…' + s.slice(-(n - 1)) : s);

function fmt(bytes) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let n = bytes, i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${i === 0 || n >= 100 ? n.toFixed(0) : n.toFixed(1)} ${units[i]}`;
}

/* ---------- talking to the server ---------- */

async function api(path, options = {}) {
  const headers = options.body ? { 'Content-Type': 'application/json' } : {};
  const res = await fetch(path, { headers, ...options });
  if (!res.ok) {
    let message = res.statusText || `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data && data.detail) message = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    } catch (_) { /* keep the default message */ }
    throw new Error(message);
  }
  return res.json();
}

let toastTimer;
function toast(message, isError = false) {
  const t = $('#toast');
  t.textContent = message;
  t.className = isError ? 'error' : '';
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 5000);
}

async function post(path, method = 'POST') {
  try { await api(path, { method }); } catch (err) { toast(err.message, true); }
  refresh();
}
const act = (id, name) => post(`/api/jobs/${id}/${name}`);

/* ---------- the groups: where each status is shown ---------- */

const GROUPS = [
  { id: 'attention', title: 'Needs your decision', color: 'violet', legend: 'need you', statuses: ['needs_decision', 'duplicate'] },
  { id: 'downloading', title: 'Downloading', color: 'blue', legend: 'downloading', statuses: ['downloading'] },
  { id: 'waiting', title: 'Waiting', color: 'amber', legend: 'waiting', statuses: ['queued', 'resolving', 'waiting', 'paused'] },
  { id: 'failed', title: 'Failed', color: 'red', legend: 'failed', statuses: ['failed'] },
  { id: 'done', title: 'Done', color: 'green', legend: 'done', statuses: ['done'], newestFirst: true },
  { id: 'stopped', title: 'Skipped and cancelled', color: 'grey', legend: 'stopped', statuses: ['skipped', 'cancelled'], collapsed: true },
];
const groupById = (id) => GROUPS.find((g) => g.id === id);
const groupOf = (status) => GROUPS.find((g) => g.statuses.includes(status));

for (const g of GROUPS) {
  g.list = el('ul', { class: 'list' });
  g.count = el('span', { class: 'count' });
  g.extra = el('span', { class: 'extra' });
  g.box = el('details', { class: `group ${g.color}` },
    el('summary', {}, el('span', { class: 'gname', text: g.title }), g.count, g.extra), g.list);
  g.box.open = !g.collapsed;
  g.box.hidden = true;
  g.seg = el('span', { class: `seg ${g.color}` });
  g.pill = el('button', {
    class: `legend ${g.color}`, type: 'button',
    onclick: () => { g.box.open = true; g.box.scrollIntoView({ block: 'start', behavior: 'smooth' }); },
  });
  $('#groups').append(g.box);
  $('#barline').append(g.seg);
  $('#legend').append(g.pill);
}

function headerButton(label, title, handler) {
  return el('button', {
    class: 'small', type: 'button', text: label, title,
    onclick: (e) => { e.preventDefault(); e.stopPropagation(); handler(); },
  });
}
groupById('failed').extra.append(
  headerButton('Retry all failed', 'Put every failed link back in the queue', () => post('/api/jobs/retry-failed')));
groupById('done').extra.append(
  headerButton('Clear finished', 'Remove finished entries from this list. Your files stay on disk.', () => post('/api/jobs/clear-finished')));

/* ---------- one row per link ---------- */

const rows = new Map();

function createRow(job) {
  const r = {
    id: job.id, job,
    title: el('div', { class: 'title' }),
    chips: el('div', { class: 'chips' }),
    detail: el('div', { class: 'detail' }),
    barFill: el('i'),
    actions: el('div', { class: 'actions' }),
    sig: '', chipSig: '', last: null, speed: 0,
  };
  r.bar = el('div', { class: 'bar' }, r.barFill);
  r.bar.hidden = true;
  r.li = el('li', { class: 'row' }, el('div', { class: 'main' }, r.title, r.chips, r.detail, r.bar), r.actions);
  rows.set(job.id, r);
  return r;
}

function button(label, handler, kind = '') {
  return el('button', { class: `small ${kind}`.trim(), type: 'button', text: label, onclick: handler });
}

function cancelJob(r) {
  const started = r.job.bytes_done > 0;
  if (started && !window.confirm('Cancel this download and delete the part that is already saved?')) return;
  act(r.id, 'cancel');
}

async function copyPath(btn, r) {
  try {
    await navigator.clipboard.writeText(r.job.path || '');
    btn.textContent = 'Copied';
    setTimeout(() => { btn.textContent = 'Copy path'; }, 1500);
  } catch (_) { toast('Could not copy. The path is shown on the row.', true); }
}

function actionsFor(job, r) {
  const id = job.id;
  const remove = () => post(`/api/jobs/${id}`, 'DELETE');
  switch (job.status) {
    case 'queued': case 'resolving': case 'waiting': case 'downloading':
      return [button('Pause', () => act(id, 'pause')), button('Cancel', () => cancelJob(r), 'danger')];
    case 'paused':
      return [button('Resume', () => act(id, 'resume'), 'primary'), button('Cancel', () => cancelJob(r), 'danger')];
    case 'needs_decision':
      return [button('Download with watermark', () => act(id, 'accept-watermarked'), 'primary'), button('Skip', () => act(id, 'skip'))];
    case 'duplicate':
      return [button('Download again', () => act(id, 'download-again'), 'primary'), button('Skip', () => act(id, 'skip-duplicate'))];
    case 'failed': case 'cancelled':
      return [button('Retry', () => act(id, 'retry'), 'primary'), button('Remove', remove)];
    case 'skipped':
      return [button('Remove', remove)];
    case 'done':
      return [button('Copy path', (e) => copyPath(e.currentTarget, r)), button('Remove', remove)];
    default:
      return [];
  }
}

function progressText(r, job, pct) {
  const now = performance.now();
  if (r.last && job.bytes_done >= r.last.bytes) {
    const seconds = (now - r.last.t) / 1000;
    if (seconds >= 0.8) {
      const instant = (job.bytes_done - r.last.bytes) / seconds;
      r.speed = r.speed ? r.speed * 0.6 + instant * 0.4 : instant;
      r.last = { t: now, bytes: job.bytes_done };
    }
  } else {
    r.last = { t: now, bytes: job.bytes_done };
  }
  const parts = [];
  if (job.items_total) parts.push(`${job.items_done} of ${job.items_total} files`);
  else if (pct != null) parts.push(`${pct.toFixed(0)}%`);
  parts.push(job.bytes_total && !job.items_total ? `${fmt(job.bytes_done)} of ${fmt(job.bytes_total)}` : fmt(job.bytes_done));
  if (r.speed > 0) parts.push(`${fmt(r.speed)}/s`);
  return parts.join(', ');
}

function statusText(r, job, pct) {
  switch (job.status) {
    case 'queued': return 'Queued';
    case 'resolving': return 'Looking up the link';
    case 'waiting': return `Waiting for a free ${job.lane === 'large' ? 'large-file' : 'download'} slot`;
    case 'downloading': return progressText(r, job, pct);
    case 'paused': return pct == null ? 'Paused' : `Paused at ${pct.toFixed(0)}%, ${fmt(job.bytes_done)} saved`;
    case 'needs_decision': return 'Only a watermarked copy exists. Download it anyway?';
    case 'duplicate': return `You already have this video${job.duplicate_of ? ` (${shorten(job.duplicate_of, 70)})` : ''}. Download it again?`;
    case 'failed': return job.error || 'Download failed';
    case 'cancelled': return 'Cancelled';
    case 'skipped': return 'Skipped. You chose not to download this video again.';
    case 'done': return job.items_total > 1 ? `${job.items_total} files saved, starting with ${job.path}` : (job.path || 'Saved');
    default: return job.status;
  }
}

function updateRow(r, job) {
  r.job = job;
  const link = linkOf(job);
  r.title.textContent = job.title || link;
  r.title.title = job.title ? link : '';

  const chipSig = `${job.platform}|${job.lane}|${job.watermark_free}|${job.author}|${job.items_total}`;
  if (r.chipSig !== chipSig) {
    r.chipSig = chipSig;
    r.chips.replaceChildren(...[
      job.platform && el('span', { class: 'chip', text: cap(job.platform) }),
      job.kind === 'gallery' && el('span', { class: 'chip', text: `${job.items_total} ${job.items_total === 1 ? 'file' : 'files'}` }),
      job.lane && job.kind !== 'gallery' && el('span', { class: 'chip', text: job.lane === 'large' ? 'Large file' : 'Small file' }),
      job.watermark_free === false && el('span', { class: 'chip warn', text: 'Watermarked' }),
      job.author && el('span', { text: job.author }),
    ].filter(Boolean));
  }

  if (job.status !== 'downloading') { r.last = null; r.speed = 0; }
  const pct = job.items_total
    ? Math.min(100, (job.items_done / job.items_total) * 100)
    : job.bytes_total ? Math.min(100, (job.bytes_done / job.bytes_total) * 100) : null;
  r.detail.textContent = statusText(r, job, pct);
  r.detail.className = job.status === 'failed' ? 'detail err' : 'detail';

  const showBar = pct != null && (job.status === 'downloading' || job.status === 'paused');
  r.bar.hidden = !showBar;
  r.bar.classList.toggle('paused', job.status === 'paused');
  if (showBar) r.barFill.style.width = `${pct.toFixed(1)}%`;

  const sig = job.status;
  if (r.sig !== sig) {
    r.sig = sig;
    r.actions.replaceChildren(...actionsFor(job, r));
  }
}

function syncList(list, items) {
  const same = list.children.length === items.length && items.every((li, i) => list.children[i] === li);
  if (!same) list.replaceChildren(...items);
}

function render(jobs) {
  const buckets = new Map(GROUPS.map((g) => [g, []]));
  const alive = new Set();
  const ordered = [...jobs].sort((a, b) => a.seq - b.seq);
  for (const job of ordered) {
    alive.add(job.id);
    const r = rows.get(job.id) || createRow(job);
    updateRow(r, job);
    const g = groupOf(job.status);
    if (g) buckets.get(g).push(r.li);
  }
  for (const [id, r] of rows) {
    if (!alive.has(id)) { r.li.remove(); rows.delete(id); }
  }
  for (const g of GROUPS) {
    const items = buckets.get(g);
    if (g.newestFirst) items.reverse();
    syncList(g.list, items);
    g.count.textContent = items.length;
    g.box.hidden = items.length === 0;
    g.seg.hidden = items.length === 0;
    g.seg.style.flexGrow = items.length;
    g.pill.hidden = items.length === 0;
    g.pill.textContent = `${items.length} ${g.legend}`;
  }
  $('#overview').hidden = jobs.length === 0;
  $('#empty').hidden = jobs.length > 0;
}

/* ---------- polling ---------- */

let busy = false;
async function refresh() {
  if (busy) return;
  busy = true;
  try {
    render(await api('/api/jobs'));
    $('#offline').hidden = true;
  } catch (_) {
    $('#offline').hidden = false;
  } finally {
    busy = false;
  }
}

function showCookies(c) {
  const chip = $('#cookies');
  let text, kind, title = '';
  if (!c.found) {
    text = 'No Douyin cookies yet'; kind = 'warn';
    title = c.auto_refresh && c.browser_support
      ? 'They are fetched automatically when you add a Douyin link, or press Refresh.'
      : 'Many Douyin links need cookies. See the README.';
  } else if (c.stale) {
    text = `Douyin cookies are ${Math.round(c.age_hours)}h old`; kind = 'warn';
    title = c.auto_refresh && c.browser_support ? 'They are refreshed automatically when you add a Douyin link.' : '';
  } else {
    text = c.age_hours < 1 ? 'Douyin cookies are fresh' : `Douyin cookies: ${Math.round(c.age_hours)}h old`; kind = 'ok';
  }
  if (c.last_error) { kind = 'warn'; title = c.last_error; }
  chip.hidden = false;
  chip.className = `chip ${kind}`;
  chip.textContent = text;
  chip.title = title;
  for (const id of ['#cookieRefresh', '#cookieSignin']) $(id).hidden = !c.browser_support;
  if (!c.browser_support) chip.title = 'Automatic refresh needs Playwright: run pip install playwright';
}

function showXhs(c) {
  const chip = $('#xhsStatus');
  chip.hidden = false;
  if (c.found) {
    const age = c.age_hours < 1 ? 'just now' : c.age_hours < 48 ? `${Math.round(c.age_hours)}h old` : `${Math.round(c.age_hours / 24)}d old`;
    chip.className = 'chip ok';
    chip.textContent = `Xiaohongshu cookies saved (${age})`;
    chip.title = 'If a link still asks you to log in, press Sign in to Xiaohongshu again.';
  } else {
    chip.className = 'chip warn';
    chip.textContent = 'Xiaohongshu: not signed in';
    chip.title = 'Xiaohongshu usually needs you to be logged in. Press Sign in to Xiaohongshu.';
  }
  if (c.last_error) { chip.className = 'chip warn'; chip.title = c.last_error; }
  $('#xhsSignin').hidden = !c.browser_support;
  if (!c.browser_support) chip.title = 'Signing in from the page needs Playwright: run pip install playwright';
}

async function refreshCookies(visible, platform = 'douyin') {
  const buttons = [$('#cookieRefresh'), $('#cookieSignin'), $('#xhsSignin')];
  buttons.forEach((b) => { b.disabled = true; });
  const name = platform === 'xiaohongshu' ? 'Xiaohongshu' : 'Douyin';
  toast(visible
    ? `A browser window opened. Log in to ${name} if asked (or solve any check), then close the window.`
    : `Refreshing ${name} cookies. This takes about 15 seconds.`);
  try {
    const r = await api(`/api/cookies/refresh?visible=${visible}&platform=${platform}`, { method: 'POST' });
    toast(`${name} cookies saved (${r.cookie_count} cookies).`);
  } catch (err) {
    toast(err.message, true);
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
    loadMeta();
  }
}
$('#cookieRefresh').addEventListener('click', () => refreshCookies(false));
$('#cookieSignin').addEventListener('click', () => refreshCookies(true));
$('#xhsSignin').addEventListener('click', () => refreshCookies(true, 'xiaohongshu'));

let maxBulk = 100;
async function loadMeta() {
  try {
    const h = await api('/api/health');
    maxBulk = h.max_bulk_links || maxBulk;
    $('#folderText').textContent = shorten(h.download_dir, 46);
    $('#folderText').title = h.download_dir;
    $('#ffmpeg').hidden = h.ffmpeg_found !== false;
    showCookies(await api('/api/cookies'));
    showXhs(await api('/api/cookies?platform=xiaohongshu'));
  } catch (_) { /* the offline notice is handled by refresh() */ }
}

let ticks = 0;
setInterval(() => {
  if (document.hidden) return;
  refresh();
  if (++ticks % 10 === 0) loadMeta();
}, 1000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { refresh(); loadMeta(); } });

/* ---------- adding links ---------- */

const linksBox = $('#links');
function say(message, isError = false) {
  const m = $('#addMsg');
  m.textContent = message;
  m.className = isError ? 'error' : '';
}

async function addLinks() {
  const urls = linksBox.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  if (!urls.length) { say('Paste at least one link first.', true); return; }
  $('#addBtn').disabled = true;
  try {
    let added = 0;
    for (let i = 0; i < urls.length; i += maxBulk) {
      const jobs = await api('/api/jobs/bulk', { method: 'POST', body: JSON.stringify({ urls: urls.slice(i, i + maxBulk) }) });
      added += jobs.length;
    }
    linksBox.value = '';
    say(`Added ${added} ${added === 1 ? 'link' : 'links'} to the queue.`);
    refresh();
  } catch (err) {
    say(err.message, true);
  } finally {
    $('#addBtn').disabled = false;
  }
}
$('#addBtn').addEventListener('click', addLinks);
linksBox.addEventListener('keydown', (e) => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') addLinks(); });

/* ---------- save folder dialog ---------- */

const dlg = $('#folderDlg');
const folderInput = $('#folderInput');
const folderErr = $('#folderErr');

$('#folderBtn').addEventListener('click', async () => {
  folderErr.textContent = '';
  try { folderInput.value = (await api('/api/settings')).download_dir; } catch (_) { folderInput.value = ''; }
  dlg.showModal();
  folderInput.select();
});
$('#folderCancel').addEventListener('click', () => dlg.close());

async function saveFolder(request) {
  folderErr.textContent = '';
  try {
    await request();
    dlg.close();
    toast('Save folder updated. It applies to new downloads.');
    loadMeta();
  } catch (err) {
    folderErr.textContent = err.message;
  }
}
$('#folderForm').addEventListener('submit', (e) => {
  e.preventDefault();
  saveFolder(() => api('/api/settings', { method: 'PUT', body: JSON.stringify({ download_dir: folderInput.value }) }));
});
$('#folderReset').addEventListener('click', () => saveFolder(() => api('/api/settings/download-dir', { method: 'DELETE' })));

refresh();
loadMeta();