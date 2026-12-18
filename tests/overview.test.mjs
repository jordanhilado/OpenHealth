import assert from 'node:assert/strict'
import test from 'node:test'
import { s, dateSpan } from '../openhealth/static/ui.js'
import { overview, delta } from '../openhealth/static/overview.js'
import { gettingStarted } from '../openhealth/static/data.js'

test('Greeting distinguishes generated text from local readings and keeps Ask Coach tied to the selected day', () => {
  s.day = '2026-04-09'
  s.db = {
    today: s.day, items: [], movement: [], demo: false, sources: { Manual: {} }, capabilities: { ai: true },
    profile: { name: 'Alex', timezone: 'UTC', sleep_goal: 480, step_goal: 10000, kcal_goal: 1000 },
    days: [{ day: s.day, sleep: 462, hrv: 60, recovery: 82, steps: 7100, sources: {}, baseline: { hrv: 50 } }],
    overview: { summaries: {} },
  }
  const local = overview()
  assert.match(local, /82%.*7h 42m.*20% above.*7,100 steps/)
  assert.doesNotMatch(local, /summary-credit/)
  s.db.overview.summaries[s.day] = { text: 'First. Second. Third. <img src=x>', generated: '2026-04-09T10:30:00Z' }
  const generated = overview()
  assert.match(generated, /<blockquote.*AI overview.*First\. Second\. Third\. &lt;img src=x&gt;/s)
  assert.match(generated, /data-action="coach-attach" data-value="day:2026-04-09"/)
  s.day = '2026-04-07'
  assert.match(overview(), /No readings on this date/)
  assert.doesNotMatch(overview(), /summary-credit|data-action="overview-ai"/)
})

test('Overview chooses an eligible step week, falls back to an earlier panel and never borrows future results', () => {
  s.db = {
    today: '2026-04-09', days: [], items: [], movement: [],
    profile: { name: 'Test', timezone: 'UTC', sleep_goal: 480, step_goal: 9000, kcal_goal: 1000 },
  }
  s.day = s.db.today
  const ageCard = () => {
    const html = overview()
    assert.match(html, /<a class="blue" href="#records\/age"[^>]*>\s*<svg[^>]*>.*?<\/svg><span>Biological age<\/span>/s)
    return html.match(/href="#records\/age"[^>]+aria-label="([^"]+)"/)[1]
  }
  assert.match(ageCard(), /no data/)
  s.db.items = [{ kind: 'panel', day: '2026-04-10', pheno_age: 36 }, { kind: 'panel', day: '2026-04-03', pheno_age: 33.2 }]
  assert.match(ageCard(), /33.2 years. Labs/)
  s.db.movement = [{ day: '2026-04-08', movement_age: 31.4 }]
  assert.match(ageCard(), /31.4 years. Steps/)
  s.day = '2026-04-08'
  assert.match(ageCard(), /31.4 years. Steps/)
  s.day = '2026-04-05'
  assert.match(ageCard(), /33.2 years. Labs/)
  s.day = '2026-04-01'
  assert.match(ageCard(), /no data/)
})

test('Overview keeps three score rings and fills goal cards without capping the recorded totals', () => {
  s.day = '2026-04-09'
  s.db = {
    today: s.day, items: [], days: [{ day: s.day, baseline: {}, steps: 6750, kcal: 1200 }],
    profile: { name: 'Test', timezone: 'UTC', sleep_goal: 480, step_goal: 9000, kcal_goal: 800 },
  }
  const widths = html => [...html.matchAll(/--progress:([\d.]+)%/g)].map(m => Number(m[1]))
  const html = overview()
  assert.deepEqual([...html.matchAll(/class="ring-name">([^<]+)/g)].map(m => m[1]), ['Strain', 'Recovery', 'Sleep'])
  assert.deepEqual(widths(html), [75, 100])
  assert.match(html, /data-action="metric-info" data-value="steps" aria-label="Steps: 75%\. 6,750 \/ 9,000\."/)
  assert.match(html, /data-action="metric-info" data-value="kcal" aria-label="Calories: 100%\. 1,200 \/ 800 kcal\."/)

  s.db.days = [{ day: s.day, baseline: {}, steps: 0 }]
  const empty = overview()
  assert.deepEqual(widths(empty), [0, 0])
  assert.match(empty, /aria-label="Steps: 0%\. 0 \/ 9,000\."/)
  assert.match(empty, /aria-label="Calories: no data\."/)
})

test('Line charts bridge missing days with a dashed gap instead of breaking the trend', async () => {
  const { chart } = await import('../openhealth/static/overview.js')
  const days = ['2026-09-26', '2026-09-27', '2026-09-28', '2026-09-29', '2026-09-30', '2026-10-01', '2026-10-02']
  const rhr = [47, null, null, 46, null, 54, 48]
  const html = chart(days.map((day, i) => ({ day, rhr: rhr[i] })), 'rhr')
  assert.equal((html.match(/class="chart-gap"/g) || []).length, 2)
  assert.equal((html.match(/class="chart-line"/g) || []).length, 1)
  assert.equal((html.match(/<circle /g) || []).length, 2)
  assert.equal((html.match(/fill="url\(#/g) || []).length, 1)
  assert.equal((html.match(/class="point /g) || []).length, 4)
  assert.doesNotMatch(chart(days.map((day, i) => ({ day, steps: rhr[i] })), 'steps', { bars: true }), /chart-gap/)
})

test('Sleep is always shown as hours and minutes, and typed as separate hour and minute boxes', async () => {
  const { chart } = await import('../openhealth/static/overview.js')
  const { units, amount, durationField } = await import('../openhealth/static/ui.js')
  s.db = { ...s.db, profile: { ...s.db?.profile, units: 'us' } }
  const html = chart([{ day: '2026-12-15', sleep: 401 }, { day: '2026-12-16', sleep: 468 }, { day: '2026-12-17', sleep: 522 }], 'sleep')
  assert.match(html, /Dec 16 · 7h 48m/)
  const ticks = [...html.matchAll(/class="grid-line"[^>]*><b>([^<]+)/g)].map(m => m[1])
  assert.ok(ticks.every(t => /^(\d+h )?\d+m$/.test(t)), ticks.join(', '))
  assert.ok(ticks.every(t => /h (0|15|30|45)m$/.test(t)), ticks.join(', '))
  assert.equal(units(468, 'duration'), '7<small>h</small> 48<small>m</small>')
  assert.equal(amount(45, 'duration'), '45m')
  const field = durationField('sleep_goal', 'Sleep goal', 450)
  assert.match(field, /data-duration="h"[^>]*value="7"/)
  assert.match(field, /data-duration="m"[^>]*value="30"/)
})

test('Score rings draw progress in the groove, keep a start cap at zero and hatch the suggested strain range', async () => {
  const { ring, strainTarget } = await import('../openhealth/static/overview.js')
  const count = (html, pattern) => (html.match(pattern) || []).length
  const empty = ring(null)
  assert.equal(count(empty, /<path /g), 0)
  assert.equal(count(empty, /<circle /g), 1)
  assert.equal(count(ring(0), /<circle /g), 2)
  const half = ring(50, ['#000000', '#ffffff'])
  assert.equal(count(half, /<path /g), 45)
  assert.match(half, /stroke="rgb\(3 3 3\)"/)
  assert.match(half, /A38.9 38.9 0 0 1 50 88.9"/)
  assert.equal(count(ring(250), /<path /g), 90)
  const zoned = ring(70, undefined, [50, 60])
  assert.equal(count(zoned, /class="tick"/g), 2)
  assert.equal(count(zoned, /stroke="url\(#hatch-\d+(-on)?\)"/g), 2)
  assert.equal(count(ring(20, undefined, [50, 60]), /stroke="url\(#hatch-\d+-on\)"/g), 0)
  assert.deepEqual([null, 20, 55, 79, 80].map(strainTarget), [null, [4, 9], [8, 13], [8, 13], [12, 17]])
})

test('The first-run checklist follows the vault: connect, importing, nothing received, then gone once data exists', () => {
  const profile = { name: 'Test', timezone: 'America/Los_Angeles', sleep_goal: 450, step_goal: 9000, units: 'us' }
  const base = { today: '2026-04-09', days: [], items: [], movement: [], profile, sources: {}, capabilities: { online: true } }
  s.db = { ...base }
  assert.match(gettingStarted(), /Get started.*1 of 3 done.*Connect device.*Imperial units · America\/Los Angeles · sleep goal 7h 30m · 9,000 steps/s)
  s.db = { ...base, capabilities: { online: false } }
  assert.doesNotMatch(gettingStarted(), /data-action="connect"/)
  s.db = { ...base, connected: true, syncing: true }
  assert.match(gettingStarted(), /first import is running/)
  s.db = { ...base, connected: true, syncing: false, poll: { status: 'success' } }
  assert.match(gettingStarted(), /no readings have arrived yet.*data-action="sync-now"/s)
  s.db = { ...base, sources: { COROS: { count: 3 } } }
  assert.equal(gettingStarted(), '')
  s.db = { ...base, demo: true }
  assert.equal(gettingStarted(), '')
})

test('Trend badges are green for a good change, amber for a bad one and neutral where direction means nothing', () => {
  assert.match(delta(70, 60, '%', 'hrv'), /class="delta ">↑ 16\.7%/)
  assert.match(delta(50, 60, '%', 'hrv'), /class="delta warn">↓/)
  assert.match(delta(60, 54, '%', 'rhr'), /class="delta warn">↑/)
  assert.match(delta(50, 54, '%', 'rhr'), /class="delta ">↓/)
  assert.match(delta(71, 70, '%', 'weight'), /class="delta flat">↑/)
  assert.equal(delta(null, 5), '')
})

test('date ranges use short months and name the year once unless the range crosses a new year', () => {
  assert.equal(dateSpan('2026-09-19', '2026-12-17'), 'Sep 19 – Dec 17, 2026')
  assert.equal(dateSpan('2025-12-29', '2026-01-04'), 'Dec 29, 2025 – Jan 4, 2026')
})

test('Chart lines are smooth curves that never overshoot the values they join', async () => {
  const { curve, curveSegments } = await import('../openhealth/static/ui.js')
  const { chart } = await import('../openhealth/static/overview.js')
  const points = [[0, 50], [10, 10], [20, 12], [30, 90], [40, 90], [55, 20]]
  const segments = curveSegments(points)
  assert.equal(segments.length, points.length - 1)
  segments.forEach((segment, i) => {
    const [, y1, , y2, x, y] = segment.slice(1).split(' ').map(Number)
    const lo = Math.min(points[i][1], points[i + 1][1]), hi = Math.max(points[i][1], points[i + 1][1])
    assert.ok(segment.startsWith('C') && y1 >= lo && y1 <= hi && y2 >= lo && y2 <= hi, segment)
    assert.deepEqual([x, y], points[i + 1])
  })
  assert.equal(curve([]), '')
  assert.equal(curve([[3, 4]]), 'M3 4')
  assert.equal(curve([[0, 0], [9, 9]]), 'M0 0C3 3 6 6 9 9')
  const html = chart([41, 47, 44, 52, 49].map((rhr, i) => ({ day: `2026-12-1${i}`, rhr })), 'rhr')
  assert.match(html, /class="chart-line" d="M[\d. ]+C/)
})
