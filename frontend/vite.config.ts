import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [vue()],
    server: {
      host: process.env.FRONTEND_HOST || '127.0.0.1',
      port: Number(process.env.FRONTEND_PORT || 6173),
      strictPort: true,
      proxy: {
        '/api': {
          target: process.env.BACKEND_PROXY_TARGET || env.BACKEND_PROXY_TARGET || 'http://127.0.0.1:9090',
          changeOrigin: true,
        },
      },
    },
    build: { outDir: 'dist' },
  }
})
