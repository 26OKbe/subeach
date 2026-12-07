import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
export default defineConfig({
  plugins: [vue()],
  build: { rollupOptions: { input: { app: 'index.html', esciTests: 'esci-tests/index.html' } } },
  server: { port: 5173, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8088', '/actuator': 'http://127.0.0.1:8088' } },
});
