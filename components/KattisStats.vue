<template>
  <div class="kt">
    <p v-if="loading" class="kt__note">Loading Kattis statistics…</p>
    <p v-else-if="error" class="kt__note" role="alert">{{ error }}</p>
    <template v-else>
      <div class="kt__cards">
        <OverviewCard label="Global rank" :value="'#' + stats.rank">
          <template #icon><Trophy :size="16" :stroke-width="2" /></template>
        </OverviewCard>
        <OverviewCard label="Score" :value="String(stats.score)">
          <template #icon><Target :size="16" :stroke-width="2" /></template>
        </OverviewCard>
        <OverviewCard v-if="stats.campus_rank" label="Rank at UKSW" :value="'#' + stats.campus_rank">
          <template #icon><Medal :size="16" :stroke-width="2" /></template>
        </OverviewCard>
        <OverviewCard v-if="stats.campus_province_rank" label="UKSW in Central Java" :value="'#' + stats.campus_province_rank">
          <template #icon><School :size="16" :stroke-width="2" /></template>
        </OverviewCard>
      </div>
      <a :href="stats.profile_url" target="_blank" rel="noopener" class="kt__link">View Kattis profile →</a>
    </template>
  </div>
</template>

<script>
import OverviewCard from '~/components/OverviewCard.vue'
import { Trophy, Target, Medal, School } from 'lucide-vue'

export default {
  name: 'KattisStats',
  components: { OverviewCard, Trophy, Target, Medal, School },
  data() {
    return { loading: true, stats: null, error: null }
  },
  async mounted() {
    try {
      const res = await fetch('/api/kattis', { cache: 'no-cache' })
      const data = await res.json()
      if (!res.ok || data.error) throw new Error(data.error)
      this.stats = data
    } catch (e) {
      this.error = 'Kattis statistics are unavailable right now.'
    } finally {
      this.loading = false
    }
  }
}
</script>

<style lang="scss" scoped>
.kt {
  display: flex;
  flex-direction: column;
  gap: 12px;

  &__cards {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
  }

  &__note,
  &__link {
    font-size: $fs-caption;
    color: $text-secondary;
  }
}
</style>
