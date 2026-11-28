// Visual identity for each aisle. Names and shelves come from the data (site_stats.overview).
export const AISLE_LOOK: Record<string, { emoji: string; tint: string }> = {
  'fruit-veg':  { emoji: '🥦', tint: '#e8f7e4' },
  'meat-fish':  { emoji: '🥩', tint: '#fde8e6' },
  'dairy-eggs': { emoji: '🥛', tint: '#e9f1fb' },
  'bakery':     { emoji: '🥐', tint: '#fbf0df' },
  'breakfast':  { emoji: '🍯', tint: '#fdf4d7' },
  'pantry':     { emoji: '🥫', tint: '#fbe9df' },
  'snacks':     { emoji: '🍫', tint: '#f3e9e3' },
  'drinks':     { emoji: '🥤', tint: '#e5f5f7' },
  'coffee-tea': { emoji: '☕', tint: '#efe8e1' },
  'frozen':     { emoji: '🧊', tint: '#e6f3fb' },
  'household':  { emoji: '🧽', tint: '#eef0f8' },
  'beauty':     { emoji: '🧴', tint: '#f7ebf5' },
  'baby':       { emoji: '🍼', tint: '#fdf0f3' },
  'pets':       { emoji: '🐾', tint: '#f1efe7' },
}

export function aisleLook(slug: string | null | undefined) {
  return AISLE_LOOK[slug ?? ''] ?? { emoji: '🛒', tint: '#f3f3f3' }
}
