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
          const normalized = id.replace(/\\/g, '/');
          if (normalized.includes('/node_modules/')) {
            if (
              normalized.includes('/react-markdown/')
              || normalized.includes('/remark-')
              || normalized.includes('/rehype-')
              || normalized.includes('/katex/')
              || normalized.includes('/micromark')
              || normalized.includes('/mdast-')
              || normalized.includes('/hast-')
              || normalized.includes('/unist-')
            ) {
              return 'vendor-markdown';
            }
            if (normalized.includes('/lucide-react/')) {
              return 'vendor-icons';
            }
            if (normalized.includes('/react-dom/') || normalized.includes('/react-router') || normalized.includes('/react/')) {
              return 'vendor-react';
            }
          }
          return undefined;
        },
      },
    },
  },
});
