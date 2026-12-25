import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const n = id.replace(/\\/g, '/');
          if (!n.includes('/node_modules/')) return undefined;
          if (
            n.includes('/react/') || n.includes('/react-dom/') || n.includes('/scheduler/')
            || n.includes('/react-router') || n.includes('/@remix-run/router/')
            || n.includes('/loose-envify/') || n.includes('/js-tokens/')
          ) {
            return 'vendor-react';
          }
          if (n.includes('/lucide-react/')) return 'vendor-icons';
          if (n.includes('/katex/')) return 'vendor-katex';
          return 'vendor-markdown';
        },
      },
    },
  },
});
