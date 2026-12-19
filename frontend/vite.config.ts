import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

function containsServerCredential(name: string, value: string) {
  if (/(?:service.?role|secret|password|private.?key)/i.test(name) || value.includes('sb_secret_')) {
    return true
  }
  const parts = value.trim().split('.')
  if (parts.length !== 3) return false
  try {
    const claims = JSON.parse(Buffer.from(parts[1], 'base64url').toString('utf8'))
    return claims?.role === 'service_role'
  } catch {
    return false
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'mediqo-frontend-credentials',
      configResolved(config) {
        for (const [name, value] of Object.entries(config.env)) {
          if (name.startsWith('VITE_') && typeof value === 'string' && containsServerCredential(name, value)) {
            throw new Error('A server-only credential was supplied to the frontend environment.')
          }
        }
      },
    },
  ],
})
