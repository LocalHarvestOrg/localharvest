import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'

import type { OwnServerCheck } from '@/api/types'

import { useConfigStore } from './config'
import { useSidecarStore } from './sidecar'

function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', '::1'])

/** The host of a server address on another computer; null for this computer or an address that is not a URL. */
export function remoteHostOf(url: string): string | null {
  try {
    const { protocol, hostname } = new URL(url.trim())
    if ((protocol !== 'http:' && protocol !== 'https:') || !hostname) return null
    return LOCAL_HOSTS.has(hostname) ? null : hostname
  } catch {
    return null
  }
}

/**
 * "Use my own model server": the check of the server at the address in the settings
 * (it answers, which models it serves, whether the model reads images) and its API key,
 * which the sidecar keeps and never sends back. A check fills in the model name.
 * A server on another computer is checked, and used, only once the user agrees to
 * send it the pages (server.allow_remote).
 */
export const useOwnServerStore = defineStore('ownServer', () => {
  const sidecar = useSidecarStore()
  const config = useConfigStore()

  /** The sidecar holds a key for the user's server; null until asked. */
  const apiKeySet = ref<boolean | null>(null)
  const result = shallowRef<OwnServerCheck | null>(null)
  const checking = ref(false)
  /** The sidecar itself failed (not the user's server: that is result.error). */
  const error = ref<string | null>(null)
  let controller: AbortController | null = null

  const url = computed(() => String(config.get('server.url') ?? '').trim())
  const model = computed(() => String(config.get('server.model') ?? '').trim())
  /** The address is on another computer: its host, else null. */
  const remoteHost = computed(() => remoteHostOf(url.value))
  /** The user agreed to send the pages to a server on another computer. */
  const allowRemote = computed(() => config.get('server.allow_remote') === true)
  /** The address is on another computer and the user has not agreed to send it the pages yet. */
  const needsConsent = computed(() => !!remoteHost.value && !allowRemote.value)
  /** The last check was about the address in the settings now. */
  const current = computed(() => !!result.value && result.value.url === url.value)

  async function loadStatus(): Promise<void> {
    try {
      apiKeySet.value = (await sidecar.api.ownServer()).api_key_set
    } catch (e) {
      error.value = message(e)
    }
  }

  async function check(): Promise<void> {
    controller?.abort()
    if (!url.value || needsConsent.value) {
      result.value = null
      checking.value = false
      return
    }
    const mine = new AbortController()
    controller = mine
    checking.value = true
    error.value = null
    try {
      const answer = await sidecar.api.checkOwnServer(url.value, model.value || null, allowRemote.value, mine.signal)
      if (controller !== mine) return
      result.value = answer
      // The model the server serves: nobody has to type its name
      if (answer.model && answer.model !== model.value) config.set('server.model', answer.model)
    } catch (e) {
      if (mine.signal.aborted) return
      result.value = null
      error.value = message(e)
    } finally {
      if (controller === mine) {
        controller = null
        checking.value = false
      }
    }
  }

  /** Picks one of the models the server lists, and tests it. */
  async function chooseModel(name: string): Promise<void> {
    config.set('server.model', name)
    await check()
  }

  /** Keeps the key (or forgets it with null), then checks the server again with it. */
  async function setApiKey(key: string | null): Promise<boolean> {
    error.value = null
    try {
      apiKeySet.value = (await sidecar.api.setOwnServerKey(key)).api_key_set
    } catch (e) {
      error.value = message(e)
      return false
    }
    await check()
    return true
  }

  /** Agrees (or no longer agrees) to send the pages to the server on another computer. */
  async function setAllowRemote(allowed: boolean): Promise<void> {
    config.set('server.allow_remote', allowed)
    await check()
  }

  function forget(): void {
    controller?.abort()
    controller = null
    checking.value = false
    result.value = null
  }

  return {
    apiKeySet,
    result,
    checking,
    error,
    url,
    model,
    remoteHost,
    allowRemote,
    needsConsent,
    current,
    loadStatus,
    check,
    chooseModel,
    setApiKey,
    setAllowRemote,
    forget,
  }
})
