'use client'

import { addToList, removeFromList, useList, type ListEntry } from '@/lib/list'
import { CheckIcon, PlusIcon } from './icons'

type Props = Omit<ListEntry, 'qty'> & { variant?: 'round' | 'wide' }

export function AddButton({ variant = 'round', ...entry }: Props) {
  const list = useList()
  const inList = list.some(e => e.num === entry.num)

  function toggle(e: React.MouseEvent) {
    e.preventDefault()
    e.stopPropagation()
    if (inList) removeFromList(entry.num)
    else addToList(entry)
  }

  if (variant === 'wide') {
    return (
      <button
        type="button"
        onClick={toggle}
        className={`inline-flex h-11 items-center justify-center gap-2 rounded-full px-5 text-sm font-bold transition ${
          inList ? 'bg-save-soft text-save' : 'bg-ink text-white hover:bg-ink-2'
        }`}
      >
        {inList ? <CheckIcon size={18} /> : <PlusIcon size={18} />}
        {inList ? 'On your list' : 'Add to list'}
      </button>
    )
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={inList ? `Remove ${entry.title} from list` : `Add ${entry.title} to list`}
      aria-pressed={inList}
      className={`flex h-9 w-9 items-center justify-center rounded-full shadow-sm ring-1 transition active:scale-90 ${
        inList ? 'bg-save text-white ring-save' : 'bg-white text-ink ring-line hover:bg-ink hover:text-white hover:ring-ink'
      }`}
    >
      {inList ? <CheckIcon size={17} strokeWidth={2.6} /> : <PlusIcon size={17} strokeWidth={2.6} />}
    </button>
  )
}
