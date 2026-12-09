import { expect, test } from 'vitest'
import { buttonClass, cardButtonClass, cardSecondaryButtonClass, secondaryButtonClass } from './buttons'

const tokens = (className: string) => className.split(/\s+/)

test('every button shares one shape, and none is underlined', () => {
  for (const className of [buttonClass, secondaryButtonClass, cardButtonClass, cardSecondaryButtonClass]) {
    expect(tokens(className)).toEqual(expect.arrayContaining(['rounded-full', 'px-5', 'py-2.5', 'text-sm', 'font-semibold']))
    expect(tokens(className)).not.toContain('underline')
    expect(tokens(className)).toContain('no-underline')
  }
  expect(tokens(buttonClass)).toContain('bg-accent')
  expect(tokens(secondaryButtonClass)).toContain('border-line-strong')
})

test('a button inside a card is close to full width and centred', () => {
  for (const className of [cardButtonClass, cardSecondaryButtonClass]) {
    expect(tokens(className)).toEqual(expect.arrayContaining(['flex', 'w-11/12', 'mx-auto']))
    expect(tokens(className)).not.toContain('inline-flex')
  }
  expect(tokens(cardButtonClass)).toContain('bg-accent')
})
