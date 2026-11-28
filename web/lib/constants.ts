export const VENDORS = ['Gourmet', 'Hyper One', 'Seoudi', 'Spinneys', 'Metro'] as const

export const VENDOR_COLOR: Record<string, string> = {
  'Gourmet':   '#1d7a4e',
  'Hyper One': '#0369a1',
  'Seoudi':    '#b45309',
  'Spinneys':  '#E8002D',
  'Metro':     '#1e3a8a',
}

export const VENDOR_BG: Record<string, string> = {
  'Gourmet':   '#f0fdf4',
  'Hyper One': '#f0f9ff',
  'Seoudi':    '#fffbeb',
  'Spinneys':  '#fff1f2',
  'Metro':     '#eff6ff',
}

// `match` terms are matched (case-insensitive, partial) against each store's own
// top-level category names, which differ between stores.
export const CATEGORIES: { label: string; emoji: string; slug: string; match: string[] }[] = [
  { label: 'Fruit & Veg',          emoji: '🥦', slug: 'fruit-veg',  match: ['fruit', 'vegetable'] },
  { label: 'Dairy & Eggs',         emoji: '🥛', slug: 'dairy',      match: ['dairy', 'egg', 'cheese', 'milk'] },
  { label: 'Bakery',               emoji: '🍞', slug: 'bakery',     match: ['bakery', 'bread'] },
  { label: 'Meat & Seafood',       emoji: '🍗', slug: 'meat',       match: ['meat', 'poultry', 'seafood', 'fish', 'butcher'] },
  { label: 'Beverages',            emoji: '🧃', slug: 'beverages',  match: ['beverage', 'drinks', 'water', 'juice'] },
  { label: 'Snacks & Sweets',      emoji: '🍫', slug: 'snacks',     match: ['snack', 'chips', 'chocolate', 'sweet', 'biscuit', 'confection'] },
  { label: 'Frozen',               emoji: '🧊', slug: 'frozen',     match: ['frozen'] },
  { label: 'Food Cupboard',        emoji: '🥫', slug: 'cupboard',   match: ['cupboard', 'pantry', 'rice', 'pasta', 'canned', 'commodit', 'grocery'] },
  { label: 'Cleaning & Household', emoji: '🧹', slug: 'household',  match: ['household', 'cleaning', 'paper', 'laundry'] },
  { label: 'Health & Beauty',      emoji: '🧴', slug: 'beauty',     match: ['beauty', 'health', 'personal care'] },
  { label: 'Baby',                 emoji: '🍼', slug: 'baby',       match: ['baby'] },
  { label: 'Pets',                 emoji: '🐾', slug: 'pets',       match: ['pet'] },
]
