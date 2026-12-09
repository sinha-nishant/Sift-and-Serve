import type { ReactNode } from 'react'

// Line drawings for the Equipment on the recipe page, from the "Equipment icons" artboard in
// the Recipe website design canvas: three-quarter view, outlines only, on a 64 × 64 grid.
const DRAWINGS: Record<string, ReactNode> = {
  'Square pan': (
    <>
      <path d="M32 14 L54 25 L32 36 L10 25 Z" /><path d="M10 25 L12.6 33 L32 42.7 L51.4 33 L54 25 M32 36 V42.7" />
    </>
  ),
  'Rectangular pan': (
    <>
      <path d="M6 24 L24 15 L58 32 L40 41 Z" /><path d="M6 24 L8.6 32.4 L39.2 47.7 L55.4 39.6 L58 32 M40 41 L39.2 47.7" />
    </>
  ),
  'Half sheet pan': (
    <>
      <path d="M4 30 L26 19 L60 36 L38 47 Z" /><path d="M4 30 L5.4 33.2 L37.7 49.3 L58.6 38.9 L60 36 M38 47 L37.7 49.3" />
    </>
  ),
  'Round pan': (
    <>
      <ellipse cx="32" cy="24" rx="24" ry="9" /><path d="M8 24 V36 A24 9 0 0 0 56 36 V24" />
    </>
  ),
  'Loaf pan': (
    <>
      <path d="M8 22 L22 15 L56 32 L42 39 Z" /><path d="M8 22 L11 36 L41 51 L54 44 L56 32 M42 39 L41 51" />
    </>
  ),
  'Bundt pan': (
    <>
      <ellipse cx="32" cy="26" rx="24" ry="10" /><path d="M8 26 V37 A24 10 0 0 0 56 37 V26" /><path d="M14 33.5 V42.5 M22 36 V45 M32 37 V46 M42 36 V45 M50 33.5 V42.5" /><ellipse cx="32" cy="26.5" rx="19" ry="7.5" /><path d="M27.5 20 V30 M36.5 20 V30" /><ellipse cx="32" cy="20" rx="4.5" ry="2" />
    </>
  ),
  'Tube pan': (
    <>
      <ellipse cx="32" cy="26" rx="24" ry="9" /><path d="M8 26 V43 A24 9 0 0 0 56 43 V26" /><path d="M29 12 V31 M35 12 V31" /><ellipse cx="32" cy="12" rx="3" ry="1.3" />
    </>
  ),
  'Springform pan': (
    <>
      <path d="M8 36.5 Q4.5 37.5 4.5 40 A27.5 9 0 0 0 59.5 40 Q59.5 37.5 56 36.5" /><ellipse cx="32" cy="24" rx="24" ry="9" /><path d="M8 24 V36 A24 9 0 0 0 56 36 V24" /><rect x="52.5" y="27" width="7" height="7" rx="1.5" /><path d="M59.5 30.5 H62.5" />
    </>
  ),
  'Muffin tin': (
    <>
      <path d="M4 30 L28 18 L60 34 L36 46 Z" /><path d="M4 30 V35 L36 51 L60 39 V34 M36 46 V51" /><ellipse cx="16.9" cy="30" rx="4" ry="2" /><ellipse cx="27.9" cy="24.4" rx="4" ry="2" /><ellipse cx="26.5" cy="34.8" rx="4" ry="2" /><ellipse cx="37.5" cy="29.2" rx="4" ry="2" /><ellipse cx="36.1" cy="39.6" rx="4" ry="2" /><ellipse cx="47.1" cy="34" rx="4" ry="2" />
    </>
  ),
  'Saucepan': (
    <>
      <ellipse cx="26" cy="24" rx="16" ry="6" /><path d="M10 24 V42 A16 6 0 0 0 42 42 V24" /><path d="M41.5 25.5 L59 17.8 Q62 17.4 61.2 20.4 L42 29.5" />
    </>
  ),
  'Pot': (
    <>
      <path d="M12 23 V46 A20 7 0 0 0 52 46 V23" /><path d="M11 22 C13 9.5 51 9.5 53 22 A21 7.5 0 0 1 11 22 Z" /><path d="M29 12.6 V9 M35 12.6 V9" /><ellipse cx="32" cy="9" rx="3" ry="1.2" /><path d="M12 28 H8 V33 H12 M52 28 H56 V33 H52" />
    </>
  ),
  'Food scale': (
    <>
      <path d="M6 36 L28 25 L58 40 L36 51 Z" /><path d="M6 36 V42 L36 57 L58 46 V40 M36 51 V57" /><ellipse cx="32" cy="38" rx="13" ry="5.5" />
    </>
  ),
  'Stand mixer': (
    <>
      <path d="M14 50 V24 C14 15 20 11 29 11 H46 C51 11 54 14 54 18 C54 22 51 24 47 24 H26 C24 24 23 25.5 23 27.5 V50" /><rect x="9" y="50" width="44" height="6" rx="3" /><path d="M41 24 V30.5" /><ellipse cx="42" cy="33" rx="13" ry="2.5" /><path d="M29 33 C29 43 34 49 42 49 C50 49 55 43 55 33" />
    </>
  ),
  'Hand mixer': (
    <>
      <path d="M20 18 Q20 7 31 7 H40 Q47 7 47 18 M25 18 Q25 12 31 12 H39 Q42 12 42 18" /><path d="M10 26 Q10 18 20 18 H44 Q54 18 54 27 Q54 34 46 34 H18 Q10 34 10 26 Z" /><path d="M26 34 V44 M36 34 V44" /><ellipse cx="26" cy="50" rx="3.2" ry="6" /><ellipse cx="36" cy="50" rx="3.2" ry="6" />
    </>
  ),
  'Food processor': (
    <>
      <rect x="13" y="41" width="38" height="15" rx="4" /><circle cx="32" cy="48.5" r="2.3" /><path d="M16 20 V41 M48 20 V41" /><rect x="14" y="15" width="36" height="5" rx="2.5" /><path d="M36 15 V6 H44 V15" /><path d="M32 24 V38 M24 33 L40 31" />
    </>
  ),
  'Food thermometer': (
    <>
      <rect x="7" y="7" width="22" height="28" rx="7" /><rect x="11" y="11" width="14" height="9" rx="2" /><circle cx="18" cy="27" r="2.6" /><path d="M24.5 35 L53 56.2 Q55.8 56.6 55.2 53.8 L27.5 33" />
    </>
  ),
  'Sieve': (
    <>
      <ellipse cx="28" cy="26" rx="18" ry="6" /><path d="M10 26 A18 19 0 0 0 46 26" /><path d="M14 29.5 Q16 37 19.5 42.6 M20.5 31.2 Q22 38 23.5 43.3 M28 32 V43.8 M35.5 31.2 Q34 38 32.5 43.6 M42 29.5 Q40 37 36.5 42.6 M11 32.5 Q28 39 45 32.5 M13.7 37.5 Q28 43 42.3 37.5 M18.3 42 Q28 45.5 37.7 42" /><path d="M45.5 23.5 L59.5 17.5 Q61.5 17 61.5 19 Q61.5 20.3 60 21 L46 27 M10 26 H6.5" />
    </>
  ),
  'Cooling rack': (
    <>
      <path d="M6 30 L28 19 L58 34 L36 45 Z" /><path d="M13.5 33.8 L35.5 22.8 M21 37.5 L43 26.5 M28.5 41.3 L50.5 30.3 M13.3 26.3 L43.3 41.3 M20.6 22.7 L50.6 37.7" /><path d="M6 30 V36 M36 45 V51 M58 34 V40" />
    </>
  ),
  'Parchment paper': (
    <>
      <path d="M10 22 L4 46 H60 L54 22" /><rect x="8" y="14" width="48" height="10" rx="5" /><ellipse cx="51" cy="19" rx="2.5" ry="5" />
    </>
  ),
  'Rolling pin': (
    <>
      <g transform="rotate(-28 32 32)"><rect x="13" y="25" width="38" height="14" rx="6" /><path d="M13 29 H6 A3 3 0 0 0 6 35 H13 M51 29 H58 A3 3 0 0 1 58 35 H51" /></g>
    </>
  ),
  'Pastry brush': (
    <>
      <g transform="rotate(-38 32 32)"><path d="M30 29 H6 A3 3 0 0 0 6 35 H30" /><rect x="30" y="27" width="8" height="10" rx="1.5" /><path d="M38 27 H54 Q59 32 54 37 H38 M42 32 H55" /></g>
    </>
  ),
  // Not on the Equipment list, but a recipe can still name one.
  Whisk: (
    <>
      <path d="M32 37 V58" />
      <path d="M32 37 C21 37 19 24 19 16 A13 13 0 0 1 45 16 C45 24 43 37 32 37 Z" />
      <path d="M32 37 C28 37 26.5 24 26.5 16 S28 5.5 32 5.5 S37.5 8 37.5 16 S36 37 32 37 Z" />
    </>
  ),
  Spatula: (
    <>
      <rect x="22" y="6" width="20" height="26" rx="8" />
      <path d="M32 32 V58" />
    </>
  ),
  Bowl: (
    <>
      <ellipse cx="32" cy="26" rx="22" ry="6" />
      <path d="M10 26 A22 22 0 0 0 54 26" />
      <path d="M24 50.5 H40" />
    </>
  ),
}

// Picked by the words in the Equipment's name, most specific first ("parchment sheet" is paper,
// not a sheet pan); anything else gets a bowl.
const MATCHES: [RegExp, string][] = [
  [/\b(springform)\b/i, 'Springform pan'],
  [/\b(bundt)\b/i, 'Bundt pan'],
  [/\b(tube|angel food)\b/i, 'Tube pan'],
  [/\b(loaf)\b/i, 'Loaf pan'],
  [/\b(muffin|cupcake)\b/i, 'Muffin tin'],
  [/\b(parchment|paper|liners?)\b/i, 'Parchment paper'],
  [/\b(sheet|baking trays?|sheet pans?)\b/i, 'Half sheet pan'],
  [/\b(square)\b/i, 'Square pan'],
  [/\b(round|cake pans?)\b/i, 'Round pan'],
  [/\b(saucepans?|skillets?|frying pans?|woks?)\b/i, 'Saucepan'],
  [/\b(pots?|stockpots?|dutch ovens?)\b/i, 'Pot'],
  [/\b(scales?)\b/i, 'Food scale'],
  [/\b(stand mixers?)\b/i, 'Stand mixer'],
  [/\b(spatulas?|spoons?|scrapers?)\b/i, 'Spatula'],
  [/\b(whisks?)\b/i, 'Whisk'],
  [/\b(mixers?|beaters?)\b/i, 'Hand mixer'],
  [/\b(food processors?|blenders?)\b/i, 'Food processor'],
  [/\b(thermometers?)\b/i, 'Food thermometer'],
  [/\b(sieves?|sifters?|strainers?)\b/i, 'Sieve'],
  [/\b(racks?)\b/i, 'Cooling rack'],
  [/\b(rolling pins?)\b/i, 'Rolling pin'],
  [/\b(brush(es)?)\b/i, 'Pastry brush'],
  [/\b(pans?|tins?|dish(es)?|trays?|mou?lds?)\b/i, 'Rectangular pan'],
]

function equipmentIconName(name: string): string {
  return MATCHES.find(([words]) => words.test(name))?.[1] ?? 'Bowl'
}

export function EquipmentIcon({ name }: { name: string }) {
  const icon = equipmentIconName(name)
  return (
    <svg
      aria-hidden="true"
      data-icon={icon}
      width="40"
      height="40"
      viewBox="0 0 64 64"
      fill="none"
      className="stroke-accent"
      strokeWidth="2.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {DRAWINGS[icon]}
    </svg>
  )
}
