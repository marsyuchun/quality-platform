<script setup lang="ts">
defineProps<{ status?: string | null; closable?: boolean }>()
const emit = defineEmits<{ close: [event: MouseEvent] }>()
</script>

<template>
  <el-tag v-if="status" class="requirement-status" :class="{ 'is-cancelled': status === '已取消' }"
    :type="status === '已取消' ? 'info' : 'primary'" :title="status" :closable="closable"
    size="small" disable-transitions @close="emit('close', $event)">{{ status }}</el-tag>
  <span v-else>—</span>
</template>

<style scoped>
.requirement-status { max-width: 100%; --el-tag-text-color: #435f71; --el-tag-bg-color: #eaf1f5; }
.requirement-status.is-cancelled { --el-tag-text-color: #626469; --el-tag-bg-color: #ebebed; }
.requirement-status :deep(.el-tag__content) { overflow: hidden; text-overflow: ellipsis; }
</style>
