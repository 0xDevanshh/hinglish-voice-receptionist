import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // Share the single .env file in the project root.
  envDir: '..',
  // The backend only accepts this port (CORS), so fail instead of switching.
  server: { port: 5173, strictPort: true },
})
