/** Mahjong tile helpers: Unicode glyphs, sorting and seat-wind math (mirrors backend/mjai.py). */

/** MJAI tile code -> coloured Unicode mahjong glyph. */
export const TILE_UNICODE: Record<string, string> = {
  '1m': '\u{1f007}',
  '2m': '\u{1f008}',
  '3m': '\u{1f009}',
  '4m': '\u{1f00a}',
  '5mr': '\u{1f00b}',
  '5m': '\u{1f00b}',
  '6m': '\u{1f00c}',
  '7m': '\u{1f00d}',
  '8m': '\u{1f00e}',
  '9m': '\u{1f00f}',
  '1p': '\u{1f019}',
  '2p': '\u{1f01a}',
  '3p': '\u{1f01b}',
  '4p': '\u{1f01c}',
  '5pr': '\u{1f01d}',
  '5p': '\u{1f01d}',
  '6p': '\u{1f01e}',
  '7p': '\u{1f01f}',
  '8p': '\u{1f020}',
  '9p': '\u{1f021}',
  '1s': '\u{1f010}',
  '2s': '\u{1f011}',
  '3s': '\u{1f012}',
  '4s': '\u{1f013}',
  '5sr': '\u{1f014}',
  '5s': '\u{1f014}',
  '6s': '\u{1f015}',
  '7s': '\u{1f016}',
  '8s': '\u{1f017}',
  '9s': '\u{1f018}',
  E: '\u{1f000}',
  S: '\u{1f001}',
  W: '\u{1f002}',
  N: '\u{1f003}',
  P: '\u{1f006}',
  F: '\u{1f005}',
  C: '\u{1f004}',
  '?': '\u{1f02b}',
}

/** Canonical sort order; red fives sort just before their normal counterpart. */
export const TILE_ORDER: string[] = [
  '1m', '2m', '3m', '4m', '5mr', '5m', '6m', '7m', '8m', '9m',
  '1p', '2p', '3p', '4p', '5pr', '5p', '6p', '7p', '8p', '9p',
  '1s', '2s', '3s', '4s', '5sr', '5s', '6s', '7s', '8s', '9s',
  'E', 'S', 'W', 'N', 'P', 'F', 'C', '?',
]

const SORT_INDEX = new Map(TILE_ORDER.map((tile, index) => [tile, index]))

const AKA_DORAS = new Set(['5mr', '5pr', '5sr'])

export function sortTiles(tiles: readonly string[]): string[] {
  return [...tiles].sort((a, b) => (SORT_INDEX.get(a) ?? 99) - (SORT_INDEX.get(b) ?? 99))
}

export function isAka(tile: string): boolean {
  return AKA_DORAS.has(tile)
}

export function tileGlyph(tile: string): string {
  return TILE_UNICODE[tile] ?? TILE_UNICODE['?']
}

export function tileLabel(tile: string, mjai2str: Record<string, string>): string {
  return mjai2str[tile] ?? tile
}

const FOUR_WINDS = ['E', 'S', 'W', 'N'] as const
const THREE_WINDS = ['E', 'S', 'W'] as const

/**
 * Seat wind of `playerSeat` given the self player's seat and seat wind.
 * In 3-player mahjong there is no North seat, so the rotation uses E/S/W only.
 */
export function seatWindFor(
  playerSeat: number,
  selfSeat: number,
  selfWind: string | null,
  playerCount: number,
): string {
  const list: readonly string[] = playerCount >= 4 ? FOUR_WINDS : THREE_WINDS
  const base = Math.max(0, list.indexOf(selfWind ?? ''))
  const offset = playerSeat - selfSeat
  return list[(((base + offset) % list.length) + list.length) % list.length]
}

export function formatScore(value: number): string {
  return value.toLocaleString('en-US')
}
