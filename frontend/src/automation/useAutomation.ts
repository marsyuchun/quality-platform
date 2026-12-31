import { onUnmounted, ref, shallowRef } from 'vue'
import { isAxiosError } from 'axios'
import { query, explain } from '../api/client'

export function message(cause: unknown) {
  return isAxiosError(cause) ? explain(cause) : cause instanceof Error ? cause.message : '操作失败，请稍后重试'
}

export function useCompactList() {
  const media = window.matchMedia('(max-width: 700px)')
  const compact = ref(media.matches)
  const sync = () => { compact.value = media.matches }
  media.addEventListener('change', sync)
  onUnmounted(() => media.removeEventListener('change', sync))
  return compact
}

// Discard late responses when filters change or the user leaves the page.
export function useAutomation<T>(path: string, initial: T, params?: () => Record<string, unknown>) {
  const data = shallowRef<T>(initial)
  const loading = ref(false)
  const error = ref('')
  let request: AbortController | undefined
  async function load() {
    request?.abort()
    const current = new AbortController()
    request = current
    loading.value = true
    error.value = ''
    try {
      const response = await query<T>('/automation/' + path, params?.(), { signal: current.signal })
      if (!current.signal.aborted) data.value = response.data
    } catch (cause) {
      if (current.signal.aborted) return
      data.value = initial
      error.value = message(cause)
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  }
  onUnmounted(() => request?.abort())
  return { data, loading, error, load }
}
