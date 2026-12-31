import { $, s, actions, forms, changes, api, icon, badge, button, small, cap, esc, field, area, select,
  modal, close, fmt, fullDate, timestamp, group, tip, pill, submit, owner, rowActions,
  mutate, toast, original, confirmDialog, shift, durationField, duration, UNIT_CHOICES } from './ui.js'
import { importSources } from './imports.js'

function runList(list) {
  return list.map(r => `<details class="run"><summary><div class="line-item">
    ${badge(r.status === 'success' ? 'check' : r.status === 'running' ? 'sync' : 'info', { error: 'rose', partial: 'orange', running: 'blue' }[r.status])}
    <div class="grow"><b>${esc(r.source)}</b><small>${timestamp(r.started)} · ${r.added} new · ${r.changed} updated · ${r.unchanged} unchanged</small></div>
    ${pill(r.status, { error: 'rose', partial: 'orange', running: 'blue' }[r.status])}${icon('down', 17)}</div></summary>
    <p>${esc(r.detail || 'Completed.')}</p><div class="row"><small>Finished: ${r.ended ? timestamp(r.ended) : 'In progress'}</small>${original(r)}</div></details>`).join('')
}
function connectorList() {
  return s.db.connectors || []
}
function connectorById(id) {
  return connectorList().find(c => c.id === id)
}
// First-run checklist. It shows until the vault holds a daily reading or workout, then disappears on its own.
export function gettingStarted() {
  const { connected, sources = {}, profile: p, demo, syncing, poll, capabilities: c = {} } = s.db
  if (demo || Object.keys(sources).length) return ''
  const linked = connectorList().filter(item => item.connected)
  const names = linked.map(item => item.name).join(' & ') || 'Your device'
  // A watch read over Bluetooth has its own first steps, and a server without Bluetooth cannot take them itself.
  const direct = linked.length > 0 && linked.every(item => item.capabilities?.bluetooth)
  const remote = direct && linked.every(item => !item.bluetooth)
  const waiting = connected && !remote && (syncing || !poll)
  const data = remote ? `${names} is connected. This server has no Bluetooth, so its data arrives when you run the watch command on a computer near the watch. The card below shows the command.`
    : direct && !waiting ? `${names} is connected, but nothing has been read yet. Turn off your phone’s Bluetooth, wake the watch, then choose Sync now.`
    : !connected ? `Connect COROS, Garmin Connect or Intervals.icu for automatic sync${c.online ? '' : ' (off while this server runs offline)'}, or import an export from Apple Health, Strava, Garmin or COROS.`
    : waiting ? `${names} is connected and the first import is running. The last 14 days arrive first, then older history in the background. This page updates on its own.`
    : `${names} is connected, but no readings have arrived yet. Sync your watch with its companion app first, then choose Sync now. Sync history below shows what each attempt returned.`
  const steps = [
    [true, 'Create your vault', 'Keep your passphrase and recovery key safe. You can replace the key in Settings.', ''],
    [false, 'Bring in your data', data, connected ? (waiting || remote ? '' : button('sync-now', 'Sync now', 'sync', 'btn primary'))
      : `${button('import', 'Import files', 'upload')}${c.online ? button('connect', 'Connect device', 'watch', 'btn primary') : ''}`],
    [false, 'Check your settings', `${p.units === 'us' ? 'Imperial' : 'Metric'} units · ${p.timezone.replaceAll('_', ' ')} · sleep goal ${duration(p.sleep_goal, false)} · ${fmt(p.step_goal)} steps a day.`,
      `<a class="btn" href="#settings">${icon('settings', 17)}Review settings</a>`],
  ]
  return `<article class="panel start">${cap('Get started', pill('1 of 3 done', 'neutral'))}
    <ol class="list">${steps.map(([done, title, text, cta], i) => `<li class="line-item">
      ${done ? badge('check') : `<span class="badge neutral" aria-hidden="true">${i + 1}</span>`}
      <div class="grow"><b>${title}</b><small>${esc(text)}</small></div>${cta ? `<div class="actions">${cta}</div>` : ''}</li>`).join('')}</ol></article>`
}
function syncWarning(conn) {
  const { sources } = s.db
  if (!conn.connected || conn.syncing || !conn.poll) return ''
  if (conn.poll.status === 'error') return `<div class="warning">${icon('info', 17)}<span>The last sync failed. Open the newest entry in Sync history below for the reason.</span></div>`
  if (conn.capabilities?.bluetooth) return ''
  return sources[conn.source] ? '' : `<div class="warning">${icon('info', 17)}<span>The last sync finished without any readings. Confirm your device has uploaded to ${esc(conn.name)}, then sync again.</span></div>`
}
// A watch read over Bluetooth has no dates to choose and may be synced by another computer.
function watchCard(conn, src, last) {
  const d = conn.device
  return `<div class="sync-stats"><span>Watch</span><b>${d ? `${esc(d.model || 'COROS')}${d.battery ? ` · battery ${esc(d.battery)}%` : ''}` : 'Not yet read'}</b>
    <span>Latest measurement day</span><b>${src ? fullDate(src.latest) : 'Not yet received'}</b>
    <span>Last attempt</span><b>${timestamp(last?.started)}</b><span>Data last received</span><b>${timestamp(conn.received)}</b>
    <span>Bluetooth on this server</span><b>${conn.bluetooth ? 'Available' : 'Not available'}</b></div>
    ${syncWarning(conn)}${conn.bluetooth ? tip('The watch answers one device at a time. Turn off your phone’s Bluetooth or close the COROS app, wake the watch, then sync. Automatic sync reads it whenever it is nearby and free.')
      : tip(`This server has no Bluetooth. On a computer near the watch, run <code>openhealth watch --server ${esc(location.origin)}</code> and give it a personal app token that can read and write.`)}
    <div class="actions">${button('disconnect', 'Disconnect', '', 'text-link', conn.id)}
      ${conn.bluetooth ? button('sync-watch', conn.syncing ? 'Syncing…' : 'Sync now', 'sync', `btn primary ${conn.syncing ? 'spin' : ''}`, conn.id) : button('tab', 'Personal API', '', 'btn', 'sources:api')}</div>`
}
function connectorCard(conn) {
  const { sources, profile: p } = s.db
  const src = sources[conn.source]
  const last = conn.poll
  const history = conn.history
  const badgeText = conn.connected ? 'Connected' : conn.auth_type === 'oauth_dcr' ? 'OAuth · no app' : conn.auth_type === 'account' ? 'Bluetooth' : 'Personal API key'
  return `<article class="panel stack"><div class="row">${badge('watch', conn.connected ? '' : 'blue')}${pill(badgeText + (conn.experimental ? ' · experimental' : ''), conn.connected ? 'teal' : 'neutral')}</div>
    <h2>${esc(conn.name)}</h2><p>${esc(conn.description)}</p>
    ${conn.connected && conn.capabilities?.bluetooth ? watchCard(conn, src, last) : conn.connected ? `<div class="sync-stats"><span>Latest measurement day</span><b>${src ? fullDate(src.latest) : 'Not yet received'}</b>
      <span>Last attempt</span><b>${timestamp(last?.started)}</b><span>Data last received</span><b>${timestamp(conn.received)}</b>
      <span>Automatic sync</span><b>${p.sync_minutes ? `Every ${p.sync_minutes} min` : 'Off'}</b>
      ${history ? `<span>History import</span><b>${history.done ? `Complete${src ? ` · from ${fullDate(src.first)}` : ''}`
        : !p.sync_minutes ? 'Paused while automatic sync is off' : history.wait ? 'Paused by rate limit, retrying soon'
        : `In progress · reached ${fullDate(history.end)}`}</b>` : ''}</div>
      ${syncWarning(conn)}<div class="actions">${button('disconnect', 'Disconnect', '', 'text-link', conn.id)}
        ${conn.capabilities?.extra_tools ? button('extra', 'More data', 'download', 'btn', conn.id) : ''}
        ${button('sync-options', conn.syncing ? 'Syncing…' : 'Sync dates', 'sync', `btn primary ${conn.syncing ? 'spin' : ''}`, conn.id)}</div>` :
      `<div class="grow"></div>${button('connect', `Connect ${conn.name}`, 'watch', 'btn primary', conn.id)}`}
  </article>`
}
function integration() {
  const { sources, runs, demo } = s.db
  const list = connectorList()
  return `${gettingStarted()}<div class="columns">
    ${list.map(connectorCard).join('')}
    <article class="panel stack"><div class="row">${badge('upload', 'blue')}${pill('Local import', 'blue')}</div>
      <h2>Import health data</h2><p>Bring in a COROS Training Hub export, Apple Health archive, Garmin/Strava export, lab results or another app’s data.</p>
      <div class="chips">${['FIT', 'FIT.GZ', 'TCX', 'GPX', 'ZIP', 'XML', 'CSV', 'JSON'].map(k => pill(k, 'neutral')).join('')}</div>
      ${button('apple-shortcut', 'Apple Health shortcut', 'upRight', 'text-link')}
      ${button('run-import', 'Strava, Garmin & TrainingPeaks history', 'run', 'text-link')}
      <div class="grow"></div><div class="row">${button('import-guide', 'Formats & templates', 'info', 'text-link')}${button('import', 'Import files', 'upload')}</div>
    </article></div>
    ${tip('Watches must first sync to their companion app and cloud. OpenHealth polls each connected provider for new uploads; it cannot trigger Bluetooth sync. Configure preferred sources per metric in Settings.')}
    <article class="panel">${cap('Source coverage', button('raw', 'Browse data', 'sources', 'btn compact'))}
      ${Object.keys(sources).length ? Object.entries(sources).map(([name, val]) => `<div class="line-item">${badge('activity')}
        <div class="grow"><b>${esc(name)}</b><small>${fmt(val.count)} daily records and workouts · Last changed: ${demo ? 'Sample' : timestamp(val.updated)}</small></div>
        <span><small>Latest data</small><br><b>${fullDate(val.latest)}</b></span></div>`).join('') :
        '<p>No readings yet. Connect a device above or add a manual entry.</p>'}
      <p class="footnote">${fmt(s.db.duplicates)} cross-source workout matches counted once. Manual daily readings take precedence, followed by your source priority in Settings. Totals from devices are never added together.</p>
    </article>
    <article class="panel">${cap('Sync history', button('history', 'Full history', 'clock', 'btn compact', '0'))}
      ${runs?.length ? runList(runs) : '<p>No sync attempts yet. Imports and device polls will appear here.</p>'}</article>`
}

function backupControls() {
  const b = s.db.backups
  if (!b || s.db.demo) return ''
  return `<article class="panel stack">${cap('Encrypted backups', pill(b.enabled ? 'Daily' : 'Off', b.enabled ? 'teal' : 'neutral'))}
    ${b.enabled ? `<p>Last completed: <b>${timestamp(b.last)}</b>. Keep a copy on another device in case this server is lost.</p>
      ${b.failed ? `<div class="warning">${icon('info', 17)}<span>Backup failed. Check disk space, permissions and the server log. OpenHealth will retry in an hour.</span></div>` : ''}
      <small>Up to seven rotating copies on this server: <code>${esc(b.folder)}</code></small>` :
      '<p>While OpenHealth is running, save a daily backup protected by a separate passphrase.</p>'}
    <div class="actions">
      ${b.enabled ? `${b.last ? `<a class="btn primary" href="/api/backups/latest" download>${icon('download', 17)} Download latest</a>` : ''}
        ${button('backup-status', 'Refresh status', 'sync')}` : ''}
      ${button('backups', b.enabled ? 'Turn off daily backups' : 'Set up daily backups', 'lock')}
      ${button('restore-backup', 'Restore backup', 'upload')}
    </div></article>`
}
actions['backup-status'] = () => s.reload()
actions.backups = () => {
  if (!owner()) return
  const b = s.db.backups
  modal(b.enabled ? 'Turn off daily backups' : 'Set up daily backups', `<form class="stack" data-form="backups">
    ${b.enabled ? '<p>Stop automatic backups and remove the saved backup key. Existing copies will stay on the server.</p>' :
      `<p>Save up to seven daily copies in <code>${esc(b.folder)}</code> on the server. After that the oldest copy is replaced.</p>
      ${field('phrase', 'Separate backup passphrase', 'password', '', 'required minlength="12" maxlength="256" autocomplete="new-password" placeholder="At least 12 characters"')}
      ${field('confirm', 'Confirm backup passphrase', 'password', '', 'required autocomplete="new-password"')}
      ${tip('Save this passphrase separately. Neither your vault passphrase nor your recovery key can restore these backups.')}`}
    ${field('current', 'Current vault passphrase', 'password', '', 'required autocomplete="current-password"')}
    ${submit(b.enabled ? 'Turn off backups' : 'Enable daily backups', 'lock')}</form>`, 'narrow')
}
forms.backups = data => {
  const enabled = !s.db.backups.enabled
  if (enabled && data.phrase !== data.confirm) throw new Error('Backup passphrases do not match.')
  return mutate('backups', { current: data.current, phrase: data.phrase, enabled },
    enabled ? 'First backup scheduled. Refresh status in a minute.' : 'Daily backups turned off')
}
actions['restore-backup'] = () => {
  if (!owner()) return
  modal('Restore encrypted backup', `<form class="stack" data-form="restore-backup">
    <p>Use a new, empty vault before connecting apps or importing anything. This restores your records, files and profile, not sign-in credentials. Reconnect integrations afterward.</p>
    <label class="field"><span>Trusted .ohbackup file (up to 500 MiB)</span><input type="file" name="file" required accept=".ohbackup"></label>
    ${field('phrase', 'Backup passphrase', 'password', '', 'required autocomplete="off"')}
    ${field('current', 'Current vault passphrase', 'password', '', 'required autocomplete="current-password"')}
    <small>For larger files or a plain ZIP, use the server’s restore command.</small>
    ${submit('Restore into empty vault', 'upload')}</form>`, 'narrow')
}
forms['restore-backup'] = async (_, form, data) => {
  if (data.get('file').size > 500 * 1024 ** 2) throw new Error('Over 500 MiB. Use the server restore command.')
  const { restored } = await api('backups/restore', data)
  close()
  await s.reload()
  toast(`Restored ${fmt(restored)} records. Reconnect your apps.`)
}
function backup() {
  return `<article class="panel stack">${cap('Export your data')}
    <p>A full backup contains your normalized records, profile, import history and original files. It excludes passwords, app tokens and provider credentials.</p>
    <div class="row">${button('export', 'Full backup · ZIP', 'download', 'btn primary', 'zip')}${button('export', 'Records · JSON', 'download', 'btn', 'json')}${button('export', 'Daily metrics · CSV', 'download', 'btn', 'csv')}</div>
    ${tip('Downloads may contain sensitive health and location data. Encrypt them before using cloud storage. To restore, create an empty vault and run the restore command in the README.')}
    </article>${backupControls()}<article class="panel stack">${cap('Original files', pill(fmt(s.db.file_count || 0), 'neutral'))}
    <p>Download archived uploads, clinical attachments and unmodified provider responses, including fields not yet displayed.</p>
    <div class="row">${button('files', 'Browse files', 'sources', 'btn', '0')}${button('raw', 'View source rows', 'code')}</div></article>`
}
function apiPanel() {
  return `<article class="panel stack">${cap('Connected apps', button('create-token', 'New token', 'plus', 'btn compact'))}
    <p>Give a personal iOS app, script or automation its own revocable token. The API only covers daily metrics and workouts. Private notes, GPS samples, lab results, conversations and files are excluded.</p>
    <div class="row">${button('clients', 'Manage tokens', 'code')}${button('apple-shortcut', 'Apple Health shortcut', 'upRight')}</div></article>
    <article class="panel stack">${cap('Personal API · v1')}
    <p>Send <code>Authorization: Bearer YOUR_TOKEN</code> from a trusted client over HTTPS. Use the Keychain on iOS, not a token embedded in app code.</p>
    <h3>Read measurements or calculated days</h3>
    <pre>GET /api/v1/entries?kind=activity&amp;limit=100&amp;offset=0
GET /api/v1/days?from=${shift(s.db.today, -6)}&amp;to=${s.db.today}</pre>
    <h3>Sync a daily summary or workout</h3>
    <pre>POST /api/v1/ingest
Content-Type: application/json

${esc(JSON.stringify({ days: [{ day: s.db.today, rhr: 56, hrv: 48, steps: 6302 }], activities: [
    { day: s.db.today, sport: 'Running', duration: 32, distance: 5.2, external_id: 'my-run-123' }] }, null, 2))}</pre>
    ${tip('Send cumulative totals per date, not increments. Reusing the same workout external_id updates that workout. Durations are minutes and distances are km.')}
    </article>`
}
export function sources() {
  const view = s.tabs.sources || 'connect'
  return group('sources', [['connect', 'Connections'], ['api', 'Personal API'], ['backup', 'Files & export']]) +
    (view === 'connect' ? integration() : view === 'api' ? apiPanel() : backup())
}
actions.connect = id => {
  if (!owner()) return
  if (!id) {
    const available = connectorList().filter(c => !c.connected)
    if (available.length === 1) return actions.connect(available[0].id)
    modal('Connect a device or service', `<div class="stack">
      <p>All connectors run locally on your self-hosted server with zero third-party proxy or developer API approval.</p>
      ${available.map(c => `<div class="line-item">${badge('watch', 'blue')}
        <div class="grow"><b>${esc(c.name)}</b><small>${esc(c.description)}</small></div>
        ${button('connect', 'Connect', 'arrow', 'btn primary compact', c.id)}</div>`).join('')}</div>`)
    return
  }
  const c = connectorById(id)
  if (!c) return
  if (id === 'coros') {
    modal('Connect COROS', `<form data-form="connect" data-id="coros" class="stack">
      <p>Authorize OpenHealth directly with COROS. Your COROS password stays on their site. This connector calls read tools only.</p>
      ${select('region', 'Account region', [['us', 'United States & other regions'], ['eu', 'Europe'], ['cn', 'Mainland China']], c.config?.region || s.db.region)}
      ${tip('After you approve, OpenHealth imports the last 14 days, then works back through your older history in the background. Original replies are saved locally. Automatic sync can be turned off in Settings.')}
      ${submit('Continue to COROS', 'arrow')}</form>`)
  } else if (id === 'coroswatch') {
    modal('Connect a COROS watch', `<form data-form="connect" data-id="coroswatch" class="stack">
      <p>Reads activities, sleep, steps and heart rate straight from the watch. Nothing is marked as synced, so the COROS app keeps working.</p>
      <p>The watch only answers a device that holds your account’s watch key. Sign in once to fetch it. The password goes to COROS only and is not saved.</p>
      ${field('email', 'COROS email', 'email', '', 'required autocomplete="off" autocapitalize="none" spellcheck="false"')}
      ${field('password', 'COROS password', 'password', '', 'required autocomplete="off"')}
      ${select('region', 'Account region', [['us', 'United States & other regions'], ['eu', 'Europe'], ['cn', 'Mainland China'], ['sg', 'Singapore']], s.db.region)}
      <label class="check full"><input name="hour24" type="checkbox">My watch shows 24-hour time</label>
      ${tip('This may sign the COROS app on your phone out; sign back in there afterwards. Experimental: tested on one PACE 3 only. If you use the COROS app, connecting COROS instead is simpler and more complete.')}
      ${submit('Connect watch', 'check')}</form>`)
  } else if (id === 'garmin') {
    modal('Connect Garmin Connect', `<form data-form="connect" data-id="garmin" class="stack">
      <p>Uses Garmin’s official Personal API—no developer application or Garmin password required.</p>
      <ol class="list"><li>Sign in to <a href="https://connect.garmin.com/" target="_blank" rel="noreferrer">Garmin Connect Web</a>.</li>
        <li>Open <b>Profile &amp; Account → Account Settings → Personal API Key</b>.</li>
        <li>Choose <b>Create Key</b>, select an expiration period, and paste the key below.</li></ol>
      ${field('api_key', 'Garmin Personal API key', 'password', '', 'required autocomplete="off" autocapitalize="none" spellcheck="false"')}
      ${tip('Your key is encrypted with vault.key, never exported in backups, and exchanged for short-lived 24h tokens. After connecting, OpenHealth imports 14 days immediately and walks back through older history in the background.')}
      ${submit('Connect Garmin', 'check')}</form>`)
  } else if (id === 'intervals') {
    modal('Connect Intervals.icu', `<form data-form="connect" data-id="intervals" class="stack">
      <p>Pull wellness and activities synced into Intervals.icu from Wahoo, Polar, Suunto, Zwift, Hammerhead, Oura, WHOOP and more.</p>
      <ol class="list"><li>Open <a href="https://intervals.icu/settings" target="_blank" rel="noreferrer">intervals.icu/settings</a> → <b>Developer Settings</b>.</li>
        <li>Generate or copy your personal <b>API Key</b> and paste it below.</li></ol>
      ${field('api_key', 'Intervals.icu API key', 'password', '', 'required autocomplete="off" autocapitalize="none" spellcheck="false"')}
      ${field('athlete_id', 'Athlete ID (optional)', 'text', '', 'placeholder="Auto-detected (or e.g. i12345)" autocomplete="off" maxlength="40"')}
      ${tip('Your API key is encrypted locally with vault.key and excluded from backups. OpenHealth pulls 14 days immediately and backfills older history in the background.')}
      ${submit('Connect Intervals.icu', 'check')}</form>`)
  }
}
forms.connect = async (data, form) => {
  const id = form?.dataset.id || 'coros'
  const c = connectorById(id)
  if (c?.auth_type === 'oauth_dcr') {
    location.assign((await api(`connectors/${id}/authorize`, data)).url)
    return
  }
  const result = await api(`connectors/${id}/connect`, data)
  close(); await s.reload()
  toast(c?.capabilities?.bluetooth ? (result.scheduled ? 'Watch connected. Reading it now if it is nearby and free.' : 'Watch connected. Run the watch command on a computer near it to sync.')
    : `${c?.name || id} connected. Importing the past 14 days, then older history in the background.`)
}
actions.disconnect = id => {
  const cid = id || 'coros'
  const c = connectorById(cid)
  const name = c?.name || 'COROS'
  confirmDialog(`Disconnect ${name}?`, 'Stop sync and remove stored credentials. Existing health data will stay in your vault.', 'Disconnect', async () => {
    const result = await api(`connectors/${cid}/disconnect`, {})
    close(); await s.reload()
    toast(result.revoked ? `${name} disconnected` : `Disconnected locally. Revoke access in ${name} too.`)
  })
}
actions['sync-now'] = async () => {
  await api('connectors/sync', {})
  await s.reload()
  toast('Sync started. Data sources shows the result when it finishes.')
}
actions['sync-watch'] = async id => {
  if (connectorById(id)?.syncing) return toast('The watch is already syncing.')
  await api(`connectors/${id}/sync`, {})
  await s.reload()
  toast('Looking for the watch. Sync history shows the result when it finishes.')
}
actions['sync-options'] = id => {
  const cid = id || 'coros'
  const c = connectorById(cid)
  if (c?.syncing) return toast(`${c.name} is already syncing.`)
  modal(`Sync ${c?.name || 'device'} history`, `<form class="stack" data-form="sync" data-id="${esc(cid)}">${field('end', 'Last day', 'date', s.db.today, `max="${s.db.today}" required`)}
    ${field('days', 'Days to retrieve (1–31)', 'number', 7, 'min="1" max="31" required')}
    <p>Backfill earlier dates or refresh late uploads. Identical data will not create new entries.</p>${submit('Sync dates', 'sync')}</form>`)
}
forms.sync = async (data, form) => {
  const cid = form?.dataset.id || 'coros'
  await api(`connectors/${cid}/sync`, data)
  close(); await s.reload()
  toast('Sync started. Data sources shows the result when it finishes.')
}
actions.extra = id => {
  const cid = id || 'coros'
  const c = connectorById(cid)
  modal(`Archive more ${c?.name || 'COROS'} data`, `<form class="stack" data-form="extra" data-id="${esc(cid)}">
  <p>Save additional read-only tool responses, including high-resolution samples. Responses are saved under Files & export, not substituted for daily readings.</p>
  ${select('tool', 'COROS read tool', c?.extras || s.db.extras)}
  ${area('params', 'Arguments (JSON)', JSON.stringify({ startDate: s.db.today.replaceAll('-', '') }), 'required')}
  <a class="text-link" href="https://github.com/coroslab/COROS-MCP/blob/main/docs/en/tools.md" target="_blank" rel="noreferrer">Tool arguments and limits ${icon('upRight', 15)}</a>
  ${tip('FIT downloads share a COROS limit of 50 files per 24 hours. Use a cursor in a new request for paged results.')}
  ${submit('Fetch and archive', 'download')}</form>`)
}
forms.extra = async (data, form) => {
  const cid = form?.dataset.id || 'coros'
  const r = await api(`connectors/${cid}/extra`, { tool: data.tool, arguments: JSON.parse(data.params) })
  await s.reload()
  modal('Reply archived', `<div class="stack">${original(r)}<p>Open sync history for details about any imported FIT sessions.</p></div>`)
}
actions.import = () => {
  if (!owner()) return
  modal('Import health data', `<form class="stack" data-form="import">
    ${importSources()}
    <label class="drop-zone">${icon('upload', 30)}<b>Drop files here or choose files</b>
      <small>FIT, FIT.GZ, TCX, GPX, ZIP, XML, CSV or JSON · up to 500 MiB each</small>
      <input required type="file" name="files" multiple accept=".fit,.gz,.tcx,.gpx,.xml,.zip,.csv,.json"></label>
    ${select('csv_units', 'Garmin / single-distance Strava CSV units', [['metric', 'Kilometers'], ['us', 'Miles']], s.db.profile.units)}
    ${tip('Originals are kept on this server, including GPS and any unmapped fields. Repeat uploads update matching records instead of adding them twice.')}
    <div id="import-results" class="stack tight" aria-live="polite"></div>
    <footer>${button('import-guide', 'View formats', 'info', 'text-link')}${submit('Import files', 'upload')}</footer></form>`)
  const zone = $('.drop-zone')
  zone.ondragover = e => { e.preventDefault(); zone.classList.add('over') }
  zone.ondragleave = () => zone.classList.remove('over')
  zone.ondrop = e => { e.preventDefault(); zone.classList.remove('over'); $('input', zone).files = e.dataTransfer.files }
}
forms.import = async (_, form, fd) => {
  const output = $('#import-results')
  output.replaceChildren()
  for (const file of fd.getAll('files')) {
    const p = document.createElement('p')
    p.textContent = `Reading ${file.name}…`
    output.append(p)
    const body = new FormData()
    body.append('file', file)
    body.append('csv_units', fd.get('csv_units'))
    try {
      if (file.size > 500 * 1024 ** 2) throw new Error('Over 500 MiB. Split this file into smaller exports.')
      const result = await api('import', body)
      p.textContent = `${file.name}: ${result.added} added, ${result.changed} updated, ${result.unchanged} unchanged. ${result.notes.join(' ')}`
    } catch (e) {
      p.className = 'error'
      p.textContent = `${file.name}: ${e.message}`
    }
  }
  form.reset()
  await s.reload()
  if (s.db.days.length) output.insertAdjacentHTML('beforeend', button('latest', 'See latest measurements', 'arrow'))
}
actions.latest = () => { s.day = s.db.days.at(-1).day; close(); location.hash = 'overview'; s.render() }
actions.export = fmt => { if (owner()) location.assign(`/api/export/${fmt}`) }
actions.clients = async () => {
  if (!owner()) return
  const list = await api('clients')
  modal('Personal access tokens', `<div class="stack">${list.map(c => `<div class="line-item">
    <div class="grow"><b>${esc(c.name)} · ${esc(c.scope)}</b><small>Last used: ${timestamp(c.used)}</small></div>
    ${button('revoke', 'Revoke', 'trash', 'btn compact', c.id)}</div>`).join('') || '<p>No apps have access.</p>'}
    ${button('create-token', 'New token', 'plus')}</div>`)
}
actions['create-token'] = () => {
  if (!owner()) return
  modal('Create personal token', `<form data-form="token" class="stack">
    ${field('name', 'App name', 'text', '', 'maxlength="70" required')}
    ${select('scope', 'Permission', [['read', 'Read metrics and workouts'], ['write', 'Write from this app only'], ['both', 'Read and write']])}
    ${submit('Create token', 'lock')}</form>`)
}
forms.token = async data => {
  const r = await api('clients', data)
  modal('Save this token now', `<div class="stack"><p>Only displayed once. Store it privately in your app.</p><pre>${esc(r.token)}</pre>${button('close', 'Done', 'check', 'btn primary')}</div>`)
}
actions.revoke = id => confirmDialog('Revoke access?', 'The client loses access immediately. Its imported entries will stay.', 'Revoke', async () => {
  await api(`clients/${id}`, undefined, 'DELETE')
  await actions.clients()
})
function pager(act, offset, length, page = 50) {
  return `<footer>${offset ? button(act, 'Previous', 'left', 'btn', Math.max(0, offset - page)) : ''}
    ${length === page ? button(act, 'Next', 'right', 'btn', offset + page) : ''}</footer>`
}
actions.files = async (n = 0) => {
  if (!owner()) return
  const list = await api(`files?offset=${n}`)
  modal('Original files', `<div class="stack">${list.map(f => `<div class="line-item"><div class="grow"><b>${esc(f.name)}</b>
    <small>${esc(f.category)} · ${fmt(f.size / 1024)} KiB · ${timestamp(f.created)}</small></div>
    ${original({ file: f.sha })}${small('delete-file', 'Delete original', 'trash', f.sha)}</div>`).join('') || '<p>No more originals.</p>'}
    ${pager('files', +n, list.length)}</div>`, 'wide')
}
actions['delete-file'] = sha => confirmDialog('Remove original file?', 'This removes the uploaded bytes, not the measurements and notes extracted from them.', 'Delete file',
  () => mutate(`files/${sha}`, undefined, 'Original removed', 'DELETE'))
actions.history = async n => {
  if (!owner()) return
  const list = await api(`history?offset=${n}`)
  modal('Sync history', `${runList(list) || '<p>No more attempts.</p>'}${pager('history', +n, list.length)}`, 'wide')
}
function sourceActions(i) {
  if (i.kind === 'chat') return button('coach-resume', 'Open conversation', 'coach', 'btn compact', i.conversation || i.id)
  if (i.kind === 'memory') return button('coach-memory', 'Open memory.md', 'records', 'btn compact')
  const ask = ['daily', 'activity'].includes(i.kind) ? button('coach-attach', 'Ask Coach', 'coach', 'btn compact', `source:${i.id}`) : ''
  return ask + rowActions(i, !['event', 'custom_chart', 'race_result'].includes(i.kind))
}
actions.raw = async (n = 0) => {
  if (!owner()) return
  const list = await api(`entries?offset=${n}&limit=30`)
  modal('Source records', `<p>All saved values before dashboard merging, newest date first.</p>
    ${list.map(i => `<details class="run"><summary>${fullDate(i.day)} · ${esc(i.kind)} · ${esc(i.source)}</summary>
      <pre>${esc(JSON.stringify(i, null, 2))}</pre><footer>${sourceActions(i)}</footer></details>`).join('') || '<p>No more entries.</p>'}
    ${pager('raw', +n, list.length, 30)}`, 'wide')
}

function themePicker(selected) {
  const rings = [2, 1, 3, 4, 5].map((series, i) => `<g transform="translate(${78 + i * 27} 37)">
    <circle r="8" stroke="var(--ink)" opacity=".1"/>
    <circle r="8" stroke="var(--series-${series})" stroke-dasharray="${[29, 41, 37, 33, 23][i]} 51" transform="rotate(-90)"/></g>`).join('')
  const preview = `<span class="brand-mark"></span>
    <svg viewBox="0 0 208 104" fill="none">
      <path stroke="var(--ink)" opacity=".12" d="M54 0v104"/>
      <rect x="6" y="27" width="42" height="13" rx="5" fill="var(--surface)"/>
      <g stroke-linecap="round">
        <path stroke="var(--brand)" stroke-width="3.5" d="M28 15h13M13 33.5h22M175 13h19"/>
        <path stroke="var(--ink)" opacity=".28" stroke-width="3.5" d="M13 48h26M13 59h18M13 70h22M13 92h17M67 13h38"/>
        <rect x="63" y="22" width="136" height="31" rx="7" fill="var(--surface)"/>
        <g stroke-width="3.8">${rings}</g>
        <rect x="63" y="59" width="78" height="37" rx="7" fill="var(--surface)"/>
        <path stroke="var(--ink)" opacity=".16" d="M71 70h62M71 78h62M71 86h62"/>
        <path stroke="var(--brand)" stroke-width="2.8" stroke-linejoin="round" d="m71 85 11-8 11 4 10-12 10 6 9-4 10-5"/>
        <rect x="147" y="59" width="52" height="37" rx="7" fill="var(--surface)"/>
        <path stroke="var(--series-3)" stroke-width="5" d="M157 87v-7m8 7V75m8 12V69m8 18V76m8 11V66"/>
      </g>
    </svg>`
  return `<section class="full theme-picker" aria-labelledby="theme-title">
    <div class="row"><h3 id="theme-title">Color theme</h3>
      <small>${s.db.demo ? 'Preview only · try it across the demo' : 'Preview instantly · Save settings to keep'}</small></div>
    <div class="theme-grid" role="radiogroup" aria-labelledby="theme-title">
      ${Object.entries(s.db.palettes).map(([id, name]) => `<label class="theme-option">
        <input type="radio" name="palette" value="${esc(id)}" data-change="appearance" ${id === selected ? 'checked' : ''}>
        <span class="theme-card">
          <span class="theme-art" data-palette="${esc(id)}" aria-hidden="true">${preview}</span>
          <span class="theme-caption">${esc(name)}${icon('check', 16)}</span>
        </span></label>`).join('')}
    </div>
  </section>`
}
changes.appearance = el => {
  const { theme, palette } = el.form.elements
  window.setTheme(theme.value, palette.value, false)
}
export function settings() {
  const p = s.db.profile, c = s.db.capabilities
  const appearance = s.db.demo ? document.documentElement.dataset : p
  return `<article class="panel">${cap('Preferences')}
    <form data-form="profile" class="stack prefs">
      <div class="grid">
      <h3 class="full group-title">Profile</h3>
      ${field('name', 'Name', 'text', p.name, 'required maxlength="45"')}
      ${field('timezone', 'Time zone', 'text', p.timezone, 'required list="zones"')}
      ${field('birth_date', 'Birth date (optional, for movement age)', 'date', p.birth_date, `max="${s.db.today}"`)}
      <small class="full">Your name is only used for the greeting and profile menu. Match the time zone to your wearable account; a change applies to new imports, not to days already stored.</small>
      <h3 class="full group-title">Goals</h3>
      ${durationField('sleep_goal', 'Sleep goal', p.sleep_goal)}
      ${field('step_goal', 'Step goal', 'number', p.step_goal, 'min="100" required')}
      ${field('kcal_goal', 'Active calorie goal (kcal)', 'number', p.kcal_goal, 'min="50" max="20000" required')}
      ${area('focus', 'Current goal', p.focus, 'maxlength="500"')}
      <h3 class="full group-title">Display</h3>
      ${select('units', 'Units', UNIT_CHOICES, p.units || 'us')}
      ${select('theme', 'Appearance', [['light', 'Light'], ['dark', 'Dark'], ['system', 'System (match device)']], appearance.theme, 'data-change="appearance"')}
      ${themePicker(appearance.palette)}
      <h3 class="full group-title">Device sync</h3>
      ${select('sync_minutes', 'Check connected devices for new data', [[0, 'Off'], [15, 'Every 15 minutes'], [30, 'Every 30 minutes'], [60, 'Every hour'], [180, 'Every 3 hours']], p.sync_minutes)}
      <small class="full">Runs on the server, even with the browser closed. Turning it off also pauses background history imports.</small>
      <label class="check full"><input name="auto_fit" type="checkbox" ${p.auto_fit ? 'checked' : ''}>Also download the original recording (FIT) for new runs and rides</label>
      <small class="full">Adds GPS routes, laps and second-by-second charts for COROS and Garmin Connect. Requests are rate-capped daily.</small>
      <label class="check full"><input name="sleep_samples" type="checkbox" ${p.sleep_samples ? 'checked' : ''}>Match COROS sleep stages with heart rate samples during sync</label>
      <small class="full">Downloads detailed sleep and pulse data for COROS synced dates. The lowest sleeping heart rate is only shown when sleep intervals can be identified.</small>
      <h3 class="full group-title">Source priority</h3>
      ${(() => {
        const known = [...new Set([...connectorList().map(item => item.source), ...Object.keys(s.db.sources || {}), 'FIT', 'Apple Health'])].filter(name => name && name !== 'Manual')
        const choices = [['', 'Automatic (default)'], ...known.map(name => [name, name])]
        const prefs = p.source_preferences || {}
        return [
          ['pref_sleep', 'Sleep & stages', prefs.sleep || ''],
          ['pref_hrv_rhr', 'HRV, resting HR & stress', prefs.hrv_rhr || ''],
          ['pref_steps', 'Steps, active calories & exercise', prefs.steps || ''],
          ['pref_body', 'Weight & VO₂ max', prefs.body || ''],
          ['pref_activity', 'Workouts (when summaries overlap)', prefs.activity || ''],
        ].map(([name, label, value]) => select(name, label, choices, value)).join('')
      })()}
      <small class="full">Manual entries always take precedence. Choose a preferred device per category when using multiple wearables (for example, one device for sleep and another for workouts).</small></div>
      <datalist id="zones">${['UTC', ...(Intl.supportedValuesOf?.('timeZone') || [])].map(z => `<option value="${esc(z)}"></option>`).join('')}</datalist>
      <footer>${submit('Save settings', 'check')}</footer>
    </form></article>
    <article class="panel stack">${cap('Coach memory', button('coach-memory', 'View & edit memory.md', 'records', 'btn compact'))}
      <p>Your saved preferences, workouts and data sources update one profile. Edit the notes or ask Coach to remember a preference.</p>
    </article>
    <article class="panel stack">${cap('AI provider', button('provider', c.ai ? 'Change provider' : 'Connect AI', 'coach', 'btn compact'))}
      <p>${c.ai ? `${esc(c.provider_name)} · <b>${esc(c.model)}</b>` : 'Use local statistics alone, or connect Claude, Ollama or another model for coaching and personalized planning.'}</p>
      ${c.provider_error ? tip(esc(c.provider_error)) : ''}
      <small>Race forecasts, health charts and scores run locally. Cloud model requests require your permission. Dictation uses a separate speech service or your iPhone keyboard.</small>
    </article>
    <article class="panel">${cap('AI overview')}
      <form data-form="overview-settings" class="stack">
        ${area('overview_prompt', 'System prompt', p.overview_prompt || s.db.overview.default_prompt, 'maxlength="8000"')}
        <small>These are the complete instructions for the Overview greeting, not Coach chat. The model receives this prompt, your goals, daily readings, workout summaries, baselines and the previous seven days’ averages. It doesn’t receive your name, chat or memory notes.</small>
        ${c.ai ? `<label class="check"><input type="checkbox" name="overview_auto" ${s.db.overview.automatic ? 'checked' : ''}>
          <span>Automatically send this data to ${esc(c.provider_name)}${c.remote ? ` (${esc(c.destination)})` : ''} once a day when I open today’s Overview with readings.${c.remote ? ' API charges may apply.' : ''}</span></label>` :
          '<small>Connect an AI provider to generate overviews. Until then, the greeting uses a local summary.</small>'}
        <footer>${button('overview-default', 'Restore default', '', 'btn ghost')}${submit('Save overview', 'check')}</footer>
      </form></article>
    <article class="panel stack">${cap('Privacy & integrations')}
    ${[['Whisper · dictation', c.voice], ['Web services · devices', c.online]].map(([name, on]) =>
      `<div class="row"><span>${name}</span>${pill(s.db.demo ? 'Demo' : on ? 'Enabled' : 'Off', on ? 'teal' : 'neutral')}</div>`).join('')}
    <p>No tracking scripts or cloud account. Optional endpoints are controlled on the server. Keep the database on an encrypted volume and use HTTPS on other devices.</p>
    <div class="row">${button('phone', 'Connect your phone', 'upRight')}${button('export', 'Back up vault', 'download')}${button('clients', 'App tokens', 'code')}</div></article>
    ${backupControls()}<article class="panel stack">${cap('Manage vault')}
    <div class="row">${button('password', 'Change passphrase', 'lock')}${button('recovery-key', s.db.has_recovery_key ? 'Replace recovery key' : 'Create recovery key', 'shield')}
    ${s.db.demo ? button('setup', 'Use my data', 'arrow') : button('logout', 'Lock vault', 'lock')}
    ${button('erase', 'Erase health data', 'trash', 'btn danger')}</div></article>`
}
actions.phone = async () => {
  if (!owner()) return
  const { url, qr } = await api('phone')
  modal('Connect your phone', `<div class="stack">
    ${url ? `<p>Scan this address with your phone’s camera, then unlock the vault. The code contains only the address, not your passphrase or a sign-in token.</p>
      <img class="phone-qr" src="${esc(qr)}" alt="QR code for the vault address below">
      <pre>${esc(url)}</pre>
      <small>On a private network, connect the phone to that network first. For Tailscale, sign in to the same tailnet.</small>
      ${tip('In Safari, choose Share → Add to Home Screen. The shortcut needs a connection to your server.')}` :
      `<p>This address only works on this computer. Keep the server running and give it a private HTTPS address first.</p>
      <h3>Using Docker?</h3><p>Use the private Tailscale Compose option. It sets your address automatically.</p>
      <h3>Running directly?</h3><p>Install Tailscale on both devices. On the computer running OpenHealth, run:</p>
      <pre>tailscale serve --bg ${esc(location.origin)}</pre>
      <p>Set <code>OPENHEALTH_ORIGIN</code> to the HTTPS address it prints and restart OpenHealth. Reopen Settings at that address for a QR code.</p>
      <a class="text-link" href="https://github.com/jordanhilado/OpenHealth/blob/main/docs/setup.md#private-phone-access-with-tailscale" target="_blank" rel="noreferrer">Private setup instructions ${icon('upRight', 16)}</a>
      ${tip('Do not forward the dashboard port or enable public Funnel.')}`}
    ${button('close', 'Done', 'check', 'btn primary')}</div>`, 'narrow')
}
forms.profile = async data => {
  if (!owner()) return
  const goal = Number(data.sleep_goal)
  if (data.sleep_goal === '' || goal < 180 || goal > 840) throw new Error('Sleep goal must be between 3h 0m and 14h 0m.')
  const source_preferences = {}
  for (const key of ['sleep', 'hrv_rhr', 'steps', 'body', 'activity']) {
    const val = data[`pref_${key}`]
    if (val) source_preferences[key] = val
    delete data[`pref_${key}`]
  }
  await mutate('profile', { ...data, sync_minutes: Number(data.sync_minutes), auto_fit: !!data.auto_fit, sleep_samples: !!data.sleep_samples, source_preferences }, 'Settings saved')
}
actions['overview-default'] = (_, btn) => {
  const prompt = btn.form.elements.overview_prompt
  prompt.value = s.db.overview.default_prompt
  prompt.focus()
}
forms['overview-settings'] = data => {
  const automatic = !!data.overview_auto
  return mutate('profile', { overview_prompt: data.overview_prompt === s.db.overview.default_prompt ? '' : data.overview_prompt,
    overview_auto: automatic, overview_target: s.db.overview.target, consent: automatic }, 'Overview settings saved')
}
actions.provider = () => {
  if (!owner()) return
  const c = s.db.capabilities
  const choices = c.ai_choices.map(p => [p.id, p.label])
  if (c.ollama) choices.push(['ollama', 'Ollama · server configuration'])
  choices.push(['off', 'Disable AI and remove saved key'], ['server', 'Remove saved key and use server settings'])
  modal('AI provider', `<form class="stack" data-form="provider">
    ${select('provider', 'Provider', choices, c.provider || 'anthropic', 'data-change="provider"')}
    <div class="stack" id="provider-fields"></div>
    ${field('password', 'Confirm vault passphrase', 'password', '', 'required autocomplete="current-password"')}
    <small>Saving replaces the previous vault key for AI. No request is sent to a model until you explicitly use it.</small>
    <footer>${button('close', 'Cancel')}${submit('Save provider', 'lock')}</footer></form>`)
  changes.provider($('[name=provider]', $('#modal')))
}
changes.provider = el => {
  const c = s.db.capabilities, p = c.ai_choices.find(item => item.id === el.value)
  $('#provider-fields').innerHTML = !p ? '' : `
    ${field('model', 'Model ID', 'text', c.provider === p.id ? c.model : p.model, 'required autocapitalize="none" spellcheck="false" maxlength="150"')}
    ${field('api_key', `${p.label} API key`, 'password', '', 'required autocomplete="off" autocapitalize="none" spellcheck="false"')}
    ${p.id === 'anthropic' ? tip('Claude Max: link your Console organization in <a href="https://claude.ai/settings/billing" target="_blank" rel="noreferrer">Billing</a>, then create a <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noreferrer">Claude API key</a> there. API credits and usage are separate from chat limits.') : ''}
    <small>Use only your own key. It is encrypted on this server, never shown again or included in exported backups. Provider terms and billing apply.</small>`
}
forms.provider = async data => {
  await api('inference', data)
  actions['coach-reset']()
  close(); await s.reload()
  toast('Provider settings saved')
}
actions.password = () => {
  if (!owner()) return
  modal('Change passphrase', `<form data-form="password" class="stack">${field('current', 'Current passphrase', 'password', '', 'required autocomplete="current-password"')}
    ${field('password', 'New passphrase', 'password', '', 'required minlength="12" autocomplete="new-password"')}
    ${field('confirm', 'Repeat new passphrase', 'password', '', 'required autocomplete="new-password"')}
    ${submit('Change and sign out other sessions', 'lock')}</form>`)
}
forms.password = data => {
  if (data.confirm !== data.password) throw new Error('Passphrases do not match.')
  return mutate('password', data, 'Passphrase changed')
}
export function showRecoveryKey(key) {
  modal('Save your recovery key', `<div class="stack">
    <p>This key is shown just once. Anyone with it can reset your passphrase. Save it separately from your vault, for example in a password manager.</p>
    <pre id="recovery-key">${esc(key)}</pre>
    ${button('copy-text', 'Copy recovery key', 'code')}
    <small>It works once and cannot decrypt a backup. Lost it? Replace it in Settings while you know your passphrase.</small>
    ${button('close', 'I’ve saved my key', 'check', 'btn primary')}</div>`, 'narrow')
}
actions['recovery-key'] = () => {
  if (!owner()) return
  modal('New recovery key', `<form class="stack" data-form="recovery-key">
    <p>Creating a key immediately invalidates the previous one. Keep the new key somewhere private.</p>
    ${field('current', 'Current passphrase', 'password', '', 'required autocomplete="current-password"')}
    ${submit('Create new key', 'shield')}</form>`, 'narrow')
}
forms['recovery-key'] = async data => {
  const result = await api('recovery-key', data)
  showRecoveryKey(result.recovery_key)
  await s.reload()
}
actions.erase = () => {
  if (!owner()) return
  modal('Erase all health data?', `<form data-form="erase" class="stack">
    <p>This permanently removes records, files, tokens, history and integrations from this vault and turns off daily backups. Your sign-in, name and time zone stay. It does not delete remote data or existing backups.</p>
    ${field('password', 'Passphrase', 'password', '', 'autocomplete="current-password" required')}
    ${field('confirm', 'Type ERASE to confirm', 'text', '', 'required pattern="ERASE"')}
    <footer>${button('close', 'Cancel')}<button type="submit" class="btn danger">Erase data</button></footer></form>`)
}
forms.erase = async data => {
  const r = await api('erase', data)
  actions['coach-reset']()
  close(); s.filters = {}
  await s.reload()
  toast(r.revoked ? 'Health data erased' : 'Erased locally. Revoke access on connected providers too.')
}
