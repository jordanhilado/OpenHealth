import assert from 'node:assert/strict'
import test from 'node:test'
import { mile, defaults, dayNumber, isoDay, monday, metricValue, metricText, runningReport, regression,
  rolling, performanceHistory, catalogue, customSeries, seasons, annotations, formReport, formRating,
  formValues } from '../openhealth/static/fitness.js'
import { scatterPlot, mileagePlot, seasonPlot, loadPlot, customPlot, formPlot } from '../openhealth/static/plots.js'

const start = dayNumber('2025-04-01')
const session = (offset, overrides = {}) => ({ day: isoDay(start + offset), kind: 'activity', sport: 'Running',
  title: 'Steady run', duration: 60, distance: 10, raw_mps: 3, gap_mps: 3.2, steady_hr: 150, avg_hr: 150,
  steady: true, outlier: false, steady_min: 55, ...overrides })
const report = (items, options = {}) => runningReport({ items }, { ...defaults, ...options }, '2026-11-30')

test('fixed-HR pace and 90-day medians use eligible runs, not a count of the last 90 samples', () => {
  const rows = [...Array.from({ length: 21 }, (_, i) => session(i * 4, { gap_mps: mile / 609 })),
    session(90, { gap_mps: 3.1 }), ...Array.from({ length: 40 }, (_, i) => session(300 + i * 2, { gap_mps: mile / 501 }))]
  const { summary, monthly } = report(rows)
  assert.deepEqual([summary.start.n, summary.now.n], [21, 40])
  assert.equal(metricText(summary.start.value, 'pace'), '10:09 /mi')
  assert.equal(metricText(summary.now.value, 'pace'), '8:21 /mi')
  assert.equal(Math.round(summary.change), -108)
  assert.equal(Math.round(summary.speed), 22)
  assert.ok(monthly[0].month > monthly.at(-1).month)
  assert.equal(metricValue(3, 86, defaults), null)
  assert.ok(metricValue(3, 155, { ...defaults, target: 165 }) < metricValue(3, 155, defaults))
  assert.equal(metricValue(3, 150, { ...defaults, metric: 'beats' }), 150 * (mile / 3) / 60)
  assert.equal(metricValue(3, 150, { ...defaults, metric: 'efficiency' }), 3 * 1.09361 * 60 / 150)
})

test('exclusions never affect total mileage; treadmill dots and trend membership are independent', () => {
  const rows = [session(0), session(1, { steady: false }), session(2, { outlier: true }),
    session(3, { run_type: 'treadmill' }), session(4, { steady_hr: undefined, avg_hr: undefined })]
  const a = report(rows)
  assert.deepEqual([a.visible.length, a.used.length, a.noData], [2, 1, 1])
  assert.equal(a.visible[1].gap, a.visible[1].raw)
  assert.equal(a.weeks[0].t, dayNumber('2025-03-31'))
  assert.ok(Math.abs(a.weeks[0].value - 50000 / mile) < 1e-9)
  const b = report(rows, { include_treadmill: true, show_excluded: true })
  assert.deepEqual([b.visible.length, b.used.length, b.outdoor.length], [4, 2, 1])
  assert.equal(monday(dayNumber('2025-04-06')), a.weeks[0].t)
})

test('adaptive windows widen a week per side and preserve long gaps and the latest point', () => {
  const points = [0, 7, 14, 35, 260, 267, 274, 281].map((t, i) => ({ t, value: i }))
  const trend = rolling(points)
  assert.equal(trend[0].radius, 35)
  assert.equal(trend[0].value, 1.5)
  assert.equal(trend[2].radius, 21)
  assert.equal(trend.find(p => p.t === 140).value, null)
  assert.equal(trend.at(-1).t, 281)
  assert.equal(trend.at(-1).wide, false)
  assert.equal(rolling(points.slice(0, 3)).at(-1).value, null)
  assert.equal(rolling(points.slice(0, 3), 28, 63, 3).at(-1).value, 1)
})

test('season fits use only outdoor data with at least eight efforts and restrict the line to central speeds', () => {
  const rows = Array.from({ length: 10 }, (_, i) => ({ gap: 3 + i / 10, hr: 100 + 20 * (3 + i / 10) }))
  assert.equal(regression(rows.slice(0, 7)), null)
  const line = regression(rows)
  assert.ok(Math.abs(line.intercept - 100) < 1e-8 && Math.abs(line.slope - 20) < 1e-8)
  assert.ok(Math.abs(line.low - 3.09) < 1e-10)
  assert.ok(Math.abs(line.high - 3.81) < 1e-10)
  const runs = rows.map(({ gap, hr }, i) => session(i, { gap_mps: gap, steady_hr: hr }))
  assert.equal(report([...runs, session(11, { run_type: 'treadmill' })], { include_treadmill: true }).periods[0].runs.length, 10)
})

test('seasons are the four half-years ending with the report date, and only saved events are annotated', () => {
  assert.deepEqual(seasons('2026-12-17').map(s => s.slice(0, 3)), [['Jan–Jun 2025', '2025-01-01', '2025-06-30'],
    ['Jul–Dec 2025', '2025-07-01', '2025-12-31'], ['Jan–Jun 2026', '2026-01-01', '2026-06-30'], ['Jul–Dec 2026', '2026-07-01', '2026-12-31']])
  assert.deepEqual(seasons('2027-03-02').map(s => s[0]), ['Jul–Dec 2025', 'Jan–Jun 2026', 'Jul–Dec 2026', 'Jan–Jun 2027'])
  const late = report([session(0), session(600)], {})
  assert.deepEqual(late.periods.map(p => p.runs.length), [1, 0, 0, 1])
  assert.equal(report([session(-400)]).all.length, 1)
  assert.deepEqual(annotations({ items: [] }, '2026-12-17'), [])
  const events = annotations({ items: [{ kind: 'event', day: '2026-07-26', title: 'City marathon', category: 'Race' }] }, '2026-12-17')
  assert.deepEqual(events.map(e => e.title), ['City marathon'])
})

test('drift uses separate eligibility, 120-day windows and strictly below five percent', () => {
  const r = report([session(0, { drift_pct: 1 }), session(119, { drift_pct: 5 }), session(125, { drift_pct: 60, steady_min: 54 }),
    session(250, { drift_pct: 2, race: true }), session(251, { drift_pct: 3, drift_steady: false })])
  assert.equal(r.long.length, 3)
  assert.equal(r.driftStats.start.value, 3)
  assert.equal(r.driftStats.start.lowDrift, .5)
  assert.equal(r.driftStats.now.value, 2)
  assert.equal(r.long.at(-1).race, true)
})

test('load uses full history, aggregates double days and decays through rest with prior-day form', () => {
  const data = { items: [session(0, { effort: 7 }), session(0, { effort: 7 }), session(1, { effort: null })] }
  const p = performanceHistory(data, { ...defaults, model: 'rpe', ctl: 40, atl: 10 }, isoDay(start + 2))
  assert.equal(p.skipped, 1)
  assert.deepEqual(p.rows.map(d => d.load), [200, 0, 0])
  assert.equal(p.rows[0].tsb, 0)
  assert.equal(p.rows[1].tsb, -15)
  assert.ok(Math.abs(p.latest.ctl - 5 * (39 / 40) ** 2) < 1e-10)
  assert.ok(Math.abs(p.latest.atl - 20 * .9 ** 2) < 1e-10)
  const threshold = session(1, { avg_hr: 170, gap_mps: mile / 480 })
  for (const model of ['pace', 'hr']) {
    assert.equal(performanceHistory({ items: [threshold] }, { ...defaults, model }, threshold.day).latest.load, 100)
  }
})

test('single-effort eFTP is sport-specific, expires after 90 days and supports an override', () => {
  const data = { items: [session(0, { power: 190, power20: 200 }), session(0, { sport: 'Cycling', power20: 300, power: 285 }),
    session(90, { power: 190 })] }
  const pm = performanceHistory(data, { ...defaults, model: 'power' }, isoDay(start + 90))
  assert.equal(pm.rows[0].load, 200)
  assert.equal(pm.rows[89].run_eftp, 190)
  assert.equal(pm.rows[89].bike_eftp, 285)
  assert.equal(pm.latest.run_eftp, undefined)
  assert.equal(pm.skipped, 1)
  const manual = performanceHistory(data, { ...defaults, model: 'power', run_ftp: 190, discipline: 'run' }, isoDay(start + 90))
  assert.equal(manual.latest.load, 100)
})

test('SVG scales stay finite, outliers are pinned, and custom metrics use shared dates', () => {
  const data = { items: Array.from({ length: 120 }, (_, i) => session(i, {
    gap_mps: i === 99 ? .1 : 3 + i / 500, drift_pct: i === 0 ? 42 : i % 7,
  })), days: [{ day: isoDay(start), hrv: 64 }] }
  const r = report(data.items)
  const pm = performanceHistory(data, defaults, isoDay(start + 120))
  assert.ok(new Set(catalogue.map(m => m.id)).size > 140)
  const metrics = customSeries(data, pm, r, defaults, isoDay(start + 120), ['run_miles_7', 'hrv', 'tsb'])
  assert.ok(Math.abs(metrics[0].points[8].value - 70000 / mile) < 1e-7)
  assert.equal(metrics[1].points[1].value, null)
  for (const width of [290, 1000]) {
    const fitness = scatterPlot(r, defaults, width), drift = scatterPlot(r, defaults, width, true)
    assert.equal(fitness.hits[99].y, fitness.h - 31)
    assert.equal(drift.hits[0].y, 28)
    const miles = mileagePlot(r, defaults, width)
    assert.equal(miles.hits.length, r.weeks.length)
    for (const plot of [fitness, drift, miles, seasonPlot(r.periods, defaults, width),
      loadPlot(pm.rows, [], width), customPlot(metrics, width)]) {
      assert.doesNotMatch(plot.svg, /NaN|Infinity|undefined/)
      assert.ok(plot.hits.length > 0)
    }
  }
})

test('running form reads each run, rates it and follows pace', () => {
  const end = isoDay(start + 200)
  // Twelve wrist-only runs, then twelve with a pod at the waist; faster runs spend less time on the ground.
  const items = Array.from({ length: 24 }, (_, i) => session(i * 8, { distance: 9 + i % 3 * 2, cadence: 170,
    stats: { ground_contact: 250 - i % 3 * 20, vertical_oscillation: 90, vertical_ratio: 7.5,
      ...(i >= 12 ? { balance: 50.9 - i % 2 * .6, step_length: 1200 } : {}) } }))
  items.push(session(190, { stats: undefined, cadence: undefined }), { ...session(192), sport: 'Cycling', cadence: 85 })
  const ground = formReport({ items }, end, 'ground', 0), balance = formReport({ items }, end, 'balance', 60)
  assert.deepEqual([ground.runs.length, ground.rows.length, ground.counts.balance, ground.counts.cadence], [25, 24, 12, 24])
  assert.deepEqual([ground.recent.n, ground.recent.value, ground.before.n], [2, 220, 11])
  assert.deepEqual(ground.thirds.map(t => [t.n, t.values.ground]), [[8, 250], [8, 230], [8, 210]])
  assert.deepEqual([balance.shown.length, balance.rows.length], [7, 6])  // the last 60 days, one run without a reading
  // Stride comes from the recording, or from speed and cadence: 9 km in an hour at 170 steps a minute.
  assert.equal(formValues(items[12]).stride, 120)
  assert.ok(Math.abs(formValues(items[0]).stride - 9000 / 60 / 170 * 100) < 1e-9)
  assert.deepEqual([209.4, 209.6, 245, 301].map(v => formRating('ground', v)), ['Excellent', 'Very good', 'Good', 'Poor'])
  assert.deepEqual([50.5, 49.2, 51.6, null].map(v => formRating('balance', v)),
    ['Balanced', 'Slightly more on the right', 'Far more on the left', null])
  assert.equal(formRating('cadence', 170), null)
  for (const report of [ground, balance]) {
    const plot = formPlot(report, { text: v => String(Math.round(v)), band: report === balance ? [49.5, 50.5] : null }, 600)
    assert.equal(plot.hits.length, report.rows.length)
    assert.ok(!/NaN|Infinity/.test(plot.svg))
  }
  const pm = performanceHistory({ items }, defaults, end)
  const [contact, share, ride] = customSeries({ items, days: [] }, pm, report(items), defaults, end, ['run_ground', 'run_balance', 'bike_ground'])
  assert.equal(contact.points[0].value, 250)
  assert.equal(share.points[0].value, null)
  assert.equal(ride, undefined)
})
