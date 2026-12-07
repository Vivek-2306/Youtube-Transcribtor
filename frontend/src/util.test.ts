import { describe, expect, it } from 'vitest'
import { clock, watchUrl } from './util'

describe('util', () => {
  it('formats times', () => {
    expect(clock(5)).toBe('0:05')
    expect(clock(3723)).toBe('1:02:03')
  })
  it('builds timestamp links', () => {
    expect(watchUrl('abc', 9.7)).toBe('https://www.youtube.com/watch?v=abc&t=9s')
  })
})
