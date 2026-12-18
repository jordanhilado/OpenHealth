// The calendar in the page header: the week around the selected day as a strip of day tiles, and a dialog with the
// whole month. Past days are muted, today is tinted, the selected day is filled. Dots under a number say what is
// recorded for that day.
import { $, s, actions, forms, icon, small, action, button, submit, esc, shift, dayOf, dayText, modal } from './ui.js'

// One dot per kind of entry, in this order: its key, its tone class, its name, and its name in the month's key.
const marks = [
  ['workout', 'orange', 'Workout', 'Workout'], ['planned', 'orange hollow', 'Planned workout', 'Planned'], ['race', 'rose', 'Race', 'Race'],
  ['journal', 'blue', 'Journal entry', 'Journal'], ['record', 'purple', 'Health record', 'Record'],
]
const monday = day => shift(day, -((dayOf(day).getUTCDay() + 6) % 7))

function entries() {
  const found = new Map()
  const add = (day, key) => found.set(day, (found.get(day) || new Set()).add(key))
  for (const i of s.db.items) {
    if (!i.day) continue
    if (i.kind === 'activity') add(i.day, i.race ? 'race' : 'workout')
    else if (i.kind === 'scheduled' && !i.paused) add(i.day, i.done ? 'workout' : 'planned')
    else if (i.kind === 'race_result') add(i.day, 'race')
    else if (i.kind === 'journal') add(i.day, 'journal')
    else if (['lab', 'panel', 'record'].includes(i.kind)) add(i.day, 'record')
  }
  return found
}

// A day, in the strip (with its weekday) or in the month grid (where a day of another month is faint).
function tile(day, found, month = '') {
  const today = s.db.today, has = found.get(day) || new Set()
  // A session that was planned and then done, or raced, shows as what happened.
  const shown = marks.filter(([key]) => has.has(key) && !(key === 'planned' && (has.has('workout') || has.has('race'))))
  const state = [day === s.day && 'selected', day === today ? 'today' : day < today && 'past', month && !day.startsWith(month) && 'outside']
  const label = `${dayText(day, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}${day === today ? ', today' : ''}${
    shown.length ? `. ${shown.map(mark => mark[2]).join(', ')}` : ''}`
  return `<button type="button" class="${state.filter(Boolean).join(' ')}" ${action('day', day)} title="${esc(label)}" aria-label="${esc(label)}"${
    day === s.day ? ' aria-current="date"' : ''}>${month ? '' : `<span>${dayText(day, { weekday: 'short' })}</span>`}<b>${Number(day.slice(-2))}</b>
    <span class="marks">${shown.map(([, tone]) => `<i class="${tone}"></i>`).join('')}</span></button>`
}

export function dayStrip() {
  const start = monday(s.day), found = entries()
  return `<div class="day-strip">
    <button type="button" class="month-open" ${action('calendar')} title="Open the month" aria-label="${esc(dayText(s.day, { month: 'long', year: 'numeric' }))}, open the month">
      ${icon('calendar', 15)}<b>${dayText(s.day, { month: 'short' })}</b><small>${s.day.slice(0, 4)}</small></button>
    ${small('day', 'Previous week', 'left', shift(s.day, -7))}
    <div class="days" role="group" aria-label="Week of ${esc(dayText(start, { month: 'long', day: 'numeric' }))}">
      ${Array.from({ length: 7 }, (_, i) => tile(shift(start, i), found)).join('')}</div>
    ${small('day', 'Next week', 'right', shift(s.day, 7))}</div>`
}

// Six weeks are always drawn, so the dialog keeps its height from month to month.
let shownMonth = ''
const monthTitle = () => dayText(`${shownMonth}-01`, { month: 'long', year: 'numeric' })
const step = months => {
  const d = dayOf(`${shownMonth}-01`)
  d.setUTCMonth(d.getUTCMonth() + months)
  return d.toISOString().slice(0, 7)
}
function monthView() {
  const start = monday(`${shownMonth}-01`), found = entries()
  return `<div class="month-view">
    <div class="row month-bar">${button('day', 'Today', '', 'btn compact', s.db.today)}
      <span class="actions">${small('month', 'Previous month', 'left', step(-1))}${small('month', 'Next month', 'right', step(1))}</span></div>
    <div class="month-grid">${Array.from({ length: 7 }, (_, i) => `<span>${dayText(shift(start, i), { weekday: 'short' })}</span>`).join('')}
      ${Array.from({ length: 42 }, (_, i) => tile(shift(start, i), found, shownMonth)).join('')}</div>
    <p class="mark-key">${marks.map(([, tone, , name]) => `<span><i class="${tone}"></i>${name}</span>`).join('')}</p>
    <form data-form="calendar" class="go-date"><label class="field"><span>Go to date</span>
      <input name="day" type="date" value="${s.day}" min="1900-01-01" max="2200-12-31" required></label>${submit('Go')}</form></div>`
}
actions.calendar = () => {
  shownMonth = s.day.slice(0, 7)
  modal(monthTitle(), monthView(), 'narrow')
}
// Another month replaces the grid in place, and the arrow that was pressed keeps the focus.
actions.month = month => {
  const back = month < shownMonth
  shownMonth = month
  $('#modal-title').textContent = monthTitle()
  $('#modal .modal-body').innerHTML = monthView()
  $(`#modal [title="${back ? 'Previous' : 'Next'} month"]`).focus()
}
forms.calendar = ({ day }) => actions.day(day)
