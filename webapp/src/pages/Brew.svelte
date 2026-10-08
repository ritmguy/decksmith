<!--
  Brew -- building a 60-card deck WITH the AI (plans/brew.md).

  Two addresses, one page: `/brew` is the list of brews and the way to start
  one; `/brew/<id>` is a build in progress. They share nothing but the name, so
  this file only chooses, and each half is its own component.

  The model proposes, the engine measures, the person decides (D3). That is
  why the workspace is two panes and not a chat: the conversation is where a
  decision is talked through, and the draft beside it is where it is SEEN --
  thesis, packages, what each card is for, and what is still pencilled in.
-->
<script lang="ts">
  import BrewHome from '../components/brew/BrewHome.svelte'
  import BrewWorkspace from '../components/brew/BrewWorkspace.svelte'

  let { id }: { id: number | null } = $props()
</script>

{#if id === null}
  <BrewHome />
{:else}
  <BrewWorkspace {id} />
{/if}
