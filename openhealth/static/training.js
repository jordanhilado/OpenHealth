import { $, s, actions, forms, changes, api, icon, badge, button, small, action, cap, blank, esc, field, dayField,
  select, num, modal, close, fmt, units, distance, duration, dayText, fullDate, items, item, rangeData, shift,
  group, tip, pill, submit, owner, mutate, confirmDialog, rowActions, modelOption, consentField, measure, convert, unconvert,
  unitLabel, us } from './ui.js'
import { chart, statsGrid, activityList } from './overview.js'

const volume = a => (a.blocks || []).reduce((v, b) => v + (b.sets ? b.sets * b.reps * b.kg : 0), 0)
const sports = ['Running', 'Trail running', 'Treadmill', 'Walking', 'Cycling', 'Strength', 'Swimming', 'Hiking', 'Yoga', 'Other']
const tabs = [['calendar', 'Schedule'], ['routines', 'Routines'], ['load', 'Training load']]

export function activities() {
  const all = items('activity').filter(a => a.day <= s.day)
  const category = s.filters.sport ?? ''
  const available = [...new Set(all.map(i => i.sport))].sort()
  const selected = category ? all.filter(i => i.sport === category) : all
  const count = s.filters.activityCount ?? 12
  const records = selected.reduce((best, a) => {
    if (a.distance && (!best.long || a.distance > best.long.distance)) best.long = a
    if (!best.time || a.duration > best.time.duration) best.time = a
    if (volume(a) && (!best.lift || volume(a) > volume(best.lift))) best.lift = a
    if (a.distance >= (us() ? 1.609344 : 1) && (!best.pace || a.distance / a.duration > best.pace.distance / best.pace.duration)) best.pace = a
    return best
  }, {})
  const km = selected.reduce((t, i) => t + (i.distance || 0), 0)
  return `<article class="panel">${cap('Workout history', button('entry', 'Log activity', 'plus', 'btn compact', 'activity'))}
    <div class="form-row">${select('sport', 'Filter by sport', [['', 'All sports'], ...available], category, 'data-change="sport"')}
      ${button('import', 'Import workout', 'upload')}</div>
    ${statsGrid([['Activities', fmt(selected.length)], ['Distance', distance(km)], ['Time', duration(selected.reduce((t, a) => t + a.duration, 0))],
      ['Volume', units(selected.reduce((t, a) => t + volume(a), 0), 'kg')]])}
    <small>Through ${fullDate(s.day)} · known distances and logged lifts only</small></article>
    ${selected.length ? `<article class="panel">${cap('Personal records')}
      <div class="tile-grid">${[
        ['Longest distance', records.long, distance(records.long?.distance)], ['Longest session', records.time, duration(records.time?.duration)],
        [`Fastest average (≥${us() ? '1 mi' : '1 km'})`, records.pace, units(records.pace ? records.pace.distance / records.pace.duration * 60 : null, 'km/h')],
        ['Most weight moved', records.lift, units(records.lift ? volume(records.lift) : null, 'kg')],
      ].filter(([, r]) => r).map(([t, r, value]) => `<button class="record-tile" ${action('activity', r.id)}>
        ${icon('target', 19)}<span>${t}</span><strong>${value}</strong><small>${esc(r.sport)} · ${fullDate(r.day)}</small></button>`).join('')}</div>
      </article>` : ''}
    <article class="panel">${cap('Activity log', pill(fmt(selected.length), 'neutral'))}${activityList(selected.slice(0, count))}
    ${selected.length > count ? `<footer>${button('more-activities', 'Show more', 'down')}</footer>` : ''}</article>`
}
actions['more-activities'] = () => { s.filters.activityCount = (s.filters.activityCount || 12) + 20; s.render() }
changes.sport = el => { s.filters.sport = el.value; s.render() }

function blocksList(a) {
  return (a.blocks || []).map((b, n) => `<div class="row step"><span>${n + 1}. ${esc(b.label)}</span>
    <b>${b.sets ? `${b.sets} × ${b.reps} · ${b.kg ? `${fmt(convert(b.kg, 'kg'))} ${unitLabel('kg')}` : 'Bodyweight'}` : duration(b.minutes, false)}</b></div>`).join('')
}
function loadGraphs() {
  const data = rangeData(28), byDay = new Map(data.map(d => [d.day, { day: d.day }]))
  for (const a of items('activity')) {
    const d = byDay.get(a.day)
    if (d && volume(a)) d.volume = (d.volume || 0) + volume(a)
  }
  const total = list => list.reduce((n, d) => n + (d.effort_load || 0), 0)
  return `<article class="panel">${cap('Session load · last 28 days', small('metric-info', 'About load', 'info', 'effort_load'))}
    ${statsGrid([['Last 7 days', units(total(data.slice(-7)), 'AU')], ['Previous 7 days', units(total(data.slice(-14, -7)), 'AU')],
      ['Training days', fmt(data.filter(d => d.training).length)]])}
    ${chart(data, 'effort_load', { bars: true })}<small>Sum of recorded minutes × estimated or logged effort. Missing days are not workouts.</small></article>
    <div class="columns"><article class="panel">${cap('Cardio · workout distance')}${chart(data, 'workout_km', { bars: true })}</article>
    <article class="panel">${cap('Strength · lifted volume')}${chart([...byDay.values()], 'volume', { bars: true, color: 'purple', unit: 'kg' })}</article></div>`
}

function sessionLine(i) {
  return `<button class="line-item" ${action('routine', i.id)}>${badge(i.done ? 'check' : i.sport === 'Strength' ? 'training' : 'run', i.done ? 'teal' : 'blue')}
    <span class="grow"><b>${esc(i.title)}</b><small>${esc(i.sport)}${i.day && i.kind === 'scheduled' ? ` · ${fullDate(i.day)}` : ''} ${esc(i.time?.slice(0, 5))}</small></span>
    <span>${i.duration ? duration(i.duration, false) : `${i.blocks.length} steps`}</span>${icon('right', 16)}</button>`
}
export function training() {
  const tab = s.tabs.training || 'calendar'
  const head = `<div class="row">${group('training', tabs)}${button('make-plan', 'Build plan', 'coach', 'btn primary', 'training')}</div>`
  if (tab === 'load') return head + loadGraphs()
  if (tab === 'routines') return `${head}<article class="panel">${cap('Cardio & strength routines', button('entry', 'Create routine', 'plus', 'btn compact', 'routine'))}
    <p>Build a reusable workout, schedule it or start a guided session.</p>
    ${items('routine').map(sessionLine).join('') || blank('training', 'No saved routines', 'Add timed intervals or sets and reps.')}</article>`
  const first = shift(s.day, -(new Date(s.day).getUTCDay() + 6) % 7)
  const week = Array.from({ length: 7 }, (_, i) => shift(first, i))
  const scheduled = items('scheduled').reverse()
  const planned = scheduled.filter(i => !i.paused)
  const plans = [...new Set(scheduled.map(i => i.plan).filter(Boolean))]
  return `${head}<article class="panel">
    ${cap(`${dayText(first)} – ${dayText(week.at(-1))}`, `<div class="actions">${small('day', 'Previous week', 'left', shift(s.day, -7))}${small('day', 'Next week', 'right', shift(s.day, 7))}</div>`)}
    <div class="week">${week.map(day => {
      const sessions = planned.filter(i => i.day === day)
      return `<button ${action('day', day)} class="${day === s.day ? 'active' : ''}">
        <span>${dayText(day, { weekday: 'short' })}</span><b>${Number(day.slice(-2))}</b>
        ${sessions.length ? icon(sessions.every(i => i.done) ? 'check' : 'run', 17) : '<i></i>'}</button>`
    }).join('')}</div>
    ${cap(fullDate(s.day), button('entry', 'Schedule', 'plus', 'btn compact', 'scheduled'))}
    ${planned.filter(i => i.day === s.day).map(sessionLine).join('') || '<p>Nothing scheduled for this day.</p>'}
    </article>
    ${plans.map(label => {
      const sessions = scheduled.filter(i => i.plan === label)
      const completed = sessions.filter(i => i.done).length
      const paused = sessions.some(i => i.paused)
      return `<article class="panel">${cap(label, pill(`${paused ? 'Paused · ' : ''}${completed} of ${sessions.length} done`, paused ? 'orange' : 'teal'))}
        <div class="track"><i style="width:${completed / sessions.length * 100}%"></i></div>
        <details><summary>View all sessions</summary>${sessions.map(sessionLine).join('')}</details>
        ${completed < sessions.length ? `<footer>${button(paused ? 'resume-plan' : 'pause-plan', paused ? 'Resume' : 'Pause', paused ? 'play' : 'pause', 'btn compact', label)}
        ${button('remove-plan', 'Remove unfinished', 'trash', 'btn compact', label)}</footer>` : ''}</article>`
    }).join('')}
    <article class="panel">${cap('Next sessions', button('tab', 'Routines', 'training', 'btn compact', 'training:routines'))}
    ${planned.filter(i => i.day > s.day && !i.done).slice(0, 6).map(sessionLine).join('') || '<p>No upcoming sessions.</p>'}</article>`
}
actions['remove-plan'] = plan => {
  if (owner()) confirmDialog('Remove the remaining plan?', 'Completed sessions and logged meals will stay in your history.', 'Remove', () => mutate('plan/delete', { plan }, 'Plan removed'))
}
actions['pause-plan'] = plan => mutate('plan/schedule', { plan, pause: true }, 'Unfinished sessions removed from the calendar until you resume.')
actions['resume-plan'] = plan => {
  if (!owner()) return
  modal('Resume training', `<form data-form="resume" class="stack" data-plan="${esc(plan)}">
    ${field('start', 'First unfinished workout', 'date', s.db.today, 'required')}
    <p>The remaining sessions move together. Completed workouts keep their original dates.</p>${submit('Resume')}</form>`)
}
forms.resume = async (data, form) => {
  s.day = data.start
  await mutate('plan/schedule', { plan: form.dataset.plan, pause: false, ...data }, 'Plan resumed')
}
actions['make-plan'] = kind => {
  if (!owner()) return
  const meal = kind === 'meals'
  modal(meal ? 'Plan meals' : 'Build a training plan', `<form data-form="plan" class="stack" data-kind="${kind}">
    <div class="grid">${field('start', 'Start date', 'date', s.day, 'required')}
    ${meal ? `${field('days', 'Days', 'number', 7, 'min="1" max="14" required')}${select('diet', 'Meal preference', ['Any', 'Vegetarian', 'Vegan'], s.db.profile.diet)}` :
    `${field('weeks', 'Weeks', 'number', 4, 'min="1" max="16" required')}
    ${select('goal', 'Goal', ['Run 5K', 'Run 10K', 'Build endurance', 'Cycling', 'Strength'])}
    ${select('level', 'Experience', ['New', 'Regular', 'Experienced'])}
    ${field('minutes', 'Minutes available per session', 'number', 40, 'min="15" max="180" required')}
    <div class="full"><b>Training days</b><div class="week weekdays">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((n, i) =>
      `<label><input type="checkbox" name="days" value="${i}" ${[0, 2, 5].includes(i) ? 'checked' : ''}>${n}</label>`).join('')}</div></div>`}
    </div>${s.db.capabilities.ai ? `${select('model', 'Planner', [['template', 'Offline template'], ...modelOption()], '', 'data-change="ai-select"')}
      ${field('preferences', 'Model preferences (optional)', 'text', '', 'maxlength="500"')}
      <small>When selected, ${esc(s.db.capabilities.provider_name)} receives these preferences, your goals, schedule and 28-day metrics summary. It designs one repeating week; workout durations follow the selected progression.</small>${consentField()}` : ''}
    ${tip(meal ? 'Meal ideas with estimated macros, not a complete diet. Adjust portions and ingredients for your needs.' :
      'A local template adapts to your goal, time and schedule. Adjust or skip sessions as needed. This does not change your watch.')}
    <footer>${submit('Preview plan', 'calendar')}</footer></form>`)
}
forms.plan = async (data, form, fd) => {
  const kind = form.dataset.kind
  data.consent = !!data.consent
  if (kind === 'training') data.days = fd.getAll('days')
  const list = await api(`plan/${kind}`, data)
  modal('Review plan', `<div class="stack"><p>${esc(list[0].plan)} · ${list.length} entries</p>
    ${data.model && data.model !== 'template' ? tip('Model draft. Check every workout or meal, including quantities and allergens, before saving.') : ''}
    <div class="scroll">${list.map(i => `<div class="line-item"><b>${dayText(i.day)}</b>
      <div class="grow">${esc(i.title)}<small>${esc(i.slot || i.note)}</small>
      ${i.blocks ? `<details><summary>Steps</summary>${blocksList(i)}</details>` : `<small>${esc(i.note)} · ${fmt(i.protein)}g protein, ${fmt(i.carbs)}g carbs, ${fmt(i.fat)}g fat</small>`}</div>
      ${i.duration ? duration(i.duration, false) : units(i.kcal, 'kcal')}</div>`).join('')}</div>
    <footer>${button('make-plan', 'Start over', '', 'btn', kind)}${button('confirm-plan', 'Add to calendar', 'check', 'btn primary')}</footer></div>`)
  actions['confirm-plan'] = () => {
    s.tabs[kind === 'training' ? 'training' : 'nutrition'] = kind === 'training' ? 'calendar' : 'planned'
    s.day = list[0].day
    return mutate(`plan/${kind}`, { ...data, save: true, preview: list }, `${list.length} entries added`)
  }
}

function blockInputs(b = {}) {
  const type = b.sets ? 'lift' : 'interval'
  return `<div class="block-input" data-kind="${type}">
    ${field('label', b.sets ? 'Exercise' : 'Interval', 'text', b.label, 'maxlength="160" required')}
    ${b.sets ? field('sets', 'Sets', 'number', b.sets, 'min="1" max="100" required') + field('reps', 'Reps', 'number', b.reps, 'min="1" required') +
      measure('kg', 'Weight', b.kg, 'kg', 'required') : num('minutes', 'Minutes', b.minutes || 5, 'required')}${small('remove-step', 'Remove step', 'close')}</div>`
}
actions['add-step'] = type => {
  $('#steps').insertAdjacentHTML('beforeend', blockInputs(type === 'lift' ? { sets: 3, reps: 8, kg: 0 } : {}))
  $('#steps .block-input:last-child input').focus()
}
actions['remove-step'] = (_, b) => b.closest('.block-input').remove()
export function workoutFields(kind, row) {
  const activity = kind === 'activity', routine = kind === 'routine'
  return `<div class="grid">${routine ? '' : dayField(row.day) + field('time', 'Local time', 'time', row.time?.slice(0, 5))}
    ${field('title', 'Name', 'text', row.title, activity ? '' : 'required')}
    ${select('sport', 'Sport', [...new Set([...sports, row.sport].filter(Boolean))], row.sport)}
    ${routine ? '' : num('duration', 'Duration (minutes)', row.duration, 'required')}
    ${activity ? measure('distance', 'Distance', row.distance, 'km') + num('avg_hr', 'Average heart rate (bpm)', row.avg_hr)
      + num('kcal', 'Active calories (kcal)', row.kcal) + num('effort', 'Effort (1–10)', row.effort, 'max="10"')
      + measure('elevation', 'Elevation gain', row.elevation, 'm') + num('power', 'Average power (W)', row.power)
      + num('power20', 'Best 20-minute power (W)', row.power20) : ''}
    </div><div class="row"><b>Workout steps</b><div class="actions">
    ${button('add-step', 'Interval', 'plus', 'btn compact', 'interval')}${button('add-step', 'Exercise', 'plus', 'btn compact', 'lift')}</div></div>
    <div id="steps">${(row.blocks || []).map(blockInputs).join('')}</div>`
}
export function readBlocks(form) {
  return [...form.querySelectorAll('.block-input')].map(group =>
    Object.fromEntries([...group.querySelectorAll('input')].map(input => [input.name,
      input.dataset.unit && input.value !== '' ? String(+unconvert(input.value, input.dataset.unit).toFixed(4)) : input.value])))
}
actions.routine = id => {
  const i = item(id)
  modal(i.title, `<div class="stack"><p>${esc(i.sport)} · ${i.kind === 'scheduled' ? fullDate(i.day) : 'Saved routine'} ${esc(i.time?.slice(0, 5))}</p>
    ${i.note ? `<p>${esc(i.note)}</p>` : ''}${blocksList(i)}
    <footer>${rowActions(i)}${i.kind === 'routine' ? button('schedule', 'Schedule', 'calendar', 'btn', id) :
      button('toggle-done', i.done ? 'Reopen' : 'Mark done', 'check', 'btn', id)}
    ${i.blocks?.length ? button('start', 'Start session', 'play', 'btn primary', id) : ''}</footer></div>`)
}
actions['toggle-done'] = id => mutate(`entries/${id}`, { done: !item(id).done }, 'Session updated', 'PUT')
actions.schedule = id => {
  const i = item(id)
  actions.recordForm('scheduled', { ...i, id: '', day: s.day, duration: i.blocks.reduce((t, b) => t + (b.minutes || b.sets * 2), 0) })
}
actions.start = id => {
  const i = item(id)
  let index = 0, elapsed = 0, accumulated = 0, startTime = Date.now(), paused = false
  modal(i.title, '<div class="timer"><span class="muted"></span><h2></h2><strong></strong><div class="actions"></div></div>')
  const timer = $('.timer')
  function draw() {
    const b = i.blocks[index]
    $('.muted', timer).textContent = `Step ${index + 1} of ${i.blocks.length}`
    $('h2', timer).textContent = b.label
    $('.actions', timer).innerHTML = button('pause', paused ? 'Resume' : 'Pause', paused ? 'play' : 'pause') +
      button('next-step', index === i.blocks.length - 1 ? 'Finish' : 'Next', 'check', 'btn primary')
    tick()
  }
  function tick() {
    const b = i.blocks[index]
    if (!paused) elapsed = Math.round((Date.now() - startTime) / 1000)
    const seconds = b.minutes ? Math.max(0, Math.round(b.minutes * 60) - elapsed) : elapsed
    const time = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
    $('strong', timer).textContent = b.sets ? `${b.sets} × ${b.reps} · ${fmt(convert(b.kg, 'kg'))} ${unitLabel('kg')} · ${time}` : time
  }
  actions.pause = () => { paused = !paused; startTime = Date.now() - elapsed * 1000; draw() }
  actions['next-step'] = () => {
    accumulated += elapsed
    if (++index === i.blocks.length) {
      clearInterval(clock)
      if (s.db.demo) return close()
      actions.recordForm('activity', { ...i, id: '', day: s.db.today,
        duration: Math.max(1, Math.round(accumulated / 60)), scheduledId: i.kind === 'scheduled' ? i.id : null })
      return
    }
    elapsed = 0; startTime = Date.now(); draw()
  }
  const clock = setInterval(tick, 500)
  function stopTimer() {
    if (!timer.isConnected || !$('#modal').open) {
      clearInterval(clock)
      $('#modal').removeEventListener('close', stopTimer)
    }
  }
  $('#modal').addEventListener('close', stopTimer)
  draw()
}
