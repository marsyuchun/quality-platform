<script setup lang="ts">
import { onUnmounted } from 'vue'
import { ElDrawer } from 'element-plus'
import './evaluation.css'

defineProps<{ title: string; wide?: boolean; busy?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const opener = document.activeElement
onUnmounted(() => {
  if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true })
})
</script>

<template>
  <ElDrawer :model-value="true" append-to-body :title="title" :size="wide ? 'min(1100px, 94vw)' : 'min(620px, 100vw)'"
    class="ev-workspace ev-drawer" modal-class="ev-transparent" :close-on-click-modal="false"
    :close-on-press-escape="!busy" :show-close="!busy" @close="emit('close')">
    <div class="ev-drawer-content"><slot /></div>
    <template v-if="$slots.footer" #footer><div class="ev-actions"><slot name="footer" /></div></template>
  </ElDrawer>
</template>
