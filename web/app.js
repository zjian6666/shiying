'use strict';

const $ = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const token = document.querySelector('meta[name="session-token"]').content;
const active = new Set(['queued', 'analyzing', 'downloading', 'processing']);
const finished = new Set(['completed', 'failed', 'cancelled']);
const labels = {
  queued: '等待中', analyzing: '正在解析', downloading: '下载中', processing: '处理中',
  ready: '已解析', paused: '已暂停', completed: '已完成', failed: '下载失败', cancelled: '已取消'
};
let view = 'queue', filter = 'all', jobs = [], info = null;
let toastTimer, saving = Promise.resolve(), pending = false, pollTimer, generation = 0;
let confirmedProxy = '', limit = 50;

function icon(name) {
  return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => (
    {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]
  ));
}

function toast(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3200);
}

function errorAt(id, message = '') {
  $(id).textContent = message;
  $(id).hidden = !message;
}

async function api(path, body) {
  const options = {cache: 'no-store'};
  if (body !== undefined) Object.assign(options, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Shiying-Token': token},
    body: JSON.stringify(body)
  });
  let result;
  try {
    result = await fetch('/api/' + path, options);
  } catch {
    throw Error('本机引擎暂时无法连接，请检查拾影是否正在运行。');
  }
  const data = await result.json();
  if (!result.ok) throw Error(data.error || '操作失败，请重试。');
  return data;
}

function bytes(value) {
  let n = Math.max(0, Number(value) || 0);
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { i++; n /= 1024; }
  return `${n.toFixed(i === 0 || n >= 100 ? 0 : 1)} ${units[i]}`;
}

function duration(value) {
  const s = Math.max(0, Math.round(value));
  return [Math.floor(s / 3600) || null, Math.floor(s / 60) % 60, s % 60]
    .filter(v => v !== null).map(v => String(v).padStart(2, '0')).join(':');
}

function countLinks() {
  const re = /(?:https?:\/\/|(?:^|[^a-zA-Z0-9._@/-])(?=(?:[a-z0-9-]+\.)+[a-z]{2,24}\/))[^\s<>"“”‘’【】《》「」。，、！？；：\u200b]+/gim;
  const matches = $('links').value.match(re) || [];
  const count = new Set(matches.map(s => s.trim().replace(/[.,;!，。！、》】）'…]+$/, ''))).size;
  const max = info?.max_batch || 50;
  $('link-count').textContent = `${count} / ${max}`;
  $('link-count').classList.toggle('excess', count > max);
  $('clear-input').disabled = !$('links').value;
  errorAt('form-error', count > max ? `每批最多 ${max} 个不同链接，请分批提交。` : '');
}

function addText(text) {
  if (!text.trim()) return;
  const box = $('links');
  box.value = [box.value.trim(), text.trim()].filter(Boolean).join('\n');
  countLinks();
  box.focus();
  box.scrollTop = box.scrollHeight;
}

async function importText(file) {
  if (!file) return;
  try {
    if (!/\.txt$/i.test(file.name)) throw Error('请使用 UTF-8 编码的 TXT 文件。');
    if (file.size > 262144) throw Error('请使用小于 256 KB 的 TXT 文件。');
    const text = await file.text();
    if (text.includes('\0') || text.includes('\uFFFD')) throw Error('请检查 TXT 文件是否为 UTF-8 编码。');
    addText(text.replace(/^\ufeff/, ''));
  } catch (e) {
    errorAt('form-error', e.message);
  }
}

function settings() {
  return {
    parallelism: Number($('parallelism').value),
    options: {
      mode: document.querySelector('input[name=mode]:checked').value,
      quality: $('quality').value, container: $('container').value,
      connections: Number($('connections').value), proxy: confirmedProxy
    }
  };
}

function displayControls() {
  const {parallelism, options} = settings();
  $('video-options').hidden = options.mode === 'audio';
  $('audio-description').hidden = !$('video-options').hidden;
  $('max-speed').classList.toggle('selected', parallelism === (info?.max_concurrency || 50)
    && options.connections === (info?.max_connections || 16));
}

function session(sites) {
  $('cookie-clear').hidden = !sites.length;
  $('session-dot').hidden = !sites.length;
  $('session-status').textContent = sites.length ? `本次已导入 · ${sites.join('、')}` : '尚未导入';
}

function showDirectory(status) {
  const path = status.download_dir;
  $('save-path').textContent = path.replace(/\\/g, '/').split('/').slice(-2).join(' / ').replace(/^Downloads /, '下载 ');
  $('save-path').title = path;
  info.download_dir = path;
}

function initialize(status) {
  info = status;
  limit = status.concurrency;
  confirmedProxy = status.options.proxy;
  for (const id of ['quality', 'container', 'parallelism', 'connections']) {
    const value = String(id === 'parallelism' ? limit : status.options[id]);
    if (!Array.from($(id).options).some(o => o.value === value)) {
      $(id).add(new Option(value + (id === 'parallelism' ? ' 个' : ' 路'), value));
    }
    $(id).value = value;
  }
  all('input[name=mode]').forEach(el => { el.checked = el.value === status.options.mode; });
  showDirectory(status);
  if (status.location_warning) toast(status.location_warning);
  $('version-info').textContent = `拾影 ${status.version} · yt-dlp ${status.engine}`;
  $('extractor-note').textContent = `本机引擎已加载 ${status.extractors.toLocaleString('zh-CN')} 个解析器。一个平台可能对应多个解析器，能否下载取决于具体视频和访问权限。`;
  session(status.session_sites);
  displayControls();
  countLinks();
  if (!status.ffmpeg) errorAt('form-error', '未找到 FFmpeg，请补齐组件或选择原始封装。');
}

// Serialize local preference writes. A late response must never revert a newer choice.
function savePreferences(proxy) {
  const request = settings();
  if (proxy !== undefined) request.options.proxy = proxy;
  const task = saving.then(async () => {
    if (proxy === undefined) request.options.proxy = confirmedProxy;
    const result = await api('settings', request);
    confirmedProxy = result.options.proxy;
    limit = result.concurrency;
    render();
  });
  saving = task.catch(() => {});
  return task;
}

async function submit(parseOnly = false) {
  if (pending) return;
  errorAt('form-error');
  const input = $('links').value;
  if (!input.trim()) {
    errorAt('form-error', '请先粘贴视频链接或分享文案。');
    $('links').focus();
    return;
  }
  pending = true;
  $('submit-button').disabled = $('parse-button').disabled = true;
  try {
    await savePreferences();
    const {ids, skipped} = await api('batch', {text: input, options: settings().options, parse_only: parseOnly});
    if (input === $('links').value && ids.length) $('links').value = '';
    countLinks();
    toast(`已添加 ${ids.length} 个任务` + (skipped ? `，跳过 ${skipped} 个重复链接` : ''));
    $('queue-search').value = '';
    filter = 'all';
    await refresh();
    if (ids.length && $('queue-heading').getBoundingClientRect().top > innerHeight - 120) {
      $('queue-heading').scrollIntoView({block: 'start', behavior: 'smooth'});
    }
  } catch (e) {
    errorAt('form-error', e.message);
  } finally {
    pending = false;
    $('submit-button').disabled = $('parse-button').disabled = false;
  }
}

function matches(job, key) {
  if (key === 'all') return true;
  if (key === 'active') return active.has(job.status);
  if (key === 'failed') return job.status === 'failed' || job.status === 'cancelled';
  return job.status === key;
}

function row(job) {
  const j = job, status = j.status;
  const ongoing = active.has(status), done = status === 'completed';
  const audio = j.options.mode === 'audio';
  const name = j.title || j.source;
  const thumb = /^https?:\/\//i.test(j.thumbnail) ? `<img loading="lazy" src="${esc(j.thumbnail)}" referrerpolicy="no-referrer" alt="">` : '';
  const media = audio ? 'MP3' : (j.options.container === 'original' ? '原始封装' :
    j.options.container === 'compatible' || j.transcoded ? 'MP4 · H.264' : 'MP4');
  const details = [j.source, j.uploader, media, !audio && j.resolution, j.duration && duration(j.duration),
    done && j.total && bytes(j.total), status === 'ready' && j.estimate && '约 ' + bytes(j.estimate), !done && j.transport && `${j.transport} · ${j.lanes} 路`,
    view === 'history' && new Date(j.created_at * 1000).toLocaleString('zh-CN', {hour12: false})].filter(Boolean);
  const percent = Math.max(0, Math.min(100, +j.progress || 0));
  const state = j.cancelling ? '正在取消' : j.pausing ? '正在暂停' : status === 'processing' && j.transcoded ?
    '正在转码' : (status === 'failed' && j.parse_only ? '解析失败' : labels[status]);
  let action = '';
  const button = (key, text, svg, accent = false) =>
    `<button class="row-action${accent ? ' accent' : ''}" data-action="${key}" ${j.cancelling || j.pausing ? 'disabled' : ''}>${icon(svg)}${text}</button>`;
  if (ongoing) action = button('pause', '暂停', 'pause') + button('cancel', '取消', 'close');
  else if (status === 'paused') action = button('resume', '继续', 'play', true) + button('cancel', '取消', 'close');
  else if (status === 'ready') action = button('download', '下载', 'download', true) + button('output', '选格式', 'settings');
  else if (done && j.file_available) {
    action = button('play', '播放', 'play', true) + button('open', '定位文件', 'folder');
    if (!info.desktop) action += `<a class="row-action" href="/files/${esc(j.id)}" download>${icon('download')}另存</a>`;
  } else if (!done) action = button('retry', '重试', 'retry');
  else action = '<small>文件已移动</small>';
  if (!ongoing && status !== 'paused') action += `<button class="icon-button remove" data-action="remove" title="移除记录，保留文件" aria-label="移除记录">${icon('close')}</button>`;
  let progress = '';
  if (ongoing || (status === 'paused' && percent)) {
    const stats = [j.total ? `${bytes(j.downloaded)} / ${bytes(j.total)}` : (j.downloaded && bytes(j.downloaded)),
      j.speed && bytes(j.speed) + '/s', j.eta > 0 && '剩余 ' + duration(j.eta)].filter(Boolean);
    progress = `<div class="progress-line">
      <progress max="100" aria-label="下载进度" ${status === 'analyzing' || (status === 'downloading' && !j.total) ? '' : `value="${percent}"`}></progress>
      ${percent ? `<strong>${Math.floor(percent)}%</strong>` : ''}
    </div><div class="transfer-stats">${esc(stats.join('　'))}</div>`;
  }
  return `<div class="preview">${icon(audio ? 'audio' : 'video')}${thumb}</div>
    <div class="row-main">
      <div class="row-title"><strong title="${esc(name)}" dir="auto">${esc(name)}</strong><span class="badge ${esc(status)}">${esc(state)}</span></div>
      <div class="details" title="${esc(details.join(' · '))}">${esc(details.join(' · '))}</div>
      ${progress}
      ${j.error ? `<div class="row-error">${esc(j.error)}</div>` : ''}
      ${j.detail ? `<details><summary>查看详情</summary><p>${esc(j.detail)}</p></details>` : ''}
    </div><div class="row-actions">${action}</div>`;
}

function render() {
  if (!info) return;
  const history = view === 'history';
  const running = jobs.filter(j => active.has(j.status));
  const waiting = running.filter(j => j.status === 'queued').length;
  const query = $('queue-search').value.trim().toLowerCase();
  const available = (history ? jobs.filter(j => finished.has(j.status)) : jobs).slice().reverse();
  const list = !query ? available : available.filter(j => [j.title, j.source, j.uploader, j.filename]
    .some(field => String(field || '').toLowerCase().includes(query)));
  $('queue-search-wrap').hidden = !history && !query && available.length < 4;
  // Bulk controls apply to the entire queue. Hide them while filtering by text.
  document.querySelector('.queue-actions').hidden = Boolean(query);
  const visible = list.filter(j => matches(j, filter));
  $('queue-total').textContent = list.length;
  $('speed').textContent = bytes(running.reduce((sum, j) => sum + (j.speed || 0), 0)) + '/s';
  $('concurrency').textContent = history ? '记录仅保存在本机' :
    `运行 ${running.length - waiting} / ${limit}　排队 ${waiting}`;
  $('start-ready').hidden = !list.some(j => j.status === 'ready');
  $('retry-all').hidden = !list.some(j => j.status === 'failed');
  const paused = jobs.filter(j => j.status === 'paused').length;
  $('pause-all').hidden = history || !running.length;
  $('resume-all').hidden = history || !paused;
  $('cancel-all').hidden = history || (!running.length && !paused);
  $('clear-history').disabled = !list.some(j => finished.has(j.status));
  for (const button of all('.filter-tab')) {
    const key = button.dataset.filter;
    button.hidden = (history && (key === 'ready' || key === 'active')) || (key === 'paused' && (!paused || history) && filter !== 'paused');
    button.classList.toggle('active', key === filter);
    button.setAttribute('aria-selected', String(key === filter));
    button.querySelector('span').textContent = list.filter(j => matches(j, key)).length;
  }
  const root = $('queue-content');
  if (!visible.length) {
    const title = query && !list.length ? '没有匹配的任务' : list.length ? '当前筛选下没有任务' : (history ? '暂无下载记录' : '队列为空');
    const desc = query && !list.length ? '可以尝试其他关键词，或清空搜索条件。' : list.length ? '切换筛选条件，查看其他任务。' :
      history ? '下载结束后，记录会出现在这里。' : '添加链接后，可在这里查看解析结果和下载进度。';
    const markup = `<div class="empty-state">${icon(history ? 'history' : 'download')}<div><strong>${title}</strong><p>${desc}</p></div></div>`;
    if (root.dataset.empty !== title) { root.innerHTML = markup; root.dataset.empty = title; }
    return;
  }
  if (root.dataset.empty) { root.replaceChildren(); delete root.dataset.empty; }
  const nodes = new Map(Array.from(root.children).map(node => [node.dataset.id, node]));
  let reference = root.firstElementChild;
  for (const j of visible) {
    const node = nodes.get(j.id) || document.createElement('article');
    node.className = 'job';
    node.dataset.id = j.id;
    nodes.delete(j.id);
    const stamp = [j.updated_at, j.status, j.file_available, j.cancelling, j.pausing, view].join('-');
    if (node.dataset.stamp !== stamp) {
      const wasOpen = node.querySelector('details')?.open;
      const focusKey = node.contains(document.activeElement) ? document.activeElement.dataset.action : null;
      node.innerHTML = row(j);
      if (wasOpen && node.querySelector('details')) node.querySelector('details').open = true;
      if (focusKey) node.querySelector(`[data-action="${focusKey}"]`)?.focus({preventScroll: true});
      node.dataset.stamp = stamp;
    }
    if (reference !== node) root.insertBefore(node, reference);
    reference = node.nextElementSibling;
  }
  for (const el of nodes.values()) el.remove();
}

function setView(next) {
  view = next;
  $('queue-search').value = '';
  filter = 'all';
  const history = next === 'history';
  $('composer').hidden = history;
  $('page-heading').textContent = history ? '下载记录' : '批量下载';
  $('page-description').textContent = history ? '查看已结束的任务，定位保存的文件。' : '粘贴链接或分享文案，一次保存多个视频。';
  $('queue-heading').textContent = history ? '已结束的任务' : '下载队列';
  for (const button of all('.nav-button')) {
    const selected = button.dataset.view === next;
    button.classList.toggle('active', selected);
    if (selected) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  render();
}

async function refresh() {
  clearTimeout(pollTimer);
  const current = ++generation;
  try {
    if (!info) {
      const status = await api('status');
      if (current !== generation) return;
      initialize(status);
    }
    const data = await api('jobs');
    if (current !== generation) return;
    jobs = data.jobs;
    limit = data.concurrency;
    render();
    $('engine-state').className = 'online';
    $('engine-state').lastElementChild.textContent = '本机引擎已就绪';
    $('connection-error').hidden = true;
  } catch {
    $('engine-state').className = 'offline';
    $('engine-state').lastElementChild.textContent = '本机引擎已断开';
    $('connection-error').hidden = false;
  } finally {
    if (current === generation) {
      const interval = document.hidden ? 3500 : jobs.some(j => active.has(j.status)) ? 650 : 2400;
      pollTimer = setTimeout(refresh, interval);
    }
  }
}

async function perform(path, body, message) {
  try {
    await saving;
    const result = await api(path, body);
    if (message) toast(message(result));
    await refresh();
  } catch (e) { toast(e.message); }
}

async function bulk(action) {
  if (action === 'retry') setView('queue');
  filter = 'all';
  await perform('bulk', {action}, data => {
    const verb = {cancel: '正在取消', pause: '正在暂停', resume: '已继续', retry: '已重新提交', download: '已添加'}[action];
    return `${verb} ${data.count} 个任务` + (data.skipped ? `，跳过 ${data.skipped} 个` : '');
  });
}

$('links').addEventListener('input', countLinks);
$('links').addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.isComposing) { e.preventDefault(); submit(); }
});
$('clear-input').onclick = () => { $('links').value = ''; countLinks(); $('links').focus(); };
$('paste-button').onclick = async () => {
  try {
    if (window.webkit?.messageHandlers?.paste) {
      window.webkit.messageHandlers.paste.postMessage('paste');
      return;
    }
    const value = await navigator.clipboard.readText();
    if (value) addText(value);
    else toast('剪贴板中没有文字。');
  } catch {
    $('links').focus();
    toast('请使用 ⌘ + V 或 Ctrl + V 粘贴。');
  }
};
$('import-button').onclick = () => $('import-file').click();
$('import-file').onchange = e => { importText(e.target.files[0]); e.target.value = ''; };
$('dropzone').ondragover = e => { e.preventDefault(); $('dropzone').classList.add('dragging'); };
$('dropzone').ondragleave = () => $('dropzone').classList.remove('dragging');
document.addEventListener('dragover', e => e.preventDefault());
document.addEventListener('drop', e => {
  e.preventDefault();
  $('dropzone').classList.remove('dragging');
  if (view !== 'queue') return;
  if (e.dataTransfer.files.length) importText(e.dataTransfer.files[0]);
  else addText(e.dataTransfer.getData('text/plain'));
});
$('submit-button').onclick = () => submit();
$('parse-button').onclick = () => submit(true);
$('open-folder').onclick = () => perform('open-folder', {});
$('queue-search').oninput = render;
$('start-ready').onclick = () => bulk('download');
$('retry-all').onclick = () => bulk('retry');
$('pause-all').onclick = () => bulk('pause');
$('resume-all').onclick = () => bulk('resume');
$('cancel-all').onclick = () => $('stop-dialog').showModal();
$('confirm-stop').onclick = () => { $('stop-dialog').close(); bulk('cancel'); };
$('clear-history').onclick = () => $('clear-dialog').showModal();
$('confirm-clear').onclick = () => {
  $('clear-dialog').close();
  perform('clear', {}, r => `已清除 ${r.removed} 条记录，文件已保留。`);
};
$('queue-content').addEventListener('click', e => {
  const button = e.target.closest('[data-action]');
  if (!button) return;
  const id = button.closest('.job').dataset.id;
  const action = button.dataset.action;
  if (action === 'output') return chooseOutput(id);
  if (action === 'play') return playFile(id);
  if (action === 'open') return perform('open-folder', {id});
  if (action === 'retry' && view === 'history') setView('queue');
  if (['download', 'retry', 'resume', 'pause'].includes(action)) filter = 'all';
  perform('action', {id, action}, action === 'remove' ? () => '已移除该记录。' : null);
});
$('queue-content').addEventListener('error', e => {
  if (e.target.nodeName === 'IMG') e.target.remove();
}, true);

document.querySelector('.brand').onclick = e => { e.preventDefault(); setView('queue'); };
all('.nav-button').forEach(btn => { btn.onclick = () => setView(btn.dataset.view); });
all('.filter-tab').forEach(btn => {
  btn.onclick = () => { filter = btn.dataset.filter; render(); };
  btn.onkeydown = e => {
    if (!['ArrowRight', 'ArrowLeft'].includes(e.key)) return;
    const tabs = all('.filter-tab').filter(b => !b.hidden);
    const next = tabs[(tabs.indexOf(btn) + tabs.length + (e.key === 'ArrowRight' ? 1 : -1)) % tabs.length];
    next.focus(); next.click();
  };
});
all('input[name=mode], .option-row select').forEach(el => {
  el.addEventListener('change', () => {
    displayControls();
    savePreferences().catch(e => errorAt('form-error', e.message));
  });
});
$('max-speed').onclick = async () => {
  $('parallelism').value = String(info?.max_concurrency || 50);
  $('connections').value = String(info?.max_connections || 16);
  displayControls();
  try {
    await savePreferences();
    toast('已启用全速模式，最多同时运行 50 个任务，每个任务最多 16 路。');
  } catch (e) { errorAt('form-error', e.message); }
};
$('help-button').onclick = () => $('help-dialog').showModal();
$('settings-button').onclick = () => {
  errorAt('network-error');
  $('proxy').value = confirmedProxy;
  $('settings-dialog').showModal();
};
all('[data-close]').forEach(btn => { btn.onclick = () => btn.closest('dialog').close(); });
all('dialog').forEach(dialog => {
  dialog.addEventListener('click', e => {
    const box = dialog.getBoundingClientRect();
    if (e.target === dialog && (e.clientX < box.left || e.clientX > box.right ||
        e.clientY < box.top || e.clientY > box.bottom)) dialog.close();
  });
});
$('save-network').onclick = async () => {
  errorAt('network-error');
  try {
    await savePreferences($('proxy').value.trim());
    $('settings-dialog').close();
    toast('代理设置已保存，对新任务与重试生效。');
  } catch (e) { errorAt('network-error', e.message); }
};
async function changeSession(file) {
  errorAt('network-error');
  try {
    if (file && (!file.size || file.size > 1048576)) throw Error('请选择非空且不超过 1 MB 的 Cookie 文件。');
    const result = await api('session', {contents: file ? await file.text() : ''});
    session(result.session_sites);
  } catch (e) { errorAt('network-error', e.message); }
}
$('cookie-import').onclick = () => $('cookie-file').click();
$('cookie-file').onchange = e => {
  if (e.target.files[0]) changeSession(e.target.files[0]);
  e.target.value = '';
};
$('cookie-clear').onclick = () => changeSession(null);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
countLinks();
refresh();

let catalog;
function findSites() {
  if (!catalog) return;
  const query = $('site-search').value.trim().toLowerCase();
  const aliases = {'B站': 'BiliBili', '推特': 'Twitter', '油管': 'YouTube', 'Twitter': 'X'};
  const preferred = Object.entries(catalog.families).filter(([name, domains]) =>
    [name, ...domains].some(term => term.toLowerCase().includes(query))).map(([name]) => name);
  const alias = Object.entries(aliases).find(([name]) => name.toLowerCase() === query)?.[1];
  if (alias) preferred.unshift(alias);
  const results = [...new Set([...preferred, ...catalog.names.filter(name =>
    name.toLowerCase().includes(query) || (alias && name.toLowerCase().includes(alias.toLowerCase())))])];
  $('site-count').textContent = query ? `匹配到 ${results.length} 个平台名或解析器` : '常见平台与解析器';
  $('site-results').innerHTML = results.length
    ? results.slice(0, 84).map(name => `<span>${esc(name)}</span>`).join('')
    : '<p>没有找到对应名称。可以回到主页，粘贴完整链接后点击「仅解析」。</p>';
  if (results.length > 84) $('site-count').textContent += ' · 显示前 84 项';
}
$('site-search').oninput = findSites;
$('site-search').onkeydown = e => {
  if (e.key === 'Escape') { e.preventDefault(); $('sites-dialog').close(); }
};
$('sites-button').onclick = async () => {
  $('site-search').value = '';
  $('sites-dialog').showModal();
  $('site-search').focus();
  try {
    if (!catalog) catalog = await api('sites');
    findSites();
  } catch (e) { $('site-count').textContent = e.message; }
};
function selectedDirectory(path) {
  if ($('folder-dialog').open && typeof path === 'string' && path) $('directory').value = path;
}
window.chrome?.webview?.addEventListener('message', event => selectedDirectory(event.data));
$('edit-folder').onclick = () => {
  if (!info) return;
  $('directory').value = info.download_dir;
  $('choose-directory').hidden = !(window.webkit?.messageHandlers?.chooseFolder || window.chrome?.webview);
  errorAt('directory-error');
  $('folder-dialog').showModal();
};
$('reset-directory').onclick = () => { $('directory').value = info.default_dir; };
$('choose-directory').onclick = () => {
  if (window.webkit?.messageHandlers?.chooseFolder) window.webkit.messageHandlers.chooseFolder.postMessage('folder');
  else if (window.chrome?.webview) window.chrome.webview.postMessage('choose-folder');
};
$('save-directory').onclick = async () => {
  try {
    const result = await api('directory', {directory: $('directory').value});
    showDirectory(result);
    $('folder-dialog').close();
    toast('新下载目录已保存。');
  } catch (e) { errorAt('directory-error', e.message); }
};

function explainOutput() {
  const format = $('output-format').value;
  $('output-quality-wrap').hidden = format === 'mp3';
  $('output-explain').textContent = {
    mp4: '优先保留原始视频编码。无法直接封装为 MP4 时，自动转为 H.264。',
    compatible: '重新编码为 H.264，便于在不同设备上播放。转码会增加处理时间。',
    original: '跳过最终的 MP4 转换。音视频分开的作品仍会合并。',
    mp3: '只保存音轨，转码目标为 192 kbps。无声视频没有可提取的音轨。'
  }[format];
}
$('output-format').onchange = explainOutput;
function chooseOutput(id) {
  const job = jobs.find(j => j.id === id && j.status === 'ready');
  if (!job) return toast('任务状态已变化，请刷新后重试。');
  const prefs = job.options;
  $('output-name').textContent = job.title || job.source;
  $('output-format').value = prefs.mode === 'audio' ? 'mp3' : prefs.container;
  const select = $('output-quality');
  select.replaceChildren(new Option('最佳可用', 'best'));
  const available = (job.qualities || []).filter(n => Number.isSafeInteger(n) && n > 0);
  const current = prefs.quality || 'best';
  if (available.length) {
    for (const n of available) select.add(new Option(n + 'p', String(n)));
    const cap = available.find(n => n <= Number(current));
    select.value = cap ? String(cap) : 'best';
  } else {
    for (const item of $('quality').options) if (item.value !== 'best') select.add(item.cloneNode(true));
    select.value = current;
  }
  explainOutput();
  errorAt('output-error');
  $('output-dialog').dataset.id = id;
  $('output-dialog').showModal();
}
$('download-selected').onclick = async () => {
  const dialog = $('output-dialog');
  const id = dialog.dataset.id;
  const format = $('output-format').value;
  const output = format === 'mp3' ? {mode: 'audio'} :
    {mode: 'video', container: format, quality: $('output-quality').value};
  $('download-selected').disabled = true;
  errorAt('output-error');
  try {
    await saving;
    await api('action', {id, action: 'download', output});
    if (dialog.dataset.id === id) dialog.close();
    filter = 'all';
    await refresh();
  } catch (e) {
    if (dialog.open && dialog.dataset.id === id) errorAt('output-error', e.message);
    else toast(e.message);
  } finally {
    $('download-selected').disabled = false;
  }
};

function playFile(id) {
  const job = jobs.find(j => j.id === id);
  if (!job?.file_available) return toast('文件已被移动或删除。');
  const player = $('player');
  $('player-title').textContent = job.title || job.filename;
  $('player-filename').textContent = job.filename || job.source;
  $('player-error').hidden = true;
  $('player-locate').onclick = () => perform('open-folder', {id});
  player.classList.toggle('audio-only', job.options.mode === 'audio');
  player.src = '/media/' + encodeURIComponent(id);
  $('player-dialog').showModal();
  player.play().catch(() => {
    if (player.error && $('player-dialog').open) $('player-error').hidden = false;
  });
}
$('player').onerror = () => {
  if ($('player-dialog').open) $('player-error').hidden = false;
};
$('player-dialog').onclose = () => {
  const player = $('player');
  player.pause();
  player.removeAttribute('src');
  player.load();
  $('player-locate').onclick = null;
};
