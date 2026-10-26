import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react()],
    server: {
      port: Number(env.FRONTEND_PORT || 5173),
      proxy: {
        '/api': {
          target: env.BACKEND_URL || 'http://127.0.0.1:8000',
          changeOrigin: true,
          timeout: Number(env.VITE_REQUEST_TIMEOUT_MS || 1800000),
          proxyTimeout: Number(env.VITE_REQUEST_TIMEOUT_MS || 1800000),
        },
      },
    },
  }
})
