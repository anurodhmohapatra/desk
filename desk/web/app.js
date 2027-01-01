'use strict';
// ---- small helpers. h`` escapes everything put into it, so text from YouTube can never become code.
class Html { constructor(s) { this.s = s; } toString() { return this.s; } }
const esc = v => v instanceof Html ? v.s : Array.isArray(v) ? v.map(esc).join('') : v == null || v === false ? ''
  : String(v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const h = (parts, ...values) => new Html(parts.reduce((out, p, i) => out + p + (i < values.length ? esc(values[i]) : ''), ''));
const SEL = new Html(' selected'), option = (v, t, on) => h`<option value="${v}"${on ? SEL : ''}>${t}</option>`;
const $ = (q, el = document) => el.querySelector(q), $$ = (q, el = document) => [...el.querySelectorAll(q)];
const page = $('#page'), n = x => x == null ? '–' : Math.round(x).toLocaleString('en-US');
const pct = x => x == null ? '–' : Math.round(x) + '%', one = x => x == null ? '–' : x.toFixed(1);
const times = x => (x >= 10 ? Math.round(x) : x.toFixed(1)) + '×';
const clock = s => { s = Math.round(s); const p = x => String(x).padStart(2, '0'); return s >= 3600 ? `${Math.floor(s / 3600)}:${p(Math.floor(s / 60) % 60)}:${p(s % 60)}` : `${Math.floor(s / 60)}:${p(s % 60)}`; };
const say = (d, o) => new Intl.DateTimeFormat('en-GB', o).format(d).replace(',', '');
const day = d => say(d, {day: 'numeric', month: 'short'}), wday = d => say(d, {weekday: 'short', day: 'numeric', month: 'short'});
const hour = d => new Intl.DateTimeFormat('en-US', {hour: 'numeric', minute: '2-digit'}).format(d).replace(/\s/g, ' ').toLowerCase();
const same = (a, b) => a.toDateString() === b.toDateString();
const plain = text => new Date(text + 'T00:00');           // a day without a time, as YouTube counts them
const near = d => { const t = new Date(), m = new Date(); m.setDate(m.getDate() + 1); return same(d, t) ? 'Today' : same(d, m) ? 'Tomorrow' : wday(d) + (d.getFullYear() !== t.getFullYear() && Math.abs(d - t) > 180 * 864e5 ? ' ' + d.getFullYear() : ''); };
const input = d => { const x = new Date(d - d.getTimezoneOffset() * 6e4); return x.toISOString().slice(0, 16); };
const ago = t => { const m = (Date.now() - new Date(t)) / 6e4; if (m < 60) return Math.max(1, Math.floor(m)) + ' min ago'; if (m < 1440) { const k = Math.floor(m / 60); return k + (k === 1 ? ' hour ago' : ' hours ago'); } const k = Math.floor(m / 1440); return k === 1 ? 'Yesterday' : k < 30 ? k + ' days ago' : day(new Date(t)); };
const plural = (k, w) => `${n(k)} ${w}${k === 1 ? '' : 's'}`;
const dot = c => h`<span class="dot c${c}" aria-hidden="true"></span>`;
const thumb = v => v && v.thumb ? h`<img class="th ${v.format}" src="${v.thumb}" alt="" loading="lazy">` : h`<span class="th"></span>`;
const insta = x => x?.site === 'instagram', site = x => insta(x) ? 'Instagram' : 'YouTube';
const link = (to, text, cls = '') => h`<a href="${to}" class="${cls}">${text}</a>`;

async function api(path, body, {method, type, onsend} = {}) {
  if (app.demo && body !== undefined && !path.endsWith('/words')) throw new Error(app.demo);
  let r;
  try {
    const file = body instanceof Blob;
    r = await fetch(path, body === undefined ? {} : {method: method || (file ? 'PUT' : 'POST'),
      headers: {'X-Desk': '1', 'Content-Type': type || (file ? body.type || 'application/octet-stream' : 'application/json')},
      body: file || typeof body === 'string' ? body : JSON.stringify(body)});
  } catch (e) { throw Object.assign(new Error('Desk has stopped. Open it again from its icon.'), {code: 'stopped'}); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || 'Something went wrong.'), {code: data.code});
  return data;
}
let toast;
function tell(text) { $('#said').textContent = text; clearTimeout(toast); toast = setTimeout(() => $('#said').textContent = '', 6000); }
// Run one button's work: no double presses, and problems are shown beside it.
async function doing(button, words, work) {
  const old = button.textContent; let note = button.closest('[data-area]')?.querySelector('[data-note]');
  button.disabled = true; button.textContent = words; if (note) note.textContent = '';
  try { return await work(); }
  catch (e) { if (note?.isConnected) note.textContent = e.message; else tell(e.message); }
  finally { button.disabled = false; button.textContent = old; }
}
function confirmBox(content, yes) {
  const box = $('#ask');
  box.innerHTML = h`${content}<div class="row" style="margin-top:20px"><button class="main" value="y">${yes}</button><button value="n">Cancel</button></div>`;
  box.showModal();
  return new Promise(done => { box.onclose = () => done(false); $$('button', box).forEach(b => b.onclick = () => { const y = b.value === 'y'; box.onclose = null; box.close(); done(y); }); });
}

// ---- the frame around every screen
let app = {}, view = {}, data = null, seen = '', turn = 0;
// In the order of the work: plan a video, publish it, learn from it. Each part has its own colour.
const PARTS = [['plan', 'Plan', 'Ideas, research and your playbook', [['/ideas', 'Ideas'], ['/research', 'Research'], ['/playbook', 'Playbook']]],
  ['publish', 'Publish', 'Uploads and your schedule', [['/upload', 'Upload'], ['/schedule', 'Schedule']]],
  ['learn', 'Learn', 'Videos, results and comments', [['/videos', 'Videos'], ['/results', 'Results'], ['/comments', 'Comments'], ['/numbers', 'Numbers']]]];
const TABS = [['/', 'Home'], ...PARTS.flatMap(p => p[3])];
const LEAVE = 'You have text here that is not saved. Leave without saving it?';
const mayLeave = () => view.sending ? confirm('The file is still being prepared. Leave and stop it?') : !(view.dirty && view.work) || confirm(LEAVE);
const isDark = () => { const t = document.documentElement.dataset.theme; return t ? t === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches; };
// Which channels the screens are about: '' for all, 'youtube', 'instagram', or the ID of one channel.
let pick = ''; try { pick = localStorage.getItem('pick') || ''; } catch (e) {}
const SITES = [['youtube', 'YouTube'], ['instagram', 'Instagram']];
const both = () => SITES.every(([k]) => app.channels.some(c => c.site === k));
const chosen = () => app.channels.find(c => c.id === pick);
const on = id => !pick || id === pick || app.channels.find(c => c.id === id)?.site === pick;
const checkPick = () => { if (pick && !chosen() && !app.channels.some(c => c.site === pick)) pick = ''; };  // it was removed
const short = c => both() ? c.title.replace(/ on Instagram$/, '') : c.title;
const about = () => { const c = chosen(); return c ? short(c) + (both() ? ', ' + site(c) : '') : pick ? 'All ' + Object.fromEntries(SITES)[pick] : app.channels.length > 1 ? 'All channels' : app.channels[0]?.title; };
const UPLOAD = link('/upload', 'Upload a video', 'btn main');
async function choose(v) {
  if (!mayLeave()) return drawTop(true);
  pick = v; try { localStorage.setItem('pick', v); } catch (e) {}
  const path = location.pathname;
  if (path === '/upload') {  // what is typed stays, and one channel is chosen in the form
    const own = $$('[name=c]').find(x => x.value === v); if (own) { own.checked = true; fitUpload(); }
    return drawTop();
  }
  if (location.search && WORK.test(path)) history.replaceState(null, '', path);
  if (TABS.some(t => t[0] === path)) { if (WORK.test(path)) await show(); else { Object.assign(view, {dirty: false, open: '', writing: ''}); await show(false); } scrollTo(0, 0); }
  else await go(path.startsWith('/videos/') ? '/videos' : path.startsWith('/ideas/') ? '/ideas' : '/');
}
const ICON = d => h`<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
// A few channels are buttons. With more of them, or on a narrow screen, they are one list.
function channelList() {
  const cs = app.channels; if (cs.length < 2) return '';
  const of = k => cs.filter(c => c.site === k).sort((a, b) => (b.views28 || 0) - (a.views28 || 0)), few = cs.length < 4 && !both();
  const item = (v, name, c) => h`<button data-act="pick" data-v="${v}" aria-pressed="${String(pick === v)}" title="${name}">${c && dot(c.colour)}<span class="cut">${name}</span></button>`;
  return h`${few && h`<div class="chs" role="group" aria-label="Channels">${item('', 'All channels')}${cs.map(c => item(c.id, short(c), c))}</div>`}
    <select id="pick" class="${few ? 'few' : ''}" aria-label="Channel">${option('', 'All channels', !pick)}${SITES.map(([k, t]) => of(k).length > 0 && h`<optgroup label="${t}">${both() && option(k, 'All ' + t, pick === k)}${of(k).map(c => option(c.id, short(c) + (both() ? ', ' + t : ''), pick === c.id))}</optgroup>`)}</select>`;
}
let drawn = '';
function drawTop(again) {
  const path = location.pathname, plainTop = !app.channels?.length, at = p => path === p || path.startsWith(p + '/'), part = PARTS.find(p => p[3].some(([x]) => at(x)));
  document.body.classList.toggle('setup', path.startsWith('/setup')); document.body.classList.toggle('home', !plainTop && !part && !path.startsWith('/setup'));
  document.body.dataset.part = part?.[0] || '';
  const put = html => { html = String(html); if (html !== drawn || again === true) { const open = $('.menu')?.open, at = $$('.menu :is(summary,a,button)').indexOf(document.activeElement); $('#top').innerHTML = drawn = html; if (open && $('.menu')) $('.menu').open = true; if (at >= 0) $$('.menu :is(summary,a,button)')[at]?.focus(); $('.tabs [aria-current]')?.scrollIntoView({block: 'nearest', inline: 'center'}); } };  // an open settings menu stays open, for example while an upload counts up
  const theme = cls => h`<button class="${cls}" data-act="theme">${isDark() ? 'Light' : 'Dark'} mode</button>`, now = on => on ? new Html(' aria-current="page"') : '';
  if (plainTop) return put(h`<div class="in"><strong class="logo">Desk</strong><span class="gap"></span>${theme('link')}</div>`);
  const s = app.synced && new Date(app.synced), up = (app.jobs || []).find(j => j.state !== 'waiting') || (app.jobs || [])[0];
  const when = s ? `Last synced ${same(s, new Date()) ? 'today' : near(s)}, ${hour(s)}` : 'Not synced yet';
  put(h`<div class="in"><a class="logo" href="/">Desk</a><nav aria-label="Main">${[['home', 'Home', '', [['/']]], ...PARTS].map(([k, name, , tabs]) => h`<a class="${k}" href="${tabs[0][0]}"${now(k === 'home' ? path === '/' : part?.[0] === k)}>${name}</a>`)}</nav><span class="gap"></span>
    ${up && h`<a class="s" href="/upload">${up.state === 'finishing' ? 'Finishing upload' : `Uploading ${Math.floor(100 * up.sent / up.size)}%`}</a>`}${channelList()}
    <details class="menu"><summary aria-label="Settings${app.trouble ? ', something needs a look' : ''}">${ICON('M4 7h10M18 7h2M4 17h2M10 17h10M14 5v4M6 15v4')}${app.trouble && h`<i></i>`}</summary><div>${app.demo && h`<p class="s m">Demo with made-up channels</p>`}<a href="/setup/channels">Add or remove channels</a><a class="${app.trouble ? 'e' : ''}" href="/setup/health">Backup and health</a><button data-act="sync"${app.syncing ? new Html(' disabled') : ''}>${app.syncing ? 'Syncing…' : 'Sync now'}</button><p class="s m">${when}</p>${theme('')}</div></details></div>
    ${part && h`<nav class="tabs" aria-label="${part[1]}"><div>${part[3].map(([p, t]) => h`<a href="${p}"${now(at(p))}>${t}${p === '/playbook' && app.waiting > 0 && h`<span class="count" title="Suggestions waiting for your answer">${app.waiting}</span>`}</a>`)}</div></nav>`}`);
}
const shut = e => { const m = $('.menu[open]'); if (m && (!e || !m.contains(e.target))) m.open = false; };
document.addEventListener('click', shut, true);
document.addEventListener('keydown', e => { const m = $('.menu[open]'); if (m && e.key === 'Escape') { m.open = false; $('summary', m).focus(); } });
const SCREENS = [
  [/^\/$/, 'Home', () => '/api/home' + (pick && '?channel=' + encodeURIComponent(pick)), drawHome], [/^\/numbers$/, 'Numbers', () => '/api/overview' + (pick && '?channel=' + encodeURIComponent(pick)), drawNumbers], [/^\/schedule$/, 'Schedule', '/api/schedule', drawSchedule],
  [/^\/videos$/, 'Videos', '/api/videos', drawVideos], [/^\/videos\/([\w-]{11}|\d{12,25})$/, 'Video', m => '/api/videos/' + m[1], drawVideo],
  [/^\/upload$/, 'Upload', '/api/jobs', drawUpload], [/^\/comments$/, 'Comments', '/api/comments', drawComments],
  [/^\/ideas$/, 'Ideas', '/api/ideas', drawIdeas], [/^\/ideas\/(\d{1,9})$/, 'Idea', m => '/api/ideas/' + m[1], drawIdea],
  [/^\/research$/, 'Research', () => forOne('/api/research'), drawResearch], [/^\/results$/, 'Results', () => '/api/results' + (pick && '?channel=' + encodeURIComponent(pick)), drawResults],
  [/^\/playbook$/, 'Playbook', () => forOne('/api/playbook'), drawPlaybook], [/^\/setup\/health$/, 'Backup and health', '/api/health', drawHealth],
  [/^\/setup$/, 'Setup: key', null, drawSetup], [/^\/setup\/channels$/, 'Setup: channels', null, drawChannels], [/^\/setup\/instagram$/, 'Setup: Instagram', null, drawInstagram]];
async function show(fresh = true, quiet = false) {
  const mine = ++turn, path = location.pathname;
  if (!app.key && !app.channels.length && !['/setup', '/setup/instagram', '/setup/health'].includes(path)) return go('/setup', true);
  if (!app.channels.length && !path.startsWith('/setup')) return go('/setup/channels', true);
  const [pattern, title, source, draw] = SCREENS.find(s => s[0].test(path)) || SCREENS[0], m = path.match(pattern);
  if (fresh) { view = {dirty: false}; page.innerHTML = ''; }
  document.title = title === 'Home' ? 'Desk' : title + ' – Desk';
  drawTop();
  try {
    const from = typeof source === 'function' ? source(m) : source, got = from ? await api(from) : null;
    if (mine !== turn || quiet && (view.dirty || JSON.stringify(got) === JSON.stringify(data))) return;
    data = got; view.draw = draw; draw();
    if (fresh) { scrollTo(0, 0); page.focus({preventScroll: true}); }
  } catch (e) { if (mine === turn) page.innerHTML = h`<p>${e.message}</p>`; }
}
function go(to, replace) { history[replace ? 'replaceState' : 'pushState'](null, '', to); return show(); }
async function tick(first) {
  try {
    const got = await api('/api/state'), was = seen, news = JSON.stringify([got.synced, got.channels, got.syncing]);
    app = got; seen = news;
    checkPick();
    if (first) return await show();
    drawTop();
    if (location.pathname === '/upload') { data = await api('/api/jobs'); drawJobs(); }
    else if (was !== news && !view.dirty && !$('#ask').open && !['/setup', '/setup/instagram'].includes(location.pathname)) await show(false);
  } catch (e) { if (first) page.innerHTML = h`<p>${e.message}</p>`; else if (e.code === 'stopped') tell(e.message); }
  finally { clearTimeout(tick.t); tick.t = setTimeout(tick, app.syncing || app.jobs?.length ? 2500 : 60000); }
}
addEventListener('popstate', () => show());
addEventListener('beforeunload', e => { if (view.sending || view.dirty && view.work) e.preventDefault(); });
// Claude may have saved something while this window was behind another one.
const WORK = /^\/(ideas|research|results|playbook)/;
addEventListener('focus', () => setTimeout(() => {  // later, so that the click that brought it back still finds its button
  if (WORK.test(location.pathname) && !view.dirty && !view.busy && !$('#ask').open && data && !$('button:disabled', page)) show(false, true);
}, 500));
document.addEventListener('click', e => {
  const a = e.target.closest('a[href^="/"]');
  if (a && !a.hasAttribute('download') && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.button) {
    e.preventDefault();
    if (!mayLeave()) return;
    shut();
    return go(a.getAttribute('href'));
  }
  const b = e.target.closest('[data-act]'); if (b) return void ACTS[b.dataset.act]?.(b, b.dataset);
  const row = e.target.closest('tr[data-go]'); if (row && !a && !String(getSelection())) go(row.dataset.go);
});
document.addEventListener('change', e => { if (e.target.id === 'pick') choose(e.target.value).then(() => $('#pick')?.focus()); });
document.addEventListener('input', e => { if (e.target.closest('[data-form]')) view.dirty = true; });
const ACTS = {
  theme() { const t = isDark() ? 'light' : 'dark'; document.documentElement.dataset.theme = t; try { localStorage.setItem('theme', t); } catch (e) {} drawTop(); },
  sync: b => doing(b, 'Syncing…', async () => { await api('/api/sync', {}); await tick(); }),
  pick: (b, d) => choose(d.v).then(() => $(`[data-act=pick][data-v="${CSS.escape(d.v)}"]`)?.focus()),
  set(b, d) { view[d.k] = d.v; view.draw(); const again = $(`[data-act=set][data-k="${d.k}"][data-v="${CSS.escape(d.v)}"]`); again?.focus(); },
};
const group = (label, k, options) => h`<div class="group" role="group" aria-label="${label}">${options.map(([v, t]) => h`<button data-act="set" data-k="${k}" data-v="${v}" aria-pressed="${String(view[k] === v)}">${t}</button>`)}</div>`;
const head = (title, sub, extra) => h`<div class="head"><div><h1>${title}</h1>${sub && h`<p class="s m">${sub}</p>`}</div>${extra}</div>`;

// ---- tables of videos, shared by Overview and Videos. On a narrow screen the less important columns go first.
const secs = x => x == null ? '–' : x.toFixed(1) + ' s';
const CELL = {
  published(r) { const d = new Date(r.published), now = new Date(); return r.publish_at ? h`<span class="m">Goes out ${day(new Date(r.publish_at))}</span>` : r.privacy === 'private' ? h`<span class="m">Private</span>` : day(d) + (d.getFullYear() !== now.getFullYear() && now - d > 300 * 864e5 ? ' ' + d.getFullYear() : ''); },
  usual: r => r.usual != null ? r.usual >= 2 ? h`<b>${times(r.usual)}</b>` : times(r.usual) : r.early ? h`<span class="m">Too early</span>` : '–',
  views: r => n(r.views), stayed: r => r.format === 'L' ? '–' : pct(r.stayed), clicks: r => r.clicks == null ? '–' : one(r.clicks) + '%', watched: r => pct(r.watched), average: r => secs(r.average),
  reach: r => n(r.reach), likes: r => one(r.likes), subs: r => n(r.subs), saved: r => n(r.saved), shares: r => n(r.shares)};
const LATER = {likes: 'x1', subs: 'x1', saved: 'x1', shares: 'x1', published: 'x2', usual: 'x2', watched: 'x3', average: 'x3', reach: 'x2'};
const videoTable = (rows, cols, title) => h`<table class="vids"><thead><tr><th scope="col">Video</th>${cols.map(c => h`<th scope="col" class="n ${LATER[c[0]]}"${title(c)[1]}>${title(c)[0]}</th>`)}</tr></thead>
  <tbody>${rows.map(r => h`<tr data-go="/videos/${r.id}"><th scope="row"><div class="vid">${thumb(r)}<div><a class="plain cut" href="/videos/${r.id}" title="${r.title}">${r.title}</a><div class="s m cut">${dot(r.colour)}${r.channel}${r.seconds ? ', ' + clock(r.seconds) : ''}</div></div></div></th>${cols.map(([k]) => h`<td class="n ${LATER[k]}">${CELL[k](r)}</td>`)}</tr>`)}</tbody></table>`;

// ---- home: one panel for each part of the work, each with one next step
let skipped = []; try { skipped = JSON.parse(localStorage.getItem('skipped')) || []; } catch (e) {}
const big = (v, to) => v?.thumb ? h`<a class="pic" href="${to}" tabindex="-1" aria-hidden="true"><img src="${v.thumb}" alt=""></a>` : '';
const words = (text, by, to) => h`<a class="pic words" href="${to}"><span class="two">${text}</span>${by && h`<span class="s m cut">${by}</span>`}</a>`;
function planPanel(d) {
  const v = d.steps.find(x => !skipped.includes(x.id + x.verdict)), g = d.gaining.items.find(x => !skipped.some(k => k.startsWith(x.id))), s = d.stages, going = s.script + s.ready;
  const more = d.suggestions.count ? link('/playbook?channel=' + encodeURIComponent(d.suggestions.channel), `${plural(d.suggestions.count, 'playbook suggestion')} to answer`)
    : going ? link('/ideas', `${plural(going, 'idea')} in progress`) : s.idea ? link('/ideas', plural(s.idea, 'idea') + ' waiting') : link('/research', 'See what works for others');
  const start = link('/ideas', 'Open ideas', 'btn main');
  if (!v) return [g ? big(g, '/videos/' + g.id) : words('What will you make next?', '', '/ideas'), g ? `“${g.title}” is gaining views` : 'Write down your next idea', more, start];
  const text = v.verdict === 'winner' ? `Make another one like “${v.title}”` : `“${v.title}”: ${v.says[0].toLowerCase() + v.says.slice(1)}`;
  return [big(v, '/videos/' + v.id) || words(v.title, v.channel, '/videos/' + v.id), text, h`${v.verdict === 'winner' ? `It reached ${times(v.times)} your usual after ${v.window}.` : v.next} ${h`<button class="link" data-act="skip" data-v="${v.id + v.verdict}">Not this one</button>`}<br>${more}`,
    v.verdict === 'winner' ? h`<button class="main" data-act="another" data-v="${v.id}">Start this idea</button>` : link('/videos/' + v.id, 'Open this video', 'btn main')];
}
function publishPanel(d) {
  const [v, w] = d.coming, at = x => { const t = new Date(x.publish_at); return `${near(t).replace(/^To/, 'to')} at ${hour(t)}`; };
  if (!v) return [words('Nothing is scheduled', '', '/schedule'), 'Your next video can go out while you sleep', link('/schedule', 'Open schedule'), UPLOAD];
  return [big(v, '/schedule') || words(v.title, v.channel, '/schedule'), `“${v.title}” goes out ${at(v)}`, link('/schedule', w ? `Then “${w.title}”, ${near(new Date(w.publish_at)).replace(/^To/, 'to')}` : 'Nothing after that yet'), UPLOAD];
}
function learnPanel(d) {
  const c = d.comments, r = d.checked, more = link('/results', 'See your latest results');
  if (c.count) return [words(`“${c.last.text}”`, c.last.video && 'On ' + c.last.video, '/comments'), c.count === 1 ? '1 comment is waiting for a reply' : `${n(c.count)} comments are waiting for a reply`, more, link('/comments', 'Read comments', 'btn main')];
  if (r) return [big(r, '/videos/' + r.id) || words(r.title, r.channel, '/videos/' + r.id), `“${r.title}”: ${r.says[0].toLowerCase() + r.says.slice(1)}`, c.replied ? 'Every comment has a reply' : 'No comments are waiting', link('/results', 'See results', 'btn main')];
  return [words('Results come 2 days after a video goes out', '', '/results'), 'No comments are waiting', link('/numbers', 'See your numbers'), link('/videos', 'See your videos', 'btn main')];
}
const troubles = d => d.channels.filter(c => c.note || c.status !== 'ok').map(c => h`<p class="trouble">${c.title}: ${c.status !== 'ok' ? insta(c) ? h`The token has ended. ${link('/setup/instagram', 'Give Desk a new one')}` : h`Google has ended this sign-in. ${link('/setup/channels', 'Sign in again')}` : c.note}</p>`);
const dayBars = d => { const top = Math.max(1, ...d.days.map(x => x.views)); return h`<div class="spark" role="img" aria-label="Views each day: ${d.days.map(x => `${day(plain(x.day))} ${n(x.views)}`).join(', ')}">${d.days.map(x => h`<div title="${wday(plain(x.day))}: ${n(x.views)}"><i${x.views === top ? new Html(' class="top"') : ''} style="height:${Math.max(3, Math.round(x.views / top * 112))}px"></i>${plain(x.day).getDate()}</div>`)}</div>`; };
function drawHome() {
  const d = data, g = d.gaining.items[0], has = d.channels.some(c => c.views != null), views = d.channels.reduce((a, c) => a + (c.views || 0), 0), panels = {plan: planPanel, publish: publishPanel, learn: learnPanel};
  const line = d.first ? 'You can close this page and it will carry on.' : g ? `“${g.title}” is growing fastest, with ${n(g.gain)} new views since ${wday(new Date(d.gaining.since))}.` : has ? 'Nothing is gaining many views right now.' : 'The first numbers show here once they are counted.';
  page.innerHTML = h`<section class="sky"><div class="in"><div><h1>${d.first ? 'Desk is fetching your past numbers' : has ? `${n(views)} views in 28 days` : 'Your next video starts here'}</h1><p>${line} ${link('/numbers', d.first ? 'See what arrives when' : 'See all numbers')}</p>${troubles(d)}</div>${!d.first && d.days.length > 1 && dayBars(d)}</div></section>
  <div class="in panels">${PARTS.map(([k, name, what, tabs]) => { const [pic, text, more, button] = panels[k](d); return h`<section class="panel ${k}"><h2>${link(tabs[0][0], name)}</h2><p>${what}</p>${pic}<p class="say">${text}</p><p class="more">${more}</p>${button}</section>`; })}</div>`;
}
ACTS.skip = (b, d) => { skipped = [...skipped, d.v].slice(-200); try { localStorage.setItem('skipped', JSON.stringify(skipped)); } catch (e) {} drawHome(); $('.plan .main')?.focus(); };
ACTS.another = (b, d) => doing(b, 'Starting…', async () => {
  const v = data.steps.find(x => x.id === d.v), from = insta(v) ? v.link || '' : 'https://www.youtube.com/watch?v=' + v.id;
  const {id} = await api('/api/ideas', {channel: v.channel_id, title: `Another one like “${v.title}”`.slice(0, 200), note: `“${v.title}” reached ${times(v.times)} your usual after ${v.window}. ${v.next}`, link: from});
  await go('/ideas/' + id);
});

// ---- numbers
function drawNumbers() {
  const d = data, up = d.upto && plain(d.upto), yt = d.channels.filter(c => !insta(c)), ig = d.channels.filter(insta), one1 = d.channels.length === 1 && d.channels[0];
  const line = d.first ? 'Desk is fetching your past numbers. You can close this page and it will carry on.'
    : d.headline && `${d.headline.n} of ${d.headline.of} videos brought ${d.headline.share}% of ${d.headline.channel}'s views.`;
  const wait = t => h`<span class="m">${t}</span>`, sum = (cs, k) => cs.some(c => c[k] != null) ? n(cs.reduce((a, c) => a + (c[k] || 0), 0)) : '–';
  const people = yt.length && ig.length ? 'Subscribers and followers' : yt.length ? 'Subscribers' : 'Followers', fans = one1 && one1.subs == null ? 'Hidden' : sum(d.channels, 'subs');
  const figures = [['Views', sum(d.channels, 'views')], ...(yt.length && ig.length ? [['YouTube', sum(yt, 'views')], ['Instagram', sum(ig, 'views')], [people, fans]]
    : [[people, fans], ...(one1 ? insta(one1) ? [['Reach', n(one1.reach)], ['Posts', n(d.count)]] : [['Stayed', pct(one1.stayed)], ['Watched', pct(one1.watched)]] : [['Videos', n(d.count)]])])];
  const channels = (cs, name, fan, cols) => cs.length > 0 && h`<table><thead><tr><th scope="col">${name}</th><th scope="col" class="n">${fan}</th><th scope="col" class="n">Views</th>${cols.map(([, t]) => h`<th scope="col" class="n">${t}</th>`)}</tr></thead><tbody>${cs.map(c => h`<tr><th scope="row"><button class="link name" data-act="pick" data-v="${c.id}">${dot(c.colour)}${short(c)}</button></th><td class="n">${c.subs == null ? wait('Hidden') : n(c.subs)}</td>
    <td class="n">${c.views != null ? n(c.views) : wait(c.ready ? 'Not counted yet' : 'On its way')}</td>${cols.map(([k, , f]) => h`<td class="n">${c[k] != null ? f(c[k]) : wait(c.ready ? '–' : 'On its way')}</td>`)}</tr>`)}</tbody></table>`;
  const top = Math.max(1, ...d.days.map(x => x.views));
  const count = x => x < 1e5 ? n(x) : new Intl.NumberFormat('en-US', {notation: 'compact', maximumFractionDigits: 1}).format(x);
  const each = h`<section><h2>${pick ? 'These channels' : 'Your channels'}</h2><div class="stack" style="gap:20px;margin-top:10px">${channels(yt, 'YouTube', 'Subscribers', [['stayed', 'Stayed', pct], ['watched', 'Watched', pct]])}${channels(ig, 'Instagram', 'Followers', [['reach', 'Reach', n]])}</div></section>`;
  page.innerHTML = h`<section>${head('Numbers', about() + '. ' + (up ? `Last 28 days. YouTube has finished counting up to ${day(up)}.` : 'Last 28 days'))}${line && h`<p class="big wide" style="margin-bottom:16px">${line}</p>`}
  ${!d.first && h`<dl class="kpi">${figures.map(([a, b]) => h`<div><dt class="s m">${a}</dt><dd>${b}</dd></div>`)}</dl>`}
  ${troubles(d)}</section>
  ${d.first ? h`${each}${firstDay(d)}` : h`<div class="cols"><div class="stack">
  ${d.days.length > 0 && h`<section>${yt.length > 0 && ig.length > 0 && h`<p class="sites s" aria-hidden="true"><span><i></i>YouTube</span><span><i class="g"></i>Instagram</span></p>`}<h2>Views each day</h2><p class="s m">With how many videos went out that day</p><div class="bars">${d.days.map(x => { const part = v => Math.round(v / top * 130), g = x.instagram, y = x.views - g; return h`<div><div class="col"><span>${count(x.views)}</span>${g > 0 && h`<i class="g" style="height:${Math.max(2, part(g))}px" title="Instagram ${n(g)}"></i>`}${(y > 0 || !g) && h`<i style="height:${Math.max(2, part(y))}px" title="YouTube ${n(y)}"></i>`}</div><span class="d">${say(plain(x.day), {weekday: 'short'})}</span> ${plain(x.day).getDate()}<div class="m">${plural(x.videos, 'video')}</div></div>`; })}</div></section>`}
  ${!one1 && each}</div><div class="stack">
  <section><h2>Gaining views now</h2>${d.gaining.items.length ? h`<p class="s m">Added since ${wday(new Date(d.gaining.since))}</p><ul class="list">${d.gaining.items.map(v => h`<li class="gain">${thumb(v)}<span><a class="plain two" href="/videos/${v.id}">${v.title}</a><span class="s m cut">${dot(v.colour)}${v.channel}, ${v.days ? plural(v.days, 'day') + ' old' : 'new today'}</span></span><strong>+${n(v.gain)}</strong></li>`)}</ul>`
    : h`<p class="m" style="margin-top:8px">No new views to show yet.</p>`}</section>
  ${d.earning.length > 0 && h`<section><h2>On the way to earning</h2><ul class="list">${d.earning.map(e => h`<li><b>${dot(e.colour)}${e.title}</b>${e.done ? h`<div class="s">Has reached the numbers YouTube asks for</div>` : h`<div class="s">${n(e.subs)} of ${n(e.subs_need)} subscribers</div>${meter(e.subs, e.subs_need)}<div class="s">${e.kind === 'shorts' ? (e.have == null ? 'Shorts views not counted yet' : `${n(e.have)} of ${e.need / 1e6} million engaged Shorts views in 90 days`) : e.have == null ? 'Watch hours not counted yet' : `${n(e.have)} of ${n(e.need)} watch hours in a year`}</div>${meter(e.have, e.need)}`}</li>`)}</ul></section>`}</div></div>`}`;
}
const meter = (have, need) => h`<div class="meter" aria-hidden="true"><i style="width:${Math.min(100, 100 * (have || 0) / need).toFixed(1)}%"></i></div>`;
function firstDay(d) {
  const row = (a, b, c, done) => h`<tr><th scope="row"><b>${a}</b></th><td>${b}</td><td class="n ${done ? '' : 'm'}">${c}</td></tr>`;
  return h`<section><h2>What arrives when</h2><div class="scroll" style="margin-top:14px"><table style="min-width:680px"><thead><tr><th scope="col" style="width:26%">What</th><th scope="col">Includes</th><th scope="col" class="n" style="width:22%">When</th></tr></thead><tbody>
  ${row('Your videos', 'Titles, thumbnails, views and the schedule', d.videos ? `Ready, ${plural(d.videos, 'video')}` : 'In a minute', d.videos)}${row('Past numbers', 'Views each day, Stayed, Watched and where people stop', 'In a few minutes')}${row('Gaining views now', 'Which videos are growing, new and old together', 'In a few minutes')}${row('Click rate', 'YouTube prepares this report after you connect', 'In about 2 days')}</tbody></table></div></section>
  <section><h2>You can start now</h2><p style="margin:6px 0 16px">Uploading, scheduling and comments work already.</p><div class="row">${link('/upload', 'Upload a video', 'btn')}${link('/schedule', 'Open schedule', 'btn')}${link('/comments', 'Read comments', 'btn')}</div></section>`;
}

// ---- schedule
function drawSchedule() {
  const now = new Date(), start = new Date(now.getFullYear(), now.getMonth(), now.getDate()), move = Number(view.move || 0);
  start.setDate(start.getDate() - (start.getDay() + 6) % 7 - 7 + move * 7);
  const waits = v => v.privacy === 'private', at = v => new Date(waits(v) ? v.publish_at : v.published), cells = [];
  const list = data.videos.filter(v => on(v.channel_id)).sort((a, b) => at(a) - at(b));
  for (let i = 0; i < 28; i++) {
    const d = new Date(start); d.setDate(d.getDate() + i);
    cells.push(h`<div class="day ${same(d, now) ? 'today' : ''}"><div>${day(d)}${same(d, now) ? ', today' : ''}</div>${list.filter(v => same(at(v), d)).map(v => waits(v)
      ? h`<button class="ev wait c${v.colour}" data-act="set" data-k="open" data-v="${v.id}" aria-pressed="${String(view.open === v.id)}"><b>${hour(at(v))}</b><span>${v.title}</span></button>`
      : h`<a class="ev c${v.colour}" href="/videos/${v.id}"><b>${hour(at(v))}</b><span>${v.title}</span></a>`)}</div>`);
  }
  const v = list.find(x => x.id === view.open && waits(x));
  page.innerHTML = h`<section>${head('Schedule', about(), UPLOAD)}<div class="tools"><span class="s row" style="gap:6px 20px">${data.channels.filter(c => on(c.id)).map(c => h`<span class="sw who c${c.colour}"><i></i>${c.title}</span>`)}<span class="sw"><i></i>Scheduled</span><span class="sw"><i class="o"></i>Published</span></span>
  <div class="row"><button data-act="weeks" data-by="-2">Earlier</button>${move !== 0 && h`<button data-act="weeks" data-by="0">Today</button>`}<button data-act="weeks" data-by="2">Later</button></div></div>
  <div class="scroll"><div class="cal"><div class="wk">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(x => h`<span>${x}</span>`)}</div><div class="wk days">${cells}</div></div></div></section>
  <section>${v && h`<div class="edit" data-area data-form><h2>${v.title}</h2><p class="s m" style="margin:4px 0 16px">${dot(v.colour)}${v.channel}, ${v.job ? 'waiting in Desk. Desk must be open and this computer awake at that time.' : h`private on YouTube until it goes out. ${link('/videos/' + v.id, 'Open video')}`}</p>
  <div class="row" style="align-items:flex-end"><div><label class="lab" for="when">Goes public, your local time</label><input id="when" type="datetime-local" value="${input(new Date(v.publish_at))}"></div><button class="main" data-act="retime">Save new time</button>${v.job ? h`<button data-act="unplan">Do not post it</button>` : h`<button data-act="unschedule">Keep private</button>`}<button data-act="set" data-k="open" data-v="">Close</button></div><p class="e" role="alert" data-note style="margin-top:8px"></p></div>`}
  <p class="m wide">Click a waiting video to change its time. Videos uploaded from Desk are sent to YouTube straight away as private and go public at the time you set, even if this computer is off.${data.channels.some(insta) && ' Instagram cannot hold a Reel for later, so for those Desk must be open and this computer awake.'}</p></section>`;
}
ACTS.weeks = (b, d) => { view.move = Number(d.by) ? Number(view.move || 0) + Number(d.by) : 0; drawSchedule(); };
ACTS.retime = b => doing(b, 'Saving…', async () => {
  const t = $('#when').value; if (!t) throw new Error('Pick a time first.');
  const v = data.videos.find(x => x.id === view.open);
  await api(v.job ? `/api/jobs/${v.job}/time` : `/api/videos/${v.id}/time`, {at: new Date(t).toISOString()}); tell(v.job ? 'Saved.' : 'Saved on YouTube.'); view.dirty = false; view.open = ''; await show(false);
});
ACTS.unschedule = b => doing(b, 'Saving…', async () => { await api(`/api/videos/${view.open}/time`, {at: null}); tell('It stays private until you choose a new time.'); view.dirty = false; view.open = ''; await show(false); });
ACTS.unplan = b => doing(b, 'Stopping…', async () => { await api(`/api/jobs/${data.videos.find(x => x.id === view.open).job}/stop`, {}); tell('It will not be posted.'); view.dirty = false; view.open = ''; await show(false); });

// ---- videos
const FORMATS = [['S', 'Shorts'], ['L', 'Long videos'], ['R', 'Reels'], ['P', 'Posts']];
const HELP = {stayed: ['Stayed', 'Views that carried on past the first moment. Low means the opening is weak.'], clicks: ['Click rate', 'How often people click after seeing the thumbnail. Low means the title or thumbnail needs work.']};
let asTable = false; try { asTable = localStorage.getItem('table') === '1'; } catch (e) {}
ACTS.layout = (b, d) => { asTable = d.v === '1'; try { localStorage.setItem('table', d.v); } catch (e) {} drawVideos(); $(`[data-act=layout][data-v="${d.v}"]`).focus(); };
function videoGrid(rows) {
  const out = rows.filter(r => !r.publish_at), wait = rows.length - out.length;
  return h`${out.length ? h`<ul class="grid">${out.map(r => h`<li><a href="/videos/${r.id}"><span class="shot">${r.thumb && h`<img src="${r.thumb}" alt="" loading="lazy">`}</span><b class="two">${r.title}</b><span class="s m">${n(r.views)} views, ${r.privacy === 'private' ? 'private' : CELL.published(r)}</span>${!chosen() && app.channels.length > 1 && h`<span class="s m cut">${dot(r.colour)}${r.channel}</span>`}${r.usual >= 2 && h`<span class="hit">${times(r.usual)} your usual</span>`}</a></li>`)}</ul>` : h`<p>Nothing is published here yet.</p>`}
  ${wait > 0 && h`<p class="m" style="margin-top:32px">${plural(wait, 'more video')} ${wait === 1 ? 'is' : 'are'} waiting to go out. ${link('/schedule', 'Open schedule')}</p>`}`;
}
function drawVideos() {
  const mine = data.rows.filter(r => on(r.channel_id)), some = FORMATS.filter(([k]) => mine.some(r => r.format === k)), kinds = some.length > 1 ? [['', 'All'], ...some] : some;
  if (!kinds.some(([k]) => k === view.format)) view.format = kinds[0]?.[0] ?? '';
  view.sort ??= 'published';
  const f = view.format, S = f === 'S', I = 'RP'.includes(f || 'x'), hook = f === 'L' ? 'clicks' : 'stayed', rows = mine.filter(r => !f || r.format === f);
  const cols = [['views', 'Views'], ['usual', 'Against usual'], ...(f !== 'P' ? [[hook, HELP[hook][0]]] : []), ...(!f ? [] : f === 'R' ? [['average', 'Average watch'], ['reach', 'Reach']] : f === 'P' ? [['reach', 'Reach']] : [['watched', 'Watched']]), ['likes', 'Likes per\u00a0100'],
    ...(!f ? [] : I ? [['saved', 'Saved'], ['shares', 'Shared']] : [['subs', 'Subs gained']]), ['published', 'Published']];
  const wanted = view.sort === 'stayed' || view.sort === 'clicks' ? hook : view.sort, sort = cols.some(c => c[0] === wanted) ? wanted : 'published';
  const val = r => sort === 'published' ? r.publish_at || r.published : sort === 'stayed' && r.format === 'L' ? null : r[sort], way = view.up ? -1 : 1;
  rows.sort((a, b) => { const x = val(a), y = val(b); return x == null ? y == null ? 0 : 1 : y == null ? -1 : x < y ? way : x > y ? -way : 0; });
  const topics = S ? data.topics[chosen() ? pick : ''] || [] : [];
  const title = ([k, t]) => [h`<button data-act="sort" data-v="${k}">${t}${sort === k && h`<span aria-hidden="true">${view.up ? ' ↑' : ' ↓'}</span>`}</button>`, sort === k ? new Html(` aria-sort="${view.up ? 'ascending' : 'descending'}"`) : ''];
  page.innerHTML = h`<section>${head('Videos', `${about()}, ${plural(rows.length, 'video')}`)}<div class="tools">${kinds.length > 1 && group('Format', 'format', kinds)}<span class="gap"></span>${rows.length > 0 && h`<div class="group" role="group" aria-label="Show as">${[['0', 'Pictures'], ['1', 'Table']].map(([v, t]) => h`<button data-act="layout" data-v="${v}" aria-pressed="${String(asTable === (v === '1'))}">${t}</button>`)}</div>`}</div>
  ${!rows.length ? h`<p>No videos here yet.</p>` : asTable ? videoTable(rows, cols, title) : videoGrid(rows.sort((a, b) => a.published < b.published ? 1 : -1))}
  ${asTable && topics.length > 0 && h`<div style="margin-top:44px"><h2>By topic</h2><p class="s m" style="margin:2px 0 14px">YouTube gives each video its topics, and one video can have several. Shown once a topic has 3 counted Shorts.</p><div class="scroll"><table style="min-width:620px"><thead><tr><th scope="col" style="width:34%">Topic</th><th scope="col" class="n">Shorts counted</th><th scope="col" class="n">Against usual</th><th scope="col" class="n">Stayed</th><th scope="col" class="n">Watched</th></tr></thead><tbody>${topics.map(t => h`<tr><th scope="row"><b>${t.topic}</b></th><td class="n">${t.count}</td><td class="n">${times(t.usual)}</td><td class="n">${pct(t.stayed)}</td><td class="n">${pct(t.watched)}</td></tr>`)}</tbody></table></div></div>`}
  ${asTable && rows.length > 0 && h`<dl class="terms" style="margin-top:24px">${[...(!f ? [['Stayed', 'Views of a Short or Reel that carried on past the first moment. Low means the opening is weak.']] : !I ? [HELP[hook], ['Watched', 'How much of the video people watch on average. Low means the story loses them.']] : view.format === 'R' ? [['Stayed', 'Views that carried on past the first 3 seconds. Low means the opening is weak.'], ['Average watch', 'How long people watch the Reel on average.'], ['Reach', 'How many different accounts saw it. This is Instagram\'s estimate.']] : [['Reach', 'How many different accounts saw it. This is Instagram\'s estimate.']]), ['Likes per 100', 'Likes for every 100 views. Shows whether people enjoyed it.'], ['Against usual', 'Views next to the middle video of that channel at the same age. 2× means twice as many.']].map(([a, b]) => h`<div><dt>${a}</dt><dd>${b}</dd></div>`)}</dl>
  <p class="s m" style="margin-top:24px;max-width:80ch">${I ? 'Numbers are from the last sync. Instagram can take up to two days to finish counting.' : 'Views are from the last sync.'}${!I && data.upto && mine.some(r => !insta(r)) && ` The other numbers are counted up to ${day(plain(data.upto))}, because YouTube takes two to three days.`}</p>`}</section>`;
}
ACTS.sort = (b, d) => { view.up = (view.sort || 'published') === d.v && !view.up; view.sort = d.v; drawVideos(); $(`[data-act=sort][data-v=${d.v}]`)?.focus(); };

// ---- one video
let languages;
async function fillLanguages(selects) {
  try { languages ??= await api('/api/languages'); } catch (e) { return tell(e.message); }
  const mine = languages.last || navigator.language.split('-')[0];
  for (const s of selects) if (s.isConnected && !s.options.length) s.innerHTML = h`<option value="">Choose</option>${languages.rows.map(l => h`<option value="${l.code}"${l.code === mine ? new Html(' selected') : ''}>${l.name}</option>`)}`;
}
const subFields = i => h`<div class="subs"><div><label class="lab" for="sf${i}" style="font-weight:400">SRT file</label><input id="sf${i}" type="file" accept=".srt" data-srt></div><div><label class="lab" for="sl${i}" style="font-weight:400">Language</label><select id="sl${i}" data-lang></select></div></div>`;
function drawVideo() {
  if (insta(data)) return drawPost();
  const v = data, s = v.stats, u = v.usuals, S = v.format === 'S', t = new Date(v.published), wait = v.publish_at;
  const stat = (name, value, usual) => h`<div><dt>${name}</dt><dd><b>${value}</b>${usual}</dd></div>`, use = (x, f) => x == null ? '' : 'usual ' + f(x);
  const out = wait ? `goes public ${near(new Date(wait))} at ${hour(new Date(wait))}` : v.privacy === 'private' ? 'private' : `published ${wday(t)} at ${hour(t)}`;
  page.innerHTML = h`<p class="crumb">${link('/videos', 'All videos')}</p><section class="top">${v.thumb ? h`<img class="${v.format}" src="${v.thumb.replace(/mqdefault\.jpg$/, 'hqdefault.jpg')}" alt="Video thumbnail">` : ''}<div><p class="s m">${dot(v.colour)}${v.channel}, ${S ? 'Short' : 'video'}, ${out}. ${v.comments > 0 && h`${link('/comments', plural(v.comments, 'comment'))}. `}${!app.demo && h`<a href="https://www.youtube.com/watch?v=${v.id}" target="_blank" rel="noopener">Open on YouTube</a>`}</p><h1>${v.title}</h1>
  <dl class="stats">${stat('Views now', n(v.views), v.usual != null ? `${times(v.usual)} usual at ${plural(v.usual_days, 'day')}` : v.early && v.privacy !== 'private' ? 'too early to compare' : '')}${S ? stat('Stayed', pct(s.stayed), use(u.stayed, pct)) : stat('Click rate', s.clicks == null ? '–' : one(s.clicks) + '%', use(u.clicks, x => one(x) + '%'))}${stat('Watched', pct(s.watched), use(u.watched, pct))}${stat('Likes per 100', one(s.likes), use(u.likes, one))}${stat('Subs gained', n(s.subs), use(u.subs, n))}</dl></div></section>
  <div class="cols"><div class="stack"><section><h2>Where people stop watching</h2>${plot(v)}</section>
  ${v.sources.length > 0 && h`<section><h2>Where views came from</h2><p class="s m" style="margin:2px 0 14px">Up to ${day(plain(v.upto))}</p><table><thead><tr><th scope="col">Source</th><th scope="col" class="n">Views</th><th scope="col" class="n">Share</th></tr></thead><tbody>${v.sources.map(x => h`<tr><th scope="row">${x.name}</th><td class="n">${n(x.views)}</td><td class="n">${one(x.share)}%</td></tr>`)}</tbody></table></section>`}</div>
  <div><section data-area data-form><h2>Edit on YouTube</h2>${!v.write && h`<p class="s m" style="margin-top:4px">Desk may only read this channel. ${link('/setup/channels', 'Sign in again')} to change things here.</p>`}
  <div class="form"><div><label class="lab" for="t">Title</label><textarea id="t" rows="3" maxlength="100">${v.full_title}</textarea></div><div><label class="lab" for="d">Description</label><textarea id="d" rows="5">${v.description}</textarea></div>
  <div><label class="lab" for="p">Who can see it</label><select id="p">${[['public', 'Public'], ['unlisted', 'Unlisted'], ['private', 'Private']].map(([k, x]) => h`<option value="${k}"${v.privacy === k ? new Html(' selected') : ''}>${x}</option>`)}</select>${wait && h`<p class="s m" style="margin-top:6px">It goes public by itself. ${link('/schedule', 'Change the time')}</p>`}</div>
  <div class="row"><button data-act="thumb">Replace thumbnail</button><button class="main" data-act="save">Save changes</button><input type="file" id="pic" accept="image/jpeg,image/png" hidden></div><p class="e" role="alert" data-note></p></div></section>
  <section data-area data-form style="margin-top:44px"><h2>Subtitles</h2><p class="s m" style="margin-top:4px">${v.subtitles.length > 0 && `On YouTube now: ${v.subtitles.map(x => x.language + (x.automatic ? ' (automatic)' : '')).join(', ')}. `}Choosing a language that already has a file replaces it.</p>${subFields('v')}<button data-act="subs" style="margin-top:14px">Upload subtitles</button><p class="e" role="alert" data-note style="margin-top:8px"></p></section></div></div>`;
  fillLanguages($$('[data-lang]'));
  $('#pic').onchange = e => { const f = e.target.files[0]; if (f) doing($('[data-act=thumb]'), 'Sending…', async () => { await api(`/api/videos/${v.id}/thumbnail`, f); tell('The new thumbnail is on YouTube. It can take a few minutes to show.'); }); e.target.value = ''; };
  if (!view.words && v.write) {
    view.words = true; const mine = turn;
    api(`/api/videos/${v.id}/words`, {}).then(d => { if (mine === turn && !view.dirty && JSON.stringify(d) !== JSON.stringify(data)) { data = d; drawVideo(); } }).catch(() => {});
  }
}
function drawPost() {
  const v = data, s = v.stats, u = v.usuals, t = new Date(v.published), R = v.format === 'R';
  const stat = (name, value, usual, f) => h`<div><dt>${name}</dt><dd><b>${value}</b>${usual == null ? '' : f ? 'usual ' + f(usual) : usual}</dd></div>`;
  page.innerHTML = h`<p class="crumb">${link('/videos', 'All videos')}</p><section class="top">${v.thumb && h`<img class="${v.format}" src="${v.thumb}" alt="Cover picture">`}<div><p class="s m">${dot(v.colour)}${v.channel}, ${R ? 'Reel' : 'post'}, published ${wday(t)} at ${hour(t)}. ${v.comments > 0 && h`${link('/comments', plural(v.comments, 'comment'))}. `}${v.link?.startsWith('https://www.instagram.com/') && h`<a href="${v.link}" target="_blank" rel="noopener">Open on Instagram</a>`}</p><h1>${v.title}</h1>
  <dl class="stats">${stat('Views now', n(v.views), v.usual != null ? `${times(v.usual)} usual at ${plural(v.usual_days, 'day')}` : v.early ? 'too early to compare' : '')}${stat('Reach', n(s.reach), u.reach, n)}${R && h`${stat('Stayed', pct(s.stayed), u.stayed, pct)}${stat('Average watch', secs(s.average), u.average, secs)}`}${stat('Likes per 100', one(s.likes), u.likes, one)}${stat('Saved', n(s.saved), u.saved, n)}${stat('Shared', n(s.shares), u.shares, n)}${!R && stat('Followers gained', n(s.subs), u.subs, n)}</dl></div></section>
  <section><h2>Caption</h2><p class="wide" style="white-space:pre-wrap;margin-top:8px">${v.description || 'No caption.'}</p></section>
  <p class="s m wide">Instagram does not show other apps where people stop watching, and a caption can only be changed in the Instagram app.</p>`;
}
function plot(v) {
  const w = v.watching; if (!w) return h`<p class="m" style="margin-top:8px">YouTube shows this once enough people have watched, usually after two to three days.</p>`;
  const N = w.points.length, top = Math.max(110, ...w.points, ...(w.usual || [])) * 1.04, X = i => (i / (N - 1) * 760).toFixed(1), Y = p => (240 - p / top * 236).toFixed(1);
  const line = a => a.map((p, i) => X(i) + ',' + Y(p)).join(' '), D = w.drop, kind = v.format === 'S' ? 'Short' : 'video', L = v.seconds;
  const text = D && `The biggest drop is between ${clock(D.from)} and ${clock(D.to)}, shaded: from ${Math.round(D.before)}% still watching to ${Math.round(D.after)}%.`;
  return h`<p class="s m">Share still watching at each second. It can pass 100% when people replay a part.</p><p class="key" aria-hidden="true"><span><i></i>This ${kind}</span>${w.usual && h`<span><i class="u"></i>Your usual ${kind}, stretched to the same length</span>`}</p>
  <div class="plot"><div class="y" aria-hidden="true">${[100, 50, 0].map(p => h`<span style="top:${Y(p)}px">${p}%</span>`)}</div><svg role="img" aria-label="${text || 'Share of viewers still watching'}" viewBox="0 0 760 250" preserveAspectRatio="none">${D && h`<rect x="${(D.from / L * 760).toFixed(1)}" y="0" width="${((D.to - D.from) / L * 760).toFixed(1)}" height="240" style="fill:var(--tint)"/>`}${[0, 50, 100].map(p => h`<line x1="0" x2="760" y1="${Y(p)}" y2="${Y(p)}" style="stroke:var(--rule)"/>`)}
  ${w.usual && h`<polyline points="${line(w.usual)}" fill="none" style="stroke:var(--mut)" stroke-width="1.5" stroke-dasharray="5 4" vector-effect="non-scaling-stroke"/>`}<polyline points="${line(w.points)}" fill="none" style="stroke:var(--a)" stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg><div class="x" aria-hidden="true">${[0, .25, .5, .75, 1].map(q => h`<span>${clock(L * q)}</span>`)}</div></div>
  ${text && h`<p style="margin-top:14px;max-width:68ch">${text}</p>`}${w.said.length > 0 && h`<h3 style="margin:24px 0 12px">What was being said when people left</h3><table><thead><tr><th scope="col" style="width:14%">Time</th><th scope="col">Words, from the subtitles</th><th scope="col" class="n" style="width:20%">Left</th></tr></thead><tbody>${w.said.map(x => h`<tr><td>${clock(Math.floor(x.at))}</td><td>${x.words}</td><td class="n">${Math.round(x.left)} in 100</td></tr>`)}</tbody></table>`}`;
}
ACTS.thumb = () => $('#pic').click();
ACTS.save = b => doing(b, 'Saving…', async () => {
  const change = {}, t = $('#t').value.replace(/\n/g, ' '), d = $('#d').value, p = $('#p').value;
  if (t !== data.full_title) change.title = t; if (d !== data.description) change.description = d; if (p !== data.privacy) change.privacy = p;
  if (!Object.keys(change).length) return tell('Nothing was changed.');
  if (change.privacy && !await confirmBox(h`<h2>${p === 'public' ? 'Make this video public now?' : p === 'private' ? 'Make this video private?' : 'Make this video unlisted?'}</h2><p style="margin-top:8px">${data.full_title}</p>`, 'Yes, save')) return;
  data = await api('/api/videos/' + data.id, change); view.dirty = false; tell('Saved on YouTube.'); drawVideo();
});
ACTS.subs = b => doing(b, 'Sending…', async () => {
  const f = $('#sfv').files[0], l = $('#slv').value; if (!f) throw new Error('Choose the SRT file first.'); if (!l) throw new Error('Choose the language of the subtitles.');
  await api(`/api/videos/${data.id}/subtitles?language=${encodeURIComponent(l)}`, f); if (languages) languages.last = l; view.dirty = false; tell('The subtitles are on YouTube.'); await show(false);
});

// ---- upload
function drawUpload() {
  const radio = (name, o) => o.map(([v, t, on]) => h`<label class="pick"><input type="radio" name="${name}" value="${v}"${on ? new Html(' checked') : ''}><span>${t}</span></label>`), cs = app.channels;
  view.subs = 0;
  page.innerHTML = h`<section id="jobs"></section><h1>Upload a video</h1><form class="up f" data-area data-form><div>
  <div><label class="lab" for="f">Video file</label><input id="f" type="file" accept="video/*"></div>
  <div data-yt><label class="lab" for="t">Title</label><input id="t" type="text" maxlength="100"><p class="s m" style="margin-top:6px"><span id="left">Up to 100 characters</span></p></div>
  <div><label class="lab" for="d"><span id="words">Description</span></label><textarea id="d" rows="8"></textarea><p class="s m" data-ig hidden style="margin-top:6px">Up to 2,200 characters and 30 hashtags. MP4 or MOV, up to 300 MB.</p></div>
  <div data-yt><label class="lab" for="h">Thumbnail</label><input id="h" type="file" accept="image/jpeg,image/png"></div>
  <fieldset data-yt><legend>Subtitles</legend><div id="subs">${subFields(0)}</div><button type="button" data-act="moresubs" style="margin-top:14px">Add another language</button></fieldset>
  <details data-yt><summary>More options</summary><label class="lab" for="g" style="margin-top:8px">Tags</label><input id="g" type="text"><p class="s m" style="margin-top:6px">Separate with commas</p></details></div>
  <div><fieldset><legend>Channel</legend>${radio('c', cs.map(c => [c.id, h`${dot(c.colour)}${c.title}`, cs.length === 1 || c.id === pick]))}</fieldset>
  <fieldset><legend>When</legend>${radio('w', [['private', 'Keep private', 1], ['now', 'Publish now'], ['time', 'Publish at a set time']])}<div id="at" hidden><label class="lab" for="w" style="margin-top:8px;font-weight:400">Date and time, your local time</label><input id="w" type="datetime-local"><p class="s m" data-ig hidden style="margin-top:6px">Instagram cannot hold a Reel for later. Desk must be open and this computer awake at that time.</p></div></fieldset>
  <fieldset data-yt><legend>Is it made for kids?</legend>${radio('k', [['yes', 'Yes'], ['no', 'No']])}</fieldset>
  <label style="display:flex;gap:10px;align-items:flex-start"><input id="ai" type="checkbox" style="margin-top:2px"><span>It shows realistic scenes that were made or changed with AI</span></label>
  <div><p class="e" role="alert" data-note style="margin-bottom:10px"></p><button type="button" class="main" data-act="check" style="width:100%;min-height:48px">Check before uploading</button><progress id="prep" max="1" value="0" hidden style="margin-top:12px"></progress><p class="s m" style="margin-top:10px">You see the channel, title and time once more before anything is sent.</p></div></div></form>`;
  $('form').onsubmit = e => e.preventDefault();
  $('#t').oninput = e => $('#left').textContent = e.target.value ? `${100 - e.target.value.length} characters left` : 'Up to 100 characters';
  $$('[name=w]').forEach(r => r.onchange = () => $('#at').hidden = r.value !== 'time');
  $('#f').onchange = e => { const f = e.target.files[0]; if (f && !$('#t').value) { $('#t').value = f.name.replace(/\.\w+$/, '').replace(/[_-]+/g, ' ').slice(0, 100); $('#t').oninput({target: $('#t')}); } };
  $$('[name=c]').forEach(r => r.onchange = fitUpload);
  if (cs.some(c => !insta(c))) fillLanguages($$('[data-lang]'));
  fitUpload(); drawJobs();
  const from = Number(new URLSearchParams(location.search).get('idea')), mine = turn;
  if (from) api('/api/ideas/' + from).then(i => {
    if (mine !== turn || !$('#t')) return;
    view.idea = {id: i.id, channel: i.channel};
    $$('[name=c]').forEach(r => r.checked = r.value === i.channel); $('#t').value = i.title.slice(0, 100); $('#t').oninput({target: $('#t')}); $('#d').value = i.caption || ''; fitUpload();
    $('.up').insertAdjacentHTML('beforebegin', h`<p class="s m">Made from your idea ${link('/ideas/' + i.id, i.title)}. Desk connects the two when the upload is done.</p>`);
  }).catch(e => tell(e.message));
}
const picked = () => app.channels.find(c => c.id === $('[name=c]:checked')?.value);
function fitUpload() {  // Instagram has one caption, and no private Reels
  const ig = insta(picked()), own = $('[name=w][value=private]');
  $$('[data-yt]').forEach(x => x.hidden = ig); $$('[data-ig]').forEach(x => x.hidden = !ig);
  $('#words').textContent = ig ? 'Caption' : 'Description'; own.closest('label').hidden = ig;
  if (ig && own.checked) own.checked = false;
}
const STATES = {planned: 'Waiting for its time', waiting: 'Waiting to start', sending: 'Sending', finishing: 'On YouTube. Adding subtitles and thumbnail', done: 'Done', failed: 'Did not work', cancelled: 'Stopped'};
function drawJobs() {
  const box = $('#jobs'); if (!box) return;
  const live = data.rows.filter(j => ['planned', 'waiting', 'sending', 'finishing'].includes(j.state) || Date.now() - new Date(j.created) < 864e5).slice(0, 10);
  box.hidden = !live.length;
  box.innerHTML = live.length ? h`<h2>Uploads today</h2><ul class="list">${live.map(j => h`<li><div class="row" style="justify-content:space-between"><div><b>${j.title}</b><div class="s m">${dot(j.colour)}${j.channel}. ${insta(j) && j.state === 'sending' && j.sent >= j.size ? 'Instagram is preparing it' : insta(j) && j.state === 'finishing' ? 'Posted' : STATES[j.state]}${j.state === 'sending' && j.sent < j.size ? `, ${Math.floor(100 * j.sent / j.size)}%` : ''}${j.state === 'planned' ? `, ${near(new Date(j.at))} at ${hour(new Date(j.at))}` : ''}${j.state === 'done' ? insta(j) ? ', posted' : j.when === 'now' ? ', public' : j.when === 'time' ? `, goes public ${near(new Date(j.at))} at ${hour(new Date(j.at))}` : ', private' : ''}</div>${j.note && h`<div class="s ${j.state === 'sending' ? 'm' : 'e'}">${j.note}</div>`}</div>
  ${j.state === 'done' ? j.video && link('/videos/' + j.video, 'Open video') : (j.state === 'planned' || j.state === 'waiting' || j.state === 'sending') && j.sent < j.size ? h`<button data-act="stop" data-id="${j.id}">Stop</button>` : ''}</div>${j.state === 'sending' ? h`<progress max="${j.size}" value="${j.sent}" aria-label="Sent"></progress>` : ''}</li>`)}</ul>` : '';
}
ACTS.stop = (b, d) => doing(b, 'Stopping…', async () => { await api(`/api/jobs/${d.id}/stop`, {}); await tick(); });
ACTS.moresubs = () => { $('#subs').insertAdjacentHTML('beforeend', subFields(++view.subs)); fillLanguages($$('[data-lang]')); };
function hand(kind, file) {  // hands a file to Desk, with progress for big ones
  return new Promise((done, fail) => {
    if (app.demo) return fail(new Error(app.demo));
    const x = new XMLHttpRequest(), bar = $('#prep');
    x.open('PUT', `/api/files/${kind}?name=${encodeURIComponent(file.name)}`); x.setRequestHeader('X-Desk', '1');
    if (kind === 'video') { bar.hidden = false; x.upload.onprogress = e => bar.value = e.loaded / e.total; }
    x.onload = () => { bar.hidden = true; let d = {}; try { d = JSON.parse(x.responseText); } catch (e) {} x.status === 200 ? done(d.file) : fail(new Error(d.error || 'Desk could not take that file.')); };
    x.onerror = () => { bar.hidden = true; fail(new Error('Desk has stopped. Open it again from its icon.')); };
    x.send(file);
  });
}
ACTS.check = b => doing(b, 'Preparing…', async () => {
  const val = name => $(`[name=${name}]:checked`)?.value, f = $('#f').files[0], title = $('#t').value.trim(), when = val('w'), t = $('#w').value;
  const ig = insta(picked());
  if (!f) throw new Error('Choose the video file.'); if (!val('c')) throw new Error('Choose the channel.'); if (!ig && !title) throw new Error('Write a title.'); if (!when) throw new Error('Choose when it goes out.');
  if (when === 'time' && !t) throw new Error('Pick the date and time.'); if (!ig && !val('k')) throw new Error('Answer whether it is made for kids. YouTube needs this.');
  const subs = ig ? [] : $$('.subs').map(s => [$('[data-srt]', s).files[0], $('[data-lang]', s).value]).filter(x => x[0]);
  if (subs.some(x => !x[1])) throw new Error('Choose the language of the subtitles.');
  view.sending = true;
  try {
    view.files ??= new Map();  // a file already handed over is not copied twice
    const once = async (kind, file) => { if (!view.files.has(file)) view.files.set(file, await hand(kind, file)); return view.files.get(file); };
    const cover = !ig && $('#h').files[0];
    const send = {channel: val('c'), title: ig ? '' : title, description: $('#d').value, tags: ig ? [] : $('#g').value.split(',').map(x => x.trim()).filter(Boolean), when, at: when === 'time' ? new Date(t).toISOString() : null, kids: ig ? null : val('k') === 'yes', ai: $('#ai').checked, idea: view.idea?.channel === val('c') ? view.idea.id : null,
      video: await once('video', f), thumbnail: cover ? await once('thumbnail', cover) : null, subtitles: []};
    for (const [file, language] of subs) send.subtitles.push({file: await once('subtitle', file), language});
    const p = await api('/api/uploads/check', send);
    const ok = await confirmBox(h`<h2>${ig ? 'Post this Reel?' : 'Upload this?'}</h2><dl><dt>Channel</dt><dd>${p.channel}</dd><dt>${ig ? 'Caption' : 'Title'}</dt><dd style="white-space:pre-wrap">${ig ? p.caption || 'None' : p.title}</dd><dt>When</dt><dd>${p.when === 'now' ? 'Public as soon as it is uploaded' : p.when === 'private' ? 'Stays private' : `Public ${near(new Date(p.at))} at ${hour(new Date(p.at))}`}</dd><dt>Size</dt><dd>${(p.size / 1e6).toFixed(1)} MB</dd></dl>${p.before && h`<p class="e">You already uploaded this exact file to this channel on ${day(new Date(p.before.at))}. Uploading again makes a second copy.</p>`}`, p.before ? 'Upload a second copy' : ig ? p.when === 'now' ? 'Post it' : 'Plan it' : 'Upload');
    if (!ok) return;
    await api('/api/uploads', {...send, again: !!p.before});
    view = {dirty: false, draw: drawUpload}; history.replaceState(null, '', '/upload'); tell(ig && when === 'time' ? 'Planned. Keep Desk open until then.' : 'The upload has started. You can leave this page.'); data = await api('/api/jobs'); drawUpload(); await tick(); scrollTo(0, 0);
  } finally { view.sending = false; }
});

// ---- comments
function drawComments() {
  view.show ??= 'need';
  const rows = data.rows.filter(c => on(c.channel_id) && (view.show === 'need' ? !c.reply && !c.hidden : view.show === 'done' ? c.reply && !c.hidden : c.hidden)), hidden = data.rows.some(c => c.hidden && on(c.channel_id));
  page.innerHTML = h`<section>${head('Comments', about())}<div class="tools">${group('Replies', 'show', [['need', 'Need a reply'], ['done', 'Replied'], ...(hidden ? [['hidden', 'Hidden']] : [])])}</div>
  ${rows.length ? h`<ul>${rows.slice(0, 200).map(c => h`<li class="com" data-area><div><p class="s m"><b style="color:var(--ink)">${c.author}</b>, ${ago(c.at)}</p><p class="said">${c.text}</p>${c.reply && h`<p class="m" style="margin-top:12px;padding-left:20px">You replied: <span style="color:var(--ink)">${c.reply}</span></p>`}
  ${view.writing === c.id ? h`<div data-form style="margin-top:14px;max-width:640px"><label class="lab" for="reply">Reply as ${c.channel}</label><textarea id="reply" rows="3"></textarea><div class="row" style="margin-top:10px"><button class="main" data-act="reply" data-id="${c.id}">Send reply</button><button data-act="write" data-id="">Cancel</button></div></div>`
    : h`<div class="row" style="margin-top:12px">${c.hidden ? h`<button data-act="hide" data-id="${c.id}" data-to="show">Show it again</button>` : h`${!c.reply && h`<button data-act="write" data-id="${c.id}">Reply</button>`}<button data-act="hide" data-id="${c.id}" data-to="hide">Hide from video</button>`}</div>`}<p class="e s" role="alert" data-note style="margin-top:8px"></p></div>
  <div>${c.video ? h`${thumb(c.video)}<div>${link('/videos/' + c.video.id, c.video.title, 'plain')}<div class="m">${dot(c.colour)}${c.channel}</div></div>` : h`<div class="m">${dot(c.colour)}${c.channel}</div>`}</div></li>`)}</ul>` : h`<p>${view.show === 'need' ? 'No comments need a reply.' : 'No comments here yet.'}</p>`}</section>`;
}
ACTS.write = (b, d) => { view.writing = d.id; view.dirty = !!d.id; drawComments(); $('#reply')?.focus(); };
ACTS.reply = (b, d) => doing(b, 'Sending…', async () => { await api(`/api/comments/${d.id}/reply`, {text: $('#reply').value}); view.writing = ''; view.dirty = false; tell('Your reply is sent.'); await show(false); });
ACTS.hide = (b, d) => doing(b, 'Saving…', async () => { await api(`/api/comments/${d.id}/${d.to}`, {}); tell(d.to === 'hide' ? 'Hidden from the video. You can bring it back under Hidden.' : 'It is shown on the video again.'); await show(false); });

// ---- setup
const G = 'https://console.cloud.google.com/', ON = G + 'flows/enableapi?apiid=youtube.googleapis.com,youtubeanalytics.googleapis.com,youtubereporting.googleapis.com';
function drawSetup() {
  view.count ??= 'many'; view.gh ??= '';
  const many = view.count === 'many', host = (view.gh || 'your-name').toLowerCase() + '.github.io', base = `https://${host}/desk-pages/`;
  let k = 0;
  const step = (title, text, url, label, more, extra) => h`<li><span aria-hidden="true">${++k}</span><div class="do"><div><h3>${title}</h3><p style="margin-top:4px">${text}</p>${more}</div>${url && h`<span class="row"><a class="btn" href="${url}" target="_blank" rel="noopener">${label}</a>${extra}</span>`}</div></li>`;
  const name = h`<label class="lab" for="gh" style="margin-top:14px">Your GitHub username</label><input id="gh" type="text" autocomplete="off" spellcheck="false" value="${view.gh}" style="max-width:320px"><p class="s m" style="margin-top:10px">No GitHub account? Skip steps 4 to 6. On Google's Audience page, add your email under Test users. You will need to sign in again every 7 days.</p>`;
  const brand = h`<dl class="brand">${[['Home page', base], ['Privacy policy', base + 'privacy.html'], ['Terms of service', base + 'terms.html'], ['Authorized domain', host]].map(([t, v]) => h`<div><dt>${t}</dt><dd>${v}</dd><button data-act="copy" data-v="${v}" aria-label="Copy ${t.toLowerCase()}">Copy</button></div>`)}</dl>`;
  const file = h`<label class="lab" for="key" style="margin-top:14px">Key file</label><input id="key" type="file" accept=".json">`, turnon = ['Turn on YouTube', 'Pick the project you just made, then press Next and Enable.', ON, 'Open Google'];
  const last = ['Give the file to Desk', 'It is called client_secret, followed by numbers, and is probably in your Downloads folder.', '', '', file];
  page.innerHTML = h`<div><p class="s m" style="margin-bottom:4px">Step 1 of 2</p><h1>Get your free key from Google</h1><p style="margin-top:8px;max-width:62ch">Desk talks to YouTube with a key that belongs to you. It costs nothing and stays on this computer.</p>${app.key && h`<p style="margin-top:8px">Desk already has a key. A new one is used the next time you sign in. ${link('/setup/channels', 'Go to your channels')}</p>`}</div>
  <div><p style="margin-bottom:8px"><b>How many channels will you use?</b></p>${group('How many channels', 'count', [['one', 'One'], ['many', 'More than one']])}<p class="s m" style="margin-top:8px">${many ? 'More steps, done once. It works for every channel you manage.' : 'The short way. If Google shows client_user_mismatch, your channel is a Brand Account, so choose More than one.'}</p></div>
  <ol class="steps">${many ? [step('Make a project', 'Any name works, such as Desk. Press Create.', G + 'projectcreate', 'Open Google'), step(...turnon),
    step('Describe your app', 'Press Get started. Enter Desk as the name, then your email, and choose External when it asks about the audience.', G + 'auth/overview', 'Open Google'),
    step('Make your web pages', 'Google wants a published app to have a home page and a privacy policy. Get the three pages and unzip them. On GitHub, make a public repository called desk-pages, press "uploading an existing file" and drop the three files in. Then open Settings, Pages, choose the main branch and press Save.', 'https://github.com/new?name=desk-pages&visibility=public', 'Open GitHub', name, h`<a class="btn" href="/pages.zip" download>Get the pages</a>`),
    step('Fill in Branding', 'Copy these in, leave the logo empty and press Save.', G + 'auth/branding', 'Open Google', brand),
    step('Publish it', 'Press Publish app and confirm. This removes the 7-day limit. Google may mention verification, which you can skip for your own channels.', G + 'auth/audience', 'Open Google'),
    step('Make the key', 'Press Create client and choose Desktop app. Then press Download JSON. Google shows this only once.', G + 'auth/clients', 'Open Google'), step(...last)]
    : [step('Make the key', 'Use the Google account that owns your channel. Choose Desktop app, agree to the terms and press Continue. Then press Download JSON.', G + 'auth/overview/personal', 'Open Google'), step(...turnon), step(...last)]}</ol>
  <div data-area><p class="e" role="alert" data-note style="margin-bottom:10px"></p><button class="main" data-act="key">Continue</button></div>
  <p class="s m">Only want Instagram? It needs no Google key. ${link('/setup/instagram', 'Connect Instagram')}</p>
  <p class="s m">Used Desk on another computer? ${link('/setup/health', 'Bring back your backup')}</p>`;
  const gh = $('#gh'); if (gh) gh.oninput = () => { view.gh = gh.value.replace(/[^\w-]/g, ''); const at = gh.selectionStart; drawSetup(); const g = $('#gh'); g.focus(); g.setSelectionRange(at, at); };
}
ACTS.copy = async (b, d) => { try { await navigator.clipboard.writeText(d.v); b.textContent = 'Copied'; setTimeout(() => b.textContent = 'Copy', 2000); } catch (e) { tell('Copying did not work. Select the text and copy it.'); } };
ACTS.key = b => doing(b, 'Checking…', async () => {
  const f = $('#key').files[0]; if (!f) throw new Error('Choose the key file first.'); if (f.size > 1e5) throw new Error('That is not a key file. Choose the JSON file you downloaded from Google.');
  await api('/api/key', await f.text()); app.key = true; await go('/setup/channels');
});
function drawChannels() {
  const note = app.signin, bad = note && note.title && !app.channels.some(c => c.title === note.title);
  const row = (c, text, buttons, err) => h`<li><div><b>${c.colour != null && dot(c.colour)}${c.title}</b><span style="display:block" class="${err ? 'e' : 'm'}">${text}</span></div>${buttons}</li>`;
  page.innerHTML = h`<div><p class="s m" style="margin-bottom:4px">Step 2 of 2</p><h1>Add your channels</h1><p style="margin-top:8px;max-width:62ch">Sign in once for each channel. You do this on Google's own page, and Desk never sees your password.</p></div>
  <section data-area><h2>On Google's page</h2><ol style="margin-top:12px;padding-left:22px;max-width:64ch"><li>Pick the channel, not only your email address.</li><li style="margin-top:8px">If Google says it hasn't verified this app, check that it shows Desk and your own email. It is your own app, so press Advanced, then Go to Desk.</li><li style="margin-top:8px">Tick every box, then press Continue.</li></ol><p style="margin-top:20px"><button class="main" data-act="signin">Sign in with Google</button></p><p class="e" role="alert" data-note style="margin-top:10px">${note && !bad && (note.title ? note.title + ': ' : '') + note.text}</p></section>
  <section><h2>Instagram</h2><p class="m" style="margin:4px 0 12px;max-width:62ch">For Business and Creator accounts. It uses a token from your own Meta app instead of Google.</p>${link('/setup/instagram', 'Connect Instagram', 'btn')}</section>
  <section><h2>Your channels</h2>${app.channels.length || bad ? h`<ul class="chan list">${app.channels.map(c => row(c, c.status !== 'ok' ? insta(c) ? 'The token has ended. Give Desk a new one' : 'Google has ended this sign-in. Sign in again within 30 days to keep its numbers' : c.write ? 'Connected' : 'Connected, but only for reading', h`<span class="row">${(c.status !== 'ok' || !c.write) && (insta(c) ? link('/setup/instagram', 'New token', 'btn') : h`<button data-act="signin">Sign in again</button>`)}<button data-act="remove" data-id="${c.id}">Remove</button></span>`, c.status !== 'ok'))}${bad && row(note, note.text, h`<button data-act="signin">Try again</button>`, true)}</ul>` : h`<p class="m" style="margin-top:8px">None yet.</p>`}</section>
  ${app.channels.length > 0 && h`<section><h2>Open Desk in</h2><p class="m" style="margin:4px 0 12px">Used from the next time you open Desk. A separate window needs Chrome or Edge.</p><div class="group" role="group" aria-label="Open Desk in">${[['tab', 'Browser tab'], ['window', 'Separate window']].map(([v, t]) => h`<button data-act="openin" data-v="${v}" aria-pressed="${String(app.open_in === v)}">${t}</button>`)}</div></section>`}
  <section><h2>What you are allowing</h2><ul class="chan list">${[['See your videos and numbers', 'Views, watch time, subscribers and where viewers come from.'], ['Upload and edit videos', 'Only when you press the button, or say yes when your AI tool asks.'], ['Comments and subtitles', 'Google words this as full control, including deleting videos. Desk has no delete button.']].map(([a, b]) => h`<li><div><b>${a}</b><span style="display:block" class="m">${b}</span></div></li>`)}</ul></section>
  <div class="row" style="gap:12px 20px">${app.channels.length > 0 && link('/', 'Open Desk', 'btn main')}${link('/setup', 'Back')}</div>`;
}
const M = 'https://developers.facebook.com/';
function drawInstagram() {
  let k = 0;
  const step = (title, text, url, label) => h`<li><span aria-hidden="true">${++k}</span><div class="do"><div><h3>${title}</h3><p style="margin-top:4px">${text}</p></div>${url && h`<a class="btn" href="${url}" target="_blank" rel="noopener">${label}</a>`}</div></li>`;
  page.innerHTML = h`<div><h1>Connect Instagram</h1><p style="margin-top:8px;max-width:62ch">Desk talks to Instagram through a small Meta app that belongs to you. It costs nothing, and you do not need a Facebook Page. Meta moves its buttons around, so a name may differ a little.</p></div>
  <ol class="steps">${[step('Have a professional account', 'In the Instagram app, open Settings, Account type and tools. It must be a Business or Creator account. Switching is free.'),
    step('Make a business portfolio', 'This is the Meta Business part. Create a portfolio if you have none. Any name works.', 'https://business.facebook.com/', 'Open Meta Business'),
    step('Make your app', 'Press Create app and name it Desk. Choose the use case Manage messaging & content on Instagram, then pick your portfolio. Leave the app in development mode, which is enough for your own account.', M + 'apps/', 'Open Meta'),
    step('Choose what Desk may do', h`In the app, open Use cases, Customize, then the tab API setup with Unified login. Create a configuration, press Edit permissions and make sure these are in it: <b>instagram_basic</b>, <b>instagram_manage_insights</b>, <b>instagram_manage_comments</b> and <b>instagram_content_publish</b>. Desk does not use ads or messages.`),
    step('Invite your account', 'On the same tab, under Generate access tokens, press Add account and invite your Instagram account as a tester. Then accept it on the Instagram website under Website permissions, Apps and websites, Tester invites.', 'https://www.instagram.com/accounts/manage_access/', 'Open Instagram'),
    step('Generate the token', 'Back on that tab, press Generate token, sign in and copy it. Meta shows it only once.')]}</ol>
  <div data-area data-form><label class="lab" for="token">Token</label><input id="token" type="password" autocomplete="off" spellcheck="false" style="max-width:520px"><p class="s m" style="margin-top:8px;max-width:62ch">It works like a password. Desk keeps it in this computer's password store and sends it only to Meta. Do not paste it into a chat.</p><p class="e" role="alert" data-note style="margin:10px 0"></p><div class="row"><button class="main" data-act="instagram">Connect</button>${link('/setup/channels', 'Back')}</div></div>`;
}
ACTS.instagram = b => doing(b, 'Connecting…', async () => {
  const token = $('#token').value.trim(); if (!token) throw new Error('Paste the token first.');
  await api('/api/instagram', {token}); $('#token').value = ''; app = await api('/api/state'); tell('Connected. Desk is fetching your numbers.'); await go('/setup/channels');
});
ACTS.signin = b => doing(b, 'Opening Google…', async () => { location.href = (await api('/api/signin', {})).url; });
ACTS.openin = async (b, d) => {
  try { await api('/api/open-in', {where: d.v}); app.open_in = d.v; drawChannels(); $(`[data-act=openin][data-v=${d.v}]`).focus(); } catch (e) { tell(e.message); }
};
ACTS.remove = async (b, d) => {
  const c = app.channels.find(x => x.id === d.id);
  if (!await confirmBox(h`<h2>Remove ${c.title} from Desk?</h2><p style="margin-top:8px">This deletes its numbers and sign-in from this computer. Its playbook and ideas are kept, in case you connect it again. Nothing on ${site(c)} is touched.${insta(c) && ' To end the token itself, remove your Meta app from the account on Instagram.'}</p>`, 'Remove')) return;
  await doing(b, 'Removing…', async () => { await api(`/api/channels/${d.id}/remove`, {}); app = await api('/api/state'); checkPick(); drawTop(); drawChannels(); });
};

// ---- ideas, research, results and playbook: the work that comes before and after a video
// Some pages are about one channel. With "All channels" they start on the biggest one, and the others are one press away.
const forOne = path => {
  const asked = new URLSearchParams(location.search).get('channel'), some = app.channels.filter(c => on(c.id)).sort((a, b) => (b.views28 || 0) - (a.views28 || 0));
  return `${path}?channel=${encodeURIComponent((chosen() || some.find(c => c.id === asked) || some[0]).id)}`;
};
const oneOf = () => { const some = app.channels.filter(c => on(c.id)); return some.length > 1 && h`<div class="group" role="group" aria-label="Channel" style="margin-bottom:18px">${some.map(c => h`<button data-act="pick" data-v="${c.id}" aria-pressed="${String(c.id === data.channel)}">${dot(c.colour)}${short(c)}${both() && ', ' + site(c)}</button>`)}</div>`; };
// Desk prepares the request. The user gives it to Claude, and Claude saves the answer back into Desk.
const claude = (title, text, ask) => h`<section class="box"><h2>${title}</h2><p class="s m" style="margin-top:4px">${text}</p><p class="code">${ask}</p><div class="row"><button data-act="copy" data-v="${ask}">Copy</button>${!app.demo && h`<a class="s" href="claude-cli://open?q=${encodeURIComponent(ask)}">Open in terminal</a>`}</div><p class="s m" style="margin-top:8px">Paste it into Claude Code on this computer. What it saves appears here.</p></section>`;
const WHO = {you: 'You', claude: 'Claude', desk: 'Desk', suggestion: 'A suggestion you accepted'};
const pastBox = (kind, item) => h`<section data-area><h2>Earlier versions</h2><p class="s m" style="margin-top:4px">Every save is kept, so you can always go back.</p><div id="past" style="margin-top:10px">${view.past ? drawPast(view.past) : h`<button data-act="past" data-kind="${kind}" data-item="${item}">Show versions</button>`}</div><p class="e s" role="alert" data-note></p></section>`;
const drawPast = rows => rows.length ? h`<ul class="list" style="margin-top:0">${rows.map(r => h`<li><details class="past"><summary>${day(new Date(r.at))}, ${hour(new Date(r.at))}<span class="m s">${WHO[r.who] || r.who}${r.now && ', in use now'}</span></summary>
  ${r.changes.length ? r.changes.map(c => h`<p class="s" style="margin:8px 0 4px"><b>${c.name}</b></p><div class="diff">${c.lines.map(([k, t]) => h`<div class="${k === '+' ? 'add' : k === '-' ? 'del' : ''}"><span>${k}</span>${t}</div>`)}</div>`) : h`<p class="s m">Nothing changed.</p>`}${!r.now && h`<button data-act="goback" data-id="${r.id}" style="margin:12px 0 6px">Go back to this version</button>`}</details></li>`)}</ul>` : h`<p class="m">None yet.</p>`;
ACTS.past = (b, d) => doing(b, 'Loading…', async () => { view.past = (await api(`/api/history/${d.kind}/${d.item}`)).rows; $('#past').innerHTML = drawPast(view.past); });
ACTS.goback = async (b, d) => {
  if (view.dirty && !confirm(LEAVE)) return;
  if (data.links?.with.length && !await confirmBox(h`<h2>Go back to this version?</h2><p style="margin-top:8px">Parts you share go back in ${data.links.with.map(c => c.title).join(', ')} too.</p>`, 'Go back')) return;
  await doing(b, 'Going back…', async () => { await api(`/api/history/${d.id}/restore`, {}); view.dirty = false; view.past = null; tell('That version is back. The one before it is kept too.'); await show(false); });
};
const suggestionList = rows => rows.length > 0 && h`<section data-area><h2>${plural(rows.length, 'suggestion')} for your playbook</h2><p class="s m" style="margin-top:4px">Nothing changes until you accept.</p><ul class="list">${rows.map(s => h`<li><p class="s m">${s.name}, suggested by ${WHO[s.who] || s.who}</p>${s.instead && h`<p class="m" style="text-decoration:line-through;white-space:pre-wrap">${s.instead}</p>`}<p style="white-space:pre-wrap;font-weight:600">${s.text}</p><p style="margin-top:6px;white-space:pre-wrap">${s.why}</p>
  ${s.videos.length > 0 && h`<p class="s" style="margin-top:6px">Seen in ${s.videos.map((v, i) => h`${i > 0 && ', '}${link('/videos/' + v.id, v.title)}`)}</p>`}<div class="row" style="margin-top:12px"><button class="main" data-act="settle" data-id="${s.id}" data-to="accept">${s.shared.length ? 'Accept for ' + (s.shared.length > 1 ? 'all' : 'both') : 'Accept'}</button>${s.shared.length > 0 && h`<button data-act="settle" data-id="${s.id}" data-to="here">Accept only here</button>`}<button data-act="settle" data-id="${s.id}" data-to="dismiss">Dismiss</button></div>${s.shared.length > 0 && h`<p class="s m" style="margin-top:8px">This part is shared with ${s.shared.join(', ')}.</p>`}</li>`)}</ul><p class="e s" role="alert" data-note></p></section>`;
ACTS.settle = async (b, d) => {
  if (view.dirty && !confirm(LEAVE)) return;
  await doing(b, 'Saving…', async () => { await api(`/api/suggestions/${d.id}/${d.to}`, {}); view.dirty = false; view.past = null; tell(d.to === 'dismiss' ? 'Dismissed.' : 'Added to your playbook.'); await tick(); await show(false); });
};

// ---- ideas
function drawIdeas() {
  const rows = data.rows.filter(i => on(i.channel)), put = data.dropped.filter(i => on(i.channel)), many = app.channels.filter(c => on(c.id)), name = id => app.channels.find(c => c.id === id);
  const card = i => { const c = name(i.channel) || {}; return h`<li><a class="plain" href="/ideas/${i.id}">${i.title}</a><div class="s m">${dot(c.colour)}${c.title}</div>${i.result && h`<div class="s">${i.result.says}, ${times(i.result.times)} usual after ${i.result.window}</div>`}${i.stage === 'idea' && i.script && h`<div class="s">Has a script</div>`}</li>`; };
  view.work = true;
  const typed = [$('#it')?.value, $('#ic')?.value];
  page.innerHTML = h`<section>${head('Ideas', about())}<form class="row" data-area data-form style="align-items:flex-end;margin-bottom:24px"><div style="flex:3 1 260px"><label class="lab" for="it">New idea</label><input id="it" type="text" maxlength="200"></div>${many.length > 1 && h`<div style="flex:1 1 180px"><label class="lab" for="ic">Channel</label><select id="ic">${option('', 'Choose')}${many.map(c => option(c.id, c.title))}</select></div>`}<button data-act="addidea">Add</button><p class="e s" role="alert" data-note style="flex-basis:100%"></p></form>
  ${rows.length ? h`<div class="scroll"><div class="board">${data.stages.map(s => { const mine = rows.filter(i => i.stage === s.key); return h`<div><h2>${s.name} <span class="m">${mine.length}</span></h2><ul>${mine.slice(0, s.key === 'learned' ? 20 : 100).map(card)}</ul></div>`; })}</div></div>` : h`<p class="wide">No ideas here yet. Add your own, save one from ${link('/research', 'Research')}, or ask Claude for some. Each idea then moves from script to finished video to what you learned from it.</p>`}</section>
  ${chosen() && claude('Ask Claude for ideas', 'It reads your playbook, your results, your comments and what works for others.', data.ask[pick])}
  ${put.length > 0 && h`<details><summary>Put away (${put.length})</summary><ul class="list">${put.map(i => h`<li><a class="plain" href="/ideas/${i.id}">${i.title}</a></li>`)}</ul></details>`}`;
  $('form').onsubmit = e => { e.preventDefault(); ACTS.addidea($('[data-act=addidea]')); };
  if (view.dirty) { $('#it').value = typed[0] || ''; if ($('#ic')) $('#ic').value = typed[1] || ''; }
}
ACTS.addidea = b => doing(b, 'Adding…', async () => {
  const channel = $('#ic') ? $('#ic').value : app.channels.find(c => on(c.id)).id, title = $('#it').value.trim();
  if (!title) throw new Error('Write the idea first.'); if (!channel) throw new Error('Choose the channel.');
  const {id} = await api('/api/ideas', {channel, title}); view.dirty = false; await go('/ideas/' + id);
});
function drawIdea() {
  const i = data, ig = i.site === 'instagram', own = [['it', 'title'], ['in', 'note'], ['il', 'link'], ['is', 'script'], ['ic', 'caption']], words = (i.script || '').split(/\s+/).filter(Boolean).length;
  view.work = true;
  const seen = i.video && !i.videos.some(v => v.id === i.video) ? [{id: i.video, title: 'The video it became'}] : [];
  page.innerHTML = h`<p class="crumb">${link('/ideas', 'All ideas')}${i.stage !== 'dropped' && !i.video && h`<a class="btn main" href="/upload?idea=${i.id}">Upload this</a>`}</p><div><p class="s m">${dot(i.colour)}${i.title_of}</p><h1>${i.title}</h1></div>
  ${i.stage === 'dropped' && h`<div class="row" data-area><p>You put this idea away.</p><button data-act="stage" data-to="idea">Bring it back</button><p class="e s" role="alert" data-note></p></div>`}
  <div class="cols"><section class="f" data-area data-form><div class="form" style="margin-top:0"><div><label class="lab" for="it">Title</label><input id="it" type="text" maxlength="200" value="${i.title}"></div>
  <div><label class="lab" for="in">Notes</label><textarea id="in" rows="3">${i.note}</textarea></div>
  <div><label class="lab" for="is">Script</label><textarea id="is" rows="18">${i.script}</textarea><p class="s m" id="count" style="margin-top:6px">${plural(words, 'word')}</p></div>
  <div><label class="lab" for="ic">${ig ? 'Caption' : 'Description'}</label><textarea id="ic" rows="6">${i.caption}</textarea></div>
  <div><label class="lab" for="il">Link to the video that gave you the idea</label><input id="il" type="text" value="${i.link}">${i.link && h`<p class="s" style="margin-top:6px"><a href="${i.link}" target="_blank" rel="noopener">Open it</a></p>`}</div>
  <p class="e" role="alert" data-note></p><div class="row"><button class="main" data-act="saveidea">Save</button>${i.stage !== 'dropped' && h`<button data-act="stage" data-to="dropped">Put away</button>`}</div></div></section>
  <div class="stack">${i.result && h`<section class="box"><h2>${i.result.says}</h2><p style="margin-top:4px">${times(i.result.times)} your usual reach after ${i.result.window}. ${i.result.next}</p><p class="s" style="margin-top:8px">${link('/videos/' + i.video, 'Open the video')}</p></section>`}
  ${i.stage !== 'dropped' && !i.video && claude(i.script ? 'Improve the script with Claude' : 'Write the script with Claude', i.playbook ? 'It follows your playbook. It shows you two openings first, then writes the rest.' : 'This channel has no playbook yet, so the script will sound general. Make the playbook first.', i.ask)}
  ${i.stage !== 'dropped' && h`<section data-area><h2>How far it is</h2><div class="form"><div><label class="lab" for="st">Stage</label><select id="st">${i.stages.map(s => option(s.key, s.name, s.key === i.stage))}</select></div><div><label class="lab" for="vi">The video it became</label><select id="vi">${option('', 'None yet')}${[...seen, ...i.videos].map(v => option(v.id, v.title, v.id === i.video))}</select><p class="s m" style="margin-top:6px">Filled in by itself when you upload from here. Desk then checks the results after 48 hours and 7 days.</p></div></div><p class="e s" role="alert" data-note></p></section>`}
  ${pastBox('idea', i.id)}</div></div>`;
  $('#is').oninput = e => $('#count').textContent = plural(e.target.value.split(/\s+/).filter(Boolean).length, 'word');
  const at = (el, k) => { if (el) el.onchange = () => saveIdea({...typed(), [k]: el.value}).catch(e => { tell(e.message); el.value = i[k] || ''; }); };
  const typed = () => Object.fromEntries(own.map(([id, k]) => [k, $('#' + id).value]).filter(([k, v]) => v !== (i[k] || '')));
  at($('#st'), 'stage'); at($('#vi'), 'video'); view.typed = typed;
}
async function saveIdea(fields) { await api('/api/ideas/' + data.id, {fields, version: data.version}); view.dirty = false; view.past = null; tell('Saved.'); await show(false); }
ACTS.saveidea = b => doing(b, 'Saving…', () => saveIdea(view.typed()));
ACTS.stage = (b, d) => doing(b, 'Saving…', () => saveIdea({...view.typed(), stage: d.to}));

// ---- research
function drawResearch() {
  const d = data, r = d.rules, kept = [$('#who')?.value, $('#topic')?.value], topics = (r.topics || '').split(',').map(t => t.trim()).filter(Boolean);
  const find = v => h`<li class="find"><div>${thumb(v)}<div><a class="plain two" href="${v.link}" target="_blank" rel="noopener">${v.title}</a><p class="s m">${v.creator}${v.subs != null && `, ${n(v.subs)} ${v.site === 'instagram' ? 'followers' : 'subscribers'}`}. ${ago(v.published)}${v.seconds ? ', ' + clock(v.seconds) : ''}${v.via && `. Found by searching “${v.via}”`}</p></div></div>
  <div class="nums"><div><b>${times(v.times)}</b><span class="s m">their usual${!v.sure && ', rough'}</span></div><div><b>${n(v.views)}</b><span class="s m">views, usual ${n(v.usual)}</span></div></div><div class="row">${v.state === 'saved' ? h`<span class="s m">Saved as an idea</span>` : h`<button data-act="find" data-v="${v.video}" data-to="save">Save as idea</button>`}<button class="link" data-act="find" data-v="${v.video}" data-to="hide">Hide</button></div></li>`;
  page.innerHTML = h`<section>${head('Research')}${oneOf()}<p class="wide">Videos that did far better than their own creator usually does. That points to a strong subject or opening, not only to a big channel.</p><p class="s m" style="margin-top:6px">Showing ${times(r.times)} or more, from the last ${plural(r.days, 'day')}. ${link('/playbook', 'Change this in the playbook')}</p></section>
  <div class="cols"><section data-area><h2>What is working</h2><p class="e s" role="alert" data-note></p>${d.rows.length ? h`<ul class="list">${d.rows.map(find)}</ul>` : h`<p class="m" style="margin-top:8px">${d.rivals.length ? d.checked ? 'Nothing beat the limit right now. Follow more channels, or lower the limit in the playbook.' : 'Not checked yet.' : 'Follow a few channels on your subject to begin. Small ones that grow fast teach more than famous ones.'}</p>`}
  <p class="s m" style="margin-top:16px;max-width:70ch">“Their usual” is the middle of a creator's other recent videos of the same kind. It is Desk's own estimate and does not come from YouTube or Instagram. Numbers of other channels are deleted after 30 days.</p></section>
  <div class="stack"><section data-area data-form><h2>Channels you follow here</h2><form id="follow" style="margin-top:10px"><label class="lab" for="who">@handle or link</label><div class="row" style="flex-wrap:nowrap"><input id="who" type="text" autocomplete="off" spellcheck="false"><button data-act="follow">Follow</button></div></form><p class="e s" role="alert" data-note style="margin-top:8px"></p>
  ${d.rivals.length > 0 && h`<ul class="list">${d.rivals.map(x => h`<li class="row" style="justify-content:space-between;flex-wrap:nowrap"><div style="min-width:0"><span class="cut" title="${x.title}">${x.title}</span><span class="s m">${x.site === 'instagram' ? 'Instagram' : 'YouTube'}${x.subs != null && ', ' + n(x.subs)}</span>${x.note && h`<div class="s ${x.note.startsWith('Too few') ? 'm' : 'e'}">${x.note}</div>`}</div><button class="link" data-act="unfollow" data-id="${x.id}" aria-label="Stop following ${x.title}">Remove</button></li>`)}</ul><div class="row" style="margin-top:14px"><button data-act="checkrivals">Check now</button><span class="s m">${d.checked ? 'Checked ' + ago(d.checked).toLowerCase() : 'Desk also checks once a day'}</span></div>`}</section>
  ${d.can_search && h`<section data-area data-form><h2>Search a topic</h2><form id="search" style="margin-top:10px"><label class="lab" for="topic">Topic on YouTube</label><div class="row" style="flex-wrap:nowrap"><input id="topic" type="text" maxlength="100"><button data-act="search">Search</button></div></form>${topics.length > 0 && h`<p class="s" style="margin-top:8px">${topics.map(t => h`<button class="link" data-act="topic" data-v="${t}" style="margin-right:12px">${t}</button>`)}</p>`}<p class="s m" style="margin-top:8px">YouTube allows about 100 searches a day.</p><p class="e s" role="alert" data-note></p></section>`}
  ${claude('Turn this into ideas', 'Claude looks for what the good ones share and fits it to your playbook.', d.ask)}</div></div>`;
  $('#follow').onsubmit = e => { e.preventDefault(); ACTS.follow($('[data-act=follow]')); };
  if ($('#search')) $('#search').onsubmit = e => { e.preventDefault(); ACTS.search($('[data-act=search]')); };
  if (view.dirty) { $('#who').value = kept[0] || ''; if ($('#topic')) $('#topic').value = kept[1] || ''; }
}
const working = async f => { view.busy = true; try { return await f(); } finally { view.busy = false; } };
ACTS.follow = b => doing(b, 'Looking…', () => working(async () => { const who = $('#who').value.trim(); if (!who) throw new Error('Write a @handle or paste a link.'); await api('/api/rivals', {channel: data.channel, who}); $('#who').value = ''; view.dirty = false; tell('Followed. Press Check now when your list is ready.'); await show(false); $('#who')?.focus(); }));
ACTS.unfollow = (b, d) => doing(b, 'Removing…', async () => { await api(`/api/rivals/${d.id}/remove`, {}); await show(false); });
ACTS.checkrivals = b => doing(b, 'Checking…', () => working(async () => { try { const {found} = await api('/api/research/check', {channel: data.channel}); tell(found ? `${plural(found, 'video')} did better than usual.` : 'Nothing beat the limit right now.'); } finally { await show(false); } }));
ACTS.search = b => doing(b, 'Searching…', () => working(async () => { const words = $('#topic').value; const r = await api('/api/research/search', {channel: data.channel, words}); view.dirty = false; tell(`Looked at ${plural(r.creators, 'creator')}. ${plural(r.found, 'video')} did better than usual.`); await show(false); }));
ACTS.topic = (b, d) => { $('#topic').value = d.v; ACTS.search($('[data-act=search]')); };
ACTS.find = (b, d) => doing(b, 'Saving…', async () => { await api('/api/finds/' + d.to, {channel: data.channel, video: d.v}); tell(d.to === 'save' ? 'Saved on your Ideas page.' : 'Hidden.'); await show(false); });

// ---- results
function drawResults() {
  const level = (p, f) => p ? h`${f(p.value)}<div class="s m">${p.level === 'strong' ? 'strong' : p.level === 'weak' ? 'weak' : p.usual != null ? 'usual' : ''}</div>` : '–', share = x => one(x) + '%';
  const rows = data.rows, calm = rows.filter(v => v.verdict === 'usual'), loud = rows.filter(v => v.verdict !== 'usual');
  view.all ??= '';
  const row = v => h`<li>${thumb(v)}<div><a class="plain" href="/videos/${v.id}">${v.title}</a><p class="s m">${dot(v.colour)}${v.channel}, after ${v.window}</p></div><div><b>${v.says}</b><p class="m">${v.next}</p></div><strong>${times(v.times)}<span class="s m">your usual</span></strong></li>`;
  page.innerHTML = h`<section>${head('Results', about())}<p class="wide">Each video is checked after 48 hours and again after 7 days, against your own usual. For Shorts, people who swiped past at once are not counted.</p></section>
  ${suggestionList(data.suggestions)}
  <section>${!rows.length ? h`<p class="m" style="margin-top:8px">Nothing to compare yet. Desk needs at least 3 other videos of the same kind, and its numbers at the same age.</p>` : h`<div class="tools"><h2>Checked</h2><span class="gap"></span>${group('Show as', 'all', [['', 'What to do'], ['1', 'All numbers']])}</div>${view.all ? h`<table class="vids" style="margin-top:10px"><thead><tr><th scope="col">Video</th><th scope="col">What it says</th><th scope="col" class="n">Reach</th><th scope="col" class="n x2">Opening</th><th scope="col" class="n x3">Middle</th><th scope="col" class="n x1">Followers per 1,000</th></tr></thead><tbody>${rows.map(v => h`<tr data-go="/videos/${v.id}"><th scope="row"><div class="vid">${thumb(v)}<div><a class="plain cut" href="/videos/${v.id}" title="${v.title}">${v.title}</a><div class="s m cut">${dot(v.colour)}${v.channel}, after ${v.window}</div></div></div></th><td class="says"><b>${v.says}</b><div class="s m">${v.next}</div></td><td class="n">${times(v.times)}</td><td class="n x2">${level(v.hook, v.format === 'L' ? share : pct)}</td><td class="n x3">${level(v.middle, v.format === 'R' ? secs : pct)}</td><td class="n x1">${level(v.fans, one)}</td></tr>`)}</tbody></table>
  <dl class="terms" style="margin-top:24px">${[['Reach', 'Views at that age next to your usual video. 2× means twice as many.'], ['Opening', 'How many stayed past the first moment. For long videos, how many clicked.'], ['Middle', 'How much of the video people watched. For Reels, how many seconds.'], ['Strong or weak', 'At least a tenth above or below your own usual.']].map(([a, b]) => h`<div><dt>${a}</dt><dd>${b}</dd></div>`)}</dl>` : h`${loud.length ? h`<ul class="says-list">${loud.map(row)}</ul>` : h`<p class="m">Nothing stands out yet.</p>`}${calm.length > 0 && h`<details style="margin-top:20px"><summary>${plural(calm.length, 'video')} did about as usual</summary><ul class="says-list">${calm.map(row)}</ul></details>`}`}`}</section>
  ${data.waiting.length > 0 && h`<section><h2>Waiting for their first check</h2><ul class="list">${data.waiting.map(v => { const t = new Date(v.ready); return h`<li><a class="plain" href="/videos/${v.id}">${v.title}</a><div class="s m">${dot(v.colour)}${v.channel}, ${t > new Date() ? 'about ' + near(t).replace(/^To/, 'to') : 'when the numbers are complete'}</div></li>`; })}</ul></section>`}
  ${data.ask ? claude('Ask Claude what to learn', 'It compares your strong and weak videos and suggests changes to your playbook.', data.ask) : h`<p class="m">Choose one channel to ask Claude what to learn from it.</p>`}`;
}

// ---- playbook
// Every part has a switch: shared with the linked channel, or only here.
const mates = ids => { const own = app.channels.find(c => c.id === data.channel); return ids.map(id => { const c = data.links.with.find(x => x.id === id); return ids.length === 1 && c.site !== own?.site ? site(c) : c.title; }).join(', '); };
const partSwitch = k => { const l = data.links, name = (data.fields.find(f => f.key === k) || {}).name || 'this part'; if (!l.with.length || !l.parts.includes(k)) return ''; const ids = l.shared[k];
  return h`<span class="share s" id="sw-${k}">${ids.length ? h`<b>Shared with ${mates(ids)}</b><button type="button" class="link" data-act="part" data-k="${k}" data-to="own" aria-label="Make ${name} different here">Make different here</button>` : h`<span class="m">Only here</span><button type="button" class="link" data-act="part" data-k="${k}" data-to="share" aria-label="Share ${name}">Share</button>`}</span>`; };
const partLabel = (k, name) => h`<div class="part"><label class="lab" for="p-${k}">${name}</label>${partSwitch(k)}</div>`;
const linkBox = l => l.with.length ? h`<section data-area><h2>Linked with ${mates(l.with.map(c => c.id))}</h2><p class="s m" style="margin-top:4px">A shared part changes in both when you save. Each part has its own switch.</p><button data-act="unlink" style="margin-top:10px">Unlink</button><p class="e s" role="alert" data-note></p></section>`
  : l.can.length > 0 && h`<section data-area><h2>Same brand somewhere else?</h2><p class="s m" style="margin-top:4px">${l.can.some(c => c.alike) ? 'These look like the same brand. ' : ''}Link them, and choose for each part if it is shared or only here. Nothing you wrote is overwritten.</p><div class="row" style="margin-top:10px"><select id="mate" aria-label="Channel to link" style="flex:1 1 160px;width:auto;min-width:0">${[...l.can].sort((a, b) => b.alike - a.alike).map(c => option(c.id, c.title))}</select><button data-act="link">Link</button></div><p class="e s" role="alert" data-note></p></section>`;
ACTS.link = async b => { if (view.dirty && !confirm(LEAVE)) return; await doing(b, 'Linking…', async () => { await api(`/api/playbook/${data.channel}/link`, {to: $('#mate').value}); view.dirty = false; view.past = null; tell('Linked. Every part now shows if it is shared.'); await show(false); }); };
ACTS.unlink = async b => { if (view.dirty && !confirm(LEAVE)) return; if (await confirmBox(h`<h2>Unlink these playbooks?</h2><p style="margin-top:8px">Both keep the text they have now. After that, each one changes alone.</p>`, 'Unlink')) await doing(b, 'Unlinking…', async () => { await api(`/api/playbook/${data.channel}/unlink`, {}); view.dirty = false; await show(false); }); };
// Only the switch is redrawn, so text that is not saved yet stays as it is.
ACTS.part = async (b, d) => {
  const k = d.k, l = data.links, el = $('#p-' + k), share = d.to === 'share', send = {part: k, shared: share};
  if (share) {
    const mine = String(el.value).trim(), theirs = String(l.theirs[k] ?? '');
    send.text = mine || theirs; send.version = data.version;
    if (mine && theirs && mine !== theirs) {
      const choice = (v, t, x, first) => h`<label class="pick" style="align-items:flex-start;margin-top:12px"><input type="radio" name="text" value="${v}"${first ? new Html(' checked') : ''}><span><b>${t}</b><span class="pre">${x}</span></span></label>`;
      if (!await confirmBox(h`<h2>Which text should they share?</h2><p class="s m" style="margin-top:4px">The other one stays in the earlier versions.</p>${choice('mine', 'The one here', mine, true)}${choice('theirs', 'From ' + l.with[0].title, theirs)}`, 'Share this one')) return;
      if ($('#ask [name=text]:checked').value === 'theirs') send.text = theirs;
    }
  }
  try {
    const got = await api(`/api/playbook/${data.channel}/part`, send), now = (await api('/api/playbook?channel=' + encodeURIComponent(data.channel)));
    data.links = now.links;
    if (share) { data.version = got.version; data.playbook[k] = now.playbook[k]; el.value = now.playbook[k]; view.past = null; }
    $('#sw-' + k).outerHTML = partSwitch(k); $(`#sw-${k} button`).focus();
    tell(share ? 'Shared. Both have the same text now.' : 'Only here now. Change it and save, and the other one stays as it is.');
  } catch (e) { tell(e.message); }
};
function drawPlaybook() {
  const d = data, p = d.playbook, rules = ['goal', 'times', 'days', 'formats', 'topics'], tall = {structure: 9, lessons: 6, voice: 5, hooks: 4}; view.work = true;
  page.innerHTML = h`<section>${head('Playbook')}${oneOf()}<p class="wide">How this channel makes videos. Claude follows it for every idea and script, and it improves as results come in.</p></section>
  ${suggestionList(d.suggestions)}
  ${d.empty && h`<section data-area><h2>It is empty. How do you want to start?</h2><p class="wide m" style="margin-top:4px">The best start is to let Claude draft it from your own videos, with the request on this page. You can also start from a plain outline${d.others.length > 0 && ', or from another channel'}.</p><div class="row" style="margin-top:14px"><button data-act="basics">Fill in a plain outline</button>${d.others.length > 0 && h`<select id="from" aria-label="Copy from" style="width:auto">${d.others.map(o => option(o.id, o.title))}</select><button data-act="copybook">Copy this one</button>`}</div><p class="e s" role="alert" data-note></p></section>`}
  <div class="cols"><section class="f" data-area data-form><div class="form" style="margin-top:0">${d.fields.map(f => h`<div>${partLabel(f.key, f.name)}<p class="s m"style="margin-bottom:6px">${f.help}</p><textarea id="p-${f.key}" rows="${tall[f.key] || 3}">${p[f.key]}</textarea></div>`)}
  <div>${partLabel('goal', 'What matters most')}<select id="p-goal">${option('reach', 'Views and reach', p.goal === 'reach')}${option('followers', 'New followers', p.goal === 'followers')}</select></div>
  <h2 style="margin-top:12px">For research</h2><div class="subs" style="margin-top:0"><div style="flex:1 1 200px">${partLabel('times', 'Show videos with at least this many times the usual')}<input id="p-times" type="number" min="1.2" max="100" step="0.1" value="${p.times}"></div><div style="flex:1 1 200px">${partLabel('days', 'From the last how many days')}<input id="p-days" type="number" min="1" max="365" value="${p.days}"></div></div>
  ${d.site === 'youtube' && h`<div><label class="lab" for="p-formats">Kind of video</label><select id="p-formats">${option('S', 'Shorts', p.formats === 'S')}${option('L', 'Long videos', p.formats === 'L')}${option('SL', 'Both', p.formats === 'SL')}</select></div>`}
  <div>${partLabel('topics', 'Topics to search')}<input id="p-topics" type="text" maxlength="500" value="${p.topics}"><p class="s m" style="margin-top:6px">Separate with commas</p></div>
  <p class="e" role="alert" data-note></p><div class="row bar"><button class="main" data-act="savebook">Save playbook</button></div></div></section>
  <div class="stack">${linkBox(d.links)}${claude(d.empty ? 'Draft it with Claude' : 'Improve it with Claude', 'It reads your best and newest videos, and shows you the result before it saves.', d.ask)}${!d.empty && claude('Learn from results', 'It compares your strong and weak videos and suggests changes.', d.lessons)}
  ${pastBox('playbook', d.channel)}</div></div>`;
  view.typed = () => Object.fromEntries([...d.fields.map(f => f.key), ...rules].filter(k => $('#p-' + k) && $('#p-' + k).value !== String(p[k])).map(k => [k, $('#p-' + k).value]));
}
ACTS.savebook = b => doing(b, 'Saving…', async () => { const fields = view.typed(), ids = [...new Set(Object.keys(fields).flatMap(k => data.links.shared[k] || []))]; await api('/api/playbook/' + data.channel, {fields, version: data.version}); view.dirty = false; view.past = null; tell(ids.length ? `Saved here and in ${mates(ids)}.` : 'Saved.'); await show(false); });
ACTS.basics = () => { for (const [k, t] of Object.entries(data.basics)) if (!$('#p-' + k).value) $('#p-' + k).value = t; view.dirty = true; tell('Filled in. Change what does not fit, then save.'); $('#p-niche').focus(); };
ACTS.copybook = b => doing(b, 'Copying…', async () => { if (view.dirty && !confirm(LEAVE)) return; await api(`/api/playbook/${data.channel}/copy`, {from: $('#from').value}); view.dirty = false; view.past = null; tell('Copied. Change what is different here.'); await show(false); });

// ---- backup and health
function drawHealth() {
  const d = data, b = d.backup, t = b.last && new Date(b.last), bad = d.checks.filter(c => !c.ok), good = d.checks.filter(c => c.ok), typed = [$('#rn')?.value, $('#gt')?.value];
  const row = c => h`<li><div><b class="${c.ok ? '' : 'e'}">${c.name}</b><span style="display:block" class="m">${c.text}</span></div>${c.go && link(c.go, 'Open', 'btn')}${c.name === 'Claude' && !c.ok && h`<button data-act="skill">${d.skill === 'missing' ? 'Add it' : 'Renew'}</button>`}${c.name === 'Version' && !c.ok && h`<button data-act="update">Update Desk</button>`}</li>`;
  const token = h`<div><label class="lab" for="gt">GitHub token</label><input id="gt" type="password" autocomplete="off" spellcheck="false"><p class="s m" style="margin-top:6px">It works like a password. Desk keeps it in this computer's password store and sends it only to GitHub.</p></div>`;
  page.innerHTML = h`<div><h1>Backup and health</h1><p class="s m">${bad.length ? plural(bad.length, 'thing') + ' to look at' : 'Everything works'}</p></div>
  <section data-area data-form><h2>Backup on GitHub</h2><p class="wide" style="margin-top:4px">One file a day with everything in Desk: playbooks, ideas, scripts, numbers and comments. It goes to a private repository in your own GitHub account, and the last 30 days are kept. Your sign-ins are never in it.</p>
  ${b.on ? h`<dl class="stats">${[['Last backup', t ? `${near(t)}, ${hour(t)}` : 'None yet'], ['Repository', b.name]].map(([a, x]) => h`<div><dt>${a}</dt><dd><b>${x}</b></dd></div>`)}</dl>${b.problem && h`<p class="e" style="margin-top:12px">${b.problem}</p>`}<div class="row" style="margin-top:18px"><button class="main" data-act="backup">Back up now</button><button data-act="days">Bring back a day</button><a class="btn" href="${b.page}" target="_blank" rel="noopener">Open on GitHub</a><button data-act="backupoff">Turn off</button></div>
    ${view.days && h`<ul class="chan list">${view.days.length ? view.days.map(f => h`<li><div>${wday(plain(f.day))}</div><span class="s m">${f.size < 1e6 ? Math.ceil(f.size / 1e3) + ' KB' : (f.size / 1e6).toFixed(1) + ' MB'}</span><button data-act="bring" data-v="${f.day}">Bring back</button></li>`) : h`<li class="m">There is no backup yet.</li>`}</ul>`}`
    : h`<div class="form" style="max-width:520px">${!b.gh && h`<ol style="padding-left:22px;list-style:decimal"><li><a href="https://github.com/settings/tokens/new?scopes=repo&description=Desk%20backup" target="_blank" rel="noopener">Make a token on GitHub</a>. The right box is ticked already. Choose how long it lasts, then press Generate token.</li><li style="margin-top:8px">Copy it and paste it here.</li></ol>${token}`}<div><label class="lab" for="rn">Repository name</label><input id="rn" type="text" value="desk-backup" spellcheck="false" autocomplete="off"><p class="s m" style="margin-top:6px">Desk makes it for you as private. To use your backup from another computer, give the name it has there.</p></div>${b.gh && h`<p class="s m">Desk uses the GitHub sign-in that is already on this computer.</p>`}</div><button class="main" data-act="backupon" style="margin-top:16px">Turn on backup</button>`}
  ${b.before && h`<p style="margin-top:16px">A backup was brought back here. <button class="link" data-act="bring" data-v="before">Undo that</button></p>`}<p class="e" role="alert" data-note style="margin-top:10px"></p></section>
  <section data-area><h2>Health</h2><ul class="chan list">${[...bad, ...good].map(row)}</ul><p class="e" role="alert" data-note></p></section>
  <div>${app.channels.length ? link('/', 'Back to Desk') : link('/setup', 'Back to setup')}</div>`;
  if (view.dirty) { if ($('#rn') && typed[0]) $('#rn').value = typed[0]; if ($('#gt') && typed[1]) $('#gt').value = typed[1]; }
}
ACTS.backupon = b => doing(b, 'Connecting…', async () => {
  const token = $('#gt')?.value.trim(); if ($('#gt') && !token) throw new Error('Paste the token first.');
  const {old} = await api('/api/backup/on', {token: token || '', name: $('#rn').value.trim()}); view.dirty = false;
  if (old) { view.days = (await api('/api/backup/days')).rows; tell('Found your earlier backups. Bring one back, or press Back up now to go on from here.'); }
  else { await api('/api/backup/now', {}); tell('Backup is on, and the first one is saved.'); }
  await tick(); await show(false);
});
ACTS.backup = b => doing(b, 'Saving…', async () => { try { await api('/api/backup/now', {}); view.days = null; tell('Saved on GitHub.'); await tick(); } finally { const note = $('[data-note]')?.textContent; await show(false); if (note) tell(note); } });
ACTS.days = b => doing(b, 'Looking…', async () => { if (app.demo) throw new Error(app.demo); view.days = (await api('/api/backup/days')).rows; drawHealth(); });
ACTS.backupoff = async b => { if (await confirmBox(h`<h2>Turn off backup?</h2><p style="margin-top:8px">Desk stops saving copies. The ones on GitHub stay there.</p>`, 'Turn off')) await doing(b, 'Saving…', async () => { await api('/api/backup/off', {}); view.days = null; await tick(); await show(false); }); };
ACTS.bring = async (b, d) => {
  const undo = d.v === 'before';
  if (!await confirmBox(h`<h2>${undo ? 'Undo bringing back the backup?' : `Bring back ${wday(plain(d.v))}?`}</h2><p style="margin-top:8px">${undo ? 'Desk goes back to how it was before that.' : 'Everything in Desk on this computer is replaced by that day.'} What is here now is kept once, so you can undo this. Nothing on YouTube or Instagram changes.</p>`, undo ? 'Undo' : 'Bring it back')) return;
  await doing(b, 'Bringing back…', async () => { await api('/api/backup/restore', {day: d.v}); view.days = null; await tick(); tell(app.channels.some(c => c.status !== 'ok') ? 'Done. Sign in again to the channels marked below.' : 'Done.'); await show(false); });
};
ACTS.skill = b => doing(b, 'Saving…', async () => { await api('/api/skill', {}); tell('Claude knows this Desk now.'); await show(false); });
ACTS.update = b => doing(b, 'Updating…', async () => { await api('/api/update', {}); page.innerHTML = h`<h1>Desk is updated</h1><p>Close this page and open Desk again from its icon.</p>`; clearTimeout(tick.t); });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', drawTop);
tick(true);
