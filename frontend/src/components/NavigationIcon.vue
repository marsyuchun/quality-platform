<script setup lang="ts">
defineProps<{ name: string }>()

const paths: Record<string, string> = {
  流水线管理: 'M4 9h5v6H4zM15 3h6v6h-6zM15 15h6v6h-6zM9 12h3V6h3m-3 6v6h3',
  我的任务: 'M6 4h12a2 2 0 0 1 2 2v14H4V6a2 2 0 0 1 2-2Zm3-2h6v4H9ZM8 13l3 3 5-6',
  团队任务: 'M8 11a4 4 0 1 0 0-8 4 4 0 1 0 0 8Zm-6 9v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2m2-17a4 4 0 0 1 0 8m1 3a5 5 0 0 1 5 5v1',
  应用管理: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  场景管理: 'M3 4h7v5H3zM14 15h7v5h-7zM7 9v8.5h7M14 6h7m-3-3 3 3-3 3',
  用例维护: 'M5 3h14v18H5zM8 8l1 1 2-2m2 1h3M8 13l1 1 2-2m2 1h3M8 18h8',
  执行管理: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM10 8l6 4-6 4z',
  服务管理: 'M3 4h18v6H3zM3 14h18v6H3zM7 7h1M7 17h1',
  接口自动化: 'M7 7l-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',
  UI自动化: 'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM3 9h18M10 12l5 2.5-5 2.5z',
  定时任务: 'M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18ZM12 7v5l4 2',
  执行报告: 'M5 3h10l4 4v14H5zM14 3v5h5M9 17v-3m3 3v-6m3 6v-4',
  需求管理: 'M5 3h9l5 5v13H5zM14 3v6h5M8 12h8m-8 4h6',
  全部需求: 'M4 4h16v16H4zM4 9h16M4 14h16M9 9v11',
  任务跟进: 'M12 3a9 9 0 1 0 9 9m-9-5v6l4 2M16 5l2 2 4-5',
  缺陷管理: 'M6 14a6 6 0 0 0 12 0V9H6zM8 9V7a4 4 0 0 1 8 0v2m-4 2v9M3 6l3 4m12 0 3-4M2 14h4m12 0h4M3 21l4-4m10 0 4 4',
  连接器管理: 'M8 13a5 5 0 0 1 1-5l4-4a5 5 0 0 1 7 7l-3 3M16 11a5 5 0 0 1-1 5l-4 4a5 5 0 0 1-7-7l3-3',
  飞书连接器: 'M3 4l18 7-18 9 3-8zM6 12l15-1',
  用户管理: 'M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 1 0 0 9ZM4 21v-2a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v2',
  角色管理: 'M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5zM8 11l3 3 5-5',
  部门管理: 'M9 3h6v5H9zM2 16h6v5H2zM16 16h6v5h-6zM5 16v-4h14v4m-7-4V8',
  项目管理: 'M3 20V4h7l2 3h9v13zM3 10h18',
  返回门户: 'M21 12H3m7-7-7 7 7 7',
  收起菜单: 'M3 5h18M3 19h18m-12-10-5 3 5 3zM13 10h8m-8 4h8',
  展开菜单: 'M3 5h18M3 19h18M4 9l5 3-5 3zM13 10h8m-8 4h8',
  导航: 'M3 5h18M3 12h18M3 19h18',
}
</script>

<template>
  <i class="el-icon nav-icon" aria-hidden="true">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">
      <path :d="paths[name] || paths['需求管理']" />
    </svg>
  </i>
</template>
