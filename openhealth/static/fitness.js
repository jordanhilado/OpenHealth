// Report dates are integer calendar days, so windows do not change length at DST boundaries.
export const mile = 1609.34
export const dayNumber = iso => Date.parse(iso) / 86400000
export const isoDay = t => new Date(t * 86400000).toISOString().slice(0, 10)
export const monday = t => t - ((t + 3) % 7 + 7) % 7
export const defaults = { model: 'auto', discipline: 'all', ctl: 42, atl: 7, rest: 55, threshold_hr: 170,
  threshold_pace: 480, run_ftp: null, bike_ftp: null, target: 150, baseline: 86,
  metric: 'pace', include_treadmill: false, show_excluded: false }
export const metricNames = { pace: 'Pace at fixed HR', beats: 'Heartbeats per mile', efficiency: 'Efficiency factor' }
export const typeNames = { road: 'Road', trail: 'Trail', treadmill: 'Treadmill' }

export function discipline(a) {
  if (a.run_type || /run|jog|treadmill/i.test(a.sport)) return 'run'
  if (/ride|cycl|bike|biking/i.test(a.sport)) return 'bike'
  if (/strength|weight|lifting/i.test(a.sport)) return 'strength'
  if (/walk|hike|hiking/i.test(a.sport)) return 'walk'
  if (/swim/i.test(a.sport)) return 'swim'
  return 'other'
}
function terrain(a) {
  if (a.run_type) return a.run_type
  const label = a.sport + ' ' + (a.title || '')
  return /treadmill|indoor run|virtualrun/i.test(label) ? 'treadmill' : /trail/i.test(label) ? 'trail' : 'road'
}

export function quantile(values, q) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b)
  if (!sorted.length) return null
  const rank = (sorted.length - 1) * q
  const i = Math.floor(rank)
  return sorted[i] + (sorted[Math.ceil(rank)] - sorted[i]) * (rank - i)
}
export const median = values => quantile(values, .5)
export const pace = value => {
  if (!(value > 0) || !Number.isFinite(value)) return '—'
  const sec = Math.round(value)
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`
}
export function metricValue(gap, hr, { metric, baseline, target }) {
  if (!(gap > 0 && hr > 0)) return null
  if (metric === 'beats') return hr * (mile / gap) / 60
  if (metric === 'efficiency') return gap * 1.09361 * 60 / hr
  if (hr <= baseline || target <= baseline) return null
  return mile / (gap * (target - baseline) / (hr - baseline))
}
export function metricText(value, metric, unit = true) {
  if (!Number.isFinite(value)) return '—'
  if (metric === 'pace') return pace(value) + (unit ? ' /mi' : '')
  if (metric === 'beats') return Math.round(value).toLocaleString('en-US') + (unit ? ' beats/mi' : '')
  return value.toFixed(2) + (unit ? ' yd/min/bpm' : '')
}

export function regression(runs) {
  if (runs.length < 8) return null
  const speed = runs.map(r => r.gap)
  const mx = speed.reduce((a, b) => a + b, 0) / runs.length
  const my = runs.reduce((sum, r) => sum + r.hr, 0) / runs.length
  const variance = speed.reduce((sum, v) => sum + (v - mx) ** 2, 0)
  if (variance < 1e-8) return null
  const slope = runs.reduce((sum, r) => sum + (r.gap - mx) * (r.hr - my), 0) / variance
  return { slope, intercept: my - slope * mx, low: quantile(speed, .1), high: quantile(speed, .9) }
}
// The four half-years ending with the one that contains `end`, oldest first, so the comparison always follows the report date.
export function seasons(end) {
  const year = Number(end.slice(0, 4)), second = end.slice(5, 7) >= '07'
  return [3, 2, 1, 0].map((back, i) => {
    const half = year * 2 + (second ? 1 : 0) - back, y = Math.floor(half / 2), late = half % 2 === 1
    return [`${late ? 'Jul–Dec' : 'Jan–Jun'} ${y}`, `${y}-${late ? '07-01' : '01-01'}`, `${y}-${late ? '12-31' : '06-30'}`, `var(--season-${i + 1})`]
  })
}

export function rolling(runs, normal = 21, maximum = 70, minimum = 4) {
  if (!runs.length) return []
  const time = [], end = runs.at(-1).t
  for (let t = runs[0].t; t < end; t += 7) time.push(t)
  time.push(end)
  let left = 0, right = 0
  return time.map(t => {
    while (runs[left]?.t < t - maximum) left++
    while (runs[right]?.t <= t + maximum) right++
    const candidates = runs.slice(left, right)
    for (let radius = normal; radius <= maximum; radius += 7) {
      const window = candidates.filter(r => Math.abs(r.t - t) <= radius)
      if (window.length >= minimum) return { t, value: median(window.map(r => r.value)), radius, count: window.length, wide: radius > normal }
    }
    return { t, value: null, count: candidates.length, wide: true }
  })
}
function windows(runs, width) {
  if (!runs.length) return { start: null, now: null, change: null, speed: null }
  function summarize(list) {
    return { n: list.length, value: median(list.map(i => i.value)), lowDrift: list.filter(i => i.value < 5).length / list.length,
      from: list[0].day, to: list.at(-1).day }
  }
  const start = summarize(runs.filter(r => r.t < runs[0].t + width))
  const now = summarize(runs.filter(r => r.t > runs.at(-1).t - width))
  return { start, now, change: now.value - start.value, speed: now.value ? (start.value / now.value - 1) * 100 : null,
    overlap: start.to >= now.from }
}
function monthly(runs) {
  const groups = new Map()
  for (const r of runs) {
    const month = r.day.slice(0, 7)
    if (!groups.has(month)) groups.set(month, [])
    groups.get(month).push(r)
  }
  return [...groups].reverse().map(([month, group]) => ({
    month, n: group.length, value: median(group.map(r => r.value)),
    hr: median(group.map(r => r.hr)), pace: mile / median(group.map(r => r.gap)),
  }))
}
export function annotations(db, end) {
  return db.items.filter(a => a.kind === 'event' && a.day <= end)
    .map(a => ({ ...a, t: dayNumber(a.day) })).sort((a, b) => a.t - b.t)
}

export function runningReport(db, cfg, end) {
  const events = annotations(db, end)
  const raceDays = new Set(events.filter(a => a.category === 'Race').map(a => a.day))
  const entries = db.items.filter(a => a.day <= end)
  const all = entries.filter(a => a.kind === 'activity' && discipline(a) === 'run').map(a => {
    const type = terrain(a)
    return { id: a.id, t: dayNumber(a.day), day: a.day, type, name: a.title || a.sport,
      miles: a.distance == null ? null : a.distance * 1000 / mile, hr: a.steady_hr, gap: type === 'treadmill' ? a.raw_mps : a.gap_mps,
      raw: a.raw_mps, basis: a.gap_basis, steady: a.steady ?? (a.speed_cv != null && a.speed_cv <= .16),
      outlier: a.outlier, race: a.race || raceDays.has(a.day), minutes: a.steady_min, drift: a.drift_pct,
      driftSteady: a.drift_steady, driftRace: a.drift_race, report: a.source === 'Run report' || a.also?.includes('Run report') }
  }).sort((a, b) => a.t - b.t)
  const scored = all.filter(a => a.raw > 0 && a.gap > 0 && a.hr > 0 && (a.minutes == null || a.minutes >= 8))
  const ratio = a => a.gap / (a.hr - 86)
  const candidates = scored.filter(r => r.steady && r.hr > 86 && r.type !== 'treadmill' && !r.outlier).map(ratio)
  const centre = median(candidates)
  const mad = median(candidates.map(v => Math.abs(v - centre)))
  for (const a of scored) {
    a.outlier ??= a.hr <= 86 || (candidates.length >= 12 && mad > 0 && Math.abs(ratio(a) - centre) > 4.5 * 1.4826 * mad)
    a.excluded = !a.steady || a.outlier
    a.value = metricValue(a.gap, a.hr, cfg)
  }
  const outdoor = scored.filter(r => !r.excluded && r.type !== 'treadmill')
  const visible = scored.filter(r => r.value != null && (!r.excluded || cfg.show_excluded))
  const used = visible.filter(r => !r.excluded && (cfg.include_treadmill || r.type !== 'treadmill'))
  const long = all.filter(r => r.minutes >= 55 && Number.isFinite(r.drift) && (r.driftSteady ?? r.steady))
    .map(r => ({ ...r, value: r.drift, race: r.driftRace || r.race, excluded: false }))
  const periods = seasons(end).map(([label, start, stop, color]) => {
    const runs = outdoor.filter(r => r.day >= start && r.day <= stop)
    return { label, color, from: start, to: stop, runs, fit: regression(runs) }
  })
  const totals = new Map()
  const provided = new Map(entries.filter(r => r.kind === 'run_week').map(r => [dayNumber(r.day), r.miles]))
  for (const r of all) {
    const week = monday(r.t)
    if (!totals.has(week)) totals.set(week, provided.get(week) ?? 0)
    if (!(provided.has(week) && r.report)) totals.set(week, totals.get(week) + (r.miles ?? 0))
  }
  for (const [week, miles] of provided) if (!totals.has(week)) totals.set(week, miles)
  const weeks = []
  const last = monday(dayNumber(end))
  for (let t = Math.min(...totals.keys()); t <= last; t += 7) weeks.push({ t, value: totals.get(t) ?? 0 })
  return { all, used, visible, outdoor, periods, fit: regression(outdoor), events, weeks, monthly: monthly(used),
    trend: rolling(used), summary: windows(used, 90), long, driftTrend: rolling(long, 28, 63, 3), driftStats: windows(long, 120),
    noData: all.length - scored.length, noMiles: all.filter(r => r.miles == null).length }
}

// Running form, as each run's averages. Lengths in cm, ground contact in ms, balance as the left foot's share.
// Bands are the ones COROS publishes for its pod: each entry is [upper limit, label].
export const formMetrics = {
  cadence: { label: 'Cadence', unit: 'spm', digits: 0 },
  stride: { label: 'Stride length', short: 'Stride', unit: 'cm', digits: 0 },
  ground: { label: 'Ground contact', short: 'Ground', unit: 'ms', digits: 0, lower: true,
    bands: [[210, 'Excellent'], [240, 'Very good'], [270, 'Good'], [300, 'Average'], [Infinity, 'Poor']] },
  osc: { label: 'Vertical oscillation', short: 'Vert. osc.', unit: 'cm', digits: 1, lower: true,
    bands: [[5, 'Excellent'], [8, 'Very good'], [12, 'Good'], [15, 'Average'], [Infinity, 'Poor']] },
  ratio: { label: 'Vertical ratio', short: 'Vert. ratio', unit: '%', digits: 1, lower: true,
    bands: [[6, 'Excellent'], [8, 'Very good'], [10, 'Good'], [12, 'Average'], [Infinity, 'Poor']] },
  balance: { label: 'Left/right balance', short: 'L/R balance', unit: '%', digits: 1 },
}
export function formRating(metric, value) {
  if (value == null) return null
  if (metric === 'balance') {
    const off = Math.round(Math.abs(value - 50) * 10) / 10, side = value > 50 ? 'left' : 'right'
    return off <= .5 ? 'Balanced' : off <= 1.5 ? `Slightly more on the ${side}` : `Far more on the ${side}`
  }
  const shown = Number(value.toFixed(formMetrics[metric].digits))  // Rated as displayed, so 209.6 ms is not excellent.
  return formMetrics[metric].bands?.find(([limit]) => shown < limit)?.[1] ?? null
}
export function formValues(a) {
  const st = a.stats || {}
  const speed = a.distance > 0 && a.duration > 0 ? a.distance * 1000 / (a.duration * 60) : null
  return { speed, cadence: a.cadence ?? null,
    stride: st.step_length ? st.step_length / 10 : speed && a.cadence ? speed * 6000 / a.cadence : null,
    ground: st.ground_contact ?? null, osc: st.vertical_oscillation ? st.vertical_oscillation / 10 : null,
    ratio: st.vertical_ratio ?? null, balance: st.balance ?? null, temp: st.avg_temp ?? null }
}
export function formReport(db, end, metric, days = 0) {
  const last = dayNumber(end)
  const runs = db.items.filter(a => a.kind === 'activity' && a.day <= end && discipline(a) === 'run').map(a => ({
    id: a.id, t: dayNumber(a.day), day: a.day, type: terrain(a), name: a.title || a.sport, hr: a.avg_hr ?? null,
    km: a.distance ?? null, ...formValues(a) })).sort((a, b) => a.t - b.t)
  const keys = Object.keys(formMetrics), shown = days ? runs.filter(r => r.t > last - days) : runs
  const measured = runs.filter(r => r[metric] != null).map(r => ({ ...r, value: r[metric] }))
  const rows = days ? measured.filter(r => r.t > last - days) : measured
  const span = (from, to) => {
    const list = measured.filter(r => r.t > from && r.t <= to)
    return list.length ? { n: list.length, value: median(list.map(r => r.value)), from: list[0].day, to: list.at(-1).day } : null
  }
  // Form follows pace, so the same readings are also split into the slower, middle and faster thirds of these runs.
  const paced = shown.filter(r => r.speed > 1.5 && keys.some(key => r[key] != null)), cuts = [quantile(paced.map(r => r.speed), 1 / 3), quantile(paced.map(r => r.speed), 2 / 3)]
  const thirds = paced.length < 6 ? [] : ['Slower third', 'Middle third', 'Faster third'].map((label, i) => {
    const list = paced.filter(r => (i === 0 || r.speed > cuts[i - 1]) && (i === 2 || r.speed <= cuts[i]))
    const speeds = list.map(r => r.speed)
    return { label, n: list.length, slow: Math.min(...speeds), fast: Math.max(...speeds),
      values: Object.fromEntries(keys.map(key => [key, median(list.map(r => r[key]).filter(v => v != null))])) }
  })
  return { runs, shown, rows, trend: rolling(rows), recent: span(last - 30, last), before: span(last - 120, last - 30), thirds,
    counts: Object.fromEntries(keys.map(key => [key, runs.filter(r => r[key] != null).length])),
    events: annotations(db, end) }
}

function stress(a, sport, cfg, ftp) {
  const hours = a.duration / 60
  const speed = a.gap_mps || (a.distance > 0 ? a.distance * 1000 / (a.duration * 60) : null)
  const power = a.weighted_power ?? a.power
  const ratios = {
    power: power != null && ftp > 0 ? power / ftp : null,
    hr: a.avg_hr ? Math.max(0, (a.avg_hr - cfg.rest) / (cfg.threshold_hr - cfg.rest)) : null,
    pace: sport === 'run' && speed ? speed * cfg.threshold_pace / mile : null,
    rpe: a.effort ? a.effort / 7 : null,
  }
  const method = cfg.model === 'auto' ? ['power', 'pace', 'hr', 'rpe'].find(k => ratios[k] != null) : cfg.model
  return ratios[method] == null ? null : { method, load: hours * 100 * ratios[method] ** 2 }
}

export function performanceHistory(db, cfg, end) {
  const byDay = new Map()
  const sessions = db.items.filter(a => a.kind === 'activity' && a.day <= end)
  for (const a of sessions) {
    const sport = discipline(a)
    if (cfg.discipline !== 'all' && cfg.discipline !== sport) continue
    const t = dayNumber(a.day)
    if (!byDay.has(t)) byDay.set(t, [])
    byDay.get(t).push(a)
  }
  let ctl = 0, atl = 0, skipped = 0, counted = 0
  const rows = [], power = { run: [], bike: [] }, methods = {}
  const last = dayNumber(end)
  for (let t = Math.min(...byDay.keys()); t <= last; t++) {
    const workouts = byDay.get(t) || []
    const d = { t, day: isoDay(t), load: 0, misses: 0, counted: 0, tsb: ctl - atl }
    for (const sport of ['run', 'bike']) {
      const q = power[sport]
      while (q.length && q[0].t <= t - 90) q.shift()
      for (const a of workouts) {
        if (discipline(a) !== sport || !(a.power20 > 0)) continue
        while (q.length && q.at(-1).watts <= a.power20) q.pop()
        q.push({ t, watts: a.power20 })
      }
      if (q.length) d[`${sport}_eftp`] = Math.round(q[0].watts * .95)
    }
    for (const a of workouts) {
      const sport = discipline(a)
      const result = stress(a, sport, cfg, cfg[`${sport}_ftp`] || d[`${sport}_eftp`])
      if (!result) { skipped++; d.misses++; continue }
      methods[result.method] = (methods[result.method] || 0) + 1
      counted++; d.counted++
      d.load += result.load
    }
    ctl += (d.load - ctl) / cfg.ctl
    atl += (d.load - atl) / cfg.atl
    rows.push({ ...d, ctl, atl })
  }
  return { rows, counted, skipped, methods, latest: rows.at(-1), events: annotations(db, end) }
}

const signals = {
  ctl: ['Fitness (CTL)', 'AU/day'], atl: ['Fatigue (ATL)', 'AU/day'], tsb: ['Form (TSB)', 'AU/day'],
  load: ['Training stress', 'AU'], run_eftp: ['Running eFTP', 'W'], bike_eftp: ['Cycling eFTP', 'W'],
  count: ['Workouts', 'sessions'], steps: ['Steps', 'steps'], kcal: ['Active energy', 'kcal'],
  rhr: ['Resting heart rate', 'bpm'], hr: ['Heart rate', 'bpm'], hrv: ['HRV', 'ms'], sleep: ['Time asleep', 'duration'],
  sleep_score: ['Sleep score', '%'], deep: ['Deep sleep', 'duration'], light: ['Light sleep', 'duration'], rem: ['REM sleep', 'duration'],
  sleep_hr_min: ['Lowest sleeping HR', 'bpm'],
  awake: ['Awake', 'min'], recovery: ['Recovery', '%'], strain: ['Strain', '/21'], stress: ['Stress', '/100'],
  energy: ['Energy bank', '%'], spo2: ['Blood oxygen', '%'], respiration: ['Breathing rate', '/min'],
  weight: ['Weight', 'kg'], vo2: ['VO₂ max', 'ml/kg/min'], glucose: ['Glucose', 'mg/dL'], exercise: ['Exercise', 'min'],
  training: ['Workout time', 'min'], workout_km: ['Workout distance', 'km'], effort_load: ['Effort load', 'AU'],
  mood: ['Mood', '/5'],
  fixed: ['Pace at chosen HR', 's/mi'], beats: ['Heartbeats per distance', 'beats/mi'], efficiency: ['Efficiency factor', 'yd/min/bpm'],
  drift: ['Cardiac drift', '%'], volume: ['Strength volume', 'kg'], sets: ['Strength sets', 'sets'], reps: ['Repetitions', 'reps'],
}
const groups = { run: 'Running', trail: 'Trail', road: 'Road', treadmill: 'Treadmill', bike: 'Cycling', swim: 'Swimming', walk: 'Walking', strength: 'Strength' }
const details = {
  sessions: ['workouts', 'count'], duration: ['duration', 'min'], miles: ['distance', 'mi'], elevation: ['ascent', 'm'],
  longest: ['longest workout', 'min'], energy: ['active energy', 'kcal'], avg_hr: ['mean HR', 'bpm'], max_hr: ['peak HR', 'bpm'],
  rpe: ['mean RPE', '/10'], power: ['mean power', 'W'], peak20: ['20-minute peak power', 'W'], cadence: ['mean cadence', '/min'],
  pace: ['mean pace', 's/mi'], speed: ['mean speed', 'm/s'],
  stride: ['mean stride length', 'cm'], ground: ['mean ground contact', 'ms'], osc: ['mean vertical oscillation', 'cm'],
  ratio: ['mean vertical ratio', '%'], balance: ['ground time on the left foot', '%'], temp: ['mean temperature', '°C'],
}
const footOnly = ['stride', 'ground', 'osc', 'ratio', 'balance']
export const catalogue = Object.entries(signals).map(([id, [label, unit]]) => ({ id, label, unit, group: 'Daily' }))
for (const [sport, name] of Object.entries(groups)) {
  for (const [k, [label, unit]] of Object.entries(details)) {
    if (sport === 'strength' && ['miles', 'elevation', 'pace', 'speed', 'power', 'cadence', 'peak20'].includes(k)) continue
    if (['swim', 'walk'].includes(sport) && ['power', 'peak20'].includes(k)) continue
    if (['swim', 'treadmill'].includes(sport) && k === 'elevation') continue
    if (footOnly.includes(k) && !['run', 'trail', 'road', 'treadmill'].includes(sport)) continue
    if (k === 'temp' && ['strength', 'swim', 'treadmill'].includes(sport)) continue
    catalogue.push({ id: `${sport}_${k}`, label: `${name} · ${label}`, unit, group: name })
  }
}
for (const days of [7, 28]) {
  for (const id of ['run_miles', 'run_duration', 'bike_miles', 'training', 'load', 'walk_miles', 'volume', 'steps', 'count']) {
    const base = catalogue.find(m => m.id === id)
    catalogue.push({ ...base, id: `${id}_${days}`, group: 'Rolling totals', label: `${days}d · ${base.label}`, base: id, days })
  }
}

function sportMetric(list, k) {
  const sum = name => list.some(i => i[name] != null) ? list.reduce((n, i) => n + (i[name] || 0), 0) : null
  const peak = name => list.some(i => i[name] != null) ? Math.max(...list.map(i => i[name] || 0)) : null
  switch (k) {
    case 'sessions': return list.length
    case 'duration': case 'elevation': return sum(k)
    case 'longest': return peak('duration')
    case 'max_hr': return peak('max_hr')
    case 'peak20': return peak('power20')
    case 'energy': return sum('kcal')
    case 'miles': return sum('distance') == null ? null : sum('distance') * 1000 / mile
    case 'speed': case 'pace': {
      const moving = list.filter(i => i.distance > 0)
      if (!moving.length) return null
      const speed = moving.reduce((n, i) => n + i.distance * 1000, 0) / moving.reduce((n, i) => n + 60 * i.duration, 0)
      return k === 'speed' ? speed : mile / speed
    }
    default: {
      const read = footOnly.includes(k) || k === 'temp' ? i => formValues(i)[k] : i => i[k === 'rpe' ? 'effort' : k]
      const measured = list.filter(i => read(i) != null)
      return measured.length ? measured.reduce((n, i) => n + i.duration * read(i), 0) / measured.reduce((n, i) => n + i.duration, 0) : null
    }
  }
}

export function customSeries(db, pm, report, cfg, end, ids) {
  const dates = new Map()
  const row = day => {
    if (!dates.has(day)) dates.set(day, { day, t: dayNumber(day), sessions: [], runs: [] })
    return dates.get(day)
  }
  for (const d of [...db.days, ...(db.lifestyle || [])]) {
    if (d.day > end) continue
    const { load, ...fields } = d
    Object.assign(row(d.day), fields)
  }
  for (const d of pm.rows) if (pm.counted) Object.assign(row(d.day), d)
  for (const a of db.items) if (a.kind === 'activity' && a.day <= end) row(a.day).sessions.push(a)
  for (const a of report.used) row(a.day).runs.push(a)
  const periods = [...dates.values()].sort((a, b) => a.t - b.t)
  const known = new Map(catalogue.map(m => [m.id, m]))
  function daily(d, id) {
    if (id === 'count') return d.sessions.length
    if (id === 'drift') return median(d.runs.map(a => a.drift))
    if (['fixed', 'beats', 'efficiency'].includes(id)) return median(d.runs.map(a =>
      metricValue(a.gap, a.hr, { ...cfg, metric: id === 'fixed' ? 'pace' : id })))
    if (['volume', 'sets', 'reps'].includes(id)) {
      const lifts = d.sessions.flatMap(i => i.blocks || []).filter(b => b.sets)
      return lifts.length ? lifts.reduce((n, b) => n + b.sets * (id === 'sets' ? 1 : b.reps) * (id === 'volume' ? b.kg : 1), 0) : null
    }
    if (Object.hasOwn(signals, id)) return d[id] ?? null
    const [sport, ...rest] = id.split('_')
    const list = d.sessions.filter(a => Object.hasOwn(typeNames, sport)
      ? discipline(a) === 'run' && terrain(a) === sport : discipline(a) === sport)
    return sportMetric(list, rest.join('_'))
  }
  return ids.filter(id => known.has(id)).map(id => {
    const metric = known.get(id)
    const points = periods.map(d => ({ t: d.t, value: daily(d, metric.base || id) }))
    if (!metric.days) return { ...metric, points }
    let j = 0, total = 0, n = 0
    return { ...metric, points: points.map(p => {
      if (p.value != null) { total += p.value; n++ }
      while (points[j].t <= p.t - metric.days) {
        if (points[j].value != null) { total -= points[j].value; n-- }
        j++
      }
      return { t: p.t, value: n ? total : null }
    }) }
  })
}
