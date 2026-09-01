<script lang="ts">
  import { COLOR } from '../lib/util'
  let { identity }: { identity: string[] } = $props()
</script>

<span class="pips">
  {#each identity as c (c)}
    <span class="pip" data-c={c} style="background:{COLOR[c]}" title={c}>{c}</span>
  {/each}
</span>
