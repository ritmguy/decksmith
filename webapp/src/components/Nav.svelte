<script lang="ts">
  import { get } from '../lib/api'
  import { link, withUser, route } from '../lib/router.svelte'

  let meta = $state<{ user: string; users: string[] } | null>(null)
  $effect(() => { get('/api/meta').then(m => (meta = m)).catch(() => {}) })

  const here = (p: string) =>
    p === '/' ? route.path === '/' : route.path.startsWith(p)
</script>

<nav class="bar">
  <a class="mark" href={withUser('/')} use:link>Whetstone</a>
  <a class="navlink" href={withUser('/')} use:link aria-current={here('/') ? 'page' : undefined}>Decks</a>
  <a class="navlink" href={withUser('/build')} use:link aria-current={here('/build') || here('/import') ? 'page' : undefined}>Build</a>
  <a class="navlink" href={withUser('/command-zone')} use:link aria-current={here('/command-zone') ? 'page' : undefined}>Command Zone</a>
  <a class="navlink" href={withUser('/sideboard')} use:link aria-current={here('/sideboard') ? 'page' : undefined}>Sideboard</a>
  <a class="navlink" href={withUser('/corpus')} use:link aria-current={here('/corpus') ? 'page' : undefined}>Corpus</a>
  <span class="sp"></span>
  {#if meta}
    {#each meta.users as u (u)}
      <a class="who" href="/?user={u}" use:link aria-current={u === meta.user ? 'true' : 'false'}>{u}</a>
    {/each}
  {/if}
</nav>
