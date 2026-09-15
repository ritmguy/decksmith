<!--
  The mana curve with a sample deck's nonland cards: lands out, commander in,
  as on the deck page. `top` is the tallest bucket, which is what the server
  sends and what the bars are scaled against.
-->
<script lang="ts">
  import Curve from '../Curve.svelte'

  const buckets = [0, 9, 14, 17, 11, 6, 3, 2]
  const curve = { buckets, top: Math.max(...buckets) }
</script>

<Curve {curve} />
