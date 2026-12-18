import assert from 'node:assert/strict'
import test from 'node:test'
import { s } from '../openhealth/static/ui.js'
import { dayStrip } from '../openhealth/static/calendar.js'

test('The week strip runs Monday to Sunday, marks past, today and selected days, and dots what each day holds', () => {
  s.db = {
    today: '2026-04-09',
    items: [
      { kind: 'activity', day: '2026-04-07' }, { kind: 'journal', day: '2026-04-07' },
      { kind: 'scheduled', day: '2026-04-07', done: false },
      { kind: 'activity', day: '2026-04-08', race: true },
      { kind: 'scheduled', day: '2026-04-11', done: false }, { kind: 'scheduled', day: '2026-04-12', paused: true },
      { kind: 'lab', day: '2026-04-09' }, { kind: 'routine' },
    ],
  }
  s.day = '2026-04-07'
  const days = [...dayStrip().matchAll(/<button type="button" class="([^"]*)" data-action="day" data-value="([^"]+)"[^>]*>(.*?)<\/button>/gs)]
    .map(([, state, day, inner]) => [day, state, [...inner.matchAll(/<i class="([^"]+)">/g)].map(m => m[1])])
  assert.deepEqual(days, [
    ['2026-04-06', 'past', []],
    ['2026-04-07', 'selected past', ['orange', 'blue']],
    ['2026-04-08', 'past', ['rose']],
    ['2026-04-09', 'today', ['purple']],
    ['2026-04-10', '', []],
    ['2026-04-11', '', ['orange hollow']],
    ['2026-04-12', '', []],
  ])
  const html = dayStrip()
  assert.match(html, /aria-label="Tuesday, April 7, 2026\. Workout, Journal entry" aria-current="date"/)
  assert.match(html, /aria-label="Thursday, April 9, 2026, today\. Health record"/)
  assert.match(html, /title="Previous week"[^>]*data-value="2026-03-31"/)
  assert.match(html, /title="Next week"[^>]*data-value="2026-04-14"/)
  assert.match(html, /<b>Apr<\/b><small>2026<\/small>/)

  s.day = '2026-04-05'
  assert.match(dayStrip(), /data-value="2026-03-30"[^>]*>\s*<span>Mon<\/span>/)
})
