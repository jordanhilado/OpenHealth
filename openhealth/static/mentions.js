import { $, esc, icon, duration, distance, dayOf, shift } from './ui.js'

const types = {
  activity: ['Activity', 'activity'], scheduled: ['Scheduled workout', 'calendar'], routine: ['Routine', 'training'],
  journal: ['Journal', 'journal'], lab: ['Lab result', 'lab'], panel: ['Blood panel', 'lab'], record: ['Document', 'records'],
  race_result: ['Race result', 'target'], event: ['Event', 'calendar'], run_week: ['Running week', 'run'],
  custom_chart: ['Chart', 'trends'],
}

export function mentionAt(value, caret) {
  const match = value.slice(0, caret).match(/(?:^|\s)@([^@\n]*)$/)
  return match && { start: caret - match[1].length - 1, query: match[1] }
}

export function references(db) {
  const all = []
  const yesterday = shift(db.today, -1)
  const dates = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
  const longDates = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
  const add = (ref, day, kind, glyph, title, detail, terms) => {
    const relative = day === db.today ? 'today' : day === yesterday ? 'yesterday' : ''
    const search = [title, day, longDates.format(dayOf(day)), relative, kind, detail, terms].join(' ').toLowerCase()
    all.push({ ref, day, kind, glyph, title, detail, search, label: kind === 'day' ? title : `${title} · ${day}` })
  }
  for (const d of db.days) {
    const readings = [d.sleep != null && `${duration(d.sleep, false)} sleep`, d.hrv != null && `HRV ${d.hrv} ms`,
      d.steps != null && `${d.steps} steps`, d.training != null && `${duration(d.training, false)} training`]
    add(`day:${d.day}`, d.day, 'day', 'calendar', `Day log · ${dates.format(dayOf(d.day))}`,
      readings.filter(Boolean).join(' · ') || 'Daily readings', [...Object.keys(d), ...Object.values(d.sources)].join(' '))
  }
  for (const i of db.items) {
    if (!Object.hasOwn(types, i.kind)) continue
    const [name, glyph] = types[i.kind]
    const detail = [name, i.day, i.time?.slice(0, 5), i.duration && duration(i.duration, false),
      i.distance != null && distance(i.distance), i.source].filter(Boolean).join(' · ')
    add(`entry:${i.id}`, i.day, i.kind, glyph, i.title || i.sport || name, detail,
      [i.sport, i.run_type, i.plan, i.category, i.unit, i.loinc, i.note].join(' '))
  }
  for (const i of db.source_rows) {
    add(`source:${i.id}`, i.day, 'source', 'sources', `${i.source} · ${i.title || i.sport || 'Daily readings'}`,
      [i.kind, i.day, i.time?.slice(0, 5)].filter(Boolean).join(' · '), i.sport)
  }
  all.sort((a, b) => b.day.localeCompare(a.day))
  return new Map(all.map(item => [item.ref, item]))
}

export function matching(options, query, filter) {
  const words = query.toLowerCase().trim().split(/\s+/)
  return options.filter(item => (filter === 'other' ? !['day', 'activity', 'source'].includes(item.kind) :
    filter ? item.kind === filter : item.kind !== 'source')
    && words.every(word => item.search.includes(word)))
}

export function pickData(panel, index, draft, day, changed, query = '') {
  const box = document.createElement('section')
  box.className = 'coach-picker'
  box.setAttribute('aria-label', 'Attach data')
  box.innerHTML = `<div class="row"><input type="search" placeholder="Date, activity or metric" aria-label="Search your data"
      role="combobox" aria-controls="coach-options" aria-expanded="true" aria-autocomplete="list" autocomplete="off" value="${esc(query)}">
    <button type="button" class="btn compact">Done</button></div>
    <div class="ranges">${[['', 'All'], ['activity', 'Activities'], ['day', 'Days'], ['other', 'Other'], ['source', 'Sources']].map(([key, title]) =>
      `<button type="button" data-filter="${key}">${title}</button>`).join('')}</div>
    <div id="coach-options" role="listbox" aria-label="Your data" aria-multiselectable="true"></div>
    <small role="status"></small>`
  panel.append(box)
  const input = $('input', box), list = $('#coach-options', box), status = $('small', box)
  const options = [...index.values()]
  const preferred = options.filter(i => i.day === day)
  const ordered = [...preferred, ...options.filter(i => i.day !== day)]
  let filter = '', current = 0, shown = 0, results
  const focusRow = position => {
    list.children[current]?.classList.remove('active')
    current = position
    const row = list.children[current]
    if (row) {
      row.classList.add('active')
      input.setAttribute('aria-activedescendant', row.id)
      row.scrollIntoView({ block: 'nearest' })
    } else input.removeAttribute('aria-activedescendant')
  }
  function more() {
    list.insertAdjacentHTML('beforeend', results.slice(shown, shown + 30).map((i, n) =>
      `<button type="button" role="option" id="coach-option-${shown + n}" tabindex="-1" aria-selected="${draft.refs.includes(i.ref)}">
        ${icon(i.glyph, 17)}<span class="grow"><b>${esc(i.title)}</b><small>${esc(i.detail)}</small></span>${icon('check', 16)}</button>`).join(''))
    shown = list.children.length
  }
  function count() {
    status.textContent = `${draft.refs.length}/12 selected · ${results.length ? `${results.length} matches` : 'No matches. Try another name or date.'}`
  }
  function show() {
    results = matching(ordered, input.value, filter)
    for (const b of box.querySelectorAll('[data-filter]')) {
      b.classList.toggle('selected', b.dataset.filter === filter)
      b.setAttribute('aria-pressed', b.dataset.filter === filter)
    }
    shown = 0
    list.replaceChildren()
    more()
    focusRow(0)
    count()
  }
  function toggle(n) {
    const item = results[n]
    if (!item) return
    if (draft.refs.includes(item.ref)) draft.refs = draft.refs.filter(ref => ref !== item.ref)
    else if (draft.refs.length < 12) draft.refs.push(item.ref)
    else { status.textContent = 'Remove a selection before adding more than 12.'; return }
    list.children[n].setAttribute('aria-selected', draft.refs.includes(item.ref))
    focusRow(n)
    count()
    changed()
  }
  function dismiss() {
    box.remove()
    $('#question', panel).focus()
  }
  input.oninput = show
  list.onscroll = () => {
    if (shown < results.length && list.scrollTop + list.clientHeight >= list.scrollHeight - 24) more()
  }
  box.onclick = e => {
    const b = e.target.closest('button')
    if (!b) return
    if (b.hasAttribute('data-filter')) { filter = b.dataset.filter; show() }
    else if (b.getAttribute('role') === 'option') toggle([...list.children].indexOf(b))
    else return dismiss()
    input.focus({ preventScroll: true })
  }
  box.onkeydown = e => {
    if (e.isComposing) return
    if (e.key === 'Escape') { e.preventDefault(); dismiss() }
    if (e.target !== input) return
    if (e.key === 'Enter') {
      e.preventDefault()
      if (results.length) { toggle(current); if (!e.shiftKey) dismiss() }
    }
    if (['ArrowDown', 'ArrowUp'].includes(e.key) && results.length) {
      e.preventDefault()
      const n = Math.max(0, Math.min(results.length - 1, current + (e.key === 'ArrowDown' ? 1 : -1)))
      if (n >= shown) more()
      focusRow(n)
    }
  }
  show()
  input.focus({ preventScroll: true })
}
