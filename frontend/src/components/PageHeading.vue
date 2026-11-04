<script setup lang="ts">
defineProps<{ title: string; description: string; section?: string }>()
</script>
<template>
  <div class="breadcrumb">{{ section || '研发协作平台' }} <span>/</span> {{ title }}</div>
  <div class="page-heading"><div><h1>{{ title }}</h1><p>{{ description }}</p></div><div class="heading-actions"><slot /></div></div>
</template>
