<script setup>
import { ref, computed, watch, onMounted, defineAsyncComponent } from 'vue'
import {initTelegramClipboard} from "./utils/clipboard"
import {useTelegram, useVisualViewport} from './composables/useTelegram'
import { accountApi, pickDefaultResource, resourceApi, setSessionExpiredHandler } from './api.js'
import { authApi } from './auth.js'
import { tgPlatform as platform } from './platform.js'

const CategoryList = defineAsyncComponent(() => import('./components/CategoryList.vue'))
const AccountList = defineAsyncComponent(() => import('./components/AccountList.vue'))
const AccountDetail = defineAsyncComponent(() => import('./components/AccountDetail.vue'))
const AccountEditor = defineAsyncComponent(() => import('./components/AccountEditor.vue'))
const CategoryEditor = defineAsyncComponent(() => import('./components/CategoryEditor.vue'))
const Settings = defineAsyncComponent(() => import('./components/Settings.vue'))

const {tg, bio, initApp, initData} = useTelegram()
useVisualViewport()
const resources = ref([])
const defaultResourceId = ref(null)
const suggestions = ref({login: [], email: [], phone: [], label: []})
// ==================== НАВИГАЦИЯ ====================
const screenStack = ref([{name: 'menu'}])
const currentScreen = computed(() => screenStack.value[screenStack.value.length - 1].name)
const currentProps = computed(() => screenStack.value[screenStack.value.length - 1].props || {})
const screenScroller = ref(null)
watch(currentScreen, () => {
  if (screenScroller.value) screenScroller.value.scrollTop = 0
}, { flush: 'post' })

const loadResources = async () => {
  resources.value = await resourceApi.getList()
  defaultResourceId.value = pickDefaultResource(resources.value)?.id || null
  try {
    suggestions.value = await accountApi.getSuggestions()
  } catch (e) {
    console.error('Ошибка загрузки suggestions', e)
  }
}

const onResourcesUpdated = (updated) => {
  resources.value = updated
  defaultResourceId.value = pickDefaultResource(updated)?.id || null
}

const pushScreen = (name, props = {}) => {
  screenStack.value.push({name, props})
  tg?.BackButton?.show()
}

const popScreen = () => {
  if (screenStack.value.length <= 1) {
    tg?.BackButton?.hide()
    return
  }
  screenStack.value.pop()
  if (screenStack.value.length === 1) tg?.BackButton?.hide()
}


// ==================== АВТОРИЗАЦИЯ ====================
const isUnlocked = ref(false)
const password = ref('')
const isBioSupported = ref(false)
const isAuthLoading = ref(false)
const isBootstrapping = ref(!!tg)
// Сервер считает биометрию привязанной, но токен из Telegram к ней не подходит.
// Само не починится — надо предложить привязку заново после входа по паролю.
const bioNeedsRebind = ref(false)

setSessionExpiredHandler(() => {
  isUnlocked.value = false
  password.value = ''
  screenStack.value = [{name: 'menu'}]
})

const authenticateWithBio = async () => {
  if (!bio) return
  try {
    const settings = await authApi.getBioSettings()
    if (!settings.ok || !settings.data.is_enabled) {
      platform.alert('Биометрия ещё не привязана. Войдите по паролю — после входа будет предложена привязка Face ID / Touch ID.')
      return
    }
  } catch (e) {
    console.error('Bio settings check error:', e)
    return
  }

  // Telegram бросает BiometricAccessNotGranted, если доступ не выдан или отозван.
  // Любая ошибка здесь — не повод ронять приложение: остаёмся на экране пароля.
  const runAuthenticate = () => {
    try {
      bio.authenticate({reason: 'Вход в Safe Manager'}, async (success, token) => {
        if (!success) return
        try {
          const res = await authApi.unlockWithBiometric(token)
          if (res.ok) {
            isUnlocked.value = true
            await loadResources()
            platform.haptic('success')
            return
          }
          // Face ID прошёл, но сервер не смог расшифровать мастер-пароль этим
          // токеном — значит привязка на сервере от другого токена.
          bioNeedsRebind.value = true
          platform.alert('Не удалось войти по биометрии: привязка устарела. Войдите по паролю — предложим привязать заново.')
        } catch (e) {
          console.error('Bio unlock error:', e)
          platform.alert('Ошибка связи с сервером')
        }
      })
    } catch (e) {
      console.error('Bio authenticate error:', e)
    }
  }

  if (bio.isAccessGranted) {
    runAuthenticate()
    return
  }

  // Доступа нет — просим его; откажут, значит просто вход по паролю
  try {
    bio.requestAccess({reason: 'Вход в Safe Manager'}, (granted) => {
      if (granted) runAuthenticate()
    })
  } catch (e) {
    console.error('Bio access request error:', e)
  }
}

const offerBiometricSetup = async () => {
  if (!isBioSupported.value || !bio) return

  if (await platform.confirm('Привязать Face ID / Touch ID для быстрого входа?')) {
    bio.requestAccess({reason: 'Привязка биометрии'}, (granted) => {
      if (!granted) return
      // Генерируем токен и сохраняем в secure storage Telegram
      const bioToken = crypto.randomUUID()
      bio.updateBiometricToken(bioToken, async (updated) => {
        if (!updated) return
        let res = null
        try {
          // Бэкенд шифрует master_password этим токеном
          res = await authApi.enableBiometric(bioToken)
        } catch (e) {
          console.error('Bio enable error:', e)
        }
        if (!res?.ok) {
          // Не оставляем в Telegram токен, которого нет на сервере, —
          // иначе вход по биометрии будет молча отказывать
          bio.updateBiometricToken('')
          platform.alert(res?.detail || 'Не удалось привязать биометрию')
          return
        }
        bioNeedsRebind.value = false
        platform.haptic('success')
        platform.alert('Биометрия привязана!')
      })
    })
  }
}

const handleUnlock = async () => {
  if (!password.value || isAuthLoading.value) return
  isAuthLoading.value = true
  try {
    const res = await authApi.unlockWithPassword(password.value)
    if (res.ok) {
      isUnlocked.value = true
      platform.haptic('success')
      await loadResources()

      if (isBioSupported.value) {
        const settings = await authApi.getBioSettings()
        // Перепривязка нужна и когда биометрии ещё нет, и когда серверная
        // привязка перестала подходить к токену из Telegram
        if (!settings.data.is_enabled || bioNeedsRebind.value) offerBiometricSetup()
      }
    } else {
      platform.alert(res.status === 403 ? 'Неверный пароль' : 'Ошибка связи с сервером')
    }
  } catch (e) {
    platform.alert("Ошибка связи с сервером")
  } finally {
    isAuthLoading.value = false
  }
}

const initAuth = async () => {
  try {
    const status = await authApi.getStatus()
    isUnlocked.value = !!status.data.is_unlocked
    if (isUnlocked.value) await loadResources()
    if (!isUnlocked.value && isBioSupported.value) {
      const settings = await authApi.getBioSettings()
      if (settings.data.is_enabled) authenticateWithBio()
    }
  } catch (e) {
    console.error('Auth init error:', e)
  } finally {
    isBootstrapping.value = false
  }
}

let authStarted = false
const startAuth = async () => {
  if (authStarted) return
  authStarted = true
  if (bio?.isInited !== undefined) {
    isBioSupported.value = bio.isInited && bio.isBiometricAvailable
  }
  await initAuth()
}

onMounted(async () => {
  if (!tg) {
    isBootstrapping.value = false
    return
  }

  initApp()
  initTelegramClipboard()
  tg?.BackButton?.onClick(popScreen)

  if (tg?.setHeaderColor) tg.setHeaderColor('bg_color')
  if (tg?.setBackgroundColor) tg.setBackgroundColor('bg_color')

  // Инициализация биометрии
  if (bio?.init) {
    bio.init(startAuth)
    setTimeout(startAuth, 1500)
  } else {
    await startAuth()
  }

  // --- ЗАВЕРШЕНИЕ СЕССИИ ---
  const handleLogout = () => {
    const url = '/pas-manager/v1/main/auth/logout';
    const data = JSON.stringify({init_data: initData});

    fetch(url, {
      method: 'POST',
      headers: {
        'Authorization': initData,
        'Content-Type': 'application/json'
      },
      body: data,
      keepalive: true,
    }).catch(() => {
      // ignore failure during unload
    });
  }
  window.addEventListener('pagehide', handleLogout)
})


</script>

<template>
  <div v-if="!tg" class="lock-screen">
    <div class="lock-card">
      <div class="lock-icon">⚠️</div>
      <h2>Safe Manager</h2>
      <p class="lock-hint">Откройте приложение из Telegram или обновите страницу</p>
    </div>
  </div>

  <div v-else-if="isBootstrapping" class="lock-screen">
    <div class="lock-card">
      <div class="lock-icon">⏳</div>
      <h2>Safe Manager</h2>
      <p class="lock-hint">Загрузка...</p>
    </div>
  </div>

  <div v-else-if="!isUnlocked" class="lock-screen">
    <div class="lock-card">
      <div class="lock-icon">🔒</div>
      <h2>Safe Manager</h2>
      <div class="lock-input-wrapper">
        <input v-model="password" type="password" class="lock-input" placeholder="Пароль" @keyup.enter="handleUnlock"/>
        <button class="unlock-btn" @click="handleUnlock" :disabled="isAuthLoading">
          {{ isAuthLoading ? '...' : '→' }}
        </button>
      </div>
      <button v-if="isBioSupported" class="bio-btn" @click="authenticateWithBio">Face ID / Touch ID</button>
    </div>
  </div>

  <div v-else class="app-layout">
    <main ref="screenScroller" class="app-container">
      <div class="content-wrapper">
        <CategoryList
            v-if="currentScreen === 'menu'"
            @select-category="(cat) => {
              if (cat._searchAccount) {
                pushScreen('accounts', { category: cat });
                pushScreen('account_detail', { account: { id: cat._searchAccount.account_id }, category: cat });
              } else {
                pushScreen('accounts', { category: cat });
              }
            }"
            @add-category="pushScreen('category_edit')"
            @open-settings="pushScreen('settings')"
        />
        <AccountList
            v-if="currentScreen === 'accounts'"
            :categoryId="currentProps.category?.id"
            :category="currentProps.category"
            :resources="resources"
            @select-account="(acc, cat) => pushScreen('account_detail', { account: acc, category: cat || currentProps.category })"
            @add-account="pushScreen('account_edit', { currentCategory: currentProps.category })"
            @edit-category="(p) => pushScreen('category_edit', { category: p })"
        />
        <AccountDetail v-if="currentScreen === 'account_detail'" :account="currentProps.account"
                       :resources="resources"
                       :category="currentProps.category"
                       @edit="(fullAcc) => pushScreen('account_edit', { account: fullAcc, currentCategory: currentProps.category })"/>
        <AccountEditor v-if="currentScreen === 'account_edit'" :account="currentProps.account" :resources="resources"
                       :defaultResourceId="defaultResourceId" :suggestions="suggestions"
                       :currentCategory="currentProps.currentCategory" @save="popScreen" @cancel="popScreen"
                       @resource-created="resources.push($event)"/>
        <CategoryEditor
            v-if="currentScreen === 'category_edit'"
            :category="currentProps.category"
            :parentCategoryId="currentProps.parentCategoryId || null"
            @save="popScreen"
            @cancel="popScreen"
        />
        <Settings
            v-if="currentScreen === 'settings'"
            :resources="resources"
            @resources-updated="onResourcesUpdated"
        />
      </div>
    </main>
    <footer id="mini-app-actions"></footer>
  </div>
</template>

<style>
:root {
  /* Палитра общих диалогов из @pas/shared — на переменные темы Telegram */
  --pas-dialog-surface: var(--tg-theme-bg-color);
  --pas-dialog-border: rgba(128, 128, 128, 0.2);
  --pas-dialog-text: var(--tg-theme-text-color);
  --pas-dialog-muted: var(--tg-theme-hint-color);
  --pas-dialog-accent: var(--tg-theme-button-color);
  --pas-dialog-accent-text: var(--tg-theme-button-text-color);
  --pas-dialog-danger: #ff3b30;
}

body {
  margin: 0;
  background-color: var(--tg-theme-bg-color);
  color: var(--tg-theme-text-color);
  overflow: hidden;
  -webkit-user-select: none;
  user-select: none;
  -webkit-touch-callout: none;
  touch-action: manipulation;
}

.app-container,
.content-wrapper,
.lock-screen {
  -webkit-user-select: none;
  user-select: none;
  -webkit-touch-callout: none;
}

input, textarea {
  -webkit-user-select: text !important;
  -webkit-touch-callout: default !important;
  user-select: text !important;
  pointer-events: auto !important;
  z-index: 10;
  position: relative;
  caret-color: var(--tg-theme-button-color, #248bcf) !important;
}

input:focus, textarea:focus {
  outline: none !important;
  box-shadow: 0 0 0 1px var(--tg-theme-button-color);
}

.app-layout {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.app-container {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior-y: contain;
  scroll-padding: 12px 0;
  -webkit-overflow-scrolling: touch;
}

#mini-app-actions {
  flex: none;
}

.content-wrapper {
  padding: 0 4px;
  margin-top: 15px;
}

.lock-screen {
  height: 100%;
  overflow: auto;
  display: flex;
  background: var(--tg-theme-bg-color);
}

.lock-card {
  box-sizing: border-box;
  margin: auto;
  width: 100%;
  max-width: 320px;
  text-align: center;
  padding: 20px;
}

.lock-hint {
  margin: 0;
  font-size: 14px;
  color: var(--tg-theme-hint-color);
  line-height: 1.4;
}

.lock-input-wrapper {
  display: flex;
  gap: 10px;
  margin: 20px 0;
}

.lock-input {
  flex: 1;
  min-width: 0;
  background: var(--tg-theme-secondary-bg-color);
  border: 1px solid rgba(128, 128, 128, 0.2);
  padding: 14px;
  border-radius: 12px;
  color: var(--tg-theme-text-color);
  font-size: 16px;
  outline: none;
}

.unlock-btn {
  flex: 0 0 52px;
  background: var(--tg-theme-button-color);
  color: var(--tg-theme-button-text-color);
  border: none;
  border-radius: 12px;
  font-size: 20px;
  cursor: pointer;
}

.bio-btn {
  background: none;
  border: 1px solid var(--tg-theme-button-color);
  color: var(--tg-theme-button-color);
  padding: 12px;
  border-radius: 12px;
  width: 100%;
  font-weight: 600;
  cursor: pointer;
}

#app .pas-dialog-backdrop {
  box-sizing: border-box;
  bottom: auto;
  height: var(--pas-viewport-height);
  padding: calc(var(--pas-safe-top) + 1rem) calc(var(--pas-safe-right) + 1rem)
    calc(var(--pas-safe-bottom) + 1rem) calc(var(--pas-safe-left) + 1rem);
}

#app .pas-dialog-card {
  box-sizing: border-box;
  max-height: 100%;
  overflow: auto;
  overscroll-behavior: contain;
}

/* ─── Shared utilities ─── */

.spinner {
  width: 24px;
  height: 24px;
  border: 2px solid var(--tg-theme-hint-color);
  border-top-color: var(--tg-theme-button-color);
  border-radius: 50%;
  margin: 0 auto 12px;
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.status-msg,
.empty-state {
  text-align: center;
  padding: 40px 20px;
  color: var(--tg-theme-hint-color);
}

.empty-icon {
  font-size: 40px;
  margin-bottom: 12px;
}

.main-content {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
}

/* ─── Shared card item (category-item, account-item) ─── */

.card-item {
  position: relative;
  background: var(--tg-theme-secondary-bg-color);
  border-radius: 12px;
  display: flex;
  align-items: center;
  padding: 10px;
  gap: 12px;
  border: 1px solid rgba(0, 0, 0, 0.05);
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: rgba(0, 0, 0, 0.08);
  user-select: none;
  -webkit-user-select: none;
}

.card-item:active {
  transform: scale(0.98);
  opacity: 0.8;
}

.card-item.editing {
  cursor: default;
  touch-action: manipulation;
}

.card-item.editing:active {
  transform: none;
  opacity: 1;
}

/* ─── Shared swipe-to-delete ─── */

.swipe-wrapper {
  position: relative;
  border-radius: 12px;
  overflow: hidden;
}

.delete-bg {
  position: absolute;
  inset: 0;
  background: var(--tg-theme-bg-color);
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  padding-right: 20px;
  gap: 6px;
  color: var(--tg-theme-hint-color);
  font-weight: 600;
  pointer-events: none;
  transition: background 0.2s ease, color 0.2s ease;
}

.delete-bg.delete-ready {
  background: #ff3b30;
  color: #fff;
}

.delete-icon {
  font-size: 18px;
}

/* ─── Shared edit-mode & drag ─── */

.edit-mode-btn {
  background: none;
  border: none;
  color: var(--tg-theme-button-color);
  font-weight: 600;
  font-size: 14px;
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
  user-select: none;
}

.drag-handle {
  padding: 0 8px 0 4px;
  color: var(--tg-theme-hint-color);
  font-size: 20px;
  cursor: grab;
  user-select: none;
  touch-action: none;
  -webkit-tap-highlight-color: transparent;
}

/* ─── Drag-and-drop (SortableJS) ─── */
/* ВАЖНО: .sortable-fallback ПОСЛЕ .ghost-card — порядок критичен! */

.sortable-fallback {
  opacity: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
}

.ghost-card {
  background: var(--tg-theme-secondary-bg-color) !important;
  color: var(--tg-theme-text-color) !important;
  border-radius: 12px !important;
  opacity: 0.95 !important;
  transform: scale(1.03) !important;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25) !important;
  z-index: 9999 !important;
  pointer-events: none !important;
  border: 1px solid var(--tg-theme-hint-color) !important;
}

</style>
