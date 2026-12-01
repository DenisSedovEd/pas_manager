import { onMounted, onUnmounted } from 'vue'

export function useVisualViewport() {
  const viewport = window.visualViewport
  const root = document.documentElement
  const update = () => {
    // В iOS клавиатура может уменьшить только visual viewport.
    root.style.setProperty('--pas-visual-height', `${viewport.height}px`)
  }

  onMounted(() => {
    if (!viewport) return
    update()
    viewport.addEventListener('resize', update)
  })

  onUnmounted(() => {
    viewport?.removeEventListener('resize', update)
    root.style.removeProperty('--pas-visual-height')
  })
}

export function useTelegram() {
  const tg = window.Telegram?.WebApp ?? null
  const bio = tg?.BiometricManager ?? null

  const initApp = () => {
    if (!tg) return
    tg.ready()
    tg.expand()
  }

  return {
    tg,
    bio,
    initApp,
    initData: tg?.initData ?? '',
  }
}
