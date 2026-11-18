import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
// 开发环境将 /api 与 /health 代理到后端，避免 CORS 配置。
export default defineConfig({
    plugins: [vue()],
    server: {
        port: 5173,
        proxy: {
            '/api': 'http://localhost:8000',
            '/health': 'http://localhost:8000',
        },
    },
});
