export const VENDOR_COLOR: Record<string, string> = {
  'Talabat Mart': '#F26722',
  'Spinneys':     '#E8002D',
  'Metro':        '#1e3a8a',
  'Gourmet':      '#1d7a4e',
  'Kheir Zaman':  '#5BBD2A',
}

export const VENDOR_BG: Record<string, string> = {
  'Talabat Mart': '#fff3ed',
  'Spinneys':     '#fff1f2',
  'Metro':        '#eff6ff',
  'Gourmet':      '#f0fdf4',
  'Kheir Zaman':  '#f7fef0',
}

// slug maps to a partial match against the DB `categories.name` column
// (getCategoryProducts does ilike('%slug%'))
export const CATEGORIES: { label: string; emoji: string; slug: string }[] = [
  { label: 'Fruit & Veg',     emoji: '🥦', slug: 'fruit'     },
  { label: 'Dairy & Eggs',    emoji: '🥛', slug: 'dairy'     },
  { label: 'Bakery',          emoji: '🍞', slug: 'bakery'    },
  { label: 'Meat & Seafood',  emoji: '🍗', slug: 'meat'      },
  { label: 'Beverages',       emoji: '🧃', slug: 'beverage'  },
  { label: 'Snacks',          emoji: '🍿', slug: 'snack'     },
  { label: 'Frozen Food',     emoji: '🧊', slug: 'frozen'    },
  { label: 'Canned & Jarred', emoji: '🥫', slug: 'canned'    },
  { label: 'Cleaning',        emoji: '🧹', slug: 'cleaning'  },
  { label: 'Health & Beauty', emoji: '🧴', slug: 'beauty'    },
]
