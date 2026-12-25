'use strict';

const byId = id => document.getElementById(id);
const modes = [...document.querySelectorAll('[data-mode]')];
const dashboard = byId('dashboard');
const login = byId('login');
const dialog = byId('confirm');
const filter = byId('filter');
const actionStatus = byId('action-status');
let state;
let busy = false;
let generation = 0;
let noticeTimer;
let actionKey;

function node(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.classList.add('icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', '#' + name);
  svg.append(use);
  return svg;
}

function item(title, detail, symbol) {
  const row = node('div', 'item');
  if (symbol) row.append(icon(symbol));
  const info = node('div', 'info');
  info.append(node('strong', '', title));
  if (detail) info.append(node('small', '', detail));
  row.append(info);
  return row;
}

function badge(status) {
  return node('span', 'badge ' + status, status);
}

function notify(text) {
  const el = byId('notice');
  clearTimeout(noticeTimer);
  el.textContent = text;
  el.hidden = !text;
  noticeTimer = setTimeout(() => { el.hidden = true; }, 5200);
}

function renderEvents() {
  const list = byId('events');
  const onlyAgent = filter.getAttribute('aria-pressed') === 'true';
  const events = state.events.filter(event => !onlyAgent || event.actor === 'Agent');
  list.replaceChildren(...events.map(event => {
    const entry = node('div', 'entry ' + event.actor);
    const date = new Date(event.time);
    const stamp = node('time', '', date.toLocaleTimeString([], {hour12: false}));
    stamp.dateTime = event.time;
    stamp.title = date.toLocaleString();
    const line = node('div', 'row');
    line.append(node('strong', '', event.actor), stamp);
    entry.append(line, node('p', '', event.message));
    return entry;
  }));
  if (!events.length) list.append(node('p', 'empty', onlyAgent ? 'No agent decisions yet.' : 'Waiting for activity.'));
}

function render(next) {
  byId('connection').textContent = 'Connected';
  byId('connection').classList.remove('disconnected');
  if (state && JSON.stringify(state) === JSON.stringify(next)) return;
  if (state?.revision !== next.revision) actionStatus.textContent = '';
  if (state?.attempt !== next.attempt) {
    filter.setAttribute('aria-pressed', 'false');
    byId('events').scrollTop = 0;
    notify('');
    if (dialog.open) dialog.close('cancel');
  }

  state = next;
  byId('loading').hidden = true;
  login.hidden = true;
  dashboard.hidden = false;
  for (const btn of modes) btn.setAttribute('aria-pressed', String(btn.dataset.mode === state.mode));
  byId('goal-label').textContent = state.complete ? 'Exercise complete' : 'Current objective';
  byId('objective').textContent = state.objective;
  byId('score').textContent = state.score + '/100';
  byId('progress').setAttribute('stroke-dasharray', state.score + ' 100');
  byId('engine').textContent = 'Agent · ' + state.engine;
  byId('attempt').textContent = state.attempt;

  byId('services').replaceChildren(...state.services.map(service => {
    const name = service.name.toLowerCase();
    const symbol = /file|share|storage/.test(name) ? 'folder' :
      /identity|access|account/.test(name) ? 'idcard' : /database/.test(name) ? 'disk' : 'server';
    const row = item(service.name, service.detail, symbol);
    row.append(badge(service.status));
    return row;
  }));

  byId('employees').replaceChildren(...state.employees.map(employee => {
    const row = item(employee.name, employee.role);
    row.querySelector('.info').append(node('small', '', employee.email));
    row.prepend(node('span', 'avatar', employee.name.split(' ').map(part => part[0]).slice(0, 2).join('')));
    row.append(badge(employee.status));
    return row;
  }));

  const focus = document.activeElement?.dataset.fileId;
  byId('files').replaceChildren(...state.files.map(file => {
    const row = item(file.name, '', 'file');
    const btn = node('button', '', file.available ? 'Download' : 'Unavailable');
    btn.disabled = !file.available;
    btn.dataset.fileId = file.id;
    btn.setAttribute('aria-label', btn.textContent + ' ' + file.name);
    if (file.available) btn.prepend(icon('download'));
    btn.onclick = () => download('/api/files/' + encodeURIComponent(file.id), file.name);
    row.append(btn);
    return row;
  }));
  if (focus) [...byId('files').querySelectorAll('button')].find(button => button.dataset.fileId === focus)?.focus({preventScroll:true});

  const key = JSON.stringify([state.actions, state.complete]);
  if (actionKey !== key) {
    actionKey = key;
    const buttons = state.actions.map(action => {
      const btn = node('button');
      const text = node('span');
      text.append(node('strong', '', action.label), node('small', '', action.detail));
      btn.append(text, icon('arrow'));
      btn.onclick = () => run(async () => {
        actionStatus.textContent = 'Applying action…';
        try {
          const next = await request('/api/action', {action:action.id, revision:state.revision});
          render(next);
          byId('events').scrollTop = 0;
          const latest = next.events[0];
          actionStatus.textContent = latest ? latest.actor + ' · ' + latest.message : '';
        } catch (error) {
          actionStatus.textContent = '';
          throw error;
        }
      });
      return btn;
    });
    if (!buttons.length) buttons.push(node('p', 'empty', state.complete ?
      'Exercise complete. Export the evidence or reset to practice again.' : 'Waiting for the next action.'));
    byId('actions').replaceChildren(...buttons);
  }
  renderEvents();
}

function signOut(message = '') {
  generation++;
  state = undefined;
  actionKey = undefined;
  if (dialog.open) dialog.close('cancel');
  actionStatus.textContent = '';
  notify('');
  dashboard.hidden = true;
  login.hidden = false;
  byId('loading').hidden = true;
  byId('login-error').textContent = message;
  byId('password').value = '';
  byId('password').focus({preventScroll: true});
}

async function request(url, body, blob = false) {
  const options = {cache:'no-store', signal:AbortSignal.timeout(30000)};
  if (body !== undefined) {
    options.method = 'POST';
    options.headers = {'Content-Type':'application/json'};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const error = new Error(typeof data.detail === 'string' ? data.detail : 'Request failed. Please try again.');
    error.status = response.status;
    throw error;
  }
  if (response.status === 204) return;
  return blob ? response.blob() : response.json();
}

async function refresh() {
  const token = generation;
  try {
    const next = await request('/api/state');
    if (token === generation) render(next);
  } catch (error) {
    if (token !== generation) return;
    if (error.status === 401) signOut(state ? 'Your session ended. Sign in again.' : '');
    else if (!state) signOut('Unable to reach the lab. Please try again.');
    else {
      byId('connection').textContent = 'Reconnecting';
      byId('connection').classList.add('disconnected');
    }
  }
}

async function run(callback) {
  if (busy) return;
  busy = true;
  generation++; // Discard any poll started before this operation.
  dashboard.setAttribute('aria-busy', 'true');
  byId('login-form').querySelector('button').disabled = true;
  try {
    await callback();
  } catch (error) {
    const message = error.status ? error.message : 'Unable to confirm the request. Check the connection.';
    if (error.status === 401 || !state) signOut(message);
    else {
      notify(message);
      await refresh();
    }
  } finally {
    busy = false;
    dashboard.removeAttribute('aria-busy');
    byId('login-form').querySelector('button').disabled = false;
  }
}

function download(url, name) {
  run(async () => {
    const content = await request(url, undefined, true);
    const link = node('a');
    link.href = URL.createObjectURL(content);
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    await refresh();
  });
}

function newAttempt(mode) {
  if (busy) return;
  const revision = state.revision;
  const button = modes.find(btn => btn.dataset.mode === mode);
  byId('confirm-title').textContent = mode === state.mode ? 'Reset exercise?' : 'Switch exercise?';
  byId('confirm-body').textContent = 'This restarts the company in “' + button.textContent +
    '” and archives the current attempt. Export evidence first if you need a copy.';
  dialog.returnValue = '';
  dialog.onclose = () => {
    if (dialog.returnValue === 'confirm') run(async () => render(await request('/api/reset', {mode, revision})));
  };
  dialog.showModal();
}

byId('login-form').onsubmit = event => {
  event.preventDefault();
  run(async () => {
    render(await request('/api/login', {password:byId('password').value}));
    byId('password').value = '';
  });
};
byId('logout').onclick = () => run(async () => {
  await request('/api/logout', {});
  signOut();
});
byId('export').onclick = () => download('/api/evidence?attempt=' + encodeURIComponent(state.attempt), 'novatech-' + state.attempt + '.json');
byId('reset').onclick = () => newAttempt(state.mode);
for (const mode of modes) mode.onclick = () => {
  if (state.mode !== mode.dataset.mode) newAttempt(mode.dataset.mode);
};
filter.onclick = () => {
  filter.setAttribute('aria-pressed', String(filter.getAttribute('aria-pressed') !== 'true'));
  renderEvents();
  byId('events').scrollTop = 0;
};
async function poll() {
  if (!busy && (!document.hidden || !state) && (state || login.hidden)) await refresh();
  setTimeout(poll, 5000);
}
poll();
