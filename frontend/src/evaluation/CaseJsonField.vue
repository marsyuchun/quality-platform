<script setup lang="ts">
import { ref } from 'vue'

const props = defineProps<{ label: string; hint?: string; required?: boolean }>()
const value = defineModel<unknown>()
const text = ref(JSON.stringify(value.value, null, 2) || '')
const error = ref('')
function edit(event: Event) {
  const control = event.target as HTMLTextAreaElement
  const input = text.value = control.value
  try {
    value.value = input.trim() || props.required ? JSON.parse(input) : undefined
    error.value = ''
  } catch {
    error.value = '请填写有效 JSON。字符串需使用英文双引号。'
  }
  control.setCustomValidity(error.value)
}
</script>

<template>
  <label>{{ label }}
    <textarea :value="text" :placeholder="hint" :required="required" rows="3" spellcheck="false" @input="edit"></textarea>
    <small v-if="error" role="alert">{{ error }}</small>
  </label>
</template>

<style scoped>
textarea { font: 13px/1.6 ui-monospace, monospace }
small[role="alert"] { color: #b22c3e }
</style>
