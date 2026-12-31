import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import { samples } from '../pipeline'
import { useAuth } from './auth'

// Share the same demo runs across the two routes, never across user sessions.
export const usePipelineDemo = defineStore('pipelineDemo', () => {
  const auth = useAuth()
  const runs = ref(samples())
  const selected = ref(runs.value[0].id)
  let sequence = 1042
  function nextId() {
    return 'PL-' + ++sequence
  }
  function reset() {
    sequence = 1042
    runs.value = samples()
    selected.value = runs.value[0].id
  }
  watch(() => auth.user?.id, reset)
  return { runs, selected, nextId, reset }
})
