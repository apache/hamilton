// Licensed to the Apache Software Foundation (ASF) under one
// or more contributor license agreements.  See the NOTICE file
// distributed with this work for additional information
// regarding copyright ownership.  The ASF licenses this file
// to you under the Apache License, Version 2.0 (the
// "License"); you may not use this file except in compliance
// with the License.  You may obtain a copy of the License at
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing,
// software distributed under the License is distributed on an
// "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
// KIND, either express or implied.  See the License for the
// specific language governing permissions and limitations
// under the License.

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'
import tailwindPlugins from './tailwind-plugins.json'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    react(),
    {
      // CSS does not appear in JS source maps. Retain package paths for the
      // release verifier even when Vite merges multiple stylesheets.
      name: 'hamilton-css-inputs',
      apply: 'build',
      generateBundle() {
        const inputs = Array.from(this.getModuleIds())
          .map((id) => path.relative(__dirname, id).split(path.sep).join('/'))
          .filter((id) => id.startsWith('node_modules/') && /\.css($|\?)/.test(id))
          .sort()
        this.emitFile({
          type: 'asset',
          fileName: 'css-inputs.json',
          source: JSON.stringify([
            ...inputs,
            ...['tailwindcss', ...tailwindPlugins].map((name) => 'node_modules/' + name),
          ]),
        })
      },
    },
  ],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  build: {
    outDir: 'build',
    sourcemap: true,
    rollupOptions: {
      output: {
        sourcemapExcludeSources: true,
        // Split vendor chunks for better caching. Vite 8's rolldown-based
        // bundler requires manualChunks to be a function rather than an
        // object of arrays.
        manualChunks(id) {
          if (['react', 'react-dom', 'react-router-dom'].some((pkg) => id.includes(`/node_modules/${pkg}/`))) {
            return 'react-vendor'
          }
          if (
            ['@reduxjs/toolkit', 'react-redux', 'redux-persist'].some((pkg) =>
              id.includes(`/node_modules/${pkg}/`)
            )
          ) {
            return 'redux-vendor'
          }
          if (['chart.js', 'react-chartjs-2'].some((pkg) => id.includes(`/node_modules/${pkg}/`))) {
            return 'chart-vendor'
          }
        },
      },
    },
  },
  server: {
    port: parseInt(process.env.PORT || '3000'),
    host: '0.0.0.0', // Allow external connections in Docker
    proxy: {
      '/api': {
        target: process.env.REACT_APP_API_URL || 'http://localhost:8241',
        changeOrigin: true,
      },
    },
  },
  preview: {
    port: parseInt(process.env.PORT || '8242'),
    host: '0.0.0.0',
  },
})
