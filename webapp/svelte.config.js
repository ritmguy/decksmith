// `svelte-check` reads THIS, not vite.config.ts.
//
// Without it the checker falls back to loading the vite config, cannot parse a
// TypeScript one, and reports "No Svelte configuration found in vite config"
// against every component -- 33 errors in 29 files, none of them real. That is
// almost certainly why the `check` script in package.json was never wired into
// a build: it looked broken. The vite build was never affected, which is why
// nobody chased it.
//
// `vitePreprocess` is what compiles `<script lang="ts">`. The plugin applies it
// by default when there is no config; naming it here keeps that true now that
// there is one.
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte'

export default { preprocess: vitePreprocess() }
