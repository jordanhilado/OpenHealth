import { dayNumber, discipline, median, quantile } from './fitness.js'

export const races = [[5, '5K'], [10, '10K'], [21.0975, 'Half marathon'], [42.195, 'Marathon']]
const clip = (value, low, high) => Math.min(high, Math.max(low, value))
const mean = values => values.reduce((sum, v) => sum + v, 0) / values.length
const plausible = (km, seconds) => km > 0 && seconds / km >= 120 && seconds / km <= 1200
const timeAt = (r, km, exponent) => r.seconds * (km / r.km) ** exponent

export function clock(seconds) {
  if (!Number.isFinite(seconds)) return '—'
  const t = Math.round(seconds)
  const pad = n => String(n).padStart(2, '0')
  return `${t >= 3600 ? `${Math.floor(t / 3600)}:` : ''}${pad(Math.floor(t / 60) % 60)}:${pad(t % 60)}`
}

export function parseClock(value) {
  if (!value?.trim()) return null
  const parts = value.trim().split(':')
  if (![2, 3].includes(parts.length) || !/^\d{1,3}$/.test(parts[0]) || parts.slice(1).some(p => !/^[0-5]\d$/.test(p))) {
    throw new Error('Enter MM:SS or H:MM:SS, for example 22:45 or 1:38:12.')
  }
  return parts.reduce((n, p) => n * 60 + Number(p), 0)
}

function evidence(db, end) {
  const items = db.items.filter(i => i.day <= end)
  const runs = items.filter(i => i.kind === 'activity' && discipline(i) === 'run' && i.distance > 0)
    .map(i => ({ ...i, t: dayNumber(i.day), km: i.distance, seconds: i.elapsed_seconds || i.duration * 60,
      indoor: i.run_type === 'treadmill' || /treadmill|indoor run|virtualrun/i.test(i.sport),
      trail: i.run_type === 'trail' || /trail/i.test(i.sport) }))
    .sort((a, b) => a.t - b.t || b.km - a.km)
  const stated = items.filter(i => i.kind === 'race_result').map(i => ({ ...i, km: i.distance, t: dayNumber(i.day) }))
  const marked = new Set(items.filter(i => i.kind === 'event' && i.category === 'Race').map(i => i.day))
  const results = [...stated]
  for (const r of runs) {
    if (r.indoor || r.trail || r.estimated_duration || r.outlier || !plausible(r.km, r.seconds) || r.km < 1.5 || r.km > 45) continue
    if (results.some(a => a.day === r.day && Math.abs(a.km / r.km - 1) < .05)) continue
    const standard = races.find(([km]) => Math.abs(km / r.km - 1) <= .025)
    if (r.race || (standard && marked.has(r.day) && !results.some(a => a.day === r.day))) {
      results.push({ ...r, km: standard?.[0] || r.km, inferred: true })
    }
  }
  return { runs, results: results.sort((a, b) => a.t - b.t), days: db.days.filter(d => d.day <= end).map(d => ({ ...d, t: dayNumber(d.day) })) }
}

// Learn fatigue only from races close enough in time to reflect roughly the same fitness.
function fatigueExponent(results) {
  const slopes = []
  for (let i = 0; i < results.length; i++) {
    for (const b of results.slice(i + 1)) {
      const a = results[i]
      if (b.t - a.t > 120) break
      if (Math.abs(Math.log(b.km / a.km)) < Math.log(1.4) || b.t === a.t) continue
      const slope = Math.log(b.seconds / a.seconds) / Math.log(b.km / a.km)
      if (slope >= .99 && slope <= 1.25) slopes.push(slope)
    }
  }
  const weight = Math.min(8, slopes.length)
  return weight ? clip((1.07 * 3 + median(slopes) * weight) / (3 + weight), 1.02, 1.17) : 1.07
}

function criticalSpeed(runs) {
  const best = new Map()
  for (const r of runs) {
    if (r.indoor || r.trail || r.outlier) continue
    for (const [metres, sec] of Object.entries(r.best_efforts || {})) {
      const m = Number(metres)
      if (m >= 400 && m <= 5000 && m / sec >= 1.5 && m / sec <= 9 && m <= r.km * 1050) {
        best.set(m, Math.min(best.get(m) ?? Infinity, sec))
      }
    }
  }
  const points = [...best].sort(([a], [b]) => a - b)
  if (points.length < 3 || points[0][0] > 1000 || points.at(-1)[0] < 3000) return null
  const x = mean(points.map(p => p[1])), y = mean(points.map(p => p[0]))
  const sum = f => points.reduce((v, [d, t]) => v + f(d, t), 0)
  const speed = sum((d, t) => (t - x) * (d - y)) / sum((_, t) => (t - x) ** 2)
  const reserve = y - speed * x
  const r2 = 1 - sum((d, t) => (d - speed * t - reserve) ** 2) / sum(d => (d - y) ** 2)
  if (!(speed >= 1.5 && speed <= 7 && reserve >= 15 && reserve <= 500 && r2 >= .99)) return null
  return { speed, reserve, count: points.length }
}

function aerobicIndex(runs, t) {
  const eligible = runs.filter(r => !r.indoor && !r.outlier && r.steady && r.t > t - 42 && r.t <= t &&
    r.steady_hr >= 120 && r.steady_hr <= 175 && r.gap_mps > 0)
  return eligible.length >= 4 ? median(eligible.map(r => r.gap_mps * 64 / (r.steady_hr - 86))) : null
}

function fitnessIndicators(runs, days, t) {
  const vo2 = days.filter(d => d.t > t - 42 && d.t <= t && d.vo2 > 0).map(d => d.vo2)
  const power = runs.filter(r => r.t > t - 42 && r.t <= t && !r.outlier && r.power20 > 0).map(r => r.power20)
  return [aerobicIndex(runs, t), vo2.length >= 3 ? median(vo2) : null,
    power.length >= 3 ? quantile(power, .85) : null]
}

function estimate(history, t, cfg, errors) {
  const racesToDate = history.results.filter(a => a.t <= t && a.t > t - 365 && plausible(a.km, a.seconds))
  const past = history.runs.filter(r => r.t <= t && r.t > t - 410)
  const recent = past.filter(r => r.t > t - 120 && !r.outlier && !r.estimated_duration && plausible(r.km, r.seconds))
  const weeks = past.filter(r => r.t > t - 56)
  const weekly = weeks.reduce((n, r) => n + r.km, 0) / 8
  const longest = Math.max(0, ...weeks.map(r => r.km))
  const observed = past.length > 0 && past[0].t <= t - 28 && weeks.length >= 4
  const slope = fatigueExponent(racesToDate)
  const critical = criticalSpeed(recent)
  const drift = median(weeks.filter(r => r.steady && r.steady_min >= 55 && !r.race).map(r => r.drift_pct))
  const fitness = fitnessIndicators(past, history.days, t)
  const aerobic = fitness[0]
  const vitals = history.days.filter(d => d.t <= t && d.t > t - 7)
  const flags = []
  if (median(vitals.map(d => d.sleep)) != null && median(vitals.map(d => d.sleep)) < cfg.sleep_goal * .85) flags.push('Sleep is below your goal.')
  const hrv = vitals.filter(d => d.baseline?.hrv && d.hrv).map(d => d.hrv / d.baseline.hrv)
  if (hrv.length >= 3 && median(hrv) < .85) flags.push('HRV has been below your baseline.')
  if (vitals.some(d => d.t === t && d.recovery != null && d.recovery < 50)) flags.push('Recovery is low today.')
  if (drift != null && drift > 5) flags.push('Recent long runs show elevated cardiac drift.')
  const anchors = racesToDate.map(a => {
    const then = fitnessIndicators(past, history.days, a.t)
    const ratios = then.map((v, i) => v && fitness[i] ? Math.log(v / fitness[i]) : null).filter(Number.isFinite)
    const change = ratios.length ? clip(Math.exp(.5 * median(ratios)), .94, 1.06) : 1
    return { ...a, seconds: a.seconds * change, weight: (a.inferred ? 3 : 5) * 2 ** ((a.t - t) / 90) }
  })
  // Keep at most one effort per outing so a single track cannot dominate every distance.
  const training = recent.filter(r => !racesToDate.some(a => a.day === r.day))
  let previousPace = 0
  const predictions = races.map(([km, name]) => {
    const estimates = []
    const project = (a, weight) => {
      const ratio = Math.abs(Math.log(a.km / km))
      const seconds = timeAt(a, km, slope)
      if (plausible(km, seconds)) estimates.push({ seconds, weight: weight / (1 + ratio * ratio), km: a.km })
    }
    for (const a of anchors) project(a, a.weight)
    const efforts = []
    for (const a of training) {
      const choices = a.trail || a.indoor ? [] : Object.entries(a.best_efforts || {}).map(([m, seconds]) => ({ km: Number(m) / 1000, seconds }))
      const terrainFactor = a.trail && a.raw_mps && a.gap_mps ? clip(a.raw_mps / a.gap_mps, .85, 1.15) : 1
      choices.push({ km: a.km, seconds: a.seconds * terrainFactor })
      const usable = choices.filter(v => v.km >= 1.5 && v.km <= a.km * 1.05 && plausible(v.km, v.seconds))
      if (!usable.length) continue
      const scored = usable.map(v => ({ ...v, cost: timeAt(v, km, slope) * (1 + .024 * Math.abs(Math.log(v.km / km))) }))
      const fastest = scored.sort((x, y) => x.cost - y.cost)[0]
      const hard = a.effort >= 8 || a.avg_hr >= cfg.threshold_hr * .97 || (a.km >= 5 && fastest.km < a.km * .9)
      const quality = a.indoor || a.trail ? .35 : 1
      efforts.push({ ...fastest, hard, quality, t: a.t, cost: fastest.cost * (1 + (t - a.t) / 2400) / quality ** .08 })
    }
    const best = efforts.sort((a, b) => a.cost - b.cost).slice(0, 3)
    const freshRace = anchors.some(a => t - a.t <= 120)
    const trainingWeight = freshRace ? .28 : 1
    for (const b of best) project(b, trainingWeight * b.quality * (b.hard ? 1 : .35) * 2 ** ((b.t - t) / 90))
    if (critical) project({ km: (critical.speed * 1800 + critical.reserve) / 1000, seconds: 1800 }, trainingWeight)
    if (aerobic) {
      const threshold = aerobic * clip((cfg.threshold_hr - 86) / 64, 1, 1.23)
      project({ km: threshold * 3.6, seconds: 3600 }, .38 * trainingWeight)
    }
    if (!estimates.length) return { km, name }
    const total = estimates.reduce((n, a) => n + a.weight, 0)
    let cumulative = 0
    const centre = estimates.sort((a, b) => a.seconds - b.seconds).find(a => (cumulative += a.weight) >= total / 2).seconds
    const weighted = fn => estimates.reduce((sum, a) => sum + fn(a) * a.weight, 0) / total
    const logTime = weighted(a => Math.log(clip(a.seconds, centre * .93, centre * 1.07)))
    const extrapolation = weighted(a => clip(Math.log(km / a.km) / Math.log(2), 0, 1))
    const distanceWeight = km < 20 ? 0 : km < 40 ? .32 : 1
    const volumeGap = observed ? clip(1 - weekly / (km * 1.5), 0, 1) : .45
    const longGap = observed ? clip(1 - longest / (km * .75), 0, 1) : .45
    const durability = 1 + distanceWeight * extrapolation *
      (.065 * volumeGap + .045 * longGap + .025 * clip(((drift ?? 5) - 5) / 10, 0, 1))
    const raw = Math.exp(logTime) * durability
    const residuals = errors.filter(e => e.km === km && e.t > t - 730).slice(-8)
    const bias = residuals.length >= 2 ? clip(median(residuals.map(r => Math.log(r.actual / r.raw))), -.07, .07) * residuals.length / (residuals.length + 3) : 0
    const seconds = Math.round(Math.max(previousPace * km, raw * Math.exp(bias)))
    previousPace = seconds / km
    const near = anchors.some(a => t - a.t <= 90 && Math.abs(Math.log(km / a.km)) < .25)
    const support = near ? 'Recent race' : freshRace ? 'Race-based' : critical || best.some(a => a.hard) ? 'Workout-based' : anchors.length ? 'Older race' : 'Training only'
    const spread = weighted(a => Math.abs(Math.log(a.seconds / centre)))
    const prior = quantile(residuals.map(e => Math.abs(e.actual / e.seconds - 1)), .8)
    const width = clip(Math.max(prior ?? 0, spread, near ? .025 : freshRace ? .045 : .09) +
      distanceWeight * extrapolation * .035 + Math.min(.03, .01 * flags.length), .025, .35)
    return { km, name, seconds, raw, support, low: Math.round(seconds * (1 - width)), high: Math.round(seconds * (1 + width)),
      calibration: residuals.length, adjustment: Math.exp(bias) - 1, durability: durability - 1 }
  })
  return { predictions, slope, weekly, longest, observed, critical, drift, aerobic, vo2: fitness[1], power: fitness[2], flags, runCount: recent.length,
    raceCount: anchors.length, weeks: weeks.length }
}

export function raceForecast(db, day) {
  const end = day < db.today ? day : db.today
  const history = evidence(db, end), errors = []
  const cfg = { sleep_goal: db.profile.sleep_goal, threshold_hr: db.profile.runner?.threshold_hr ?? 170 }
  // Walk forward: no race, other workout, or correction from race day or the future can enter its forecast.
  for (const result of history.results) {
    if (!races.some(([km]) => result.km === km)) continue
    const prior = estimate(history, result.t - 1, cfg, errors.filter(r => r.t < result.t)).predictions.find(p => p.km === result.km)
    if (prior?.seconds) errors.push({ ...prior, actual: result.seconds, day: result.day, t: result.t,
      coros: result.coros, strava: result.strava, inferred: result.inferred })
  }
  return { ...estimate(history, dayNumber(end), cfg, errors), end, results: history.results, errors }
}

export function raceComparison(errors, provider) {
  const data = errors.filter(e => Number.isFinite(e[provider]) && e.actual > 0)
  const error = key => median(data.map(e => Math.abs(e[key] / e.actual - 1) * 100))
  return { count: data.length, openhealth: error('seconds'), provider: error(provider) }
}
