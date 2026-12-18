import { $, s, actions, forms, changes, api, icon, badge, action, button, small, cap, blank, esc, field, select,
  area, modal, close, bindDialog, shortDate, dateSpan, timestamp, items, pill, tip, submit, owner, shift, showError,
  confirmDialog, modelOption, consentField } from './ui.js'
import { references, mentionAt, pickData } from './mentions.js'

const drafts = new Map()
let panel, index, current = '', browsing = false, sending = false
const conversation = id => s.db.coach.conversations.find(c => c.id === id)
const newChat = () => button('coach-new', 'New chat', 'plus', 'btn primary')
const starter = (prompt, glyph) => `<button class="line-item" ${action('coach-prompt', prompt)}>
  ${icon(glyph, 18)}<span class="grow">${esc(prompt)}</span>${icon('arrow', 16)}</button>`
const suggestions = starter('Compare sleep and HRV over the past 30 days', 'sleep') +
  starter('Which was my longest run?', 'run') + starter('Review my training plan', 'training')

function historyList() {
  const chats = s.db.coach.conversations
  if (!chats.length) return blank('coach', 'No conversations yet', 'Start a chat to save it here. Pin the ones you want to keep close.')
  return `<div class="chat-list">${chats.map((c, i) => `
    ${!i || c.pinned !== chats[i - 1].pinned ? `<h4>${c.pinned ? 'Pinned' : 'Recent'}</h4>` : ''}
    <div class="chat-row">
      <button class="grow" ${action('coach-resume', c.id)}><b>${esc(c.title)}</b>
        <small>${esc(timestamp(c.updated))} · ${c.turns.length} ${c.turns.length === 1 ? 'turn' : 'turns'}</small></button>
      ${small('coach-pin', c.pinned ? 'Unpin conversation' : 'Pin conversation', 'pin', c.id)}
      ${small('coach-rename', 'Rename conversation', 'edit', c.id)}
      ${small('coach-delete', 'Delete conversation', 'trash', c.id)}
    </div>`).join('')}</div>`
}

export function coach() {
  const next = items('scheduled').filter(i => i.day >= s.db.today && !i.done && !i.paused).at(-1)
  const last = items('activity')[0]
  return `<div class="coach-layout"><div class="stack">
    <article class="panel">${cap('Ask Coach', newChat())}
      <p>Ask about your whole history or type <b>@</b> to compare specific workouts, days and records.</p>
      ${suggestions}
    </article>
    <article class="panel">${cap('Conversations')}${historyList()}</article></div>
    <div class="stack"><article class="panel stack">
      ${cap('Memory', badge('records', 'blue'))}
      <b>memory.md</b><p>One editable profile with your preferences, training plan, data sources and notes from chats.</p>
      ${button('coach-memory', 'View & edit memory', 'edit')}
    </article><article class="panel">${cap('Quick start')}
      ${[last, next].filter(Boolean).map(i => `<button class="line-item" ${action('coach-attach', `entry:${i.id}`)}>
        ${badge(i.kind === 'activity' ? 'activity' : 'calendar')}<span class="grow"><small>${i.kind === 'activity' ? 'Latest activity' : 'Next workout'} · ${shortDate(i.day)}</small>
        <b>${esc(i.title || i.sport)}</b></span>${icon('arrow', 16)}</button>`).join('')}
      ${button('make-plan', 'Build a training plan', 'training', 'btn compact')}
    </article>
    <small>${s.db.capabilities.ai ? `Choose ${esc(s.db.capabilities.provider_name)} in the chat for free-form replies.` :
      'Local statistics need no key. Connect a model in <a href="#settings">Settings</a> for free-form replies.'}
      Verify answers against your records. Coach is not medical advice.</small></div></div>`
}

// Escape first. Render a small text-only Markdown subset without embedding links, images or HTML.
function markdown(value) {
  return esc(value).replace(/^#{1,4} (.+)$/gm, '<strong class="coach-heading">$1</strong>')
    .replace(/^(\s*)- /gm, '$1• ').replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
}

function memoryView() {
  const doc = s.db.coach.memory
  modal('memory.md', `<div class="stack">
    <div class="row">${button('coach-edit', 'Edit memory', 'edit', 'btn primary')}
      ${s.db.demo ? pill('Demo') : `<a class="btn" href="/api/coach/memory.md" download>${icon('download', 17)}Download</a>`}</div>
    <p>Ask Coach to “remember that…” or state a preference like “I prefer morning runs.” Chat notes are linked to their conversations until you edit them.</p>
    <small>Live sections follow <a href="#settings">Settings</a>, your <a href="#training">training plan</a> and <a href="#sources">data sources</a>.</small>
    <div class="coach-copy">${markdown(doc.markdown)}</div></div>`, 'wide')
}
actions['coach-memory'] = async () => {
  if (!s.db.demo) s.db.coach = await api('coach')
  memoryView()
}
actions['coach-edit'] = () => {
  if (!owner()) return
  const doc = s.db.coach.memory
  modal('Edit memory.md', `<form data-form="coach-memory" class="stack" data-revision="${esc(doc.revision)}">
    ${area('notes', 'Notes · Markdown', doc.notes, `autofocus maxlength="${Math.max(64000, doc.notes.length)}" placeholder="Goals, preferences, constraints or coaching style…"`)}
    <small>Change or remove any note, including ones saved from chat. Preferences, workouts and data sources stay linked to the vault.</small>
    <footer>${button('coach-cancel-edit', 'Cancel')}${submit('Save memory', 'check')}</footer></form>`, 'wide')
}
actions['coach-cancel-edit'] = memoryView
forms['coach-memory'] = async (data, form) => {
  s.db.coach.memory = await api('coach/memory', { notes: data.notes, revision: form.dataset.revision }, 'PUT')
  memoryView()
}

async function reloadCoach() {
  s.db.coach = await api('coach')
  if (s.page === 'coach') s.render()
  refreshCoach()
}
async function editChat(id, data) {
  await api(`coach/conversations/${encodeURIComponent(id)}`, data, data ? 'PUT' : 'DELETE')
  if (!data) drafts.delete(id)
  close()
  await reloadCoach()
}
actions['coach-pin'] = id => editChat(id, { pinned: !conversation(id).pinned })
actions['coach-rename'] = id => modal('Rename conversation', `<form class="stack" data-form="coach-rename" data-id="${esc(id)}">
  ${field('title', 'Title', 'text', conversation(id).title, 'required maxlength="120" autofocus')}
  <footer>${button('close', 'Cancel')}${submit('Save', 'check')}</footer></form>`, 'narrow')
forms['coach-rename'] = (data, form) => editChat(form.dataset.id, data)
actions['coach-delete'] = id => confirmDialog(`Delete “${conversation(id).title}”?`,
  'This deletes the whole conversation and notes learned only from it. Your edited notes and health records stay.',
  'Delete conversation', () => editChat(id))

function draft() {
  if (!drafts.has(current)) {
    const last = conversation(current)?.turns.at(-1)
    drafts.set(current, { text: '', refs: [...(last?.refs || [])], from: last?.from || '', to: last?.to || '',
      mode: last?.mode === s.db.capabilities.provider && last?.mode ? last.mode : 'local' })
  }
  return drafts.get(current)
}
const referenceIndex = () => index ??= references(s.db)
function refTitle(ref) {
  const refs = referenceIndex()
  return refs.get(ref)?.label || refs.get(ref.replace('entry:', 'source:'))?.label || 'Unavailable record'
}
function scope() {
  const d = draft()
  if (!d.refs.length) {
    const dates = d.from && d.to ? dateSpan(d.from, d.to) : d.from ? `From ${d.from}` : d.to ? `Through ${d.to}` : 'All dates'
    return button('coach-dates', dates, 'calendar', 'btn compact')
  }
  return d.refs.map(ref => `<button type="button" class="coach-chip blue" ${action('coach-remove', ref)}
    aria-label="Remove ${esc(refTitle(ref))}"><span>${esc(refTitle(ref))}</span>${icon('close', 14)}</button>`).join('')
}
function updateScope() {
  $('.coach-scope', panel).innerHTML = scope()
  const prompts = $('.coach-intro > div', panel)
  if (prompts) prompts.innerHTML = starters()
  const privacy = $('.coach-private', panel)
  if (privacy) privacy.hidden = !!draft().refs.length
  updateSharing()
}
function updateSharing() {
  const summary = $('.coach-sharing summary', panel)
  if (summary) summary.textContent = sharingLabel()
  const consent = $('[name=consent]', panel)
  if (consent) consent.checked = false
}
function sharingLabel() {
  const d = draft()
  const scope = d.refs.length ? 'Selections & notes' : d.private ? 'Summaries & private records' : 'Summaries'
  return `Context: ${scope}${d.memory ? ' + memory.md' : ''}`
}
function attach(ref) {
  const d = draft()
  if (d.refs.includes(ref)) return
  if (d.refs.length >= 12) throw new Error('Choose up to 12 records or days.')
  d.refs.push(ref)
  updateScope()
}
actions['coach-remove'] = ref => {
  draft().refs = draft().refs.filter(i => i !== ref)
  updateScope()
}
actions['coach-dates'] = () => {
  const d = draft()
  modal('Search dates', `<form class="stack" data-form="coach-dates">
    <div class="chips">${[['Today', 1], ['7 days', 7], ['30 days', 30], ['All dates', 0]]
      .map(([label, n]) => button('coach-period', label, '', 'btn compact', n)).join('')}</div>
    <div class="grid">${field('from', 'From', 'date', d.from || shift(s.db.today, -6), 'required')}
    ${field('to', 'Through', 'date', d.to || s.db.today, 'required')}</div>
    <footer>${button('close', 'Cancel')}${submit('Use dates', 'check')}</footer></form>`)
}
actions['coach-period'] = n => forms['coach-dates'](+n ? { from: shift(s.db.today, 1 - n), to: s.db.today } : { from: '', to: '' })
forms['coach-dates'] = ({ from, to }) => {
  if (from > to) throw new Error('The start date follows the end date.')
  Object.assign(draft(), { from, to })
  close()
  updateScope()
}

function starters() {
  const d = draft()
  if (d.refs.length > 1) return starter('Compare these records', 'trends')
  if (d.refs.length) return starter('Summarize this record', 'records')
  if (d.from || d.to) return starter('Give me a summary for these dates', 'calendar')
  return suggestions
}
function messages(chat) {
  if (!chat) return `<div class="coach-intro stack">${badge('coach')}<h2>What would you like to know?</h2>
    <p>Search your history or use <b>@</b> to focus on one or more records. Selections stay attached for follow-ups.</p>
    <div>${starters()}</div>
    <small>“Remember that…” adds a note to <button type="button" class="text-link" ${action('coach-memory')}>memory.md</button>.</small>
    ${s.db.capabilities.ai ? '' : '<small>For free-form coaching, connect a model in <a href="#settings">Settings</a>.</small>'}</div>`
  return chat.turns.map(i => {
    const label = i.mode === 'local' ? 'Local statistics' : s.db.capabilities.ai_choices?.find(c => c.id === i.mode)?.label || i.mode
    return `<article class="coach-turn">
      <div class="coach-question">${i.refs?.length ? `<small>${i.refs.map(ref => esc(refTitle(ref))).join(' · ')}</small>` :
        i.from && i.to ? `<small>${dateSpan(i.from, i.to)}</small>` : ''}${esc(i.question)}</div>
      <small class="coach-byline">${icon('coach', 15)}${esc(label)} · ${timestamp(i.updated)}</small>
      <div class="coach-copy">${markdown(i.answer)}</div></article>`
  }).join('')
}

function composer() {
  const d = draft(), c = s.db.capabilities
  if (!c.ai || d.mode !== c.provider) d.mode = 'local'
  const model = d.mode !== 'local'
  return `<form class="coach-compose" data-form="ask">
    <fieldset ${sending ? 'disabled' : ''}>
    <div class="coach-scope">${scope()}</div>
    <textarea id="question" name="question" aria-label="Message Coach" rows="2" maxlength="2000"
      placeholder="Ask Coach or type @ to add data" required>${sending ? '' : esc(d.text)}</textarea>
    <div class="coach-tools">
      <button type="button" class="icon-btn" title="Attach data" aria-label="Attach data" ${action('coach-pick')}>@</button>
      ${small('dictate', 'Dictate', 'mic')}
      ${c.ai ? select('mode', 'Answer with', [['local', 'Local stats'], ...modelOption()], d.mode, 'data-change="coach-mode"') :
        '<a href="#settings" class="text-link" title="Connect a model in Settings">Local stats</a>'}
      <button class="btn primary" type="submit" aria-label="Send message" title="Send message">${icon('send', 17)}</button>
    </div>
    ${c.ai ? `<div class="coach-sharing" ${model ? '' : 'hidden'}>
      <details><summary>${sharingLabel()}</summary><div class="stack tight">
        <small>${esc(c.provider_name)} gets your question, goals, matching summaries or selected records (including notes), and recent turns in this chat.</small>
        <label class="check"><input name="memory" type="checkbox" ${d.memory ? 'checked' : ''}> Include memory.md excerpts</label>
        <label class="check coach-private" ${d.refs.length ? 'hidden' : ''}><input type="checkbox" name="private" ${d.private ? 'checked' : ''}> Search notes, journals & health records</label>
      </div></details>${consentField(model, 'Up to two calls per message.')}</div>` : ''}
    <small>${s.db.demo ? 'Demo · Set up or unlock your vault to send a message.' :
      'Verify answers against your data. Not medical advice.'}</small></fieldset></form>`
}

changes['coach-mode'] = el => {
  const d = draft()
  d.mode = el.value
  $('.coach-sharing', panel).hidden = el.value === 'local'
  changes['ai-select'](el)
}
function picker(query) {
  $('.coach-picker', panel)?.remove()
  pickData(panel, referenceIndex(), draft(), s.day, updateScope, query)
}
actions['coach-pick'] = () => picker()

function renderPanel() {
  if (!panel?.open) return
  const chat = conversation(current)
  panel.innerHTML = `<div class="coach-bar">
    <div class="grow"><small>${icon('coach', 16)}Coach</small><h2 id="chat-title">${browsing ? 'Conversations' : esc(chat?.title || 'New chat')}</h2></div>
    ${sending ? '' : small('coach-history', browsing ? 'Back to chat' : 'Conversations', browsing ? 'left' : 'clock')}
    ${small('coach-memory', 'View memory.md', 'records')}
    ${sending ? '' : small('coach-new', 'New chat', 'plus')}
    ${small('coach-close', 'Close Coach', 'close')}</div>
    ${browsing ? `<div class="coach-scroll">${historyList()}</div>` :
      `<div class="coach-scroll" role="log" aria-live="polite">${chat || !sending ? messages(chat) : ''}
        ${sending ? `<div class="coach-question">${esc(draft().text)}</div><p role="status">Reading your data…</p>` :
          draft().notice ? button('coach-memory', draft().notice, 'records', 'btn compact') : ''}</div>${composer()}`}`
  if (browsing) return
  const log = $('.coach-scroll', panel)
  if (chat || sending) log.scrollTop = log.scrollHeight
  const field = $('#question', panel)
  field.oninput = e => {
    const mention = mentionAt(field.value, field.selectionStart)
    if (mention && !e.isComposing) {
      field.setRangeText('', mention.start, field.selectionStart, 'end')
      picker(mention.query)
    }
    draft().text = field.value
  }
  field.onkeydown = e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      field.form.requestSubmit($('[type=submit]', field.form))
    }
  }
}

export function refreshCoach() {
  if (current && !conversation(current)) {
    drafts.delete(current)
    current = ''
  }
  if (!panel?.open) return
  index = null
  renderPanel()
}
function openPanel() {
  browsing = false
  close()
  if (!panel) {
    const drawer = panel = document.createElement('dialog')
    drawer.id = 'coach-panel'
    drawer.setAttribute('aria-labelledby', 'chat-title')
    document.body.append(drawer)
    bindDialog(drawer, () => {
      drawer.remove()
      if (panel === drawer) { panel = null; index = null }
    })
    drawer.onpointerdown = e => {
      if (!e.target.closest('.coach-picker')) $('.coach-picker', drawer)?.remove()
    }
    drawer.onkeydown = e => {
      if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); drawer.close() }
    }
    drawer.onchange = e => {
      if (['memory', 'private'].includes(e.target.name)) {
        draft()[e.target.name] = e.target.checked
        updateSharing()
      }
    }
    drawer.onclick = e => { if (e.target.closest('a[href^="#"]')) drawer.close() }
  }
  if (!panel.open) {
    if (matchMedia('(min-width: 1320px)').matches) panel.show()
    else panel.showModal()
  }
  refreshCoach()
  if (matchMedia('(pointer: fine)').matches) $('#question', panel)?.focus({ preventScroll: true })
}
actions['open-coach'] = openPanel
actions['coach-close'] = () => panel.close()
actions['coach-reset'] = () => {
  panel?.close()
  drafts.clear()
  current = ''
  sending = false
}
actions['coach-history'] = () => {
  if (sending) return
  browsing = !browsing
  renderPanel()
}
actions['coach-new'] = () => {
  if (sending) return
  current = ''
  drafts.delete('')
  openPanel()
}
actions['coach-resume'] = id => {
  if (sending) return
  current = id
  openPanel()
}
actions['coach-prompt'] = (prompt, btn) => {
  if (sending) return
  if (!panel?.contains(btn)) actions['coach-new']()
  draft().text = $('#question', panel).value = prompt
  $('#question', panel).focus()
}
actions['coach-attach'] = ref => {
  if (sending) return
  if (panel?.open) openPanel()
  else actions['coach-new']()
  attach(ref)
  $('#question', panel).focus()
}

forms.ask = async data => {
  if (!owner() || sending) return
  const d = draft()
  if (!data.question.trim()) throw new Error('Enter a question or a note to remember.')
  const model = d.mode !== 'local'
  const body = { question: data.question, conversation: current || null, mode: d.mode, refs: d.refs,
    from: d.from, to: d.to, memory: model && !!data.memory, private: model && !d.refs.length && !!data.private,
    consent: !!data.consent }
  sending = true
  renderPanel()
  try {
    const reply = await api('ask', body)
    if (d !== drafts.get(current)) return
    drafts.delete(current)
    current = reply.conversation
    d.text = ''
    d.notice = reply.memory_change !== reply.answer ? reply.memory_change : ''
    drafts.set(current, d)
    await reloadCoach()
  } catch (e) {
    if (d !== drafts.get(current)) return
    sending = false
    renderPanel()
    showError(e, $('#coach-panel form') || $('main'))
    return
  } finally {
    sending = false
  }
  renderPanel()
  if (matchMedia('(pointer: fine)').matches) $('#question')?.focus({ preventScroll: true })
}
actions.dictate = async () => {
  if (!owner()) return
  if (!s.db.capabilities.voice) {
    modal('Voice dictation', '<p>Configure OPENHEALTH_WHISPER with a self-hosted transcription server, or use your keyboard’s microphone to dictate into the question box.</p>')
    return
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('Recording requires a compatible browser on HTTPS or localhost.')
  modal('Voice dictation', `<div class="stack">${tip('Up to two minutes of audio go to your configured Whisper service when you transcribe. Audio is not saved by OpenHealth.')}
    ${button('record', 'Start recording', 'mic', 'btn primary')}</div>`)
}
actions.record = async (_, btn) => {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const release = () => stream.getTracks().forEach(t => t.stop())
  if (!btn.isConnected || !$('#modal').open) { release(); return }
  let recorder
  try { recorder = new MediaRecorder(stream) } catch (e) { release(); throw e }
  const chunks = []
  let send = false
  recorder.ondataavailable = e => chunks.push(e.data)
  recorder.onstop = async () => {
    release()
    clearTimeout(stop)
    if (!send) return
    const body = new FormData()
    body.append('file', new Blob(chunks, { type: recorder.mimeType }), 'dictation')
    try {
      const result = await api('transcribe', body)
      if (btn.isConnected && $('#question')) {
        draft().text = $('#question').value = [$('#question').value, result.text].filter(Boolean).join(' ')
        $('#modal').close()
      }
    } catch (e) { showError(e) }
  }
  const stop = setTimeout(() => {
    if (recorder.state !== 'inactive') recorder.stop()
    btn.textContent = 'Limit reached · record again'
    btn.dataset.action = 'record'
  }, 120000)
  $('#modal').addEventListener('close', () => {
    if (recorder.state !== 'inactive') recorder.stop()
    release(); clearTimeout(stop)
  }, { once: true })
  try { recorder.start() } catch (e) { release(); clearTimeout(stop); throw e }
  btn.textContent = 'Stop & transcribe'
  btn.dataset.action = 'transcribe'
  actions.transcribe = () => {
    send = true
    btn.textContent = 'Transcribing…'
    btn.dataset.action = 'busy'
    recorder.stop()
  }
}
actions.busy = () => {}
