import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
// FastAPI serves the build at / (spec §2); the recipes app lives under /recipes.
export default defineConfig({
  base: '/',
  plugins: [react()],
})
