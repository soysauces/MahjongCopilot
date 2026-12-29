import { useI18n } from '../i18n'
import { cn } from '../lib/utils'
import { isAka, tileGlyph } from '../tiles'

type TileSize = 'sm' | 'md' | 'lg'

const SIZES: Record<TileSize, string> = {
  sm: 'h-8 w-6 rounded-md text-[17px]',
  md: 'h-14 w-10 rounded-lg text-[30px]',
  lg: 'h-[4.5rem] w-[3.25rem] rounded-xl text-[40px]',
}

/** Ivory mahjong tile face using the Unicode glyph set; red fives get a red accent. */
export function Tile({
  tile,
  size = 'md',
  className,
  dimmed,
}: {
  tile: string
  size?: TileSize
  className?: string
  dimmed?: boolean
}) {
  const { mjai } = useI18n()
  const aka = isAka(tile)
  return (
    <span
      title={mjai(tile)}
      className={cn(
        'mc-tile relative inline-flex shrink-0 items-center justify-center border border-black/10 font-emoji leading-none select-none',
        SIZES[size],
        aka && 'ring-2 ring-danger/70',
        dimmed && 'opacity-45 grayscale',
        className,
      )}
    >
      <span className={cn('translate-y-[1px]', aka ? 'text-danger' : 'text-[#1f2937]')}>
        {tileGlyph(tile)}
      </span>
    </span>
  )
}
