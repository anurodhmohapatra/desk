'use strict';
// ---- small helpers. h`` escapes everything put into it, so text from YouTube can never become code.
class Html { constructor(s) { this.s = s; } toString() { return this.s; } }
const esc = v => v instanceof Html ? v.s : Array.isArray(v) ? v.map(esc).join('') : v == null || v === false ? ''
  : String(v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const h = (parts, ...values) => new Html(parts.reduce((out, p, i) => out + p + (i < values.length ? esc(values[i]) : ''), ''));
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
const TABS = [['/', 'Overview'], ['/schedule', 'Schedule'], ['/videos', 'Videos'], ['/comments', 'Comments']];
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
const UPLOAD = link('/upload', 'Upload', 'btn main');
async function choose(v) {
  if (view.sending && !confirm('The file is still being prepared. Leave and stop it?')) return drawTop(true);
  pick = v; try { localStorage.setItem('pick', v); } catch (e) {}
  const path = location.pathname;
  if (['/', '/schedule', '/videos', '/comments'].includes(path)) { Object.assign(view, {dirty: false, open: '', writing: ''}); await show(false); scrollTo(0, 0); }
  else await go(path.startsWith('/videos/') ? '/videos' : '/');
}
function channelList() {
  if (app.channels.length < 2) return '';
  const views = cs => cs.some(c => c.views28 != null) ? n(cs.reduce((a, c) => a + (c.views28 || 0), 0)) : '';
  const item = (v, name, cs, c) => h`<button class="it ${c && both() ? 'in' : ''}" data-act="pick" data-v="${v}" aria-pressed="${String(pick === v)}"><span class="cut" title="${name}">${c && dot(c.colour)}${name}</span><span class="m">${views(cs)}</span></button>`;
  const of = k => app.channels.filter(c => c.site === k).sort((a, b) => (b.views28 || 0) - (a.views28 || 0));
  return h`<div class="chs" role="group" aria-label="Channels"><p class="it s m"><span>Channels</span><span>28-day views</span></p>${item('', 'All channels', app.channels)}
    ${SITES.map(([k, t]) => of(k).length > 0 && h`<div>${both() && item(k, 'All ' + t, of(k))}${of(k).map(c => item(c.id, short(c), [c], c))}</div>`)}</div>
    <select id="pick" aria-label="Channel">${[['', 'All channels']].map(([v, t]) => h`<option value="${v}">${t}</option>`)}${SITES.map(([k, t]) => of(k).length > 0 && h`<optgroup label="${t}">${both() && h`<option value="${k}"${pick === k ? new Html(' selected') : ''}>All ${t}</option>`}${of(k).map(c => h`<option value="${c.id}"${pick === c.id ? new Html(' selected') : ''}>${short(c)}${both() && ', ' + t}</option>`)}</optgroup>`)}</select>`;
}
let drawn = '';
function drawTop(again) {
  const path = location.pathname, plainTop = !app.channels?.length;
  document.body.classList.toggle('setup', path.startsWith('/setup')); document.body.classList.toggle('side', !plainTop);
  const put = html => { html = String(html); if (html !== drawn || again === true) $('#top').innerHTML = drawn = html; };  // an unchanged sidebar keeps its focus and place
  const theme = h`<button class="link" data-act="theme" aria-label="Switch to ${isDark() ? 'light' : 'dark'}">${isDark() ? 'Light' : 'Dark'}</button>`;
  if (plainTop) return put(h`<strong class="logo">Desk</strong>${theme}`);
  const at = p => p === '/' ? path === '/' : path.startsWith(p);
  const s = app.synced && new Date(app.synced), up = (app.jobs || []).find(j => j.state !== 'waiting') || (app.jobs || [])[0];
  const when = app.syncing ? 'Syncing…' : s ? `Synced ${same(s, new Date()) ? 'today' : near(s)}, ${hour(s)}` : 'Not synced yet';
  put(h`<strong class="logo">Desk</strong>${app.demo && h`<p class="s m demo">Demo with made-up channels</p>`}<nav aria-label="Main">${TABS.map(([p, t]) => h`<a class="it" href="${p}"${at(p) ? new Html(' aria-current="page"') : ''}>${t}</a>`)}</nav>
    ${channelList()}<div class="foot">${up && h`<a class="s" href="/upload">${up.state === 'finishing' ? 'Finishing upload' : `Uploading ${Math.floor(100 * up.sent / up.size)}%`}</a>`}
    <a class="s m" href="/setup/channels">Add or remove channels</a><button class="link" data-act="sync" title="Sync now"${app.syncing ? new Html(' disabled') : ''}>${when}</button>${theme}</div>`);
}
const SCREENS = [
  [/^\/$/, 'Overview', () => '/api/overview' + (pick && '?channel=' + encodeURIComponent(pick)), drawOverview], [/^\/schedule$/, 'Schedule', '/api/schedule', drawSchedule],
  [/^\/videos$/, 'Videos', '/api/videos', drawVideos], [/^\/videos\/([\w-]{11}|\d{12,25})$/, 'Video', m => '/api/videos/' + m[1], drawVideo],
  [/^\/upload$/, 'Upload', '/api/jobs', drawUpload], [/^\/comments$/, 'Comments', '/api/comments', drawComments],
  [/^\/setup$/, 'Setup: key', null, drawSetup], [/^\/setup\/channels$/, 'Setup: channels', null, drawChannels], [/^\/setup\/instagram$/, 'Setup: Instagram', null, drawInstagram]];
async function show(fresh = true) {
  const mine = ++turn, path = location.pathname;
  if (!app.key && !app.channels.length && path !== '/setup' && path !== '/setup/instagram') return go('/setup', true);
  if (!app.channels.length && !path.startsWith('/setup')) return go('/setup/channels', true);
  const [pattern, title, source, draw] = SCREENS.find(s => s[0].test(path)) || SCREENS[0], m = path.match(pattern);
  if (fresh) { view = {dirty: false}; page.innerHTML = ''; }
  document.title = title === 'Overview' ? 'Desk' : title + ' – Desk';
  drawTop();
  try {
    const got = source ? await api(typeof source === 'function' ? source(m) : source) : null;
    if (mine !== turn) return;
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
addEventListener('beforeunload', e => { if (view.sending) e.preventDefault(); });
document.addEventListener('click', e => {
  const a = e.target.closest('a[href^="/"]');
  if (a && !a.hasAttribute('download') && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.button) {
    e.preventDefault();
    if (view.sending && !confirm('The file is still being prepared. Leave and stop it?')) return;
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
const head = (title, sub, extra) => h`<div class="head"><div><h1>${title}</h1>${sub && h`<p class="s m">${sub}</p>`}</div>${extra}${UPLOAD}</div>`;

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

// ---- overview
function drawOverview() {
  const d = data, up = d.upto && plain(d.upto), yt = d.channels.filter(c => !insta(c)), ig = d.channels.filter(insta), one1 = d.channels.length === 1 && d.channels[0];
  const line = d.first ? 'Desk is fetching your past numbers. You can close this page and it will carry on.'
    : d.headline && `${d.headline.n} of ${d.headline.of} videos brought ${d.headline.share}% of ${d.headline.channel}'s views.`;
  const wait = t => h`<span class="m">${t}</span>`, sum = (cs, k) => cs.some(c => c[k] != null) ? n(cs.reduce((a, c) => a + (c[k] || 0), 0)) : '–';
  const people = yt.length && ig.length ? 'Subscribers and followers' : yt.length ? 'Subscribers' : 'Followers', fans = one1 && one1.subs == null ? 'Hidden' : sum(d.channels, 'subs');
  const figures = [['Views', sum(d.channels, 'views')], ...(yt.length && ig.length ? [['YouTube', sum(yt, 'views')], ['Instagram', sum(ig, 'views')], [people, fans]]
    : [[people, fans], ...(one1 ? insta(one1) ? [['Reach', n(one1.reach)], ['Posts', n(d.count)]] : [['Stayed', pct(one1.stayed)], ['Watched', pct(one1.watched)]] : [['Videos', n(d.count)]])])];
  const channels = (cs, name, fan, cols) => cs.length > 0 && h`<table><thead><tr><th scope="col">${name}</th><th scope="col" class="n">${fan}</th><th scope="col" class="n">Views</th>${cols.map(([, t]) => h`<th scope="col" class="n">${t}</th>`)}</tr></thead><tbody>${cs.map(c => h`<tr><th scope="row"><button class="link name" data-act="pick" data-v="${c.id}">${dot(c.colour)}${short(c)}</button></th><td class="n">${c.subs == null ? wait('Hidden') : n(c.subs)}</td>
    <td class="n">${c.views != null ? n(c.views) : wait(c.ready ? 'Not counted yet' : 'On its way')}</td>${cols.map(([k, , f]) => h`<td class="n">${c[k] != null ? f(c[k]) : wait(c.ready ? '–' : 'On its way')}</td>`)}</tr>`)}</tbody></table>`;
  const problems = d.channels.filter(c => c.note || c.status !== 'ok'), top = Math.max(1, ...d.days.map(x => x.views));
  const count = x => x < 1e5 ? n(x) : new Intl.NumberFormat('en-US', {notation: 'compact', maximumFractionDigits: 1}).format(x);
  const cols = yt.length && ig.length ? [['views', 'Views'], ['stayed', 'Stayed'], ['published', 'Published']] : yt.length ? [['views', 'Views'], ['stayed', 'Stayed'], ['watched', 'Watched'], ['published', 'Published']]
    : [['views', 'Views'], ['stayed', 'Stayed'], ['reach', 'Reach'], ['saved', 'Saved'], ['published', 'Published']];
  const each = h`<section><h2>${pick ? 'These channels' : 'Your channels'}</h2><div class="stack" style="gap:20px;margin-top:10px">${channels(yt, 'YouTube', 'Subscribers', [['stayed', 'Stayed', pct], ['watched', 'Watched', pct]])}${channels(ig, 'Instagram', 'Followers', [['reach', 'Reach', n]])}</div></section>`;
  page.innerHTML = h`<section>${head(about(), up ? `Last 28 days. YouTube has finished counting up to ${day(up)}.` : 'Last 28 days')}${line && h`<p class="big wide" style="margin-bottom:16px">${line}</p>`}
  ${!d.first && h`<dl class="kpi">${figures.map(([a, b]) => h`<div><dt class="s m">${a}</dt><dd>${b}</dd></div>`)}</dl>`}
  ${problems.map(c => h`<p class="s e" style="margin-top:12px">${c.title}: ${c.status !== 'ok' ? insta(c) ? h`The token has ended. ${link('/setup/instagram', 'Give Desk a new one')}` : h`Google has ended this sign-in. ${link('/setup/channels', 'Sign in again')}` : c.note}</p>`)}</section>
  ${d.first ? h`${each}${firstDay(d)}` : h`<div class="cols"><div class="stack">
  ${d.days.length > 0 && h`<section>${yt.length > 0 && ig.length > 0 && h`<p class="sites s" aria-hidden="true"><span><i></i>YouTube</span><span><i class="g"></i>Instagram</span></p>`}<h2>Views each day</h2><p class="s m">With how many videos went out that day</p><div class="bars">${d.days.map(x => { const part = v => Math.round(v / top * 130), g = x.instagram, y = x.views - g; return h`<div><div class="col"><span>${count(x.views)}</span>${g > 0 && h`<i class="g" style="height:${Math.max(2, part(g))}px" title="Instagram ${n(g)}"></i>`}${(y > 0 || !g) && h`<i style="height:${Math.max(2, part(y))}px" title="YouTube ${n(y)}"></i>`}</div><span class="d">${say(plain(x.day), {weekday: 'short'})}</span> ${plain(x.day).getDate()}<div class="m">${plural(x.videos, 'video')}</div></div>`; })}</div></section>`}
  <section><h2>Latest videos</h2>${d.latest.length ? videoTable(d.latest, cols, c => [c[1], '']) : h`<p class="m" style="margin-top:8px">No videos yet.</p>`}<p class="s" style="margin-top:14px">${link('/videos', d.videos === 1 ? 'See your video' : `See all ${n(d.videos)} videos`)}</p></section>
  ${!one1 && each}</div><div class="stack">
  <section><h2>Gaining views now</h2>${d.gaining.items.length ? h`<p class="s m">Added since ${wday(new Date(d.gaining.since))}</p><ul class="list">${d.gaining.items.map(v => h`<li class="gain">${thumb(v)}<span><a class="plain two" href="/videos/${v.id}">${v.title}</a><span class="s m cut">${dot(v.colour)}${v.channel}, ${v.days ? plural(v.days, 'day') + ' old' : 'new today'}</span></span><strong>+${n(v.gain)}</strong></li>`)}</ul>`
    : h`<p class="m" style="margin-top:8px">No new views to show yet.</p>`}</section>
  <section><h2>Coming up</h2>${d.coming.length ? h`<ul class="list">${d.coming.map(v => { const t = new Date(v.publish_at); return h`<li><b>${near(t)}, ${hour(t)}</b><div>${v.title}</div><div class="s m">${dot(v.colour)}${v.channel}</div></li>`; })}</ul>` : h`<p class="m" style="margin-top:8px">Nothing is scheduled.</p>`}<p class="s" style="margin-top:14px">${link('/schedule', 'Open schedule')}</p></section>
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
  page.innerHTML = h`<section>${head('Schedule', about())}<div class="tools"><span class="s row" style="gap:6px 20px">${data.channels.filter(c => on(c.id)).map(c => h`<span class="sw who c${c.colour}"><i></i>${c.title}</span>`)}<span class="sw"><i></i>Scheduled</span><span class="sw"><i class="o"></i>Published</span></span>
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
  page.innerHTML = h`<section>${head('Videos', `${about()}, ${plural(rows.length, 'video')}`)}${kinds.length > 1 && h`<div class="tools">${group('Format', 'format', kinds)}</div>`}
  ${rows.length ? videoTable(rows, cols, title) : h`<p>No videos here yet.</p>`}
  ${topics.length > 0 && h`<div style="margin-top:44px"><h2>By topic</h2><p class="s m" style="margin:2px 0 14px">YouTube gives each video its topics, and one video can have several. Shown once a topic has 3 counted Shorts.</p><div class="scroll"><table style="min-width:620px"><thead><tr><th scope="col" style="width:34%">Topic</th><th scope="col" class="n">Shorts counted</th><th scope="col" class="n">Against usual</th><th scope="col" class="n">Stayed</th><th scope="col" class="n">Watched</th></tr></thead><tbody>${topics.map(t => h`<tr><th scope="row"><b>${t.topic}</b></th><td class="n">${t.count}</td><td class="n">${times(t.usual)}</td><td class="n">${pct(t.stayed)}</td><td class="n">${pct(t.watched)}</td></tr>`)}</tbody></table></div></div>`}
  ${rows.length > 0 && h`<dl class="terms" style="margin-top:24px">${[...(!f ? [['Stayed', 'Views of a Short or Reel that carried on past the first moment. Low means the opening is weak.']] : !I ? [HELP[hook], ['Watched', 'How much of the video people watch on average. Low means the story loses them.']] : view.format === 'R' ? [['Stayed', 'Views that carried on past the first 3 seconds. Low means the opening is weak.'], ['Average watch', 'How long people watch the Reel on average.'], ['Reach', 'How many different accounts saw it. This is Instagram\'s estimate.']] : [['Reach', 'How many different accounts saw it. This is Instagram\'s estimate.']]), ['Likes per 100', 'Likes for every 100 views. Shows whether people enjoyed it.'], ['Against usual', 'Views next to the middle video of that channel at the same age. 2× means twice as many.']].map(([a, b]) => h`<div><dt>${a}</dt><dd>${b}</dd></div>`)}</dl>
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
  page.innerHTML = h`<p class="crumb">${link('/videos', 'All videos')}${UPLOAD}</p><section class="top">${v.thumb ? h`<img class="${v.format}" src="${v.thumb.replace(/mqdefault\.jpg$/, 'hqdefault.jpg')}" alt="Video thumbnail">` : ''}<div><p class="s m">${dot(v.colour)}${v.channel}, ${S ? 'Short' : 'video'}, ${out}. ${v.comments > 0 && h`${link('/comments', plural(v.comments, 'comment'))}. `}${!app.demo && h`<a href="https://www.youtube.com/watch?v=${v.id}" target="_blank" rel="noopener">Open on YouTube</a>`}</p><h1>${v.title}</h1>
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
  page.innerHTML = h`<p class="crumb">${link('/videos', 'All videos')}${UPLOAD}</p><section class="top">${v.thumb && h`<img class="${v.format}" src="${v.thumb}" alt="Cover picture">`}<div><p class="s m">${dot(v.colour)}${v.channel}, ${R ? 'Reel' : 'post'}, published ${wday(t)} at ${hour(t)}. ${v.comments > 0 && h`${link('/comments', plural(v.comments, 'comment'))}. `}${v.link?.startsWith('https://www.instagram.com/') && h`<a href="${v.link}" target="_blank" rel="noopener">Open on Instagram</a>`}</p><h1>${v.title}</h1>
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
    const send = {channel: val('c'), title: ig ? '' : title, description: $('#d').value, tags: ig ? [] : $('#g').value.split(',').map(x => x.trim()).filter(Boolean), when, at: when === 'time' ? new Date(t).toISOString() : null, kids: ig ? null : val('k') === 'yes', ai: $('#ai').checked,
      video: await once('video', f), thumbnail: cover ? await once('thumbnail', cover) : null, subtitles: []};
    for (const [file, language] of subs) send.subtitles.push({file: await once('subtitle', file), language});
    const p = await api('/api/uploads/check', send);
    const ok = await confirmBox(h`<h2>${ig ? 'Post this Reel?' : 'Upload this?'}</h2><dl><dt>Channel</dt><dd>${p.channel}</dd><dt>${ig ? 'Caption' : 'Title'}</dt><dd style="white-space:pre-wrap">${ig ? p.caption || 'None' : p.title}</dd><dt>When</dt><dd>${p.when === 'now' ? 'Public as soon as it is uploaded' : p.when === 'private' ? 'Stays private' : `Public ${near(new Date(p.at))} at ${hour(new Date(p.at))}`}</dd><dt>Size</dt><dd>${(p.size / 1e6).toFixed(1)} MB</dd></dl>${p.before && h`<p class="e">You already uploaded this exact file to this channel on ${day(new Date(p.before.at))}. Uploading again makes a second copy.</p>`}`, p.before ? 'Upload a second copy' : ig ? p.when === 'now' ? 'Post it' : 'Plan it' : 'Upload');
    if (!ok) return;
    await api('/api/uploads', {...send, again: !!p.before});
    view = {dirty: false, draw: drawUpload}; tell(ig && when === 'time' ? 'Planned. Keep Desk open until then.' : 'The upload has started. You can leave this page.'); data = await api('/api/jobs'); drawUpload(); await tick(); scrollTo(0, 0);
  } finally { view.sending = false; }
});

// ---- comments
function drawComments() {
  view.show ??= 'need';
  const rows = data.rows.filter(c => on(c.channel_id) && (view.show === 'need' ? !c.reply && !c.hidden : view.show === 'done' ? c.reply && !c.hidden : c.hidden)), hidden = data.rows.some(c => c.hidden && on(c.channel_id));
  page.innerHTML = h`<section>${head('Comments', about())}<div class="tools">${group('Replies', 'show', [['need', 'Need a reply'], ['done', 'Replied'], ...(hidden ? [['hidden', 'Hidden']] : [])])}</div>
  ${rows.length ? h`<ul style="border-top:1px solid var(--rule)">${rows.slice(0, 200).map(c => h`<li class="com" data-area><div><p class="s m"><b style="color:var(--ink)">${c.author}</b>, ${ago(c.at)}</p><p class="said">${c.text}</p>${c.reply && h`<p class="m" style="margin-top:12px;padding-left:20px">You replied: <span style="color:var(--ink)">${c.reply}</span></p>`}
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
  <p class="s m">Only want Instagram? It needs no Google key. ${link('/setup/instagram', 'Connect Instagram')}</p>`;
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
  if (!await confirmBox(h`<h2>Remove ${c.title} from Desk?</h2><p style="margin-top:8px">This deletes its numbers and sign-in from this computer. Nothing on ${site(c)} is touched.${insta(c) && ' To end the token itself, remove your Meta app from the account on Instagram.'}</p>`, 'Remove')) return;
  await doing(b, 'Removing…', async () => { await api(`/api/channels/${d.id}/remove`, {}); app = await api('/api/state'); checkPick(); drawTop(); drawChannels(); });
};
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', drawTop);
tick(true);
