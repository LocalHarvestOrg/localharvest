import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import type { ModelOption, Recommendation, RuntimeStatus } from '@/api/types'
import ModelSetup from '@/components/ModelSetup.vue'
import { useModelsStore } from '@/stores/models'

const GB = 1024 ** 3

function option(verdict: ModelOption['estimate']['verdict']): ModelOption {
  return {
    id: 'qwen3.5-9b',
    label: 'Qwen3.5 9B',
    description: 'description',
    repo: 'unsloth/Qwen3.5-9B-GGUF',
    revision: 'abc',
    quant: 'Q8_0',
    context: 20480,
    tested: true,
    model_id: 'unsloth/Qwen3.5-9B-GGUF:Q8_0',
    installed: false,
    download_bytes: 10 * GB,
    estimate: { context: 20480, parts: {}, total_bytes: 11 * GB, verdict },
    benchmark: null,
  }
}

function runtime(source: RuntimeStatus['source']): RuntimeStatus {
  return {
    pinned_build: 'b1',
    installed: null,
    llama_server: null,
    source,
    build: null,
    update_available: false,
    gpu_vendors: ['nvidia'],
    recommended_variant: 'cuda',
    variants: [{ id: 'cuda', backend: 'cuda', label: 'NVIDIA', download_bytes: 200 * 1024 ** 2 }],
    job: null,
  }
}

const memory = (known: boolean) => ({
  gpu_bytes: known ? 16 * GB : 0,
  ram_bytes: 32 * GB,
  unified_memory: false,
  has_gpu: known,
  gpu_source: known ? ('llama.cpp' as const) : null,
  known,
})

function mountWith(recommendation: Recommendation, status: RuntimeStatus) {
  const models = useModelsStore()
  models.mode = 'app'
  models.recommendation = recommendation
  models.runtime = status
  return mount(ModelSetup)
}

describe('ModelSetup', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('offers to install llama.cpp before there is a recommendation (Windows and Linux)', () => {
    const wrapper = mountWith(
      {
        model: null,
        reason: "llama.cpp is needed to check this computer's graphics memory.",
        options: [option('unknown')],
        memory: memory(false),
      },
      runtime(null),
    )
    const text = wrapper.text()
    expect(text).toContain("llama.cpp is needed to check this computer's graphics memory.")
    expect(text).toContain('Install the program that runs the model')
    expect(text).toMatch(/Install \(/)
    // The model step waits for the recommendation instead of showing as done
    expect(text).toContain('the app recommends a model')
    expect(text).not.toContain('Start it to read documents')
  })

  it('walks through the download once llama.cpp has recommended a model', () => {
    const model = option('gpu')
    const wrapper = mountWith(
      { model, reason: 'It fits.', options: [model], memory: memory(true) },
      runtime('installed'),
    )
    const text = wrapper.text()
    expect(text).toContain('Qwen3.5 9B')
    expect(text).toMatch(/Download \(/)
    expect(text).not.toContain('the app recommends a model')
  })
})
