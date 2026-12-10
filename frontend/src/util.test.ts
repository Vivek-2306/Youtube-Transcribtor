import { describe, expect, it } from 'vitest'
import { activeSection, clock, isPlaylistUrl, watchUrl } from './util'

describe('util', () => {
  it('formats times', () => {
    expect(clock(5)).toBe('0:05')
    expect(clock(3723)).toBe('1:02:03')
  })
  it('builds timestamp links', () => {
    expect(watchUrl('abc', 9.7)).toBe('https://www.youtube.com/watch?v=abc&t=9s')
  })
  it('tells playlist pages from videos', () => {
    expect(isPlaylistUrl('https://www.youtube.com/playlist?list=PLabc123')).toBe(true)
    expect(isPlaylistUrl('youtube.com/playlist?list=PLabc123&si=x')).toBe(true)
    expect(isPlaylistUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc123')).toBe(false)
    expect(isPlaylistUrl('https://www.youtube.com/playlist')).toBe(false)
    expect(isPlaylistUrl('not a url at all')).toBe(false)
    expect(isPlaylistUrl('')).toBe(false)
  })
  it('finds the section being played', () => {
    const starts = [0, 60, 150, 300]
    expect(activeSection(starts, 0)).toBe(0)
    expect(activeSection(starts, 59.9)).toBe(0)
    expect(activeSection(starts, 60)).toBe(1)
    expect(activeSection(starts, 1000)).toBe(3)
    expect(activeSection([30, 90], 10)).toBe(-1)
    expect(activeSection([], 10)).toBe(-1)
  })
})
