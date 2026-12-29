import { describe, expect, it } from 'vitest'
import { formatScore, isAka, seatWindFor, sortTiles, tileGlyph, tileLabel } from './tiles'

describe('tiles', () => {
  it('sorts tiles in canonical order with red fives first', () => {
    const hand = ['9s', 'E', '5m', '1p', '5mr', '1m', '5pr', '5p', 'P']
    expect(sortTiles(hand)).toEqual(['1m', '5mr', '5m', '1p', '5pr', '5p', '9s', 'E', 'P'])
  })

  it('does not mutate the input', () => {
    const hand = ['9m', '1m']
    sortTiles(hand)
    expect(hand).toEqual(['9m', '1m'])
  })

  it('detects red fives', () => {
    expect(isAka('5mr')).toBe(true)
    expect(isAka('5pr')).toBe(true)
    expect(isAka('5sr')).toBe(true)
    expect(isAka('5m')).toBe(false)
    expect(isAka('E')).toBe(false)
  })

  it('maps tiles to unicode glyphs with a fallback', () => {
    expect(tileGlyph('1m')).toBe('\u{1f007}')
    expect(tileGlyph('C')).toBe('\u{1f004}')
    expect(tileGlyph('unknown')).toBe('\u{1f02b}')
  })

  it('localizes tile names', () => {
    expect(tileLabel('1m', { '1m': '一萬' })).toBe('一萬')
    expect(tileLabel('9p', {})).toBe('9p')
  })
})

describe('seatWindFor', () => {
  it('rotates winds around the table for 4 players', () => {
    // Self is seat 2 with seat wind South: seat 3 -> West, seat 0 -> North, seat 1 -> East.
    expect(seatWindFor(2, 2, 'S', 4)).toBe('S')
    expect(seatWindFor(3, 2, 'S', 4)).toBe('W')
    expect(seatWindFor(0, 2, 'S', 4)).toBe('N')
    expect(seatWindFor(1, 2, 'S', 4)).toBe('E')
  })

  it('uses only E/S/W for 3 players', () => {
    expect(seatWindFor(0, 0, 'E', 3)).toBe('E')
    expect(seatWindFor(1, 0, 'E', 3)).toBe('S')
    expect(seatWindFor(2, 0, 'E', 3)).toBe('W')
    expect(seatWindFor(0, 1, 'S', 3)).toBe('E')
    expect(seatWindFor(1, 1, 'S', 3)).toBe('S')
    expect(seatWindFor(2, 1, 'S', 3)).toBe('W')
  })

  it('falls back gracefully for unknown winds', () => {
    expect(seatWindFor(0, 0, null, 4)).toBe('E')
    expect(seatWindFor(1, 0, '?', 4)).toBe('S')
  })
})

describe('formatScore', () => {
  it('adds thousands separators', () => {
    expect(formatScore(25000)).toBe('25,000')
    expect(formatScore(0)).toBe('0')
  })
})
