import { expect, test } from 'vitest'
import { toFractions } from './crop'

// The crop dialog's square (spec §9), from react-easy-crop's percentages to what FastAPI reads.
const LANDSCAPE = { width: 4000, height: 3000 }
const PORTRAIT = { width: 3000, height: 4500 }

test('the largest square in the middle of a landscape or portrait photo', () => {
  expect(toFractions({ x: 12.5, y: 0, width: 75, height: 100 }, LANDSCAPE)).toEqual({ x: 0.125, y: 0, size: 1 })
  expect(toFractions({ x: 0, y: 1 / 6 * 100, width: 100, height: (3000 / 4500) * 100 }, PORTRAIT)).toEqual({
    x: 0,
    y: expect.closeTo(1 / 6) as number,
    size: 1,
  })
})

test('a zoomed-in square: its side is a fraction of the shorter edge', () => {
  expect(toFractions({ x: 50, y: 50, width: 50, height: (1500 / 4500) * 100 }, PORTRAIT)).toEqual({
    x: 0.5,
    y: 0.5,
    size: 0.5,
  })
})

test('a hair past an edge from rounding is moved back inside', () => {
  const crop = toFractions({ x: 25.01, y: 0.2, width: 75.001, height: 100 }, LANDSCAPE)!
  expect(crop.size).toBe(1)
  expect(crop.x).toBeCloseTo(0.25)
  expect(crop.y).toBe(0)
})

test("no crop when the photo's size isn't known", () => {
  expect(toFractions({ x: 0, y: 0, width: 100, height: 100 }, { width: 0, height: 0 })).toBeNull()
  expect(toFractions({ x: Number.NaN, y: 0, width: 100, height: 100 }, LANDSCAPE)).toBeNull()
})
