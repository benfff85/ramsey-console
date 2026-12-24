import { execFileSync } from 'node:child_process'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const git = (...a: string[]) => execFileSync('git', a, { encoding: 'utf8' }).trim()
const build = () => {
  try {
    return git('rev-parse', '--short', 'HEAD') + (git('status', '--porcelain', '--untracked-files=no') ? '+' : '')
  } catch {
    return 'unknown'
  }
}

export default defineConfig({
  define: { __BUILD__: JSON.stringify(build()) },
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:36010' } },
  build: { outDir: 'dist', emptyOutDir: true },
})
