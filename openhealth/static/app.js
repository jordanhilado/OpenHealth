import { $, s, actions, forms, changes, icon, badge, button, small, action, dayText, esc, field, select, submit,
  shift, modal, close, api, toast, showError, timestamp, mutate, confirmDialog, item, unconvert, UNIT_CHOICES } from './ui.js'
import { overview, trends, sleep } from './overview.js'
import { activities, training } from './training.js'
import './activity.js'
import { nutrition, journal, records } from './logs.js'
import { coach, weather } from './coach.js'
import { sources, settings } from './data.js'
import { running, fitness, charts, predictor } from './running.js'
import { mountPlots, resetPlots } from './plots.js'

const pages = {
  overview: ['Overview', overview, 'overview'], trends: ['Trends', trends, 'trends'],
  running: ['Running', running, 'run'], fitness: ['Fitness & form', fitness, 'trends'], charts: ['Custom charts', charts, 'activity'],
  races: ['Race predictor', predictor, 'target'],
  activities: ['Activities', activities, 'activity'], sleep: ['Sleep', sleep, 'sleep'],
  training: ['Training', training, 'training'], nutrition: ['Nutrition', nutrition, 'nutrition'],
  journal: ['Journal', journal, 'journal'], records: ['Health records', records, 'records'],
  coach: ['Coach', coach, 'coach'], weather: ['Weather', weather, 'weather'],
  sources: ['Data sources', sources, 'sources'], settings: ['Settings', settings, 'settings'],
}
const brand = `<a href="#overview" class="brand"><img src="/static/mark.svg" width="32" height="32" alt="">OpenHealth</a>`
const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
function home() {
  if (location.hash === '#records/age') {
    s.tabs.records = 'panel'
    return 'records'
  }
  if (location.hash === '#records') s.tabs.records = 'lab'
  return !Object.hasOwn(pages, location.hash.slice(1)) ? 'overview' : location.hash.slice(1)
}
const navItem = (key, label = pages[key][0]) => `<a href="#${key}" ${key === s.page || (s.page === 'races' && key === 'running') ? 'aria-current="page"' : ''}>
  ${icon(pages[key][2])}<span>${label}</span>${key === 'sources' && s.db.connected ? '<i class="dot"></i>' : ''}</a>`

function navigation() {
  const { profile: p, demo, connected } = s.db
  const initials = p.name.split(/\s+/).slice(0, 2).map(n => Array.from(n)[0]).join('').toUpperCase()
  return `<aside>
    ${brand}
    <nav aria-label="Primary">
      <div>${['overview', 'running', 'fitness', 'trends', 'activities', 'sleep'].map(key => navItem(key)).join('')}</div>
      <div><h4>Plan &amp; track</h4>${['training', 'nutrition', 'journal', 'records'].map(key => navItem(key)).join('')}</div>
      <div><h4>Explore</h4>${['coach', 'weather'].map(key => navItem(key)).join('')}</div>
      <div class="bottom">${navItem('sources')}${navItem('settings')}</div>
    </nav>
    <button class="profile" ${action(demo ? 'setup' : 'account')}>
      <span class="avatar">${esc(initials)}</span><span class="grow"><b>${esc(p.name)}</b><small>${demo ? 'Demo profile' : connected ? 'COROS connected' : 'Private vault'}</small></span>${icon('down', 16)}</button>
    </aside>
    <nav class="mobile-nav" aria-label="Quick access">${['overview', 'running'].map(key => navItem(key)).join('')}
      <button ${action('add')} aria-label="Add entry" class="mobile-add">${icon('plus', 24)}</button>
      ${navItem('fitness', 'Fitness')}<button ${action('menu')}>${icon('menu')}More</button></nav>`
}

function header() {
  const { demo, connected, poll, syncing, today } = s.db
  const mainDate = s.day === today ? 'Today, ' + dayText(s.day) : dayText(s.day, { year: 'numeric', month: 'short', day: 'numeric' })
  const date = `<div class="date-select">
    ${small('prev', 'Previous day', 'left')}
    <button ${action('calendar')} aria-label="Choose date: ${mainDate}">${icon('calendar', 16)}${mainDate}</button>
    ${small('next', 'Next day', 'right')}</div>`
  return `<header class="page-head">
    <div class="page-left"><h1>${pages[s.page][0]}</h1>
    ${['overview', 'running', 'races', 'fitness', 'charts', 'activities', 'sleep', 'journal', 'nutrition', 'training', 'records'].includes(s.page) ? date : ''}</div>
    <div class="page-actions">${demo ?
      `<span class="sample-label"><i></i>Demo data</span><button class="btn primary" ${action('setup')}>${s.session.configured ? 'Sign in' : 'Use my data'}${icon('arrow', 16)}</button>` :
      `${connected ? `<button class="sync-now ${syncing ? 'spin' : ''}" ${action('sync-now')} title="Last poll: ${esc(timestamp(poll?.started))}" ${syncing ? 'disabled' : ''}>${icon('sync', 17)}${syncing ? 'Syncing…' : 'Sync now'}</button>` :
        `<a class="text-link local-link" href="#sources">${icon('shield', 16)}Private vault</a>`}
       ${button('add', 'Log entry', 'plus', 'btn primary')}`}</div>
    </header>`
}

function render() {
  const app = $('#app')
  document.title = `${pages[s.page][0]} · OpenHealth`
  const report = ['running', 'races', 'fitness', 'charts'].includes(s.page)
  app.className = `shell${report ? ' report-shell' : ''}`
  if (!s.db.demo && s.db.profile?.theme) window.setTheme(s.db.profile.theme)
  resetPlots()
  app.innerHTML = `${navigation()}<main>${header()}<div class="page ${s.page}">${pages[s.page][1]()}</div></main>`
  mountPlots()
}

let poll, loaded = 0
async function reload() {
  clearTimeout(poll)
  const demo = !s.session.unlocked
  const before = s.db?.today
  s.db = await api(demo ? `sample?tz=${encodeURIComponent(tz)}` : 'state')
  loaded = Date.now()
  // An app left open overnight follows the calendar: a page that was on "today" moves to the new day.
  if (!s.day || (s.day === before && before !== s.db.today)) s.day = s.db.today
  render()
  if (s.db.notice) toast(s.db.notice)
  if (!demo && (s.db.syncing || s.db.connected)) {
    poll = setTimeout(refresh, s.db.syncing ? 2000 : 60000)
  }
}

const editing = () => $('#modal').open || $('main form') || ['input', 'textarea', 'select'].includes(document.activeElement.tagName.toLowerCase())
async function refresh() {
  if (document.hidden || editing()) {
    poll = setTimeout(refresh, 5000)
    return
  }
  try { await reload() } catch (e) { showError(e) }
}
s.render = render
s.reload = reload

function credentials(create) {
  const code = s.session.setup_code
  return `<form data-form="${create ? 'setup' : 'login'}" class="stack">
    ${create ? `<p>This creates an empty, private vault on this server. Demo data is never mixed in.</p>
      ${field('name', 'Your name', 'text', '', 'maxlength="45" required autocomplete="given-name" autofocus placeholder="First name or nickname"')}
      <small>Only used for your greeting and profile menu. It stays on this server and is not sent to AI providers.</small>
      ${code ? `${field('code', 'Server setup code', 'password', '', 'required autocomplete="off"')}<small>Find <code>setup-code</code> in the server data directory. For Docker: <code>docker compose exec openhealth cat /data/setup-code</code></small>` : ''}` : ''}
    ${field('password', 'Passphrase', 'password', '', `autocomplete="${create ? 'new' : 'current'}-password" required ${create ? 'minlength="12" placeholder="At least 12 characters"' : 'autofocus'}`)}
    ${create ? `${field('confirm', 'Confirm passphrase', 'password', '', 'autocomplete="new-password" required')}
      <div class="warning">${icon('info', 17)}<span>There is no passphrase recovery. Save it in a password manager before you continue.</span></div>
      ${select('units', 'Units', UNIT_CHOICES, 'us')}
      <small>Time zone: ${esc(tz)}. Units, time zone and goals can be changed later in Settings. The passphrase controls who can open this app; it does not encrypt the files on disk.</small>` : ''}
    ${submit(create ? 'Create my vault' : 'Unlock vault', 'lock')}</form>`
}
function locked() {
  $('#app').className = 'gate'
  $('#app').innerHTML = `<div class="panel login">${brand}<h1>Welcome back</h1>${credentials(false)}${button('preview', 'Explore demo data', '', 'btn ghost')}</div>`
}
async function start() {
  s.session = await api('session')
  s.page = home()
  if (s.session.configured && !s.session.unlocked) return locked()
  await reload()
}
actions.setup = () => modal(s.session.configured ? 'Unlock vault' : 'Set up OpenHealth', credentials(!s.session.configured), 'narrow')
actions.preview = () => reload()
actions.account = () => modal(s.db.profile.name, `<div class="stack">
  <a href="#settings" class="btn">${icon('settings', 18)} Settings</a>${button('logout', 'Lock vault', 'lock')}</div>`, 'narrow')
actions.logout = async () => {
  await api('logout', {})
  location.replace('/')
  location.reload()
}
forms.login = async data => {
  await api('login', data)
  location.reload()
}
forms.setup = async data => {
  if (data.password !== data.confirm) throw new Error('Passphrases do not match.')
  await api('setup', { ...data, timezone: tz })
  location.replace('/#sources')
  location.reload()
}
actions.close = close
$('#modal').addEventListener('close', e => { if (!e.target.open) e.target.replaceChildren() })
actions.tab = value => {
  const [page, id] = value.split(':')
  s.tabs[page] = id
  if (page === 'records') history.replaceState(null, '', id === 'panel' ? '#records/age' : '#records')
  render()
}
actions.menu = () => modal('OpenHealth', `<nav class="all-nav">${Object.keys(pages).map(key => navItem(key)).join('')}</nav>
  <footer>${s.db.demo ? button('setup', 'Use my data', 'arrow', 'btn primary') : button('logout', 'Lock vault', 'lock')}</footer>`)
actions.day = day => { s.day = day; close(); render() }
actions.prev = () => actions.day(shift(s.day, -1))
actions.next = () => actions.day(shift(s.day, 1))
actions.calendar = () => modal('Go to date', `<form data-form="calendar" class="stack">
  ${field('day', 'Date', 'date', s.day, 'min="1900-01-01" max="2200-12-31" required')}
  <footer>${button('day', 'Today', '', 'btn', s.db.today)}${submit('Go to date')}</footer></form>`, 'narrow')
forms.calendar = ({ day }) => actions.day(day)
actions.add = () => {
  const entries = [
    ['daily', 'Health metrics', 'activity'], ['activity', 'Activity', 'run'], ['meal', 'Meal', 'nutrition'],
    ['journal', 'Check-in', 'journal'], ['lab', 'Lab result', 'lab'], ['record', 'Clinical record', 'records'],
    ['scheduled', 'Schedule workout', 'calendar'], ['import', 'Import file', 'upload'], ['race-result', 'Race result', 'target'],
  ]
  modal('Log entry', `<div class="add-grid">${entries.map(([id, label, glyph]) =>
    `<button ${action(['import', 'race-result'].includes(id) ? id : 'entry', id)}>${badge(glyph)}${label}</button>`).join('')}</div>`)
}
actions.delete = id => {
  if (s.db.demo) return actions.setup()
  const row = item(id)
  confirmDialog(`Remove ${row?.title || 'record'}?`, 'This removes the dashboard record. Imported originals are managed separately in Data sources. A future sync can reimport the record.', 'Remove',
    () => mutate(`entries/${id}`, undefined, 'Record removed', 'DELETE'))
}

document.addEventListener('click', async e => {
  if (e.target.closest('a[href^="#"]')) close()
  const b = e.target.closest('[data-action]')
  if (!b || b.disabled) return
  const fn = actions[b.dataset.action]
  if (!fn) return showError(new Error('This action is not available. Reload OpenHealth.'))
  e.preventDefault()
  b.disabled = true
  try { await fn(b.dataset.value, b) } catch (err) { showError(err) }
  finally { b.disabled = false }
})
document.addEventListener('change', async e => {
  const fn = changes[e.target.dataset.change]
  if (fn) {
    try { await fn(e.target) } catch (err) { showError(err) }
  }
})
document.addEventListener('input', e => {
  if (e.target.dataset.change === 'target') e.target.nextElementSibling.value = `${e.target.value} bpm`
})
document.addEventListener('submit', async e => {
  e.preventDefault()
  const form = e.target
  const btn = e.submitter
  if (form.getAttribute('aria-busy') === 'true') return
  const data = new FormData(form)
  for (const name of new Set([...form.querySelectorAll('input[data-unit]')].map(i => i.name))) {
    const inputs = form.querySelectorAll(`input[data-unit][name="${name}"]`)
    data.delete(name)
    for (const i of inputs) data.append(name, i.value === '' ? '' : String(+unconvert(i.value, i.dataset.unit).toFixed(4)))
  }
  for (const name of new Set([...form.querySelectorAll('input[data-duration]')].map(i => i.name))) {
    const part = p => form.querySelector(`input[data-duration="${p}"][name="${name}"]`).value
    data.delete(name)
    data.append(name, part('h') === '' && part('m') === '' ? '' : String(Number(part('h') || 0) * 60 + Number(part('m') || 0)))
  }
  const label = btn?.innerHTML
  $('.error', form)?.remove()
  form.setAttribute('aria-busy', 'true')
  if (btn) { btn.disabled = true; btn.textContent = 'Working…' }
  try {
    await forms[form.dataset.form](Object.fromEntries(data), form, data)
  } catch (err) { showError(err, form) }
  finally {
    form.removeAttribute('aria-busy')
    if (btn) { btn.disabled = false; btn.innerHTML = label }
  }
})
window.addEventListener('hashchange', () => {
  if (!s.db) return
  close()
  s.page = home()
  window.scrollTo(0, 0)
  render()
})
window.addEventListener('pageshow', e => { if (e.persisted) location.reload() })

// A home-screen app is resumed, not reopened, and has no browser reload button. So it catches up by itself when
// it comes back to the front, and after a long time away it starts over to pick up a newer version of the app.
let hiddenAt = 0
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { hiddenAt = Date.now(); return }
  if (!s.db || editing()) return
  if (hiddenAt && Date.now() - hiddenAt > 4 * 3600e3) return location.reload()
  if (Date.now() - loaded > 60e3) refresh()
})
// Tapping the tab you are already on goes back to the top and refreshes, as tab bars do.
document.addEventListener('click', e => {
  const link = e.target.closest('.mobile-nav a[aria-current]')
  if (!link || link.getAttribute('href') !== location.hash) return
  e.preventDefault()
  window.scrollTo({ top: 0, behavior: 'smooth' })
  if (Date.now() - loaded > 5e3) refresh()
})
// Pull down past the top of the page to refresh. Only as a home-screen app: a browser tab has its own.
if (document.documentElement.classList.contains('standalone')) {
  const pull = $('#pull'), limit = 72
  let touching = false, lowest = 0, busy = false
  const show = () => pull.style.setProperty('--pull', busy ? 1 : Math.min(1, Math.max(0, -window.scrollY / limit)).toFixed(2))
  document.addEventListener('touchstart', () => { touching = true; lowest = 0 }, { passive: true })
  window.addEventListener('scroll', () => {
    if (touching) lowest = Math.min(lowest, window.scrollY)
    show()
  }, { passive: true })
  const release = async () => {
    if (!touching) return
    touching = false
    if (lowest > -limit || busy || !s.db || editing()) return
    busy = true
    pull.classList.add('busy')
    try { await reload() } catch (e) { showError(e) }
    busy = false
    pull.classList.remove('busy')
    show()
  }
  document.addEventListener('touchend', release, { passive: true })
  document.addEventListener('touchcancel', release, { passive: true })
}
// iOS only shows pressed (:active) styles on a page that listens for touches.
document.addEventListener('touchstart', () => {}, { passive: true })
function fitViewport() {
  const view = window.visualViewport
  if (!view) return
  document.documentElement.style.setProperty('--visible-h', `${Math.round(view.height)}px`)
  document.body.classList.toggle('keyboard', view.scale === 1 && innerHeight - view.height > 130)
}
window.visualViewport?.addEventListener('resize', fitViewport)
fitViewport()
start().catch(e => {
  $('#app').innerHTML = `<div class="loading"><b>Could not open OpenHealth.</b><p>${esc(e.message)}</p><a href="/">Try again</a></div>`
})
