import { render } from '@testing-library/react'
import { expect, test } from 'vitest'
import { EquipmentIcon } from './equipmentIcons'

// The drawing the icon for this name uses.
function equipmentIconName(name: string) {
  const { container, unmount } = render(<EquipmentIcon name={name} />)
  const icon = container.querySelector('svg')?.getAttribute('data-icon')
  unmount()
  return icon
}

test('each name on the Equipment list gets its own drawing, sizes and all', () => {
  const names: [string, string][] = [
    ['8×8 square pan', 'Square pan'],
    ['9×13 rectangular pan', 'Rectangular pan'],
    ['half sheet pan', 'Half sheet pan'],
    ['9-inch round pan', 'Round pan'],
    ['9×5 loaf pan', 'Loaf pan'],
    ['10-cup bundt pan', 'Bundt pan'],
    ['10-inch tube pan', 'Tube pan'],
    ['9-inch springform pan', 'Springform pan'],
    ['12-cup muffin tin', 'Muffin tin'],
    ['saucepan', 'Saucepan'],
    ['pot', 'Pot'],
    ['food scale', 'Food scale'],
    ['stand mixer', 'Stand mixer'],
    ['hand mixer', 'Hand mixer'],
    ['food processor', 'Food processor'],
    ['food thermometer', 'Food thermometer'],
    ['sieve', 'Sieve'],
    ['cooling rack', 'Cooling rack'],
    ['parchment paper', 'Parchment paper'],
    ['rolling pin', 'Rolling pin'],
    ['pastry brush', 'Pastry brush'],
  ]
  expect(names.map(([name]) => equipmentIconName(name))).toEqual(names.map(([, icon]) => icon))
})

test('names off the list fall back by their words, then to a bowl', () => {
  expect(equipmentIconName('parchment sheet')).toBe('Parchment paper')
  expect(equipmentIconName('baking dish')).toBe('Rectangular pan')
  expect(equipmentIconName('balloon whisk')).toBe('Whisk')
  expect(equipmentIconName('mixing bowl')).toBe('Bowl')
})

test('the icon is drawn, hidden from screen readers since its name is written beside it', () => {
  const { container } = render(<EquipmentIcon name="9-inch springform pan" />)
  const svg = container.querySelector('svg')
  expect(svg).toHaveAttribute('data-icon', 'Springform pan')
  expect(svg).toHaveAttribute('aria-hidden', 'true')
  expect(svg?.childElementCount).toBeGreaterThan(0)
})
