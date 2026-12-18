// Loaded before the app so the saved appearance applies on first paint (the CSP allows no inline scripts).
// The vault's profile setting is authoritative; it is mirrored here so the lock screen matches too.
(() => {
  const root = document.documentElement
  const media = matchMedia('(prefers-color-scheme: dark)')
  const mark = new Image()
  const color = name => getComputedStyle(root).getPropertyValue(name).trim()
  let cacheAvailable = true
  function mirror(key, value) {
    if (!cacheAvailable) return
    try {
      const saved = localStorage.getItem(key)
      if (value !== undefined && value !== saved) localStorage.setItem(key, value)
      return saved
    } catch (error) {
      if (!(error instanceof DOMException)) throw error
      cacheAvailable = false
      console.warn('Browser storage unavailable. Appearance will apply after unlocking.', error)
    }
  }

  // Use the same pulse cutout and gradient for the tab and Add to Home Screen.
  function updateIcons() {
    if (!mark.naturalWidth) return
    const canvas = document.createElement('canvas')
    const ctx = canvas.getContext('2d')
    for (const [rel, size, padding] of [['icon', 64, 3], ['apple-touch-icon', 180, 34]]) {
      canvas.width = canvas.height = size
      ctx.drawImage(mark, padding, padding, size - 2 * padding, size - 2 * padding)
      const gradient = ctx.createLinearGradient(padding, padding, size - padding, size - padding)
      gradient.addColorStop(0, color('--glow'))
      gradient.addColorStop(1, color('--brand'))
      ctx.globalCompositeOperation = 'source-in'
      ctx.fillStyle = gradient
      ctx.fillRect(0, 0, size, size)
      ctx.globalCompositeOperation = 'destination-over'
      ctx.fillStyle = color('--bg')
      ctx.fillRect(0, 0, size, size)
      document.querySelector(`link[rel="${rel}"]`).href = canvas.toDataURL()
    }
  }

  const apply = () => {
    const mode = root.dataset.theme
    const dark = mode === 'dark' || (mode === 'system' && media.matches)
    root.classList.toggle('dark', dark)
    document.querySelector('meta[name="theme-color"]').content = color('--bg')
    updateIcons()
    // As a home-screen app on iPhone, a dark page runs edge to edge under the status bar. A light page asks for the
    // standard bar instead, because the translucent one always draws white symbols.
    document.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]')?.setAttribute('content', dark ? 'black-translucent' : 'default')
  }
  root.classList.toggle('standalone', navigator.standalone === true || matchMedia('(display-mode: standalone)').matches)
  window.setTheme = (choice, palette = 'trailhead', save = true) => {
    const mode = ['light', 'dark', 'system'].includes(choice) ? choice : 'system'
    if (mode !== root.dataset.theme || palette !== root.dataset.palette) {
      root.dataset.theme = mode
      root.dataset.palette = palette
      apply()
    }
    if (save) {
      mirror('openhealth-theme', mode)
      mirror('openhealth-palette', palette)
    }
  }
  mark.onload = updateIcons
  mark.src = '/static/mark.svg'
  media.addEventListener('change', apply)
  window.setTheme(mirror('openhealth-theme'), mirror('openhealth-palette') || 'trailhead', false)
})()
