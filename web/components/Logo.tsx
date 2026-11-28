export function LogoMark({ size = 36, className = '' }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" className={className} aria-hidden>
      <path d="M14 13.5V10.5a6 6 0 0 1 12 0v3" fill="none" stroke="#17140f" strokeWidth="2.6" strokeLinecap="round" />
      <rect x="5.5" y="12.5" width="29" height="24.5" rx="5" fill="#ff4a1c" />
      <path d="M11.5 20.2l6.2 2.6M28.5 20.2l-6.2 2.6" stroke="#17140f" strokeWidth="2.5" strokeLinecap="round" />
      <circle cx="15.6" cy="25.6" r="1.9" fill="#17140f" />
      <circle cx="24.4" cy="25.6" r="1.9" fill="#17140f" />
      <path d="M15.8 32.2q4.2-3.4 8.4 0" fill="none" stroke="#17140f" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  )
}

export function Logo() {
  return (
    <span className="flex items-center gap-2">
      <LogoMark size={34} />
      <span className="leading-none">
        <span className="block text-[9px] font-bold tracking-[0.22em] text-muted">THE</span>
        <span className="block font-display text-[19px] font-extrabold tracking-tight">Angry Shopper</span>
      </span>
    </span>
  )
}
