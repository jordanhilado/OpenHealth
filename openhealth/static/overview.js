import { $, s, actions, curve, forms, changes, icon, badge, button, small, action, cap, blank, esc, field, select, tip,
  link, modal, close, api, consentField, submit, fmt, units, convert, unitLabel, unitSuffix, amount, valueText, distance, duration, dayText, fullDate, dateSpan, dayData, items, average, rangeData, shift, ageReadings, toast, moods, pageTabs } from './ui.js'
import { runnerCards, forecastCard } from './running.js'
import { gettingStarted } from './data.js'
import { queuePlot, customPlot } from './plots.js'
import { dayNumber } from './fitness.js'

const metrics = {
  hrv: ['Heart rate variability', 'ms', 'activity', 'teal'],
  rhr: ['Resting heart rate', 'bpm', 'heart', 'rose'],
  hr: ['Heart rate', 'bpm', 'activity', 'rose'],
  sleep: ['Sleep duration', 'duration', 'sleep', 'purple'],
  sleep_hr_min: ['Lowest sleeping HR', 'bpm', 'heart', 'rose'],
  light: ['Light sleep', 'duration', 'sleep', 'purple'], awake: ['Awake time', 'min', 'clock', 'orange'],
  sleep_score: ['Sleep score', '%', 'sleep', 'purple'],
  deep: ['Deep sleep', 'duration', 'sleep', 'purple'], rem: ['REM sleep', 'duration', 'sleep', 'blue'],
  recovery: ['Recovery', '%', 'heart', 'teal'],
  strain: ['Strain', '/ 21', 'bolt', 'orange'],
  steps: ['Steps', 'steps', 'walk', 'teal'],
  spo2: ['Blood oxygen', '%', 'drop', 'blue'],
  respiration: ['Respiratory rate', 'br/min', 'breath', 'purple'],
  stress: ['Stress', '/ 100', 'activity', 'orange'],
  energy: ['Energy bank', '%', 'battery', 'teal'],
  kcal: ['Active calories', 'kcal', 'flame', 'orange'],
  exercise: ['Exercise', 'min', 'run', 'blue'],
  distance: ['Daily distance', 'km', 'walk', 'teal'],
  training: ['Workout time', 'min', 'clock', 'blue'],
  workout_km: ['Workout distance', 'km', 'run', 'teal'],
  effort_load: ['Session load', 'AU', 'training', 'orange'],
  load: ['Device training load', 'AU', 'watch', 'blue'],
  vo2: ['VO₂ max', 'ml/kg/min', 'breath', 'teal'],
  weight: ['Body weight', 'kg', 'trends', 'blue'],
  glucose: ['Blood glucose', 'mg/dL', 'drop', 'rose'],
  mood: ['Mood', '/ 5', 'journal', 'purple'],
}
const options = () => Object.entries(metrics).map(([k, v]) => [k, v[0]])
function withLifestyle() {
  const result = new Map(s.db.days.map(d => [d.day, d]))
  for (const { day, sources, baseline, ...fields } of s.db.lifestyle || []) {
    result.set(day, { day, sources: {}, ...result.get(day), ...fields })
  }
  return result
}
const how = {
  recovery: 'If no device score is available, OpenHealth combines sleep (45%), HRV (35%) and resting pulse (20%). Missing vital weights are omitted and the rest rescaled. HRV and pulse need 3 prior days from the same source in 28 days.',
  sleep: 'Sleep is shown in hours and minutes. The score uses the percent of your sleep goal met, capped at 100, with a 20% adjustment for time awake. A source score takes precedence.',
  strain: 'This 0–21 effort estimate uses the larger of steps ÷ 100 or session load. It rises with effort but levels off as the day gets harder. No activity data means no estimate.',
  effort_load: 'Workout minutes times perceived effort (1–10). Without an effort rating, we use (average HR − 70) ÷ 13, limited to 1–10, or 3 if HR is missing. These are rough effort units, not COROS Training Load.',
  stress: 'Reported by your device or entered by you. A resting pulse alone cannot reliably measure stress.',
  energy: 'An illustrative daily balance: recovery minus 55 × strain ÷ 21 and 20% of your stress score. A missing input leaves this blank. This is not a real-time battery.',
  steps: 'The card fills as you approach your daily step goal, which you can change in Settings. Steps come from the highest-priority source available on that day.',
  kcal: 'Active calories burned through movement and exercise, as reported by your device. The card fills as you approach your daily goal: 1,000 kcal unless you change it in Settings.',
  hrv: 'Heart rate variability varies with measurement method and timing. Apple Health exports SDNN. Compare consistent sources; the personal baseline uses the same source only.',
  sleep_hr_min: 'The minimum recorded pulse during an asleep interval, grouped by wake-up date. Awake intervals are excluded. Resting HR and the daily minimum are never substituted. Enable detailed sleep sync in Settings or import overlapping Apple Health samples.',
}


let graphId = 0
export function chart(data, key, { color = metrics[key]?.[3] || 'teal', unit = metrics[key]?.[1] ?? '', tiny = false, bars = false } = {}) {
  data = data.map(d => d[key] == null ? d : { ...d, [key]: convert(d[key], unit) })
  const time = unit === 'duration', tickText = v => time ? amount(v, unit) : fmt(v, 2)
  const pointText = v => time ? amount(v, unit) : `${fmt(v)} ${unitLabel(unit)}`
  const values = data.map(d => d[key]).filter(Number.isFinite)
  if (!values.length) return tiny ? '' : blank('trends', 'No readings in this range', 'Choose another metric or date range.')
  const id = `curve-${++graphId}`
  const w = tiny ? 100 : 610, h = tiny ? 34 : 162
  let lo = Math.min(...values), hi = Math.max(...values)
  // Durations step in whole quarter-hours or hours so the axis reads 6h 0m, 7h 0m … rather than decimal minutes.
  const step = time ? [15, 30, 60, 120, 180, 240, 360].findLast(n => n <= Math.max(15, (hi - lo) / 3)) :
    Math.max(.1, 10 ** Math.floor(Math.log10((hi - lo || 1) / 3)))
  if (bars) lo = 0
  const pad = Math.max((hi - lo) * (tiny ? .05 : .18), step)
  lo = Math.max(lo < 0 ? -Infinity : 0, Math.floor((lo - pad) / step) * step)
  const grid = Math.ceil((hi + pad - lo) / 4 / step) * step
  hi = lo + 4 * grid
  const at = i => data.length > 1 ? (i + (bars ? .5 : 0)) / (data.length - (bars ? 0 : 1)) : .5
  const y = v => h - h * (v - lo) / (hi - lo)
  const lines = []
  const width = w / data.length
  let segment = []
  data.forEach((d, i) => {
    if (d[key] != null) segment.push([at(i) * w, y(d[key])])
    if (segment.length && (d[key] == null || i === data.length - 1)) {
      lines.push(segment)
      segment = []
    }
  })
  const grad = `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".20"/><stop offset="1" stop-color="currentColor" stop-opacity=".01"/></linearGradient></defs>`
  const stroke = tiny ? 1.7 : 2.6
  const all = lines.flat()
  // Missing days are bridged with a dashed line rather than breaking the trend; no value is invented for them.
  const series = bars ? lines.map(points => points.map(([x, yy]) => `<rect x="${x - width * .32}" y="${yy}" width="${width * .64}" height="${h - yy}" rx="${Math.min(5, width * .2)}" fill="currentColor" opacity=".84"/>`).join('')).join('') :
    `${all.length > 1 ? `<path d="${curve(all)}L${all.at(-1)[0]} ${h}H${all[0][0]}Z" fill="url(#${id})"/>` : ''}
    ${lines.slice(1).map((points, i) => `<path class="chart-gap" d="${curve([lines[i].at(-1), points[0]])}" fill="none" stroke="currentColor" stroke-width="${stroke * .6}" stroke-dasharray="${tiny ? '2 2' : '4 5'}" stroke-linecap="round" opacity=".55" vector-effect="non-scaling-stroke"/>`).join('')}
    ${lines.map(points => points.length === 1 ? `<circle cx="${points[0][0]}" cy="${points[0][1]}" r="${tiny ? 2 : 3.5}" fill="currentColor"/>` :
      `<path class="chart-line" d="${curve(points)}" fill="none" stroke="currentColor" stroke-width="${stroke}" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`).join('')}`
  const svg = `<svg class="plot ${color}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${grad}${series}</svg>`
  if (tiny) return `<span class="mini">${svg}</span>`
  const ticks = [4, 3, 2, 1, 0].map(i => `<span class="grid-line" style="bottom:${i * 25}%"><b>${tickText(lo + grid * i)}</b></span>`).join('')
  const labels = Math.min(6, data.length)
  const dates = Array.from({ length: labels }, (_, i) => {
    const idx = Math.round(i * (data.length - 1) / Math.max(labels - 1, 1))
    return `<span style="left:${at(idx) * 100}%">${esc(data[idx].tick || dayText(data[idx].day, data.length > 365 ? { month: 'short', year: '2-digit' } : undefined))}</span>`
  }).join('')
  const latest = data.findLastIndex(d => d[key] != null)
  const endDot = bars ? '' : `<i class="last-point" style="left:${at(latest) * 100}%;top:${y(data[latest][key]) / h * 100}%"></i>`
  const hover = data.length > 400 ? '' : data.map((d, i) => {
    if (d[key] == null) return ''
    const label = `${d.tick || dayText(d.day)} · ${pointText(d[key])}`
    const x = at(i)
    const start = i === 0 ? 0 : (at(i - 1) + x) / 2
    const end = i === data.length - 1 ? 1 : (at(i + 1) + x) / 2
    return `<span tabindex="${data.length < 32 ? 0 : -1}" role="img" aria-label="${esc(label)}" class="point ${x < .18 ? 'edge-left' : x > .80 ? 'edge-right' : ''}" style="left:${start * 100}%;width:${(end - start) * 100}%;--x:${(x - start) / (end - start) * 100}%;--y:${y(d[key]) / h * 100}%"><b>${esc(label)}</b></span>`
  }).join('')
  return `<div class="chart ${color}" role="group" aria-label="${esc(metrics[key]?.[0] || key)}">${ticks}${svg}${endDot}<div class="chart-dates">${dates}</div>${hover}</div>`
}

function ranges(labels = [7, 14, 30, 90]) {
  return `<div class="ranges">${labels.map(n => `<button class="${s.range === n ? 'selected' : ''}" ${action('range', n)}>${n}D</button>`).join('')}</div>`
}

// A rise is good news for most metrics, bad news for a few (resting pulse, stress) and neither for the rest (weight).
const lowerIsBetter = ['rhr', 'sleep_hr_min', 'stress', 'awake']
const noDirection = ['hr', 'respiration', 'weight', 'glucose', 'strain', 'effort_load', 'load', 'kcal']
export function delta(a, b, unit = '%', key = '') {
  if (a == null || b == null || b === 0) return ''
  const change = unit === '%' ? (a - b) / b * 100 : a - b
  const tone = !change || noDirection.includes(key) ? 'flat' : (change < 0) === lowerIsBetter.includes(key) ? '' : 'warn'
  return `<span class="delta ${tone}">${change < 0 ? '↓' : change > 0 ? '↑' : ''} ${fmt(Math.abs(change))}${unit}</span>`
}

function trendPanel() {
  const full = withLifestyle()
  const data = rangeData().map(d => full.get(d.day) || d), key = s.metric
  const [title, unit] = metrics[key]
  const d = data.findLast(r => r[key] != null)
  const mean = average(data.filter(row => row !== d).map(row => row[key]).filter(Number.isFinite))
  return `<article class="panel trend-panel">
    ${cap('Health trends', ranges())}
    <div class="metric-select">${esc(title)}${icon('down', 15)}
      <select aria-label="Select trend metric" data-change="metric">${options().map(([k, t]) => `<option value="${k}" ${k === key ? 'selected' : ''}>${t}</option>`).join('')}</select></div>
    <div class="trend-value"><strong>${units(d?.[key], unit)}</strong>${d && d.day !== s.day ?
      `<span class="muted">on ${dayText(d.day)}</span>` : d && mean ? `${delta(d[key], mean, '%', key)}<span class="muted">vs. prior days</span>` : ''}</div>
    ${chart(data, key, { bars: ['steps', 'kcal', 'exercise', 'training', 'effort_load'].includes(key) })}
  </article>`
}

// Score rings. SVG has no angular gradient, so progress is drawn as short arcs whose colour runs from the
// pale start to the saturated tip. Geometry is in a 100-unit box: the groove sits between bezel and centre disc.
const ringStops = {
  strain: ['#ffe284', '#fcbc43', '#ff981f'],
  recovery: ['#e7f13c', '#bee81b', '#82d100', '#52b505'],
  fair: ['#ffec99', '#ffd43b', '#f5a524'],
  low: ['#ffc4a8', '#ff8a5c', '#f0503c'],
  sleep: ['#bcd2fd', '#8f96ee', '#6152db'],
}

const GROOVE = 38.9, STROKE = 6.4
const channel = (hex, i) => parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16)
function blend(stops, t) {
  const at = Math.max(0, Math.min(1, t)) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(at))
  return `rgb(${[0, 1, 2].map(c => Math.round(channel(stops[i], c) + (channel(stops[i + 1], c) - channel(stops[i], c)) * (at - i))).join(' ')})`
}
const polar = (deg, r = GROOVE) => {
  const a = (deg - 90) * Math.PI / 180
  return `${+(50 + r * Math.cos(a)).toFixed(2)} ${+(50 + r * Math.sin(a)).toFixed(2)}`
}
const sweep = (from, to) => `M${polar(from)}A${GROOVE} ${GROOVE} 0 ${to - from > 180 ? 1 : 0} 1 ${polar(to)}`
let ringId = 0
export function ring(pct, stops = ringStops.recovery, zone = null, series = null) {
  const n = pct == null ? null : Math.max(0, Math.min(100, pct)), end = (n || 0) * 3.6, steps = Math.ceil(end / 4)
  const id = `hatch-${++ringId}`
  const shade = t => {
    const gradient = blend(stops, t)
    return series ? `color-mix(in srgb, var(--series-${series}) var(--ring-mix), ${gradient})` : gradient
  }
  let arcs = ''
  for (let i = 0; i < steps; i++) {
    arcs += `<path d="${sweep(end * i / steps, Math.min(end, end * (i + 1) / steps + .8))}" stroke="${shade((i + .5) / steps)}"/>`
  }
  const cap = (deg, color) => `<circle cx="${polar(deg).replace(' ', '" cy="')}" r="${STROKE / 2}" fill="${color}"/>`
  // The target band is hatched; where progress has reached it, lighter stripes stay visible over the arc.
  const [from, to] = zone ? zone.map(v => Math.max(0, Math.min(100, v)) * 3.6) : []
  const reached = zone ? Math.min(to, end) : 0
  const band = zone ? `<defs><pattern id="${id}" width="2.4" height="2.4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect class="hatch-base" width="2.4" height="2.4"/><rect class="hatch-stripe" width="1" height="2.4"/></pattern>
      <pattern id="${id}-on" width="2.4" height="2.4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="1" height="2.4" fill="#fff" opacity=".42"/></pattern></defs>
    <path d="${sweep(from, to)}" stroke="url(#${id})" stroke-width="${STROKE}" fill="none"/>` : ''
  const marks = zone ? `${reached > from ? `<path d="${sweep(from, reached)}" stroke="url(#${id}-on)" stroke-width="${STROKE}" fill="none"/>` : ''}
    ${[from, to].map(deg => `<path class="tick" d="M${polar(deg, GROOVE - STROKE / 2 - .7)}L${polar(deg, GROOVE + STROKE / 2 + .7)}"/>`).join('')}` : ''
  return `<svg viewBox="0 0 100 100" aria-hidden="true"><circle class="groove" cx="50" cy="50" r="${GROOVE}"/>${band}
    ${n == null ? '' : `<g fill="none" stroke-width="${STROKE}">${arcs}</g>${cap(0, shade(0))}${n ? cap(end, shade(1)) : ''}`}${marks}</svg>`
}

// A suggested effort range for the day, taken from recovery alone. It is a guide for the ring, not a prescription.
export function strainTarget(recovery) {
  return recovery == null ? null : recovery >= 80 ? [12, 17] : recovery >= 55 ? [8, 13] : [4, 9]
}

function ageCard() {
  const { movement, panels: [lab] } = ageReadings()
  const age = movement?.movement_age ?? lab?.pheno_age
  const source = movement ? 'Steps' : 'Labs'
  const reading = movement || lab
  const hint = reading ? `${source} estimate from ${fullDate(reading.day)}` : 'Add a birth date and seven days of steps or a blood panel'
  return `<a class="blue" href="#records/age" title="${hint}" aria-label="Biological age: ${age == null ? 'no data' : `${fmt(age)} years`}. ${hint}">
    ${icon('age', 17)}<span>Biological age</span><b>${units(age, 'yr')}</b>${icon('right', 14)}</a>`
}

function scores(d) {
  const rec = d.recovery, sleep = d.sleep, strain = d.strain
  const goal = s.db.profile.sleep_goal
  const target = strainTarget(rec)
  const [level, recoveryStops, recoverySeries] = rec >= 80 ? ['Optimal', ringStops.recovery, 1] :
    rec >= 55 ? ['Moderate', ringStops.fair, 2] : ['Low', ringStops.low, 5]
  const series = { strain: 2, recovery: recoverySeries, sleep: 3, steps: 4, kcal: 5 }
  const cells = [
    ['strain', 'Strain', strain == null ? null : strain / 21 * 100, ringStops.strain,
      strain == null ? 'No data' : `${fmt(strain)} · ${strain >= 15 ? 'High' : strain >= 8 ? 'Moderate' : 'Light'}`,
      target?.map(v => v / 21 * 100), target ? ` Suggested range ${target[0]}–${target[1]} of 21.` : ''],
    ['recovery', 'Recovery', rec, recoveryStops, rec == null ? 'No data' : level],
    ['sleep', 'Sleep', d.sleep_score ?? (sleep == null ? null : Math.min(100, sleep / goal * 100)), ringStops.sleep,
      sleep == null ? 'No data' : duration(sleep, false)],
  ]
  return `<section class="panel rings" aria-label="Daily scores">${cells.map(([key, title, pct, stops, note, zone, extra = '']) => `
    <button class="ring-cell" ${action('metric-info', key)} aria-label="${title}: ${pct == null ? 'no data' : `${Math.round(pct)}%`}. ${note}.${extra}">
      <span class="ring">${ring(pct, stops, zone, series[key])}<strong>${pct == null ? '–' : Math.round(pct)}<small>%</small></strong></span>
      <span class="ring-name">${title}</span><span class="ring-note">${note}</span>
    </button>`).join('')}</section>`
}

function quickHistory(d) {
  const history = [['hrv', 'HRV', units(d.hrv, 'ms')], ['sleep_hr_min', 'Sleep low', units(d.sleep_hr_min, 'bpm')]]
  const goalCard = (key, title, goal, color, unit = '') => {
    const value = d[key], pct = value == null ? null : Math.min(100, value / goal * 100)
    const note = value == null ? 'No data' : `${fmt(value)} / ${fmt(goal)}${unit}`
    const percent = pct == null ? '–' : `${Math.round(pct)}%`
    return `<button class="panel goal-card ${color}" ${action('metric-info', key)} aria-label="${title}: ${pct == null ? 'no data' : `${percent}. ${note}`}."
      style="--progress:${pct ?? 0}%">
      ${icon(metrics[key][2], 17)}<span>${title}</span><strong>${percent}</strong><small>${note}</small>
    </button>`
  }
  return `<div class="quick-history">${history.map(([k, name, value]) =>
    `<button class="${metrics[k][3]}" ${action('history-view', k)}>${icon(metrics[k][2], 17)}<span>${name}</span><b>${value}</b>${icon('right', 14)}</button>`).join('')}
    ${ageCard()}
    <div class="goal-stack">
      ${goalCard('steps', 'Steps', s.db.profile.step_goal, 'blue')}
      ${goalCard('kcal', 'Calories', s.db.profile.kcal_goal, 'rose', ' kcal')}
    </div>
  </div>`
}

function dailySummary(d) {
  const p = s.db.profile, parts = []
  if (d.recovery != null) {
    const level = d.recovery >= 80 ? 'strong' : d.recovery >= 55 ? 'moderate' : 'low'
    parts.push(`Your recovery is ${level} at ${fmt(d.recovery)}%.`)
  }
  if (d.sleep != null) {
    const gap = Math.round(d.sleep) - p.sleep_goal
    const comparison = gap ? `${duration(Math.abs(gap), false)} ${gap > 0 ? 'above' : 'short of'}` : 'right on'
    parts.push(`You slept ${duration(d.sleep, false)}, ${comparison} your ${duration(p.sleep_goal, false)} goal.`)
  }
  if (d.hrv != null) {
    const diff = d.baseline?.hrv ? Math.round((d.hrv / d.baseline.hrv - 1) * 100) : null
    const relative = diff ? `${Math.abs(diff)}% ${diff < 0 ? 'below' : 'above'}` : 'in line with'
    parts.push(`Your HRV was ${fmt(d.hrv)} ms${diff == null ? '' : `, ${relative} your 28-day baseline`}.`)
  } else if (d.rhr != null) parts.push(`Your resting heart rate was ${fmt(d.rhr)} bpm.`)
  if (d.training != null) parts.push(`You logged ${duration(d.training, false)} of training${d.workout_km ? ` covering ${distance(d.workout_km)}` : ''}.`)
  if (d.steps != null) parts.push(`At ${fmt(d.steps)} steps, you’ve reached ${Math.round(d.steps / p.step_goal * 100)}% of your daily goal.`)
  else if (d.kcal != null) parts.push(`You recorded ${fmt(d.kcal)} active calories against a goal of ${fmt(p.kcal_goal)}.`)
  return parts.join(' ') || 'Your readings are ready. Open Trends to explore your history.'
}

const overviewJobs = new Map()
const overviewKey = day => `${s.db.overview?.revision}:${day}`

function insight(d) {
  const current = s.day === s.db.today
  const hour = +new Intl.DateTimeFormat('en-GB', { timeZone: s.db.profile.timezone, hour: '2-digit', hourCycle: 'h23' }).format()
  const name = s.db.profile.name.split(' ')[0]
  const intro = current ? `Good ${hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'}, ${name}` : dayText(s.day, { weekday: 'long', month: 'long', day: 'numeric' })
  const greeting = `<h2>${esc(intro)}${current ? '.' : ''}</h2>`
  const latest = s.db.days.at(-1)
  if (!s.db.days.includes(d)) return `<section class="panel insight">${greeting}
    <p>${latest ? `No readings on this date. Latest measurements: ${fullDate(latest.day)}.` :
      'Your private vault is ready. Connect a device, import a file or log a measurement and your dashboard fills in from there.'}</p>
    <div>${latest ? button('day', 'View latest data', 'calendar', 'btn compact', latest.day) :
      `<a href="#sources" class="btn primary">${icon('sources', 17)}Open Data sources${icon('arrow', 15)}</a>`}</div></section>`
  const summary = s.db.overview?.summaries[s.day], job = overviewJobs.get(overviewKey(s.day))
  const generated = summary && new Date(summary.generated).toLocaleString('en-US', {
    timeZone: s.db.profile.timezone, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  })
  return `<section class="panel insight">
    <div class="row">${greeting}<button type="button" class="text-link ask-coach" ${action('coach-attach', `day:${s.day}`)}>
      Ask Coach${icon('upRight', 15)}</button></div>
    <blockquote class="day-summary${summary ? ' generated' : ''}" aria-live="polite">
      ${summary ? `<div class="summary-credit">${icon('coach', 15)}AI overview <small>${esc(generated)}</small>
        ${job?.loading ? '' : small('overview-ai', 'Refresh AI overview', 'sync', s.day)}</div>` : ''}
      <p>${esc(summary?.text || dailySummary(d))}</p>
      ${job?.error ? `<small class="summary-error" role="alert">${esc(job.error)}</small>` : ''}
      ${job?.loading ? '<small role="status">Writing your AI overview…</small>' :
        !summary && s.db.capabilities?.ai ? button('overview-ai', 'Generate AI overview', 'coach', 'text-link', s.day) : ''}
    </blockquote></section>`
}

async function generateOverview(day, automatic, consent) {
  const key = overviewKey(day), revision = s.db.overview.revision
  if (overviewJobs.get(key)?.loading) return
  const redraw = () => {
    const card = $('.overview .insight')
    if (card && day === s.day && key === overviewKey(day)) card.outerHTML = insight(dayData())
  }
  overviewJobs.set(key, { loading: true })
  redraw()
  try {
    const result = await api('coach/overview', { day, automatic, consent, revision, provider: s.db.capabilities.provider })
    if (key === overviewKey(day)) s.db.overview.summaries[day] = result
    overviewJobs.delete(key)
  } catch (e) {
    overviewJobs.set(key, { error: e.message })
  }
  redraw()
}

export function mountOverview() {
  const { overview, today, days, syncing } = s.db
  if (!overview.automatic || s.day !== today || syncing || overview.attempted || overview.summaries[today] ||
      overviewJobs.has(overviewKey(today)) || !days.some(d => d.day === today)) return
  generateOverview(today, true, false)
}

actions['overview-ai'] = day => {
  if (!s.db.capabilities.remote) return generateOverview(day, false, false)
  modal('AI overview', `<form class="stack" data-form="overview-ai" data-day="${esc(day)}">
    <p>Summarize ${fullDate(day)} using your system prompt, goals, readings, workout summaries, baselines and the previous seven days’ averages. No chat or memory notes are included.</p>
    ${consentField(true)}
    <footer>${button('close', 'Cancel')}${submit('Generate overview', 'coach')}</footer></form>`)
}
forms['overview-ai'] = (data, form) => {
  close()
  return generateOverview(form.dataset.day, false, !!data.consent)
}

function monitor(d) {
  const keys = ['rhr', 'spo2', 'respiration', 'stress', 'energy']
  const days = rangeData(12)
  return `<article class="panel monitor">${cap('Health monitor', link('trends', 'View all'))}
    ${keys.map(k => {
      const [title, unit, glyph, color] = metrics[k]
      return `<button ${action('metric-info', k)} class="monitor-row ${color}">
        ${badge(glyph, color)}<span class="monitor-title">${title}</span>${chart(days, k, { tiny: true })}
        <span class="monitor-value">${units(d[k], unit)}</span></button>`
    }).join('')}</article>`
}

export function activityList(rows) {
  if (!rows.length) return blank('run', 'No activities here', 'Import a workout or log one manually.', button('entry', 'Log activity', 'plus', 'btn', 'activity'))
  return `<div class="list">${rows.map(i => {
    const sport = i.sport.toLowerCase()
    const [glyph, color] = /cycl|bike|rid/.test(sport) ? ['bike', 'blue'] : /walk|hike/.test(sport) ? ['walk', 'teal'] : /strength/.test(sport) ? ['training', 'purple'] : ['run', 'orange']
    return `<button class="line-item" ${action('activity', i.id)}>${badge(glyph, color)}
      <span class="grow"><b>${esc(i.title || i.sport)}</b><small>${dayText(i.day)}${i.time ? ` · ${esc(i.time.slice(0, 5))}` : ''} · ${esc(i.source)}</small></span>
      <span class="cell">${distance(i.distance)}</span><span class="cell">${duration(i.duration, false)}</span>
      <span class="cell optional">${units(i.avg_hr, 'bpm')}</span>${icon('right', 16)}</button>`
  }).join('')}</div>`
}

export function overview() {
  const d = dayData()
  const last = s.db.runs?.[0]
  const log = items('journal', s.day)[0]
  return `${scores(d)}${insight(d)}${gettingStarted()}
    ${last && ['error', 'partial'].includes(last.status) ? `<a class="warning" href="#sources">${icon('info', 17)}${last.status === 'partial' ? 'Some data was not mapped.' : 'Last sync failed.'} Review Data sources ${icon('arrow', 15)}</a>` : ''}
    ${quickHistory(d)}
    ${runnerCards()}${forecastCard()}
    <div class="overview-grid">${trendPanel()}${monitor(d)}
    <article class="panel">${cap('Recent activities', link('activities', 'View all'))}
      ${activityList(items('activity').filter(i => i.day <= s.day).slice(0, 3))}</article>
    <article class="panel journal-card">${cap('Journal', link('journal', 'View all'))}
      <p>${log?.note ? esc(log.note) : 'How are you feeling? Pick a mood and write down what is on your mind.'}</p>
      <div class="check-in">${icon('journal', 19)}<b>${log?.mood ? `Mood: ${moods[Math.round(log.mood) - 1]}` : log ? 'Entry saved' : 'No entry yet'}</b>${button('entry', log ? 'Edit' : 'Write entry', '', 'btn compact', 'journal')}</div>
    </article></div>`
}

export function statsGrid(values) {
  return `<div class="stats">${values.map(([title, value, desc]) => `<div><span>${esc(title)}</span><strong>${value}</strong>${desc ? `<small>${esc(desc)}</small>` : ''}</div>`).join('')}</div>`
}

const periods = [['day', 'Day'], ['week', 'Week'], ['month', 'Month'], ['quarter', '3 months'], ['year', 'Year'], ['all', 'All'], ['custom', 'Custom']]
const sleepSet = ['sleep', 'hrv', 'sleep_hr_min']
export function rangeStart(end, period, earliest) {
  if (period === 'day') return end
  if (period === 'week') return shift(end, -6)
  if (period === 'all') return earliest && earliest < end ? earliest : end
  const [year, month, day] = end.split('-').map(Number)
  const previousMonth = month - 1 - ({ month: 1, quarter: 3, year: 12 })[period]
  const last = new Date(Date.UTC(year, previousMonth + 1, 0)).getUTCDate()
  return new Date(Date.UTC(year, previousMonth, Math.min(day, last) + 1)).toISOString().slice(0, 10)
}
export function historyStats(rows, k) {
  const vals = rows.map(d => d[k]).filter(Number.isFinite)
  return { count: vals.length, total: vals.length ? vals.reduce((a, b) => a + b, 0) : null, avg: average(vals),
    min: vals.length ? Math.min(...vals) : null, max: vals.length ? Math.max(...vals) : null }
}
function historyRows() {
  const full = withLifestyle()
  const period = s.filters.period || 'week'
  const to = s.filters.to ?? (s.day < s.db.today ? s.day : s.db.today)
  const start = period === 'custom' ? s.filters.from : rangeStart(to, period, [...full.keys()].sort()[0])
  const count = dayNumber(to) - dayNumber(start) + 1
  const all = [...full.values()].filter(d => d.day >= start && d.day <= to).sort((a, b) => a.day.localeCompare(b.day))
  const data = count <= 3660 ? Array.from({ length: count }, (_, i) => {
    const day = shift(start, i)
    return full.get(day) || { day }
  }) : all
  return { full, period, to, start, count, all, data }
}
function historyControls(keys, period, start, to) {
  const controls = [...keys]
  if (keys.length < 4) controls.push('')
  return `<div class="stack">
    <div class="chips history-shortcuts">${button('history-view', 'Steps', 'walk', 'btn compact', 'steps')}
      ${button('history-view', 'Sleep & heart', 'sleep', 'btn compact', 'sleep')}
      ${button('history-view', 'Recovery & strain', 'activity', 'btn compact', 'recovery')}</div>
    <div class="history-periods">${periods.map(([id, label]) =>
      `<button ${action('period', id)} aria-pressed="${id === period}" class="${id === period ? 'selected' : ''}">${label}</button>`).join('')}</div>
    <div class="row period-label">${small('period-prev', 'Previous period', 'left')}
      <button ${action('period', 'custom')}>${icon('calendar', 16)}${start === to ? fullDate(to) : dateSpan(start, to)}</button>
      ${small('period-next', 'Next period', 'right')}</div>
    <div class="grid">${controls.map((value, i) => select(`metric${i}`, !i ? 'Primary metric' : value ? `Metric ${i + 1}` : 'Add another metric',
      [...(i ? [['', value ? 'Remove this metric' : 'Choose a metric']] : []), ...options().filter(([id]) => !keys.includes(id) || id === value)],
      value, 'data-change="history-metrics"')).join('')}</div></div>`
}
const historyKeys = () => s.filters.metrics || [s.metric]
function readingsTable(data, keys) {
  const pageSize = 20
  const offset = Math.min(s.filters.readingsPage || 0, Math.max(0, Math.ceil(data.length / pageSize) - 1))
  const visible = [...data].reverse().slice(pageSize * offset, pageSize * (offset + 1))
  return `<article class="panel">${cap('Daily readings', button('history-csv', 'CSV', 'download', 'btn compact'))}
    <div class="table-scroll"><table class="readings"><thead><tr><th>Date</th>${keys.map(k =>
      `<th>${metrics[k][0]}<small>${unitLabel(metrics[k][1])}</small></th>`).join('')}</tr></thead>
    <tbody>${visible.map(d => `<tr><td><button ${action('single-day', d.day)}>${dayText(d.day, { month: 'short', day: 'numeric', year: '2-digit' })}</button></td>
      ${keys.map(k => `<td>${amount(d[k], metrics[k][1], 2)}<small>${esc(d.sources?.[k])}</small></td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <footer>${offset ? button('read-page', 'Newer', 'left', 'btn compact', offset-1) : ''}
      <small>${data.length ? `${offset * pageSize + 1}–${offset * pageSize + visible.length} of ${fmt(data.length)} days` : 'No readings'}</small>
      ${(offset + 1) * pageSize < data.length ? button('read-page', 'Older', 'right', 'btn compact', offset+1) : ''}</footer></article>`
}

export function trends() {
  const keys = historyKeys(), key = keys[0], [label, unit] = metrics[key]
  const { full, period, start, to, count, all, data } = historyRows()
  const stats = keys.map(k => historyStats(all, k))
  const primary = stats[0]
  const compare = s.filters.compare || keys[1] || (key === 'sleep' ? 'hrv' : 'sleep')
  const lag = s.filters.lag || 0
  const paired = all.map(d => {
    const then = shift(d.day, lag)
    return [d[key], then <= to ? full.get(then)?.[compare] : undefined, d.day]
  }).filter(([x, y]) => x != null && y != null)
  const avgA = average(paired.map(d => d[0])), avgB = average(paired.map(d => d[1]))
  let xx = 0, yy = 0, xy = 0
  paired.forEach(([a, b]) => {
    const x = a - avgA, y = b - avgB
    xx += x * x; yy += y * y; xy += x * y
  })
  const r = paired.length >= 5 && xx && yy ? xy / Math.sqrt(xx * yy) : null
  const xMin = Math.min(...paired.map(v => v[0])), xMax = Math.max(...paired.map(v => v[0]))
  const yMin = Math.min(...paired.map(v => v[1])), yMax = Math.max(...paired.map(v => v[1]))
  const plot = r == null ? '' : `<figure class="scatter ${metrics[key][3]}">
    <figcaption>↑ ${metrics[compare][0]}${unitSuffix(metrics[compare][1])}</figcaption>
    <svg viewBox="0 0 420 160" role="img" aria-label="${label} compared with ${metrics[compare][0]}">
      <path d="M12 6V149H415M12 78H415" fill="none"/>
      ${paired.map(([x, y, day]) => `<circle cx="${20 + (x - xMin) * 385 / (xMax - xMin)}" cy="${140 - (y - yMin) * 126 / (yMax - yMin)}" r="4" opacity=".7"><title>${dayText(day)}: ${valueText(x, unit)} / ${valueText(y, metrics[compare][1])}</title></circle>`).join('')}
    </svg><figcaption>${label}${unitSuffix(unit)} →</figcaption></figure>`
  const series = keys.map(k => ({ label: metrics[k][0], unit: unitLabel(metrics[k][1]), text: metrics[k][1] === 'duration' ? v => amount(v, 'duration') : null, points: data.map(d => ({ t: dayNumber(d.day), value: convert(d[k], metrics[k][1]) ?? null })) }))
  const bins = count === 1 && keys.includes('steps') && data[0]?.step_hours
  const stepRows = bins && bins.map((steps, i) => ({ day: to, tick: `${String(i).padStart(2, '0')}:00`, steps }))
  const steps = stats[keys.indexOf('steps')]
  return `<div class="report-toolbar row">${pageTabs('trends')}</div><article class="panel stack">
    ${historyControls(keys, period, start, to)}
    ${steps ? `<div class="step-summary"><span>Total steps</span><strong>${fmt(steps.total, 0)}</strong>
      <small>${fmt(steps.avg, 0)} per recorded day · ${all.filter(d => d.steps >= s.db.profile.step_goal).length} days at goal · ${steps.count} of ${count} days recorded</small></div>` : ''}
    ${keys.length === 1 ? statsGrid([['Average', units(primary.avg, unit)], ['Lowest', units(primary.min, unit)],
      ['Highest', units(primary.max, unit)], ['Coverage', units(primary.count, `/ ${fmt(count)} days`)]]) :
      `<div class="history-averages">${keys.map((k, i) => `<div><span>${metrics[k][0]}</span><b>${units(stats[i].avg, metrics[k][1])}</b>
        <small>${count === 1 ? 'On this date' : `Mean · ${stats[i].count} days`}</small></div>`).join('')}</div>`}
    ${bins ? `<h3>Steps by hour</h3>${chart(stepRows, 'steps', { bars: true })}` : ''}
    ${count === 1 && steps && !bins ? tip('Only daily totals are available. OpenHealth does not invent an hourly breakdown.') : ''}
    ${count > 1 && all.length ? (keys.length === 1 && count <= 366 ? chart(data, key, { bars: key === 'steps' }) :
      queuePlot('Health history comparison', w => customPlot(series, w))) : ''}
    ${!all.length ? blank('trends', 'No readings in this range', 'Choose another date or import a file.') : ''}
    ${count > 3660 ? '<small>The table shows logged days only for ranges longer than ten years.</small>' : ''}
    ${keys.includes('sleep_hr_min') ? tip(how.sleep_hr_min) : how[key] ? tip(how[key]) : ''}</article>
    ${readingsTable(data, keys)}
    ${count > 1 ? `<article class="panel">${cap('Compare metrics')}
      <div class="form-row">${select('compare', `Compare ${label.toLowerCase()} with`, options().filter(([k]) => k !== key), compare, 'data-change="compare"')}
      ${select('lag', 'Second metric', [[0, 'Same day'], [1, 'Following day']], lag, 'data-change="lag"')}</div>
      <div class="correlate"><strong>${r == null ? '—' : r.toFixed(2)}</strong> Pearson r · ${paired.length} paired days</div>${plot}
      <p class="muted">${r == null ? 'Requires 5 overlapping days and some variation in each metric.' : 'A linear association, not proof that one changes the other.'}</p></article>` : ''}`
}

function updateHistory(options) {
  Object.assign(s.filters, { readingsPage: 0, ...options })
  $('#modal')?.close()
  if (s.page === 'trends') s.render()
  else location.hash = 'trends'
}
actions['history-view'] = key => {
  const metrics = sleepSet.includes(key) ? [key, ...sleepSet.filter(k => k !== key)] :
    key === 'recovery' ? ['recovery', 'strain', 'stress'] : [key]
  const date = s.page === 'trends' ? {} : { to: s.day > s.db.today ? s.db.today : s.day, period: 'week' }
  updateHistory({ metrics, compare: null, ...date })
}
changes['history-metrics'] = () => updateHistory({
  metrics: [...document.querySelectorAll('select[data-change="history-metrics"]')].map(el => el.value).filter(Boolean), compare: null,
})
actions['read-page'] = i => updateHistory({ readingsPage: Number(i) })
actions['single-day'] = to => { updateHistory({ period: 'day', to }); window.scrollTo(0, 0) }
actions.period = period => {
  const { start, to } = historyRows()
  if (period === 'custom') return modal('Choose dates', `<form data-form="range" class="stack">
    ${field('from', 'From', 'date', start, `min="1900-01-01" max="${s.db.today}" required`)}
    ${field('to', 'Through', 'date', to, `min="1900-01-01" max="${s.db.today}" required`)}
    <footer>${button('range-today', 'End today')}<button class="btn primary">Apply dates</button></footer></form>`, 'narrow')
  updateHistory({ period, to: period === 'all' ? s.db.today : to })
}
actions['range-today'] = () => { $('form[data-form=range] [name=to]').value = s.db.today }
forms.range = ({ from, to }) => {
  if (from > to) throw new Error('The start date must precede the end date.')
  updateHistory({ from, to, period: 'custom' })
}
function shiftHistory(direction) {
  const { period, count, to } = historyRows()
  const newEnd = shift(to, direction * count)
  const end = newEnd > s.db.today ? s.db.today : newEnd
  if (shift(end, 1 - count) < '1900-01-01') return toast('This is the earliest supported date.')
  updateHistory({ to: end, from: shift(end, 1 - count), period: period === 'all' ? 'custom' : period })
}
actions['period-prev'] = () => shiftHistory(-1)
actions['period-next'] = () => shiftHistory(1)
actions['history-csv'] = () => {
  const { data, start, to } = historyRows(), keys = historyKeys()
  // Durations export as plain minutes so spreadsheets can still do arithmetic on them.
  const csv = [['day', ...keys.map(k => `${k} (${metrics[k][1] === 'duration' ? 'min' : unitLabel(metrics[k][1])})`)],
    ...data.map(d => [d.day, ...keys.map(k => d[k] == null ? '' : +convert(d[k], metrics[k][1]).toFixed(3))])].map(r => r.join(',')).join('\r\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
  a.download = `openhealth-${start}-${to}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}

export function sleep() {
  const d = dayData(), data = rangeData(), goal = s.db.profile.sleep_goal
  const stages = [['deep', 'Deep', 'var(--stage-deep)'], ['light', 'Light', 'var(--stage-light)'], ['rem', 'REM', 'var(--stage-rem)'], ['awake', 'Awake', 'var(--stage-awake)']]
  const total = stages.reduce((t, [k]) => t + (d[k] ?? 0), 0)
  return `<article class="panel">${cap('Nightly sleep', button('entry', 'Add sleep', 'plus', 'btn compact', 'daily'))}
    ${statsGrid([['Asleep', duration(d.sleep), d.sources.sleep], ['Sleep score', units(d.sleep_score, '%'), d.sources.sleep_score || 'Estimated if available'],
      ['Goal', duration(goal)], ['Shortfall', duration(d.sleep == null ? null : Math.max(0, goal - d.sleep))]])}
    <div class="row step"><span><b>HRV</b> ${units(d.hrv, 'ms')} · <b>Lowest sleeping HR</b> ${units(d.sleep_hr_min, 'bpm')}</span>
      ${button('history-view', 'Compare nights', 'trends', 'btn compact', 'sleep')}</div>
    ${total ? `<h3>Stages reported</h3><div class="stages">${stages.map(([k, label, color]) => `<span style="width:${(d[k] || 0) / total * 100}%;background:${color}" title="${label}"></span>`).join('')}</div>
      <div class="legend">${stages.map(([k, label, color]) => `<span><i style="background:${color}"></i>${label} <b>${duration(d[k], false)}</b></span>`).join('')}</div>` :
      tip('No sleep stages recorded. Stage details depend on what your source exports.')}
    </article><article class="panel">${cap('Time asleep', ranges())}
    <p>Average ${duration(average(data.map(d => d.sleep).filter(Number.isFinite)), false)} · by wake-up date</p>
    ${chart(data, 'sleep', { bars: true })}${tip(how.sleep)}</article>
    <article class="panel">${cap('Sleep history')}<div class="compact-line muted"><span>Date</span><span>Asleep</span><span>Deep</span><span>REM</span><span>Score</span></div>
    ${data.filter(r => r.sleep != null).reverse().map(r => `<button class="compact-line" ${action('day', r.day)}><b>${dayText(r.day)}</b><span>${duration(r.sleep, false)}</span><span>${duration(r.deep, false)}</span><span>${duration(r.rem, false)}</span><b>${units(r.sleep_score, '%')}</b></button>`).join('')}</article>`
}

actions.range = n => { s.range = Number(n); s.render() }
changes.metric = el => {
  s.metric = el.value
  if (s.filters.compare === s.metric) delete s.filters.compare
  s.render()
}
changes.compare = el => { s.filters.compare = el.value; s.render() }
changes.lag = el => { s.filters.lag = Number(el.value); s.render() }
actions['metric-info'] = key => {
  const [name, unit, glyph, color] = metrics[key], d = dayData()
  modal(name, `<div class="line-item">${badge(glyph, color)}<div><h2>${units(d[key], unit)}</h2><small>${fullDate(d.day)} · ${esc(d.sources[key] || (d[key] == null ? 'No reading' : 'OpenHealth estimate'))}</small></div></div>
    ${chart(rangeData(), key)}
    <p>${esc(how[key] || 'Each reading comes from the highest-priority source available on that day.')}</p>
    ${key === 'recovery' ? `<p>HRV baseline: ${units(d.baseline.hrv, 'ms')} · Resting pulse baseline: ${units(d.baseline.rhr, 'bpm')}</p>` : ''}
    ${key === 'strain' && strainTarget(d.recovery) ? `<p>Suggested range for this recovery: ${strainTarget(d.recovery).join('–')} of 21, shown as the hatched band on the ring. Low recovery suggests 4–9, moderate 8–13 and optimal 12–17. It is a rough guide, not a prescription.</p>` : ''}
    ${key === 'strain' ? tip(how.effort_load) : ''}
    <footer>${d[key] != null ? button('coach-attach', 'Ask Coach', 'coach', 'btn', `day:${d.day}`) : ''}
    ${button('entry', 'Add reading', 'plus', 'btn', 'daily')}${button('explore', 'View trend', 'trends', 'btn primary', key)}</footer>`)
}
actions.explore = key => {
  s.metric = key
  actions['history-view'](key)
}
