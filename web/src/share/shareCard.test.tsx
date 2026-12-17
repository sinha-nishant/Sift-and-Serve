import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { ShareCard } from './ShareCard'
import { SHARE_CARDS } from './shareCards'

test('a share card shows the logo, the headline, its line and where the site is', () => {
  const { container } = render(<ShareCard {...SHARE_CARDS.demo} />)

  expect(screen.getByText('Your recipe, written for beginners and experts')).toBeInTheDocument()
  expect(screen.getByText('Got a recipe only you know how to make? Paste it in.')).toBeInTheDocument()
  expect(screen.getByText('Sift & Serve · sinhanishant.com/recipes')).toBeInTheDocument()
  const card = container.querySelector('[data-share-card]')!
  // 1200×630 in the light palette, whatever the Reader's theme.
  expect(card).toHaveClass('light', 'w-[1200px]', 'h-[630px]', 'bg-hl')
  expect(card.querySelector('svg')).toHaveClass('size-[288px]')
})

test('there is a card for the home, demo and join pages', () => {
  expect(Object.keys(SHARE_CARDS).sort()).toEqual(['demo', 'home', 'join'])
})
