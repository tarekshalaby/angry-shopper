import 'server-only'
import { createClient } from '@supabase/supabase-js'

// Server-side only: uses the service-role key, which must never reach the browser.
export const db = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL!,
  process.env.SUPABASE_SERVICE_KEY!,
  { auth: { persistSession: false } },
)
