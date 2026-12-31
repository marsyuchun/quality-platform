import { existsSync, readFileSync } from 'node:fs'
import { parseEnv } from 'node:util'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(() => {
  const file = new URL('../.env', import.meta.url)
  const local = existsSync(file) ? parseEnv(readFileSync(file, 'utf8')) : {}
  const setting = (key: string) => process.env[key] || local[key]
  const port = setting('BACKEND_PORT') || '9090'
  return {
    // Only the public API path may enter the client bundle.
    envDir: false,
    envPrefix: [],
    define: { 'import.meta.env.VITE_API_BASE_URL': JSON.stringify(setting('VITE_API_BASE_URL') || '/api') },
    plugins: [vue(), {
      // Vite already serves these .map files. Fetch them only when DevTools
      // needs them instead of inlining them in every dependency response.
      name: 'external-dependency-maps',
      apply: 'serve',
      transform(code, id) {
        const match = id.match(/\/node_modules\/\.vite\/deps\/([^/?]+\.js)(?:\?|$)/)
        if (match) return { code: code + '\n//# sourceMappingURL=' + match[1] + '.map', map: { mappings: '' } }
      },
    }],
    server: {
      host: setting('FRONTEND_HOST') || '127.0.0.1',
      port: Number(setting('FRONTEND_PORT') || 6173),
      strictPort: true,
      proxy: {
        '/api': {
          target: setting('BACKEND_PROXY_TARGET') || `http://127.0.0.1:${port}`,
          changeOrigin: true,
        },
      },
    },
    build: { outDir: 'dist' },
  }
})
