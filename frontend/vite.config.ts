import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const DEFAULT_HOST = '127.0.0.1'
const DEFAULT_PORT = 5173
const DEFAULT_PROXY_TARGET = 'http://127.0.0.1:8000'

function readPort(name: string, fallback: number): number {
  const raw = process.env[name]
  if (!raw) return fallback
  const port = Number(raw)
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`${name} must be an integer between 1 and 65535; got ${raw}`)
  }
  return port
}

// 仅由 scripts/start.ps1 为 Vite 子进程注入；不要把这些变量传给后端 Settings。
// https://vite.dev/config/
export default defineConfig(() => {
  const host = process.env.DATAPILOT_VITE_HOST?.trim() || DEFAULT_HOST
  const port = readPort('DATAPILOT_VITE_PORT', DEFAULT_PORT)
  const proxyTarget =
    process.env.DATAPILOT_VITE_PROXY_TARGET?.trim() || DEFAULT_PROXY_TARGET

  const apiProxy = {
    '/api': {
      target: proxyTarget,
      changeOrigin: true,
    },
    '/healthz': {
      target: proxyTarget,
      changeOrigin: true,
    },
  }

  return {
    plugins: [vue()],
    server: {
      host,
      port,
      strictPort: true,
      proxy: apiProxy,
    },
    preview: {
      host,
      port,
      strictPort: true,
      proxy: apiProxy,
    },
  }
})
