// Renders docs/screenshot.png: the top of the Overview page, down to the race predictor, with demo data in the
// dark theme, 1280 wide at 2×.
// Run `node tools/screenshot.mjs` from the project root. It needs Node 22+, the app's Python environment and Chrome
// or Chromium (set CHROME or PYTHON to choose which). The date is fixed, so the same code always gives the same
// picture on the same machine and the file only changes when the page does.
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const day = '2026-06-18', clock = `${day}T10:30:00Z`, out = 'docs/screenshot.png'
const first = (...paths) => paths.find(path => path && existsSync(path))
const python = process.env.PYTHON || first('.venv/bin/python', '.venv/Scripts/python.exe') || 'python3'
const chrome = process.env.CHROME || first('/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Chromium.app/Contents/MacOS/Chromium')
if (!chrome) throw new Error('Chrome was not found. Set CHROME to its path.')

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const freePort = () => new Promise(resolve => {
  const server = createServer().listen(0, '127.0.0.1', () => {
    const { port } = server.address()
    server.close(() => resolve(port))
  })
})
async function until(what, check) {
  for (let i = 0; i < 100; i++) {
    const value = await check().catch(() => null)
    if (value) return value
    await sleep(200)
  }
  throw new Error(`Timed out waiting for ${what}.`)
}

const work = mkdtempSync(join(tmpdir(), 'openhealth-screenshot-'))
const [port, debug] = [await freePort(), await freePort()]
const origin = `http://127.0.0.1:${port}`
// The demo data is generated for the server's "today", so the server is started with that fixed as well.
const serve = `import sys, openhealth.model as model; model.today = lambda profile: ${JSON.stringify(day)}; ` +
  `sys.argv = ["openhealth"]; from openhealth.__main__ import main; main()`
const children = [
  spawn(python, ['-c', serve], { stdio: 'ignore', env: { ...process.env, OPENHEALTH_DATA: join(work, 'data'),
    OPENHEALTH_PORT: String(port), OPENHEALTH_ORIGIN: origin, OPENHEALTH_BIND: '127.0.0.1', OPENHEALTH_OFFLINE: '1' } }),
  spawn(chrome, ['--headless=new', `--remote-debugging-port=${debug}`, `--user-data-dir=${join(work, 'chrome')}`,
    '--no-first-run', '--hide-scrollbars', '--force-color-profile=srgb', '--disable-gpu', ...(process.env.CI ? ['--no-sandbox'] : []),
    'about:blank'], { stdio: 'ignore' }),
]

try {
  await until('the server', async () => (await fetch(`${origin}/healthz`)).ok)
  const page = await until('Chrome', async () =>
    (await (await fetch(`http://127.0.0.1:${debug}/json`)).json()).find(target => target.type === 'page'))
  const socket = new WebSocket(page.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
  let last = 0
  const replies = new Map()
  socket.onmessage = event => {
    const message = JSON.parse(event.data)
    replies.get(message.id)?.(message)
    replies.delete(message.id)
  }
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    replies.set(++last, message => message.error ? reject(new Error(`${method}: ${message.error.message}`)) : resolve(message.result))
    socket.send(JSON.stringify({ id: last, method, params }))
  })
  const evaluate = async expression =>
    (await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })).result.value

  await send('Page.enable')
  const size = height => send('Emulation.setDeviceMetricsOverride', { width: 1280, height, deviceScaleFactor: 2, mobile: false })
  await size(1200)
  await send('Emulation.setEmulatedMedia', { features: [
    { name: 'prefers-color-scheme', value: 'dark' }, { name: 'prefers-reduced-motion', value: 'reduce' }] })
  await send('Emulation.setTimezoneOverride', { timezoneId: 'UTC' })
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `{
    const Real = Date, fixed = Real.parse(${JSON.stringify(clock)})
    Date = class extends Real {
      constructor(...args) { args.length ? super(...args) : super(fixed) }
      static now() { return fixed }
    }
    // A formatter called without a date reads the real clock, so it is given the fixed one too.
    const proto = Intl.DateTimeFormat.prototype, format = Object.getOwnPropertyDescriptor(proto, 'format').get
    const parts = proto.formatToParts
    Object.defineProperty(proto, 'format', { get() { const real = format.call(this); return date => real(date ?? fixed) } })
    proto.formatToParts = function (date) { return parts.call(this, date ?? fixed) }
  }` })
  await send('Page.navigate', { url: `${origin}/#overview` })
  await until('the Overview page', () => evaluate(
    `document.fonts.ready.then(() => document.fonts.size > 0 && document.querySelectorAll('main [data-plot] svg').length > 0)`))
  // The picture ends half a gap below the race predictor, wherever the layout puts it.
  await size(await evaluate(`Math.round(document.querySelector('main .forecast').getBoundingClientRect().bottom + scrollY) + 8`))
  await sleep(500)
  const { data } = await send('Page.captureScreenshot', { format: 'png' })
  writeFileSync(out, Buffer.from(data, 'base64'))
  console.log(`Wrote ${out}`)
  await send('Browser.close').catch(() => {})
} finally {
  for (const child of children) child.kill()
  await sleep(300)
  rmSync(work, { recursive: true, force: true })
}
process.exit(0)
