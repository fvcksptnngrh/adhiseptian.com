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
      <div v-if="stats.leaderboard && stats.leaderboard.length" class="kt__board">
        <h3 class="kt__board-title">UKSW leaderboard</h3>
        <ol class="kt__list">
          <li v-for="user in stats.leaderboard" :key="user.rank + user.name" class="kt__row" :class="{ 'kt__row--me': user.me }">
            <span class="kt__rank">#{{ user.rank }}</span>
            <span class="kt__name">{{ user.name }}</span>
            <span class="kt__score">{{ user.score.toFixed(1) }}</span>
          </li>
        </ol>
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
      const res = await fetch('/api/kattis')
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

  &__board-title {
    font-size: $fs-caption;
    font-weight: 600;
    color: $text-secondary;
    margin-bottom: 8px;
  }

  &__list {
    list-style: none;
    padding: 0;
    margin: 0;
  }

  &__row {
    display: flex;
    gap: 10px;
    padding: 7px 10px;
    border-bottom: 1px solid $border-subtle;
    font-size: $fs-caption;
    color: $text-primary;

    &--me {
      background: $bg-elevated;
      border: 1px solid $accent-cyan;
      border-radius: 8px;
      font-weight: 700;
    }
  }

  &__rank,
  &__score {
    font-family: $font-mono;
    color: $text-secondary;
    flex-shrink: 0;
  }

  &__rank {
    width: 32px;
  }

  &__name {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  &__note,
  &__link {
    font-size: $fs-caption;
    color: $text-secondary;
  }
}
</style>
