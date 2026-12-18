import { $, s, actions, forms, changes, api, icon, badge, button, action, cap, blank, esc, field, dayField,
  select, num, area, fileField, modal, close, fmt, units, dayText, fullDate, dateSpan, items, item, dayData, shift, group, tip,
  pill, submit, owner, mutate, toast, rowActions, ageReadings, consentField, measure, convert, unitLabel, durationField } from './ui.js'
import { chart, statsGrid } from './overview.js'
import { workoutFields, readBlocks } from './training.js'

const names = {
  daily: 'Health metrics', activity: 'Activity', scheduled: 'Scheduled workout', routine: 'Workout routine',
  journal: 'Daily check-in', meal: 'Meal', lab: 'Lab result', panel: 'Biological age panel', record: 'Clinical record', memory: 'Coach memory',
}
const daily = {
  sleep: 'Time asleep', steps: 'Steps', hrv: 'HRV (ms)', rhr: 'Resting heart rate (bpm)',
  hr: 'Average pulse (bpm)', sleep_hr_min: 'Lowest sleeping HR (bpm)', stress: 'Stress (0–100)', deep: 'Deep sleep', light: 'Light sleep',
  rem: 'REM sleep', awake: 'Time awake (min)', respiration: 'Breaths / min', spo2: 'Blood oxygen (%)',
  weight: 'Body weight', vo2: 'VO₂ max (ml/kg/min)', kcal: 'Active energy (kcal)', exercise: 'Exercise (min)',
  distance: 'Distance', glucose: 'Blood glucose (mg/dL)', sleep_score: 'Sleep score (%)', recovery: 'Recovery (%)',
  load: 'Device training load',
}
const dailyUnits = { weight: 'kg', distance: 'km' }  // stored metric, typed in the profile's units
const durations = new Set(['sleep', 'deep', 'light', 'rem'])  // stored in minutes, typed as hours + minutes
const macros = { kcal: 'Calories (kcal)', protein: 'Protein (g)', carbs: 'Carbs (g)', fat: 'Fat (g)', fiber: 'Fiber (g)' }
const ratings = [['', 'Not recorded'], [1, '1 · Low'], [2, '2'], [3, '3 · Fair'], [4, '4'], [5, '5 · Great']]
const noteField = row => area('note', 'Notes', row.note || '', 'maxlength="32000"')
const formBody = (kind, r) => {
  if (['activity', 'scheduled', 'routine'].includes(kind)) return workoutFields(kind, r) + noteField(r)
  if (kind === 'daily') return `${tip('Manual values take priority over imported data. Record only measured values; leave missing readings blank.')}
    <div class="grid three">${dayField(r.day)}${Object.entries(daily).map(([k, label]) => durations.has(k) ? durationField(k, label, r[k]) : dailyUnits[k] ? measure(k, label, r[k], dailyUnits[k]) : num(k, label, r[k])).join('')}</div>`
  if (kind === 'journal') return `<div class="grid">${dayField(r.day)}
    ${field('goal', 'Focus for the day', 'text', r.goal, 'maxlength="120"')}
    ${select('mood', 'Mood', ratings, r.mood)}${select('energy', 'Energy', ratings, r.energy)}
    ${measure('water', 'Water', r.water, 'ml')}${num('caffeine', 'Caffeine (mg)', r.caffeine)}
    ${num('sunlight', 'Sunlight (min)', r.sunlight)}${num('screen', 'Screen time (min)', r.screen)}
    ${field('habits', 'Habits, comma separated', 'text', r.habits)}
    ${select('cycle', 'Cycle event (optional)', ['', 'Period start', 'Period', 'Period end', 'Spotting'], r.cycle)}
    ${noteField(r)}</div>`
  if (kind === 'meal') return `<div class="grid">${dayField(r.day)}
    ${select('slot', 'Meal', ['Breakfast', 'Lunch', 'Dinner', 'Snack'], r.slot)}
    ${field('title', 'Food and portion', 'text', r.title, 'required maxlength="200"')}${field('time', 'Time', 'time', r.time?.slice(0, 5))}
    ${Object.entries(macros).map(([k, label]) => num(k, label, r[k], k === 'kcal' ? 'required' : '')).join('')}${noteField(r)}</div>
    <label class="check"><input type="checkbox" name="planned" ${r.planned ? 'checked' : ''}>Plan for later instead of logging now</label>`
  if (kind === 'lab') return `<div class="grid">${dayField(r.day)}${field('title', 'Test name', 'text', r.title, 'required')}
    ${field('value', 'Result', 'number', r.value, 'required step="any"')}${field('unit', 'Unit', 'text', r.unit, 'required')}
    ${field('low', 'Reference low', 'number', r.low, 'step="any"')}${field('high', 'Reference high', 'number', r.high, 'step="any"')}${noteField(r)}</div>`
  if (kind === 'panel') return `${tip('Enter all values from one blood draw, in exactly these units. Use mg/dL for CRP (mg/L ÷ 10). Do not substitute zero, an inequality or a guessed result.')}
    ${r.draft ? '<p class="warning">Suggested values from this date may include unit conversions. Verify the draw, age, units and every result against the original before saving.</p>' : ''}
    <div class="grid">${dayField(r.day)}${Object.entries(s.db.panel).map(([k, [label, unit, lo, hi]]) =>
      field(k, `${label} (${unit})`, 'number', r[k], `step="any" min="${lo}" max="${hi}" required`)).join('')}</div>${noteField(r)}`
  if (kind === 'record' || kind === 'memory') return `${dayField(r.day)}${field('title', 'Title', 'text', r.title, 'required maxlength="200"')}
    ${area('note', kind === 'memory' ? 'Preferences or background for the coach' : 'Notes', r.note, kind === 'memory' ? 'required' : '')}`
}

actions.recordForm = (kind, r = {}) => {
  if (!owner()) return
  if (kind === 'journal' && !r.id) r = items('journal', s.day)[0] || r
  const wide = ['activity', 'daily', 'scheduled', 'routine', 'panel'].includes(kind)
  modal(`${r.id ? 'Edit' : 'Add'} ${names[kind].toLowerCase()}`,
    `<form class="stack" data-form="entry" data-kind="${kind}" data-id="${esc(r.id)}" data-scheduled="${esc(r.scheduledId)}">
      ${formBody(kind, r)}<footer>${button('close', 'Cancel')}${submit(r.id ? 'Save changes' : 'Save', 'check')}</footer></form>`, wide ? 'wide' : '')
}
actions.entry = async kind => {
  if (!owner()) return
  if (kind === 'daily') {
    const list = await api(`entries?kind=daily&from=${s.day}&to=${s.day}`)
    return actions.recordForm(kind, list.find(i => i.source === 'Manual'))
  }
  actions.recordForm(kind)
}
actions.edit = async id => {
  if (!owner()) return
  const row = item(id) || await api(`entries/${id}`)
  actions.recordForm(row.kind, row)
}
forms.entry = async (data, form) => {
  const { kind, id, scheduled } = form.dataset
  data.day ||= s.day
  data.kind = kind
  if (kind === 'meal') data.planned = !!data.planned
  if ($('#steps', form)) {
    const blocks = readBlocks(form)
    if (blocks.length || kind === 'routine') data.blocks = blocks
    else if (id) data.blocks = null
  }
  if (scheduled) data.scheduled_id = scheduled
  await api(id ? `entries/${id}` : 'entries', data, id ? 'PUT' : 'POST')
  s.day = data.day
  if (kind === 'routine') s.tabs.training = 'routines'
  if (kind === 'meal') s.tabs.nutrition = data.planned ? 'planned' : 'log'
  if (['lab', 'panel', 'record'].includes(kind)) s.tabs.records = kind
  if (s.page === 'records') history.replaceState(null, '', s.tabs.records === 'panel' ? '#records/age' : '#records')
  close()
  await s.reload()
  toast(`${names[kind]} saved`)
}

function mealLine(m) {
  return `<div class="line-item">${badge('nutrition', m.planned ? 'blue' : 'teal')}
    <span class="grow"><b>${esc(m.title)}</b><small>${m.planned ? `${dayText(m.day)} · ` : ''}${esc(m.slot || 'Meal')} · ${units(m.kcal, 'kcal')}${m.protein != null ? ` · ${fmt(m.protein)} g protein` : ''}</small>
    ${m.note ? `<small>${esc(m.note)}</small>` : ''}</span>
    <div class="actions">${m.planned ? button('log-meal', 'Log', 'check', 'btn compact', m.id) : ''}${rowActions(m)}</div></div>`
}
export function nutrition() {
  const tab = s.tabs.nutrition || 'log'
  const logged = items('meal', s.day).filter(i => !i.planned)
  const plans = items('meal').filter(i => i.planned).reverse()
  const total = k => logged.some(i => i[k] != null) ? logged.reduce((n, i) => n + (i[k] ?? 0), 0) : null
  const head = `<div class="row">${group('nutrition', [['log', 'Food log'], ['planned', 'Meal plan']])}
    <div class="actions">${button('food', 'AI food log', 'coach')}${button('entry', 'Add meal', 'plus', 'btn primary', 'meal')}</div></div>`
  if (tab === 'planned') return head + `<article class="panel">${cap('Planned meals', button('make-plan', 'Plan meals', 'calendar', 'btn compact', 'meals'))}
    <p>These estimates are excluded from daily totals until logged. Check ingredients and portion sizes.</p>
    ${plans.map(mealLine).join('') || blank('nutrition', 'No meal plan yet', 'Build a menu or add a future meal.')}
    ${[...new Set(plans.map(m => m.plan).filter(Boolean))].map(p => `<footer>${button('remove-plan', `Clear ${p}`, 'trash', 'btn compact', p)}</footer>`).join('')}</article>`
  const grams = [total('protein'), total('carbs'), total('fat')]
  const macroKcal = grams.map((v, i) => (v || 0) * [4, 4, 9][i])
  const sum = macroKcal.reduce((a, b) => a + b, 0)
  return head + `<article class="panel">${cap('Daily intake', pill(`${logged.length} meals`))}
    ${statsGrid([['Energy', units(total('kcal'), 'kcal')], ['Protein', units(grams[0], 'g')], ['Carbs', units(grams[1], 'g')], ['Fat', units(grams[2], 'g')]])}
    ${sum ? `<div class="stages">${macroKcal.map((k, i) => `<span style="width:${100 * k / sum}%;background:var(--macro-${['protein', 'carbs', 'fat'][i]})"></span>`).join('')}</div>
      <div class="legend">${['Protein', 'Carbs', 'Fat'].map((n, i) => `<span><i style="background:var(--macro-${['protein', 'carbs', 'fat'][i]})"></i>${n} ${Math.round(macroKcal[i] / sum * 100)}%</span>`).join('')}</div>` : ''}
    <p class="muted">Totals include recorded nutrients only. ${dayData().glucose != null ? `Blood glucose: ${fmt(dayData().glucose)} mg/dL.` : ''}</p></article>
    <article class="panel">${cap('Meals', button('make-plan', 'Plan meals', 'calendar', 'btn compact', 'meals'))}
    ${logged.concat(plans.filter(i => i.day === s.day)).map(mealLine).join('') || blank('nutrition', 'No meals logged', 'Log food manually or estimate a meal with your own model.')}</article>`
}
actions['log-meal'] = id => {
  if (!owner()) return
  actions.recordForm('meal', { ...item(id), planned: false })
}
actions.food = () => {
  if (!owner()) return
  if (!s.db.capabilities.ai) return modal('AI food log', `<div class="stack">${tip('Connect Claude or another vision model in <a href="#settings">Settings</a>.')}<p>Or record the portion and nutrition values yourself.</p>${button('entry', 'Add meal manually', 'plus', 'btn primary', 'meal')}</div>`)
  modal('Estimate a meal', `<form class="stack" data-form="food">
    <input type="hidden" name="provider" value="${esc(s.db.capabilities.provider)}">
    ${area('description', 'Describe food and portion sizes', '', 'placeholder="Two eggs, a slice of sourdough and an orange"')}
    ${fileField('image/jpeg,image/png,image/webp', 'Photo (optional)', false)}
    ${tip(`Sends your description and optional photo to ${esc(s.db.capabilities.provider_name)}. Review estimates before saving. OpenHealth does not archive photos.`)}
    ${consentField(true)}
    ${submit('Estimate macros', 'coach')}</form>`)
}
forms.food = async (_, form, fd) => {
  const result = await api('food', fd)
  actions.recordForm('meal', { ...result, note: 'Model estimate. Check ingredients and portions.' })
}

export function journal() {
  const list = items('journal').filter(i => i.day <= s.day)
  const now = list.find(i => i.day === s.day)
  const starts = list.filter(i => i.cycle === 'Period start')
  const streak = new Set(list.map(i => i.day))
  let days = 0
  while (streak.has(shift(s.day, -days))) days++
  const cycleDay = starts.length ? Math.round((Date.parse(s.day) - Date.parse(starts[0].day)) / 86400000) + 1 : null
  const ratings = now ? [['Mood', units(now.mood, '/ 5')], ['Energy', units(now.energy, '/ 5')],
    ['Water', units(now.water, 'ml')], ['Sunlight', units(now.sunlight, 'min')]] : []
  return `<article class="panel">${cap('Daily check-in', button('entry', now ? 'Edit check-in' : 'Check in', 'journal', 'btn primary', 'journal'))}
    ${now ? `${statsGrid(ratings)}<div class="stack tight"><p>${esc(now.note)}</p>
      ${now.goal ? `<b>Focus: ${esc(now.goal)}</b>` : ''}<p>${esc(now.habits)}</p></div>` :
      '<p>How are you feeling? Capture your habits and one thing you want to do today.</p>'}
    <div class="check-in">${icon('check', 17)}<b>${days} day${days === 1 ? '' : 's'} in a row</b>
      <div class="dots">${Array.from({ length: 7 }, (_, i) => shift(s.day, i - 6)).map(d => `<button class="${streak.has(d) ? 'filled' : ''}" title="${fullDate(d)}" ${action('day', d)}>${dayText(d, { weekday: 'narrow' })}</button>`).join('')}</div></div>
    <div class="row footnote"><span>${s.db.profile.checkin_time ? `Daily at ${esc(s.db.profile.checkin_time)} · ${esc(s.db.profile.timezone)}` : 'Check-in reminders are off.'}</span>
      ${s.db.profile.checkin_time ? '<a class="text-link" href="/api/checkin.ics" download>Save to calendar</a>' : ''}${button('reminder', 'Set reminder', 'clock', 'btn compact')}</div></article>
    <article class="panel">${cap('Cycle log', pill('Optional', 'neutral'))}
      ${starts.length ? `${statsGrid([['Days since start (inclusive)', fmt(cycleDay)], ['Last start', dayText(starts[0].day)],
        ['Last cycle', starts.length > 1 ? units((Date.parse(starts[0].day) - Date.parse(starts[1].day)) / 86400000, 'days') : '—']])}
        <p>Based only on logged events. Not a prediction of ovulation or fertility.</p>` : '<p>Log a period start in a check-in to see elapsed days and prior cycle lengths.</p>'}</article>
    <article class="panel">${cap('Journal history')}
    ${list.slice(0, s.filters.journals || 15).map(i => `<div class="line-item"><div class="grow"><b>${fullDate(i.day)}</b>
      <small>${['mood', 'energy', 'water', 'caffeine', 'sunlight', 'screen'].map((k, j) => i[k] != null ?
        `${k} ${fmt(convert(i[k], k === 'water' ? 'ml' : ''))}${['/5', '/5', ` ${unitLabel('ml')}`, ' mg', ' min', ' min'][j]}` : '').filter(Boolean).join(' · ')} ${esc(i.cycle)}</small>
      <p>${esc([i.goal, i.habits, i.note].filter(Boolean).join(' · '))}</p></div><div class="actions">${rowActions(i)}</div></div>`).join('') || '<p>Your check-ins will appear here.</p>'}
    ${list.length > (s.filters.journals || 15) ? button('more-journals', 'Show more', 'down') : ''}</article>`
}
actions['more-journals'] = () => { s.filters.journals = (s.filters.journals || 15) + 20; s.render() }
actions.reminder = () => {
  if (!owner()) return
  modal('Daily check-in reminder', `<form class="stack" data-form="reminder">
    ${field('checkin_time', `Local time · ${s.db.profile.timezone}`, 'time', s.db.profile.checkin_time || '08:00')}
    <p>Overview will show a prompt after this time until you check in. For reminders when the app is closed, save the calendar event from Journal. Remove old events in your calendar separately.</p>
    <footer>${button('stop-reminder', 'Disable')}${submit('Save time')}</footer></form>`, 'narrow')
}
forms.reminder = data => mutate('profile', data, 'Check-in reminder updated')
actions['stop-reminder'] = () => forms.reminder({ checkin_time: '' })

function labStatus(i) {
  if (i.low == null && i.high == null) return ''
  if (i.value < i.low || i.value > i.high) return pill('Outside range', 'orange')
  return pill('In range')
}
function labs() {
  const list = items('lab')
  const name = i => `${i.title} (${i.unit})`
  const labels = [...new Set(list.map(name))]
  const metric = labels.includes(s.filters.lab) ? s.filters.lab : labels[0]
  const matches = list.filter(i => name(i) === metric)
  return `<article class="panel">${cap('Lab results', `<div class="actions">${button('import', 'Import labs', 'upload', 'btn compact')}${button('entry', 'Add result', 'plus', 'btn primary compact', 'lab')}</div>`)}
    <p>Import FHIR Observation JSON or a lab CSV. Reference ranges come from your own report, not a generic threshold.</p>
    ${labels.length ? `<div class="form-row">${select('lab', 'Test history', labels, metric, 'data-change="lab"')}</div>
      ${matches.length > 1 ? chart([...matches].reverse(), 'value', { unit: esc(matches[0].unit) }) : ''}
      ${matches.map(i => `<div class="line-item"><div class="grow"><b>${units(i.value, esc(i.unit))}</b> ${labStatus(i)}
        <small>${fullDate(i.day)} · ${esc(i.source)}${i.high != null || i.low != null ? ` · Reference: ${fmt(i.low)} – ${fmt(i.high)}` : ''}</small>
        <p>${esc(i.note)}</p></div><div class="actions">${rowActions(i)}</div></div>`).join('')}` :
      blank('lab', 'No lab results', 'Track values and compare results that share a test name and unit.')}</article>`
}
changes.lab = el => { s.filters.lab = el.value; s.render() }
actions.birth = () => {
  if (!owner()) return
  modal('Movement age', `<form class="stack" data-form="birth">
    <p>Your birth date is used locally to calculate your age at the end of each week. It is in your profile and private backups, not the connected-app API.</p>
    ${field('birth_date', 'Birth date', 'date', s.db.profile.birth_date, `max="${s.db.today}"`)}
    <small>Clear this field to remove the date and disable the estimate.</small>${submit('Save')}</form>`, 'narrow')
}
forms.birth = data => mutate('profile', data, 'Movement age settings saved')
actions.panelDraft = day => actions.recordForm('panel', { ...s.db.panel_drafts.find(p => p.day === day), draft: true })

function movementAge(end) {
  const days = new Map(s.db.days.map(d => [d.day, d]))
  const week = Array.from({ length: 7 }, (_, i) => days.get(shift(end, i - 6)) || { day: shift(end, i - 6) })
  const n = week.filter(d => d.steps > 0).length
  const history = new Map((s.db.movement || []).map(d => [d.day, d]))
  const data = Array.from({ length: 12 }, (_, i) => {
    const day = shift(end, (i - 11) * 7)
    return history.get(day) || { day }
  })
  const latest = data.at(-1), previous = data.at(-2)
  const birth = s.db.profile.birth_date
  const complete = latest.movement_age != null
  const mixed = new Set(week.map(d => d.sources?.steps).filter(Boolean)).size > 1
  const reason = !birth ? 'Add your birth date to calculate this research estimate.' :
    n < 7 ? 'Requires seven completed days with nonzero step totals. Missing days are not treated as zero.' :
    mixed ? 'Use seven consecutive days of step counts from the same source.' :
    'Outside the reporting range. This estimate is limited to ages 20–85 and excludes extreme results.'
  return `<article class="panel">
    ${cap('Movement age', pill(`${n}/7 step days`, complete ? 'teal' : 'neutral'))}
    <p>MoveIt! Age · ${dateSpan(week[0].day, end)} · ${esc(latest.source || 'Daily steps')}</p>
    ${complete ? statsGrid([['Movement estimate', units(latest.movement_age, 'years')], ['Age at week end', units(latest.age, 'years')],
      ['Difference', units(latest.movement_age - latest.age, 'years')]]) : `<div class="tip">${esc(reason)}</div>`}
    ${data.filter(r => r.movement_age != null).length > 1 ? chart(data, 'movement_age', { unit: 'years' }) : ''}
    <details><summary>Step totals & calculation</summary>
      ${week.map(d => `<div class="compact-line"><span>${dayText(d.day)}</span><small>${esc(d.sources?.steps || 'No data')}</small><b>${units(d.steps, 'steps')}</b></div>`).join('')}
      ${complete ? `<p>Peak: ${fmt(latest.peak)} steps. Sample standard deviation: ${fmt(latest.sd)} steps.</p>` : ''}
      ${complete && previous.movement_age != null && previous.source === latest.source ?
        `<p>Change from the previous week: ${fmt(latest.movement_age - previous.movement_age)} years. The change in peak steps contributes ${fmt(-.0012294 * (latest.peak - previous.peak), 2)} years and the change in variability contributes ${fmt(.0015739 * (latest.sd - previous.sd), 2)} years. These are model terms, not changes in actual age.</p>` : ''}
      <code>4.2390852 + 1.0824163 × age − 0.0012294 × peak + 0.0015739 × step SD</code>
    </details>
    ${tip('A step-based research proxy, not measured biological age. The study used research-grade trackers, not a COROS watch. We cannot verify wear time. Incomplete wear or unusual activity may distort the estimate.')}
    <div class="row footnote"><a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC12972362/" target="_blank" rel="noreferrer">Lu et al. (2025) · MoveIt! Age</a>
      ${button('birth', birth ? 'Change birth date' : 'Add birth date', 'calendar', 'btn compact')}</div></article>`
}
function agePanel() {
  const { end, movement, panels } = ageReadings()
  const last = panels[0]
  const drafts = (s.db.panel_drafts || []).filter(d => !panels.some(p => p.day === d.day) && d.day <= s.day)
  return `<div class="stack tight"><h2>Biological age</h2>
    <p>${movement ? 'Overview shows your step-based estimate.' : last ? 'Overview shows your latest blood panel because there is no eligible step week.' : 'Use daily steps or a blood panel to get started.'} The estimates are independent, not averaged or diagnostic.</p></div>
    ${movementAge(end)}
    <article class="panel">${cap('Blood age', button('entry', 'Enter panel', 'plus', 'btn primary compact', 'panel'))}
    <p>Clinical PhenoAge · an adult population estimate using age and nine laboratory measurements from one blood draw.</p>
    ${last ? `<p class="footnote">Latest draw: ${fullDate(last.day)} · ${Math.round((Date.parse(s.db.today) - Date.parse(last.day)) / 86400000)} days ago</p>${statsGrid([['Phenotypic age', units(last.pheno_age, 'years')], ['Age at draw', units(last.age, 'years')],
      ['Difference', units(last.pheno_age - last.age, 'years')]])}
      ${panels.length > 1 ? chart([...panels].reverse(), 'pheno_age', { unit: 'years' }) : ''}` :
      blank('lab', 'Blood markers needed', 'Use a complete blood panel with exact units. Missing results are not inferred.')}
    ${drafts.length ? `<h3>Results available to review</h3>${drafts.map(d => `<div class="row step"><span>${fullDate(d.day)} · ${Object.keys(d).filter(k => k !== 'age' && k !== 'day').length}/9 markers</span>
      ${button('panelDraft', 'Review values', 'lab', 'btn compact', d.day)}</div>`).join('')}` : ''}
    ${tip('This research model estimates the age with comparable population risk. It is not your actual age, lifespan, a diagnosis or a DNA test. Individual results can be misleading. Discuss lab results with a clinician.')}
    <p class="footnote"><a href="https://pubmed.ncbi.nlm.nih.gov/29676998/" target="_blank" rel="noreferrer">Levine et al. (2018)</a> · <a href="https://github.com/dayoonkwon/BioAge/blob/master/R/phenoage_calc.R" target="_blank" rel="noreferrer">Model coefficients</a></p></article>
    <article class="panel">${cap('Blood panels')}${panels.map(i => `<details><summary>${fullDate(i.day)} · ${fmt(i.pheno_age)} years</summary>
      ${Object.entries(s.db.panel).map(([k, [title, unit]]) => `<div class="compact-line"><span>${esc(title)}</span><b>${units(i[k], esc(unit))}</b></div>`).join('')}
      <p>${esc(i.note)}</p><footer>${rowActions(i)}</footer></details>`).join('') || '<p>No panels recorded.</p>'}</article>`
}
export function records() {
  const view = s.tabs.records || 'lab'
  return group('records', [['lab', 'Lab results'], ['record', 'Documents'], ['panel', 'Biological age']]) +
    (view === 'lab' ? labs() : view === 'panel' ? agePanel() :
      `<article class="panel">${cap('Clinical records', `<div class="actions">${button('document', 'Upload', 'upload', 'btn compact', 'record')}${button('entry', 'Add note', 'plus', 'btn compact', 'record')}</div>`)}
        <p>Keep reports, images and clinical notes in your vault. Attachments are archived as-is, not analyzed by the coach.</p>
        ${items('record').map(i => `<div class="line-item">${badge('records')}<div class="grow"><b>${esc(i.title)}</b><small>${fullDate(i.day)}</small><p>${esc(i.note)}</p></div><div class="actions">${rowActions(i)}</div></div>`).join('') || blank('records', 'No documents yet')}</article>`)
}
actions.document = kind => {
  if (!owner()) return
  modal(kind === 'memory' ? 'Add memory file' : 'Upload clinical record', `<form class="stack" data-form="document">
    <input type="hidden" name="kind" value="${kind}">
    ${dayField()}${field('title', 'Title (optional)')}
    ${fileField(kind === 'memory' ? '.txt,.md' : '.pdf,.jpeg,.jpg,.png,.txt,.xml,.json')}
    ${kind === 'memory' ? tip('UTF-8 text or Markdown up to 32,000 bytes. Only include information you want available to the coach.') : area('note', 'Notes')}
    ${submit('Save file', 'upload')}</form>`)
}
forms.document = (_, form, fd) => mutate('document', fd, 'File saved')
