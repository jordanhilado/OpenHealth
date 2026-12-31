import { esc, curve, curveSegments, dayText, fullDate, fmt, convert, unitLabel, us, paceText, paceUnit, paceFromSpeed, reportMetric } from './ui.js'
import { isoDay, quantile, typeNames } from './fitness.js'

const queue = []
let observer
// Colours are theme tokens from style.css; SVG presentation attributes accept var().
const colors = { road: 'var(--road)', trail: 'var(--trail)', treadmill: 'var(--treadmill)', excluded: 'var(--excluded)' }
export const seriesColors = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)']
const limit = (v, low, high) => Math.min(high, Math.max(low, v))
const n = v => Math.round(v * 100) / 100
const scale = (lo, hi, a, b) => v => n(a + (v - lo) / (hi - lo || 1) * (b - a))
const line = (x, y, x2, y2, cls, attrs = '') => `<line x1="${x}" y1="${y}" x2="${x2}" y2="${y2}" class="${cls}" ${attrs}/>`
const label = (x, y, text, anchor = 'middle', cls = '') =>
  `<text x="${x}" y="${y}" text-anchor="${anchor}" class="${cls}">${esc(text)}</text>`
const dot = (x, y, r, color) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${color}"/>`
const marker = (x, y, shape, color, r = 4) => {
  if (shape === 'ring') return `<circle cx="${x}" cy="${y}" r="${r}" stroke="${color}" fill="none" stroke-width="1.3"/>`
  if (shape === 'trail') return `<path d="M${x} ${y - r - 1}l${r + 1} ${r * 2 + 1}h-${2 * r + 2}Z" fill="${color}"/>`
  if (shape === 'treadmill') return `<rect x="${x - r}" y="${y - r}" width="${2 * r}" height="${2 * r}" fill="${color}"/>`
  if (shape === 'race') return `<path d="M${x} ${y - r - 1}l${r + 1} ${r + 1}-${r + 1} ${r + 1}-${r + 1}-${r + 1}Z" fill="${color}"/>`
  return dot(x, y, r, color)
}

export function queuePlot(title, draw) {
  const index = queue.push({ title, draw }) - 1
  return `<div class="sport-plot" tabindex="0" role="group" aria-label="${esc(title)}. Use arrow keys to inspect values." data-plot="${index}"></div>`
}
export function resetPlots() {
  observer?.disconnect()
  queue.length = 0
}
export function mountPlots() {
  if (!queue.length) return
  const draw = (el, width) => {
    const entry = queue[Number(el.dataset.plot)]
    drawPlot(el, entry.draw(width), entry.title, width)
  }
  observer = new ResizeObserver(entries => {
    for (const { target, contentRect } of entries) {
      const width = Math.floor(contentRect.width)
      if (target.isConnected && width > 0 && target.dataset.width !== String(width)) {
        target.dataset.width = width
        requestAnimationFrame(() => {
          if (target.isConnected && target.dataset.width === String(width)) draw(target, width)
        })
      }
    }
  })
  // An empty plot has no height, so every plot that already has a width is drawn before the first paint.
  // Leaving that to the observer collapses the page for a frame or two on each render.
  const plots = [...document.querySelectorAll('[data-plot]')]
  const widths = plots.map(el => Math.floor(el.getBoundingClientRect().width))
  plots.forEach((el, i) => {
    if (widths[i] > 0) {
      el.dataset.width = widths[i]
      draw(el, widths[i])
    }
    observer.observe(el)
  })
}

function drawPlot(el, data, title, width) {
  const { svg, h, hits = [], snap = false } = data
  el.innerHTML = `<svg width="100%" viewBox="0 0 ${width} ${h}" role="img" aria-label="${esc(title)}">${svg}
    <g class="focus-mark" pointer-events="none"></g></svg><div class="plot-tooltip" role="status" hidden></div>`
  const focus = el.querySelector('.focus-mark'), tip = el.querySelector('.plot-tooltip')
  let active = -1
  function show(idx) {
    if (idx === active) return
    active = idx
    const hit = hits[idx]
    if (!hit) { focus.replaceChildren(); tip.hidden = true; return }
    focus.innerHTML = hit.highlight || `<circle cx="${hit.x}" cy="${hit.y}" r="8" fill="none" stroke="var(--ink)" stroke-width="1.6"/>`
    tip.innerHTML = hit.text.map((v, i) => i === 0 ? `<b>${esc(v)}</b>` : `<span>${esc(v)}</span>`).join('')
    tip.hidden = false
    const left = hit.x > width / 2 ? hit.x - tip.offsetWidth - 13 : hit.x + 13
    tip.style.left = `${limit(left, 0, Math.max(0, width - tip.offsetWidth))}px`
    tip.style.top = `${Math.max(0, Math.min(h - tip.offsetHeight, hit.y - tip.offsetHeight / 2))}px`
  }
  const hover = e => {
    const rect = el.getBoundingClientRect()
    const x = e.clientX - rect.left, y = e.clientY - rect.top
    let best = snap ? Infinity : 18 ** 2, index = -1
    hits.forEach((hit, i) => {
      const d = (x - hit.x) ** 2 + (snap ? 0 : (y - hit.y) ** 2)
      if (d <= best) { best = d; index = i }
    })
    show(index)
  }
  el.onpointermove = hover
  el.onpointerdown = hover
  el.onpointerleave = e => { if (e.pointerType === 'mouse') show(-1) }
  el.onblur = () => show(-1)
  el.onkeydown = e => {
    if (e.key === 'Escape') show(-1)
    if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && hits.length) {
      e.preventDefault()
      show(active < 0 ? (e.key === 'ArrowLeft' ? hits.length - 1 : 0) :
        limit(active + (e.key === 'ArrowLeft' ? -1 : 1), 0, hits.length - 1))
    }
  }
}

function extent(values, padding, clip = false) {
  const valid = values.filter(Number.isFinite)
  if (!valid.length) return [0, 1]
  const low = clip ? quantile(valid, .01) : valid.reduce((a, b) => Math.min(a, b))
  const high = clip ? quantile(valid, .99) : valid.reduce((a, b) => Math.max(a, b))
  const pad = (high - low || Math.abs(low) || 1) * padding
  return [low - pad, high + pad]
}
function horizontal(y, lo, hi, left, right, format, ticks = 4) {
  let out = ''
  for (let i = 0; i <= ticks; i++) {
    const value = lo + i * (hi - lo) / ticks
    out += line(left, y(value), right, y(value), 'guide') + label(left - 9, y(value) + 4, format(value), 'end')
  }
  return out
}
function dateAxis(x, start, end, bottom, width) {
  const parts = Math.max(1, Math.min(end - start, Math.floor((width - 60) / 92)))
  const long = end - start > 220
  return Array.from({ length: parts + 1 }, (_, i) => {
    const t = Math.round(start + (end - start) * i / parts)
    const text = dayText(isoDay(t), long ? { month: 'short', year: '2-digit' } : undefined)
    return label(x(t), bottom + 23, text, i === parts ? 'end' : !i ? 'start' : 'middle')
  }).join('')
}
function eventMarks(events, x, start, end, top, bottom, right, small = false) {
  let last = -Infinity
  return events.filter(e => e.t >= start && e.t <= end).map(e => {
    const pos = x(e.t), color = e.category === 'Illness' ? 'var(--series-5)' : e.category === 'Race' ? 'var(--trail)' : 'var(--excluded)'
    const anchor = pos > right - 135 ? 'end' : 'start'
    const show = !small && pos > last + 125
    if (show) last = pos
    return `<g><title>${esc(e.title)} · ${fullDate(e.day)}</title>` +
      line(pos, top, pos, bottom, 'event-line', `stroke="${color}"`) + dot(pos, top, 3, color) +
      (show ? label(pos + (anchor === 'end' ? -5 : 5), top + 3, e.title.slice(0, 24), anchor, 'event-label') : '') + '</g>'
  }).join('')
}
function linePath(points, x, y, color, thickness = 2.4, maxGap = Infinity) {
  const runs = []
  let previous = null
  for (const p of points) {
    if (!Number.isFinite(p.value)) { previous = null; continue }
    if (!previous || p.t - previous.t > maxGap) runs.push([])
    runs.at(-1).push([x(p.t), y(p.value)])
    previous = p
  }
  return `<path d="${runs.map(curve).join('')}" fill="none" stroke="${color}" stroke-width="${thickness}" stroke-linejoin="round" stroke-linecap="round"/>`
}
function medianLine(points, x, y, compact = false) {
  let path = ''
  const color = 'var(--trend-ink)'
  const draw = run => curveSegments(run.map(p => [x(p.t), y(p.value)])).forEach((segment, i) => {
    path += `<path d="M${x(run[i].t)} ${y(run[i].value)}${segment}" class="median-stroke" fill="none"${run[i].wide || run[i + 1].wide ? ' stroke-dasharray="5 5"' : ''}/>`
  })
  let run = []
  for (const p of points) {
    if (p.value != null) { run.push(p); continue }
    draw(run)
    run = []
  }
  draw(run)
  const last = points.findLast(p => p.value != null)
  return path + (last ? dot(x(last.t), y(last.value), compact ? 3.5 : 5, color) : '')
}
function runTip(r, cfg) {
  return [r.name, `${fullDate(r.day)} · ${typeNames[r.type]}${r.race ? ' · Race' : ''}`,
    `${fmt(convert(r.miles, 'mi'), 2)} ${unitLabel('mi')} · ${fmt(r.hr)} bpm`,
    `Raw ${paceFromSpeed(r.raw)}${paceUnit()} · GAP ${paceFromSpeed(r.gap)}${paceUnit()}`,
    `${reportMetric(r.value, cfg.metric)}${cfg.metric === 'pace' ? ` at ${cfg.target} bpm` : ''}`,
    ...(r.excluded ? [r.outlier ? 'Outlier' : 'Uneven effort'] : []),
    ...(r.basis === 'flat' ? ['No grade data · flat assumed'] : [])]
}
export function scatterPlot(report, cfg, width, drift = false, compact = false) {
  const rows = drift ? report.long : report.visible, trend = drift ? report.driftTrend : report.trend
  const h = compact ? 154 : limit(Math.round(width * .39), 262, 410)
  const left = drift ? 44 : 49, right = width - 13, top = compact ? 9 : 28, bottom = h - 31
  const start = rows[0].t, end = Math.max(start + 1, rows.at(-1).t)
  const [lo, hi] = drift ? [-10, 20] : extent(rows.map(p => p.value), .08, true)
  const reverse = !drift && cfg.metric !== 'efficiency'
  const x = scale(start, end, left, right)
  const linear = scale(lo, hi, reverse ? top : bottom, reverse ? bottom : top)
  const y = v => linear(limit(v, lo, hi))
  const format = v => drift ? `${fmt(v)}%` : reportMetric(v, cfg.metric, false)
  let svg = horizontal(y, lo, hi, left, right, format, drift ? 6 : compact ? 2 : 5) + dateAxis(x, start, end, bottom, width)
  if (drift) svg += `<rect x="${left}" y="${y(5)}" width="${right-left}" height="${y(0)-y(5)}" fill="var(--treadmill)" opacity=".14"/>` +
    line(left, y(0), right, y(0), 'zero')
  svg += eventMarks(report.events, x, start, end, top - 9, bottom, right, compact)
  const hits = rows.map(r => ({ x: x(r.t), y: y(r.value), text: drift ?
    [r.name, `${fullDate(r.day)} · ${r.race ? 'Race' : 'Training'}`, `${fmt(r.minutes)} steady min · ${fmt(convert(r.miles, 'mi'), 2)} ${unitLabel('mi')}`, `Drift ${fmt(r.value, 2)}%`] : runTip(r, cfg) }))
  svg += '<g opacity=".9">' + rows.map((r, i) => {
    const type = drift ? (r.race ? 'race' : 'road') : r.excluded ? 'ring' : r.type
    return marker(hits[i].x, hits[i].y, type, type === 'ring' ? colors.excluded : type === 'race' ? colors.trail : colors[type], compact ? 2.65 : 4)
  }).join('') + '</g>' + medianLine(trend, x, y, compact)
  return { h, svg, hits }
}
// One running-form reading per run, with its rolling median. `band` shades a reference range of the value axis.
export function formPlot(report, { text, band, flip = false }, width) {
  const { rows, trend } = report
  const h = limit(Math.round(width * .36), 250, 380)
  const left = 52, right = width - 13, top = 28, bottom = h - 31
  const start = rows[0].t, end = Math.max(start + 1, rows.at(-1).t)
  const [lo, hi] = extent([...rows.map(p => p.value), ...(band || [])], .08, !band)
  const x = scale(start, end, left, right), linear = scale(lo, hi, flip ? top : bottom, flip ? bottom : top)
  const y = v => linear(limit(v, lo, hi))
  let svg = horizontal(y, lo, hi, left, right, text, 5) + dateAxis(x, start, end, bottom, width)
  if (band) svg += `<rect x="${left}" y="${Math.min(y(band[0]), y(band[1]))}" width="${right - left}" height="${Math.abs(y(band[0]) - y(band[1]))}" fill="var(--treadmill)" opacity=".14"/>`
  svg += eventMarks(report.events, x, start, end, top - 9, bottom, right)
  const hits = rows.map(r => ({ x: x(r.t), y: y(r.value), text: [r.name, `${fullDate(r.day)} · ${typeNames[r.type]}`,
    ...(r.km ? [`${fmt(convert(r.km, 'km'), 2)} ${unitLabel('km')}${r.speed ? ` · ${paceFromSpeed(r.speed)}${paceUnit()}` : ''}`] : []),
    text(r.value, true)] }))
  svg += '<g opacity=".9">' + rows.map((r, i) => marker(hits[i].x, hits[i].y, r.type, colors[r.type])).join('') + '</g>' + medianLine(trend, x, y)
  return { h, svg, hits }
}
export function seasonPlot(periods, cfg, width) {
  const h = limit(Math.round(width * .42), 260, 410)
  const left = 42, right = width - 12, top = 16, bottom = h - 35
  const x = scale(2.7, 4.75, left, right), y = scale(125, 185, bottom, top)
  const hits = []
  let svg = horizontal(y, 125, 185, left, right, Math.round, 6)
  // Pace gridlines at round values of the displayed unit: 10:00–6:00 /mi or 6:15–3:45 /km
  const [slow, fast, step] = us() ? [600, 360, width > 610 ? 30 : 60] : [375, 225, width > 610 ? 15 : 30]
  for (let sec = slow; sec >= fast; sec -= step) {
    const pos = Math.max(left, x((us() ? 1609.344 : 1000) / sec))
    svg += line(pos, top, pos, bottom, 'guide') + label(pos, bottom + 22, paceText(sec / (us() ? 1.609344 : 1)))
  }
  for (const p of periods) {
    svg += '<g opacity=".9">'
    for (const a of p.runs) {
      if (a.hr < 125 || a.hr > 185 || a.gap < 2.7 || a.gap > 4.75) continue
      const hit = { x: x(a.gap), y: y(a.hr), text: [p.label, ...runTip(a, cfg)] }
      hits.push(hit)
      svg += dot(hit.x, hit.y, 3.5, p.color)
    }
    svg += '</g>'
    const f = p.fit
    if (!f) continue
    const bounds = f.slope === 0 ? [-Infinity, Infinity] : [(125 - f.intercept) / f.slope, (185 - f.intercept) / f.slope].sort((a, b) => a - b)
    const min = Math.max(2.7, f.low, bounds[0]), max = Math.min(4.75, f.high, bounds[1])
    if (min < max && (f.slope || (f.intercept >= 125 && f.intercept <= 185))) {
      svg += line(x(min), y(f.intercept + f.slope * min), x(max), y(f.intercept + f.slope * max), '', `stroke="${p.color}" stroke-width="3.1" stroke-linecap="round"`)
    }
  }
  return { h, svg, hits: hits.sort((a, b) => a.x - b.x) }
}
export function mileagePlot(report, cfg, width) {
  const { weeks, trend } = report
  const h = limit(Math.round(width * .5), 346, 530)
  const left = 52, right = width - 10, bottom = h - 32, split = Math.round(h * .46)
  const start = weeks[0].t - 3.5, end = Math.max(weeks.at(-1).t + 3.5, trend.at(-1)?.t || 0)
  const x = scale(start, end, left, right), bar = Math.min(32, (x(start+7) - left) * .76)
  const shown = v => convert(v, 'mi')  // weekly totals are in miles
  const max = Math.max(20, Math.ceil(Math.max(...weeks.map(r => shown(r.value))) / 20) * 20)
  const topY = scale(0, max, split, 28)
  const [lo, hi] = extent(trend.map(t => t.value), .12)
  const up = cfg.metric === 'efficiency'
  const y = scale(lo, hi, up ? bottom : split + 46, up ? split + 46 : bottom)
  let svg = label(left, 12, `Weekly ${us() ? 'miles' : 'kilometers'}`, 'start', 'axis-title') + horizontal(topY, 0, max, left, right, v => fmt(v), 4)
  svg += weeks.map(w => {
    const xx = x(w.t), yy = topY(shown(w.value)), r = Math.min(bar / 2, 4, split - yy)
    return `<path fill="var(--bar)" d="M${xx-bar/2} ${split}V${yy+r}q0 ${-r} ${r} ${-r}h${bar-2*r}q${r} 0 ${r} ${r}V${split}Z"/>`
  }).join('')
  const usable = trend.filter(p => p.value != null)
  svg += label(left, split + 28, 'Fitness trend', 'start', 'axis-title')
  if (usable.length) svg += horizontal(y, lo, hi, left, right, v => reportMetric(v, cfg.metric, false), 3) + medianLine(trend, x, y)
  else svg += label((left + right) / 2, (bottom + split) / 2 + 22, 'Not enough steady runs for a trend')
  svg += dateAxis(x, start, end, bottom, width)
  let j = 0
  const hits = weeks.map(w => {
    while (j + 1 < usable.length && Math.abs(usable[j+1].t - w.t) < Math.abs(usable[j].t - w.t)) j++
    const nearby = usable[j] && Math.abs(usable[j].t - w.t) <= 10 ? usable[j] : null
    return { x: x(w.t), y: topY(shown(w.value)), text: [`Week of ${fullDate(isoDay(w.t))}`, `${fmt(shown(w.value), 2)} ${unitLabel('mi')}`,
      ...(nearby ? [`Trend: ${reportMetric(nearby.value, cfg.metric)}`] : [])],
    highlight: line(x(w.t), 24, x(w.t), bottom, 'cursor') + (nearby ? dot(x(nearby.t), y(nearby.value), 4, 'var(--trend-ink)') : '') }
  })
  return { h, svg, hits, snap: true }
}
export function loadPlot(rows, events, width, compact = false) {
  const h = compact ? 154 : limit(Math.round(width * .44), 290, 445)
  const left = 40, right = width - 12, top = compact ? 10 : 27, bottom = h - 31
  const start = rows[0].t, end = Math.max(start + 1, rows.at(-1).t)
  const x = scale(start, end, left, right)
  const series = [['ctl', 'Fitness'], ['atl', 'Fatigue'], ['tsb', 'Form']]
  const [lo, hi] = extent([0, ...rows.flatMap(d => series.map(([k]) => d[k]))], .08)
  const y = scale(lo, hi, bottom, top)
  let svg = horizontal(y, lo, hi, left, right, v => fmt(v, 0), compact ? 2 : 5) + dateAxis(x, start, end, bottom, width)
  svg += line(left, y(0), right, y(0), 'zero') + eventMarks(events, x, start, end, top - 8, bottom, right, compact)
  series.forEach(([key], i) => {
    svg += linePath(rows.map(r => ({ t: r.t, value: r[key] })), x, y, seriesColors[i], compact ? 1.8 : 2.55)
    svg += dot(x(rows.at(-1).t), y(rows.at(-1)[key]), compact ? 2.5 : 4, seriesColors[i])
  })
  const hits = rows.map(d => ({ x: x(d.t), y: y(d.ctl),
    text: [fullDate(d.day), ...series.map(([key, name]) => `${name}: ${fmt(d[key])}`), `Daily stress: ${fmt(d.load)}`,
      ...events.filter(e => e.day === d.day).map(e => e.title), ...(d.misses ? [`Missing load: ${d.misses} sessions`] : [])],
    highlight: line(x(d.t), top, x(d.t), bottom, 'cursor') + series.map(([k], i) => dot(x(d.t), y(d[k]), 4, seriesColors[i])).join('') }))
  return { h, svg, hits, snap: true }
}
export function customPlot(series, width) {
  const size = limit(Math.round(width * .24), 150, 222), h = series.length * size + 24
  const left = 54, right = width - 13
  const points = series[0].points
  const start = points[0].t, end = Math.max(start + 1, points.at(-1).t)
  const x = scale(start, end, left, right)
  let svg = dateAxis(x, start, end, h - 31, width)
  series.forEach((m, i) => {
    const color = seriesColors[i], top = size * i
    const [lo, hi] = extent(m.points.map(p => p.value), .12)
    const y = scale(lo, hi, top + size - 12, top + 28)
    svg += dot(left, top + 10, 4, color) + label(left + 10, top + 14, m.unit ? `${m.label} (${m.unit})` : m.label, 'start', 'axis-title')
    const valid = m.points.filter(p => p.value != null)
    if (!valid.length) {
      svg += label((left + right) / 2, top + size / 2, 'No measurements in range')
      return
    }
    svg += horizontal(y, lo, hi, left, right, m.text || (v => fmt(v, 2)), 2)
    svg += linePath(m.points, x, y, color, 2.1, 1)
    svg += valid.map(p => dot(x(p.t), y(p.value), valid.length > 200 ? 1.2 : 2.5, color)).join('')
  })
  const hits = points.map((p, i) => ({ x: x(p.t), y: h / 2, text: [fullDate(isoDay(p.t)),
    ...series.map(m => `${m.label}: ${m.text && m.points[i].value != null ? m.text(m.points[i].value) : `${fmt(m.points[i].value, 2)} ${m.unit}`}`)], highlight: line(x(p.t), 16, x(p.t), h - 34, 'cursor') }))
  return { h, svg, hits, snap: true }
}
