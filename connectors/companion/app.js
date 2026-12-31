'use strict';
const el = id => document.getElementById(id);
const prefix = 'jarvis.read.';
const outcome = {
  queued: 'Queued for the next desktop sync.',
  read: 'Marked read on the desktop.',
  conflict: 'Item changed or expired. Review the current inbox.',
  blocked: 'Blocked by desktop policy. Review on the desktop.'
};
let token = '', lastCards = '', busy = false;
let session = new AbortController();

function lock() {
  session.abort();
  session = new AbortController();
  busy = false;
  el('refresh').disabled = false;
  token = lastCards = '';
  el('inbox').hidden = true;
  el('login').hidden = false;
  el('cards').replaceChildren();
  for (const id of ['message', 'heartbeat', 'result', 'empty']) el(id).textContent = '';
  el('password').value = '';
  el('password').focus();
}

async function request(path, key) {
  const response = await fetch(path, {
    method: key ? 'POST' : 'GET', body: key ? JSON.stringify({key}) : undefined,
    headers: {Authorization: `Bearer ${token}`, 'Content-Type': 'application/json'},
    credentials: 'omit', cache: 'no-store', redirect: 'error',
    signal: AbortSignal.any([session.signal, AbortSignal.timeout(9000)])
  });
  if (response.status === 409) return {status: 'conflict'};
  if (!response.ok) throw response.status;
  return response.json();
}

function date(seconds) {
  return new Date(seconds * 1000).toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'});
}

function render({heartbeat, cards, actions}) {
  el('login').hidden = true;
  el('inbox').hidden = false;
  el('heartbeat').textContent = !heartbeat ? 'Waiting for the first desktop sync.' :
    `Desktop ${Date.now() / 1000 - heartbeat > 90 ? 'not recently seen' : 'last seen'} · ${date(heartbeat)}`;
  const latest = Object.values(actions).at(-1);
  if (latest) el('result').textContent = outcome[latest];
  const view = JSON.stringify([cards, actions]);
  if (view === lastCards) return;
  lastCards = view;
  const list = el('cards');
  const focused = list.contains(document.activeElement);
  list.replaceChildren();
  for (const [key, card] of Object.entries(cards)) {
    const row = document.createElement('li');
    const due = document.createElement(card.urgent ? 'strong' : 'small');
    due.textContent = `${card.urgent ? 'Urgent · ' : ''}Due ${date(card.due)}`;
    const title = document.createElement('h2');
    title.textContent = card.title;
    title.dir = 'auto';
    title.id = `title-${key}`;
    const button = document.createElement('button');
    button.setAttribute('aria-describedby', title.id);
    button.disabled = !!actions[key];
    button.textContent = actions[key] ? outcome[actions[key]] : 'Mark read';
    button.onclick = () => {
      try {
        localStorage.setItem(prefix + key, '1');
      } catch {
        el('message').textContent = 'Device storage unavailable. Nothing queued.';
        return;
      }
      button.disabled = true;
      button.textContent = 'Waiting on this device';
      lastCards = '';
      refresh();
    };
    row.append(due, title, button);
    list.append(row);
  }
  if (focused) (list.querySelector('button:enabled') || el('refresh')).focus();
  el('empty').textContent = list.childElementCount || !heartbeat ? '' : 'No ready items at the last sync.';
}

async function refresh() {
  if (!token || busy) return;
  busy = true;
  el('refresh').disabled = true;
  const current = session;
  try {
    let result, ackError;
    // Persist only opaque, version-specific intent. Never cache tokens or inbox text.
    for (const name of Object.keys(localStorage).filter(name => name.startsWith(prefix))) {
      try {
        const {status} = await request('/ack', name.slice(prefix.length));
        localStorage.removeItem(name);
        result = outcome[status];
      } catch (error) {
        if (session !== current || error === 401 || error === 403) throw error;
        ackError = error;
      }
    }
    const view = await request('/inbox');
    if (session !== current) return;
    el('message').textContent = ackError ? 'Sync unavailable. Unsent requests stay on this device.' : '';
    render(view);
    if (result) el('result').textContent = result;
  } catch (error) {
    if (session !== current) return;
    if (error === 401 || error === 403) {
      lock();
      el('message').textContent = error === 401 ? 'Invalid owner token.' : 'Access paused by policy.';
    } else {
      if (el('inbox').hidden) lock();
      el('message').textContent = 'Sync unavailable. Displayed items may be stale. Unsent requests stay on this device.';
    }
  } finally {
    if (session === current) {
      busy = false;
      el('refresh').disabled = false;
    }
  }
}

el('login').onsubmit = event => {
  event.preventDefault();
  if (busy) return;
  token = el('password').value.trim();
  el('password').value = '';
  refresh();
};
el('lock').onclick = lock;
el('refresh').onclick = refresh;
window.addEventListener('online', refresh);
window.addEventListener('pagehide', lock);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
setInterval(() => { if (!document.hidden) refresh(); }, 30000);
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
