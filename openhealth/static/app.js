import { $, s, actions, forms, changes, icon, badge, button, small, action, esc, field, select, submit,
  shift, modal, close, bindDialog, api, toast, showError, timestamp, mutate, confirmDialog, item, unconvert, UNIT_CHOICES, parentPage } from './ui.js'
import { overview, mountOverview, trends, sleep } from './overview.js'
import { dayStrip } from './calendar.js'
import { activities, training } from './training.js'
import './activity.js'
import { journal, records } from './logs.js'
import { coach, refreshCoach } from './coach.js'
import { sources, settings, showRecoveryKey } from './data.js'
import { running, fitness, charts, predictor, form } from './running.js'
import { mountPlots, resetPlots } from './plots.js'

const pages = {
  overview: ['Overview', overview, 'overview'], trends: ['Trends', trends, 'trends'],
  running: ['Running', running, 'run'], fitness: ['Fitness & form', fitness, 'bolt'], charts: ['Custom charts', charts, 'trends'],
  races: ['Race predictor', predictor, 'target'], form: ['Running form', form, 'run'],
  activities: ['Activities', activities, 'activity'], sleep: ['Sleep', sleep, 'sleep'],
  training: ['Training plan', training, 'training'], journal: ['Journal', journal, 'journal'],
  records: ['Health records', records, 'records'], coach: ['Coach', coach, 'coach'],
  sources: ['Data sources', sources, 'sources'], settings: ['Settings', settings, 'settings'],
}
const brand = `<a href="#overview" class="brand"><span class="brand-mark" aria-hidden="true"></span>OpenHealth</a>`
const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
function home() {
  if (location.hash === '#sources/shortcut') {
    s.tabs.sources = 'api'
    return 'sources'
  }
  if (location.hash === '#records/age') {
    s.tabs.records = 'panel'
    return 'records'
  }
  if (location.hash === '#records') s.tabs.records = 'lab'
  return !Object.hasOwn(pages, location.hash.slice(1)) ? 'overview' : location.hash.slice(1)
}
// The sidebar and the phone's More menu list the same pages in the same groups. A page that is a tab of another
// (ui.js lists them) is reached from its parent, which stays highlighted.
const sections = [['', ['overview', 'coach']], ['Training', ['activities', 'running', 'fitness', 'training']],
  ['Health', ['sleep', 'trends', 'journal', 'records']], ['', ['sources', 'settings']]]
const navGroups = () => sections.map(([title, keys], i) => `<div${i === sections.length - 1 ? ' class="bottom"' : ''}>
  ${title ? `<h4>${title}</h4>` : ''}${keys.map(key => navItem(key)).join('')}</div>`).join('')
const navItem = (key, label = pages[key][0]) => `<a href="#${key}" ${key === parentPage(s.page) ? 'aria-current="page"' : ''}>
  ${icon(pages[key][2])}<span>${label}</span>${key === 'sources' && s.db.connected ? '<i class="dot"></i>' : ''}</a>`

function navigation() {
  const { profile: p, demo, connected, connectors = [] } = s.db
  const initials = p.name.split(/\s+/).slice(0, 2).map(n => Array.from(n)[0]).join('').toUpperCase()
  const active = connectors.filter(c => c.connected).map(c => c.source)
  const subtitle = demo ? 'Demo profile' : active.length ? `${active.join(' · ')} connected` : connected ? 'Device connected' : 'Private vault'
  return `<aside>
    ${brand}
    <nav aria-label="Primary">${navGroups()}</nav>
    <button class="profile" ${action(demo ? 'setup' : 'account')}>
      <span class="avatar">${esc(initials)}</span><span class="grow"><b>${esc(p.name)}</b><small>${esc(subtitle)}</small></span>${icon('down', 16)}</button>
    </aside>
    <nav class="mobile-nav" aria-label="Quick access">${['overview', 'running'].map(key => navItem(key)).join('')}
      <button ${action('add')} aria-label="Add entry" class="mobile-add">${icon('plus', 24)}</button>
      ${navItem('journal')}<button ${action('menu')}>${icon('menu')}More</button></nav>`
}

function header() {
  const { demo, connected, poll, syncing } = s.db
  return `<header class="page-head">
    <div class="page-left"><h1>${pages[parentPage(s.page)][0]}</h1>
    ${['overview', 'running', 'form', 'races', 'fitness', 'charts', 'activities', 'sleep', 'journal', 'training', 'records'].includes(s.page) ? dayStrip() : ''}</div>
    <div class="page-actions">${small('open-coach', 'Open Coach', 'coach')}${demo ?
      `<span class="sample-label"><i></i>Demo data</span><button class="btn primary" ${action('setup')}>${s.session.configured ? 'Sign in' : 'Use my data'}${icon('arrow', 16)}</button>` :
      `${connected ? `<button class="sync-now ${syncing ? 'spin' : ''}" ${action('sync-now')} title="Last poll: ${esc(timestamp(poll?.started))}" ${syncing ? 'disabled' : ''}>${icon('sync', 17)}${syncing ? 'Syncing…' : 'Sync now'}</button>` :
        `<a class="text-link local-link" href="#sources">${icon('shield', 16)}Private vault</a>`}
       ${button('add', 'Log entry', 'plus', 'btn primary')}`}</div>
    </header>`
}

// Motion, for mouse and trackpad. A new page fades and rises in, around the parts that stay where they are. A render
// that follows a click or a change within a page is shown as a view transition, so the old and new states cross-fade
// (style.css has the timing). And the highlight of the rail, or of the segmented control that was clicked, glides to
// its new item. Background refreshes and touch screens render at once.
const pointer = matchMedia('(hover: hover) and (pointer: fine)'), calm = matchMedia('(prefers-reduced-motion: reduce)')
const segments = '.ranges, .tabs, .history-periods, .days'
let gesture = -1e4, segment = -1, named, active, pressed = false
function touched(e) {
  gesture = performance.now()
  const control = e.type === 'click' && e.target.closest?.(`main :is(${segments})`)
  segment = control ? [...document.querySelectorAll(`main :is(${segments})`)].indexOf(control) : -1
}
// The page takes no clicks while a view transition plays: they land on <html>. So a press ends the transition, and
// its click is passed on to whatever is under the pointer.
document.addEventListener('pointerdown', () => {
  pressed = Boolean(active)
  active?.skipTransition()
}, true)
document.addEventListener('click', e => {
  const lost = pressed && e.target === document.documentElement
  pressed = false
  const under = lost && document.elementFromPoint(e.clientX, e.clientY)
  if (!under || under === e.target) return
  e.stopImmediatePropagation()
  under.click()
}, true)
document.addEventListener('click', touched, true)
document.addEventListener('change', touched, true)
// The clicked control is found again by its position once the page has been rebuilt.
const control = () => document.querySelectorAll(`main :is(${segments})`)[segment]
// Where a highlight sits inside its control, so that the next one can set off from there.
function spot(el, within) {
  if (!el) return
  const a = el.getBoundingClientRect(), b = el.closest(within).getBoundingClientRect()
  return { x: a.left - b.left, y: a.top - b.top, w: a.width, h: a.height }
}
// A highlight is its item's ::before layer. It starts where the old one was and settles under the new label.
function glide(el, within, from, duration) {
  const to = spot(el, within)
  if (!from?.w || !to?.w || (from.x === to.x && from.y === to.y) || calm.matches || !pointer.matches) return
  const start = `translate(${from.x - to.x}px, ${from.y - to.y}px) scale(${from.w / to.w}, ${from.h / to.h})`
  el.animate({ transform: [start, 'none'], transformOrigin: ['0 0', '0 0'] },
    { duration, easing: 'cubic-bezier(.16, 1, .3, 1)', pseudoElement: '::before' })
  // A label is only readable in the colour that suits what is under it. So the new label keeps the plain colour
  // until the highlight is nearly there, and the old one keeps the highlighted colour until it has left.
  const rest = [...el.closest(within).querySelectorAll(el.localName)].filter(item => item !== el)
  if (!rest.length) return
  const on = getComputedStyle(el).color, off = getComputedStyle(rest[0]).color
  el.animate({ color: [off, off, on], offset: [0, .2, .55] }, duration)
  const old = rest.find(item => {
    const at = spot(item, within)
    return Math.abs(at.x - from.x) < 1 && Math.abs(at.y - from.y) < 1
  })
  old?.animate({ color: [on, on, off], offset: [0, .1, .4] }, duration)
}
function draw(top) {
  const app = $('#app')
  const rail = spot($('aside nav [aria-current]'), 'aside'), pill = spot(control()?.querySelector('.selected'), segments)
  document.title = `${pages[s.page][0]} · OpenHealth`
  const report = ['running', 'form', 'races', 'fitness', 'charts'].includes(s.page)
  app.className = `shell${report ? ' report-shell' : ''}`
  if (!s.db.demo) window.setTheme(s.db.profile.theme, s.db.profile.palette)
  resetPlots()
  app.innerHTML = `${navigation()}<main>${header()}<div class="page ${s.page}">${pages[s.page][1]()}</div></main>`
  mountPlots()
  if (s.page === 'overview') mountOverview()
  if (top) window.scrollTo(0, 0)
  glide($('aside nav [aria-current]'), 'aside', rail, 340)
  glide(control()?.querySelector('.selected'), segments, pill, 240)
}
// What a new page brings fades in. The rail, the header's buttons, the date if the last page had one, and the bar
// that holds the clicked tabs are on both pages, so they stay still.
function arrive(dated) {
  const held = control()?.closest('.page > *')
  const parts = [$('main h1'), !dated && $('main .day-strip'), ...$('main .page').children]
  const steps = calm.matches ? { opacity: [0, 1] } : { opacity: [0, 1], transform: ['translateY(10px)', 'none'] }
  for (const el of parts) {
    if (el && el !== held) el.animate(steps, { duration: calm.matches ? 160 : 300, easing: 'cubic-bezier(.16, 1, .3, 1)' })
  }
}
// The clicked control is a layer of its own in the transition, so it does not cross-fade while its highlight glides.
function layer(el) {
  named?.style.removeProperty('view-transition-name')
  named = calm.matches ? null : el
  named?.style.setProperty('view-transition-name', 'segment')
}
function render(page = false) {
  const moving = performance.now() - gesture < 700 && pointer.matches && !document.hidden && $('main')
  // Two different pages are never shown on top of each other, so only a change within a page cross-fades.
  if (!moving || page || !document.startViewTransition) {
    const dated = Boolean($('main .day-strip'))
    draw(page)
    if (moving && page) arrive(dated)
    segment = -1
    return
  }
  layer(control())
  const transition = active = document.startViewTransition(() => {
    draw(page)
    layer(control())
    segment = -1
  })
  transition.ready.catch(() => {})
  transition.finished.finally(() => {
    if (transition !== active) return
    active = null
    layer()
  })
}

let poll, loaded = 0
async function reload() {
  clearTimeout(poll)
  const demo = !s.session.unlocked
  const before = s.db?.today
  s.db = await api(demo ? `sample?tz=${encodeURIComponent(tz)}` : 'state')
  if (demo && !Object.hasOwn(s.db.palettes, document.documentElement.dataset.palette)) {
    window.setTheme(document.documentElement.dataset.theme, s.db.profile.palette, false)
  }
  loaded = Date.now()
  // An app left open overnight follows the calendar: a page that was on "today" moves to the new day.
  if (!s.day || (s.day === before && before !== s.db.today)) s.day = s.db.today
  render()
  refreshCoach()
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
      ${code ? `${field('code', 'One-time setup code', 'password', '', 'required autocomplete="off" autocapitalize="none" spellcheck="false"')}
        <small>Only the server owner can set up this vault. On Render, copy <code>OPENHEALTH_SETUP_CODE</code> from Environment. With Docker, run this on the host:</small>
        <pre>docker compose exec openhealth cat /data/setup-code</pre>
        ${button('copy-text', 'Copy Docker command', 'code', 'btn compact')}
        <small>Using a server shell instead? Run <code>python -m openhealth setup-code</code> there. The code expires when you create your vault.</small>` : ''}` : ''}
    ${field('password', 'Passphrase', 'password', '', `autocomplete="${create ? 'new' : 'current'}-password" required ${create ? 'minlength="12" placeholder="At least 12 characters"' : 'autofocus'}`)}
    ${create ? `${field('confirm', 'Confirm passphrase', 'password', '', 'autocomplete="new-password" required')}
      <small>Save your passphrase in a password manager. Next, you’ll get a one-time recovery key.</small>
      ${select('units', 'Units', UNIT_CHOICES, 'us')}
      <small>Time zone: ${esc(tz)}. Units, time zone and goals can be changed later in Settings. The passphrase controls who can open this app; it does not encrypt the files on disk.</small>` : ''}
    ${submit(create ? 'Create my vault' : 'Unlock vault', 'lock')}
    ${create ? '' : button('recover', 'Forgot passphrase? Use a recovery key', '', 'text-link')}</form>`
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
  await openShortcutGuide()
}
async function openShortcutGuide() {
  if (s.session.unlocked && location.hash === '#sources/shortcut') {
    history.replaceState(null, '', '/#sources')
    await actions['apple-shortcut']()
  }
}
actions['copy-text'] = async (_, button) => {
  if (!navigator.clipboard) throw new Error('Select the text above and copy it manually.')
  await navigator.clipboard.writeText(button.previousElementSibling.textContent)
  button.textContent = 'Copied'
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
actions.recover = () => modal('Reset passphrase', `<form data-form="recover" class="stack">
  <p>Enter your saved recovery key to set a new passphrase and sign out other browsers. You’ll receive a replacement key.</p>
  ${field('recovery_key', 'One-time recovery key', 'password', '', 'required autofocus autocomplete="off" spellcheck="false" maxlength="100"')}
  ${field('password', 'New passphrase', 'password', '', 'required minlength="12" autocomplete="new-password" placeholder="At least 12 characters"')}
  ${field('confirm', 'Confirm passphrase', 'password', '', 'required autocomplete="new-password"')}
  ${submit('Reset passphrase', 'lock')}
  <small>No key? There’s no reset service. You can restore a trusted backup into a new, empty vault.</small></form>`, 'narrow')
async function unlockWithKey(path, { confirm, ...data }) {
  if (data.password !== confirm) throw new Error('Passphrases do not match.')
  const { recovery_key } = await api(path, data)
  showRecoveryKey(recovery_key)
  history.replaceState(null, '', '/#sources')
  s.session = { configured: true, unlocked: true }
  s.page = 'sources'
  s.tabs = { sources: 'connect' }
  s.filters = {}
  s.runPrefs = null
  s.day = ''
  await reload()
}
forms.setup = data => unlockWithKey('setup', { ...data, timezone: tz })
forms.recover = data => unlockWithKey('recover', data)
actions.close = close
bindDialog($('#modal'), () => $('#modal').replaceChildren())
actions.tab = value => {
  const [page, id] = value.split(':')
  s.tabs[page] = id
  if (page === 'records') history.replaceState(null, '', id === 'panel' ? '#records/age' : '#records')
  render()
}
actions.menu = () => modal('OpenHealth', `<nav class="all-nav">${navGroups()}</nav>
  <footer>${s.db.demo ? button('setup', 'Use my data', 'arrow', 'btn primary') : button('logout', 'Lock vault', 'lock')}</footer>`)
actions.day = day => { s.day = day; close(); render() }
// On a touch screen the week has no arrows: a sideways swipe across it goes to the week after or before.
let swipe = null
document.addEventListener('pointerdown', e => {
  swipe = e.pointerType !== 'mouse' && e.target.closest?.('.days') ? { x: e.clientX, y: e.clientY } : null
})
document.addEventListener('pointerup', e => {
  if (!swipe) return
  const across = e.clientX - swipe.x, down = e.clientY - swipe.y
  swipe = null
  if (Math.abs(across) > 44 && Math.abs(across) > Math.abs(down) * 1.5) actions.day(shift(s.day, across < 0 ? 7 : -7))
})
actions.add = () => {
  const entries = [
    ['daily', 'Health metrics', 'activity'], ['activity', 'Activity', 'run'],
    ['journal', 'Journal entry', 'journal'], ['lab', 'Lab result', 'lab'], ['record', 'Clinical record', 'records'],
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
  if (e.target.closest('a[href^="#"]')) {
    if ($('#coach-panel:modal')) actions['coach-close']()
    close()
  }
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
  gesture = performance.now()
  render(true)
  openShortcutGuide().catch(e => showError(e))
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
