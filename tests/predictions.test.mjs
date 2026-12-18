import test from 'node:test'
import assert from 'node:assert/strict'
import { raceForecast, raceComparison, clock, parseClock } from '../openhealth/static/predictions.js'
import { historyStats, rangeStart } from '../openhealth/static/overview.js'
import { shift } from '../openhealth/static/ui.js'

const today = '2026-04-30'
const result = (n, distance, seconds, attrs = {}) => ({ day: shift(today, -n), kind: 'race_result', distance, seconds, ...attrs })
const run = (n, km, attrs = {}) => ({ day: shift(today, -n), kind: 'activity', sport: 'Running', distance: km, duration: 6 * km, ...attrs })
const forecast = (items, days = [], end = today) => raceForecast({ today, items, days, profile: { sleep_goal: 480 } }, end)

test('no time predictions from non-running data or stale and inferred durations alone', () => {
  const p = forecast([run(1, 1), run(140, 5), run(1, 10, { sport: 'Cycling' }), run(1, 12, { estimated_duration: true })],
    [{ day: today, steps: 16000, vo2: 55 }])
  assert.ok(p.predictions.every(r => r.seconds == null))
})

test('an official result anchors all four distances and supersedes the matched GPS activity', () => {
  const p = forecast([result(3, 5, 1200), run(3, 5.08, { race: true, duration: 21 })])
  assert.equal(p.raceCount, 1)
  assert.deepEqual(p.predictions.map(a => a.km), [5, 10, 21.0975, 42.195])
  assert.equal(p.predictions[0].seconds, 1200)
  assert.equal(p.predictions[1].seconds, Math.round(1200 * 2 ** 1.07))
  assert.ok(p.predictions[3].seconds > 1200 * (42.195 / 5) ** 1.07)
  assert.ok(p.predictions.every(a => a.low < a.seconds && a.seconds < a.high))
  const elapsed = forecast([run(3, 5, { race: true, elapsed_seconds: 1400, duration: 20 })])
  assert.equal(elapsed.predictions[0].seconds, 1400)
  assert.equal(parseClock(clock(3679)), 3679)
  assert.equal(parseClock('20:00'), 1200)
  assert.throws(() => parseClock('2:93:00'))
})

test('continuous efforts contribute critical speed, but only where the distance-time fit is plausible', () => {
  const best_efforts = { 400: 75, 800: 175, 1000: 225, 3000: 725, 5000: 1225 }
  const p = forecast([run(4, 10, { best_efforts })])
  assert.equal(p.critical.speed, 4)
  assert.equal(p.critical.reserve, 100)
  assert.ok(p.predictions[0].seconds < forecast([run(4, 10)]).predictions[0].seconds)
  assert.equal(forecast([run(4, 10, { best_efforts: { 400: 85, 800: 195 } })]).critical, null)
})

test('distance-specific endurance adjustment responds to long runs, volume and drift', () => {
  const train = km => forecast([result(28, 5, 1200), ...Array.from({ length: 28 },
    (_, i) => run(2 * i + 1, km, { steady: true, drift_pct: 3, steady_min: 6 * km - 5 }))])
  const short = train(6), long = train(18)
  assert.ok(short.predictions[3].seconds > long.predictions[3].seconds)
  assert.equal(short.predictions[0].durability, 0)
  const worn = forecast([result(3, 5, 1200)], [{ day: today, recovery: 15, sleep: 300 }])
  assert.equal(worn.predictions[0].seconds, 1200)
  assert.ok(worn.predictions[0].high > forecast([result(3, 5, 1200)]).predictions[0].high)
})

test('walk-forward errors never use race-day data, future results or vendor estimates for fitting', () => {
  const history = [result(120, 5, 1320), result(90, 10, 2775), result(60, 5, 1340), result(30, 5, 1280)]
  const expected = forecast(history, [], shift(today, -1)).predictions[0]
  const p = forecast([...history, result(0, 5, 1190, { coros: 1250, strava: 1210 }),
    run(0, 5, { duration: 16, race: true }), result(-5, 5, 1010)])
  assert.equal(p.errors.at(-1).seconds, expected.seconds)
  assert.equal(p.errors.at(-1).calibration, 2)
  const cmp = raceComparison(p.errors, 'strava')
  assert.equal(cmp.count, 1)
  assert.ok(Math.abs(cmp.provider - 100 * 20 / 1190) < 1e-9)
  assert.equal(p.predictions[0].seconds, forecast([...history, result(0, 5, 1190)]).predictions[0].seconds)
  assert.deepEqual(forecast(history, [], shift(today, -61)).predictions, forecast(history.slice(0, 2), [], shift(today, -61)).predictions)
})

test('rolling periods include the end date, account for leap years, and exclude absent days from averages', () => {
  assert.equal(rangeStart('2024-02-29', 'day'), '2024-02-29')
  assert.equal(rangeStart('2024-03-01', 'week'), '2024-02-24')
  assert.equal(rangeStart('2024-03-31', 'month'), '2024-03-01')
  assert.equal(rangeStart('2024-02-29', 'year'), '2023-03-01')
  assert.equal(rangeStart(today, 'all', '2021-09-02'), '2021-09-02')
  assert.deepEqual(historyStats([{ steps: 0 }, {}, { steps: 8400 }], 'steps'),
    { total: 8400, count: 2, avg: 4200, min: 0, max: 8400 })
  assert.equal(historyStats([{}], 'steps').total, null)
})
