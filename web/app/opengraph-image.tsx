import { ImageResponse } from 'next/og'

export const alt = 'The Angry Shopper: Cairo grocery prices, compared every morning'
export const size = { width: 1200, height: 630 }
export const contentType = 'image/png'

export default function OpengraphImage() {
  const stores = [
    ['Hyper One', '#0e7490'], ['Seoudi', '#c2410c'], ['Spinneys', '#be123c'], ['Metro', '#1d4ed8'], ['Gourmet', '#15803d'],
  ]
  return new ImageResponse(
    (
      <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'space-between', background: '#f8f5ef', padding: 72, fontFamily: 'sans-serif' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 24 }}>
          <svg width="96" height="96" viewBox="0 0 40 40">
            <path d="M14 13.5V10.5a6 6 0 0 1 12 0v3" fill="none" stroke="#17140f" strokeWidth="2.6" strokeLinecap="round" />
            <rect x="5.5" y="12.5" width="29" height="24.5" rx="5" fill="#ff4a1c" />
            <path d="M11.5 20.2l6.2 2.6M28.5 20.2l-6.2 2.6" stroke="#17140f" strokeWidth="2.5" strokeLinecap="round" />
            <circle cx="15.6" cy="25.6" r="1.9" fill="#17140f" />
            <circle cx="24.4" cy="25.6" r="1.9" fill="#17140f" />
            <path d="M15.8 32.2q4.2-3.4 8.4 0" fill="none" stroke="#17140f" strokeWidth="2.4" strokeLinecap="round" />
          </svg>
          <div style={{ display: 'flex', flexDirection: 'column' }}>
            <span style={{ fontSize: 22, letterSpacing: 6, color: '#77706a', fontWeight: 700 }}>THE</span>
            <span style={{ fontSize: 56, fontWeight: 800, color: '#17140f', lineHeight: 1 }}>Angry Shopper</span>
          </div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          <span style={{ fontSize: 76, fontWeight: 800, color: '#17140f', lineHeight: 1.02, letterSpacing: -2 }}>
            Stop overpaying for groceries in Cairo.
          </span>
          <span style={{ fontSize: 30, color: '#3d3832', marginTop: 20 }}>
            55,000 prices from six Cairo grocery stores, compared every morning.
          </span>
        </div>
        <div style={{ display: 'flex', gap: 14 }}>
          {stores.map(([name, color]) => (
            <span key={name} style={{ display: 'flex', alignItems: 'center', gap: 10, background: '#fff', borderRadius: 999, padding: '10px 20px', fontSize: 24, fontWeight: 700, color }}>
              <span style={{ width: 14, height: 14, borderRadius: 999, background: color }} />
              {name}
            </span>
          ))}
        </div>
      </div>
    ),
    size,
  )
}
