<!--
  Brew -- building a deck WITH the AI, Commander or 60-card (plans/brew.md;
  plans/brew-merge.md M1-M3: one engine, and the Build page retires into it).

  Two addresses, one page: `/brew` is the way to start a brew (and to bring a
  deck in) plus the list of brews; `/brew/<id>` is a build in progress. They
  share nothing but the name, so this file only chooses, and each half is its
  own component.

  `openImport` opens the start page with the import dialog up. `/import` was
  Build's address for that dialog, and Build retires (brief Stage B), so the
  router can hand it here -- as can `/brew?import`, which `BrewHome` reads.

  The model proposes, the engine measures, the person decides (D3).
-->
<script lang="ts">
  import BrewHome from '../components/brew/BrewHome.svelte'
  import BrewWorkspace from '../components/brew/BrewWorkspace.svelte'

  let { id, openImport = false }: { id: number | null; openImport?: boolean } = $props()
</script>

{#if id === null}
  <BrewHome {openImport} />
{:else}
  <BrewWorkspace {id} />
{/if}
