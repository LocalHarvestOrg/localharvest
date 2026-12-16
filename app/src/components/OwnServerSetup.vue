<script setup lang="ts">
import { AppIcon, ButtonIcon } from '@icij/murmur'
import IPhCheckCircle from '~icons/ph/check-circle-fill'
import IPhKey from '~icons/ph/key'
import IPhPlugsConnected from '~icons/ph/plugs-connected'
import IPhWarning from '~icons/ph/warning'
import { computed, onMounted, ref, useId, watch } from 'vue'

import TextField from '@/components/TextField.vue'
import { useOwnServerStore } from '@/stores/ownServer'

// "Your own model server": the address of a server the user started, its API key if it
// has one, and a check that finds the model it serves and tests that it reads images.
// A server on another computer needs the user's agreement to send it the pages first.

const own = useOwnServerStore()
const keyId = useId()
const modelId = useId()
const remoteId = useId()
/** Plain http to another computer: nothing but the network itself protects the pages and the key. */
const unencrypted = computed(() => !!own.remoteHost && own.url.toLowerCase().startsWith('http://'))

const editingKey = ref(false)
const keyText = ref('')
const savingKey = ref(false)

const result = computed(() => (own.current || own.checking ? own.result : null))
const listed = computed(() => own.result?.models ?? [])
/** The server lists several models: the user picks one. */
const choosing = computed(() => listed.value.length > 1)
/** The server lists none: its model name has to be typed. */
const typing = computed(() => !!own.result?.listed && listed.value.length === 0)
const summary = computed(() => {
  const r = result.value
  if (!r?.ok) return ''
  const parts = [`${r.model ?? 'The model'} reads images.`]
  if (r.n_ctx) parts.push(`Context of ${r.n_ctx.toLocaleString('en')} tokens.`)
  if (r.slots) parts.push(r.slots === 1 ? 'One page at a time.' : `${r.slots} pages at a time.`)
  return parts.join(' ')
})

async function saveKey(): Promise<void> {
  savingKey.value = true
  if (await own.setApiKey(keyText.value.trim() || null)) {
    keyText.value = ''
    editingKey.value = false
  }
  savingKey.value = false
}

async function removeKey(): Promise<void> {
  savingKey.value = true
  await own.setApiKey(null)
  savingKey.value = false
}

// A new address is checked once the user stops typing
let timer: ReturnType<typeof setTimeout> | null = null
watch(
  () => own.url,
  () => {
    if (timer !== null) clearTimeout(timer)
    timer = setTimeout(() => {
      timer = null
      void own.check()
    }, 800)
  },
)

onMounted(async () => {
  await own.loadStatus()
  if (own.url && !own.current) await own.check()
})
</script>

<template>
  <div class="own-server-setup">
    <text-field
      path="server.url"
      errors-from="server"
      label="Server address"
      placeholder="http://localhost:8080/v1/chat/completions"
      help="llama.cpp listens on port 8080 by default, vLLM on 8000, LM Studio on 1234, Ollama on 11434, a LiteLLM proxy on 4000. For a server on another computer, use its address on your network."
      monospace
    />

    <div v-if="own.remoteHost" class="own-server-setup__remote border rounded p-3 mb-3">
      <div class="d-flex gap-2 small mb-2">
        <app-icon :name="IPhWarning" class="text-warning flex-shrink-0 mt-1" />
        <span>
          This server is on another computer. Every page of your documents is sent to it as an image, and whoever
          runs it can keep them. Only use it for documents you may share with that computer.
          <template v-if="unencrypted">
            The address starts with http://, so the pages and the API key are not encrypted by the app: use it only
            through a private network or VPN.
          </template>
        </span>
      </div>
      <div class="form-check mb-0">
        <input
          :id="remoteId"
          type="checkbox"
          class="form-check-input"
          :checked="own.allowRemote"
          @change="own.setAllowRemote(($event.target as HTMLInputElement).checked)"
        />
        <label :for="remoteId" class="form-check-label fw-medium">
          Send the pages to <span class="font-monospace">{{ own.remoteHost }}</span>
        </label>
        <div class="form-text mt-0">For this computer only: if the address changes to another one, the app asks again.</div>
      </div>
    </div>

    <div class="mb-3">
      <label :for="keyId" class="form-label fw-medium">API key <span class="text-secondary fw-normal">(optional)</span></label>
      <div v-if="own.apiKeySet && !editingKey" class="d-flex flex-wrap align-items-center gap-2">
        <span class="small"><app-icon :name="IPhKey" class="me-1" />A key is saved.</span>
        <button type="button" class="btn btn-link btn-sm p-0" @click="editingKey = true">Change it</button>
        <button type="button" class="btn btn-link btn-sm p-0 text-danger" :disabled="savingKey" @click="removeKey">
          Remove it
        </button>
      </div>
      <form v-else class="d-flex gap-2" @submit.prevent="saveKey">
        <input
          :id="keyId"
          v-model="keyText"
          type="password"
          class="form-control font-monospace"
          placeholder="Only if the server was started with an API key"
          autocomplete="off"
          spellcheck="false"
        />
        <button-icon type="submit" variant="outline-secondary" label="Save" :loading="savingKey" :disabled="!keyText.trim()" />
        <button v-if="editingKey" type="button" class="btn btn-link btn-sm" @click="editingKey = false">Cancel</button>
      </form>
      <div class="form-text">
        The app keeps it on this computer, readable by your account only, and never writes it into the results folder.
      </div>
    </div>

    <div v-if="choosing" class="mb-3">
      <label :for="modelId" class="form-label fw-medium">Model</label>
      <select
        :id="modelId"
        class="form-select font-monospace"
        :value="listed.includes(own.model) ? own.model : ''"
        @change="own.chooseModel(($event.target as HTMLSelectElement).value)"
      >
        <option value="" disabled>Pick the model that reads the pages</option>
        <option v-for="name in listed" :key="name" :value="name">{{ name }}</option>
      </select>
      <div class="form-text">The server serves several models.</div>
    </div>
    <text-field
      v-else-if="typing"
      path="server.model"
      label="Model name"
      help="This server does not list its models: type the name it expects."
      monospace
    />

    <div class="d-flex flex-wrap align-items-center gap-2">
      <button-icon
        variant="outline-secondary"
        :icon-left="IPhPlugsConnected"
        label="Check the server"
        :loading="own.checking"
        :disabled="!own.url || own.needsConsent"
        @click="own.check()"
      />
      <span v-if="own.checking" class="small text-secondary">Asking the server for its models, then for one word about a test image…</span>
      <span v-else-if="result?.ok" class="small text-success">
        <app-icon :name="IPhCheckCircle" class="me-1" />Ready. {{ summary }}
      </span>
    </div>
    <div v-if="!own.checking && result && !result.ok" class="alert alert-warning py-2 mt-3 mb-0 small">
      {{ result.error }}
    </div>
    <div v-if="own.error" class="alert alert-danger py-2 mt-3 mb-0 small">{{ own.error }}</div>
  </div>
</template>
