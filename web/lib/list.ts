'use client'

import { useSyncExternalStore } from 'react'

export type ListEntry = { num: number; qty: number; title: string; slug: string; image: string | null }

const KEY = 'angry-shopper:list:v1'
const EVENT = 'angry-shopper:list'
const EMPTY: ListEntry[] = []

let cachedRaw: string | null = null
let cached: ListEntry[] = EMPTY

function read(): ListEntry[] {
  let raw: string | null = null
  try {
    raw = localStorage.getItem(KEY)
  } catch {
    return EMPTY
  }
  if (raw === cachedRaw) return cached
  cachedRaw = raw
  try {
    const parsed = raw ? JSON.parse(raw) : []
    cached = Array.isArray(parsed) ? parsed.filter(e => Number.isFinite(e?.num)) : EMPTY
  } catch {
    cached = EMPTY
  }
  return cached
}

function write(entries: ListEntry[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(entries))
  } catch {
    // Storage unavailable (private mode): the list just won't persist.
  }
  window.dispatchEvent(new Event(EVENT))
}

function subscribe(onChange: () => void) {
  window.addEventListener(EVENT, onChange)
  window.addEventListener('storage', onChange)
  return () => {
    window.removeEventListener(EVENT, onChange)
    window.removeEventListener('storage', onChange)
  }
}

export function useList(): ListEntry[] {
  return useSyncExternalStore(subscribe, read, () => EMPTY)
}

export function addToList(entry: Omit<ListEntry, 'qty'>, qty = 1) {
  const list = read()
  const existing = list.find(e => e.num === entry.num)
  write(existing ? list.map(e => (e.num === entry.num ? { ...e, qty: e.qty + qty } : e)) : [...list, { ...entry, qty }])
}

export function removeFromList(num: number) {
  write(read().filter(e => e.num !== num))
}

export function setQty(num: number, qty: number) {
  if (qty <= 0) return removeFromList(num)
  write(read().map(e => (e.num === num ? { ...e, qty: Math.min(qty, 99) } : e)))
}

export function clearList() {
  write([])
}

export function replaceList(entries: ListEntry[]) {
  write(entries)
}
