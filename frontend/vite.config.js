import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const { VITE_API_TARGET = 'http://127.0.0.1:8000' } = loadEnv(mode, process.cwd());
  return {
    plugins: [react()],
    server: {
      port: 5174,
      strictPort: true,
      proxy: {
        '/api': { target: VITE_API_TARGET, changeOrigin: true },
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            markdown: ['react-markdown', 'remark-math', 'rehype-katex'],
          },
        },
      },
    },
  };
});
