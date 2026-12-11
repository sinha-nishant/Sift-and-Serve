import type { ReaderRecipe } from './recipe'

// A published Recipe's page as the server sends it at Hobbyist 1× with grams, for tests.
export const BROWNIES: ReaderRecipe = {
  slug: 'brownies',
  level: 'hobbyist',
  factor: 1,
  grams: true,
  title: 'Fudgy Brownies',
  headnote: 'Dense and dark.',
  photo: null,
  makes: '16 brownies',
  time: 'About 1 hr (25 min active)',
  category: 'Bars and brownies',
  byline: 'A Cook',
  pan: '8×8 square pan',
  equipment: ['8×8 square pan', 'parchment paper'],
  groups: [
    {
      name: 'Ganache',
      lines: [
        {
          amount: '134 g',
          item: 'Dark chocolate',
          brand: 'Guittard',
          prep_note: 'chopped',
          substitution_note: '',
          optional: false,
          looked_up: false,
        },
        {
          amount: '½ cup (100 g)',
          item: 'Coconut oil',
          brand: '',
          prep_note: '',
          substitution_note: '',
          optional: false,
          looked_up: true,
        },
      ],
    },
    {
      name: '',
      lines: [
        {
          amount: '',
          item: 'Salt, to taste',
          brand: '',
          prep_note: '',
          substitution_note: '',
          optional: false,
          looked_up: false,
        },
      ],
    },
  ],
  sources: [{ item: 'coconut oil', sources: [{ name: 'USDA FoodData Central', url: 'https://fdc.nal.usda.gov/' }] }],
  scales: [
    {
      factor: 0.5,
      label: '½×',
      available: false,
      reason: 'No standard pan fits half this recipe',
      makes: '8 brownies',
      pan: null,
      bake_time: '25 minutes',
    },
    { factor: 1, label: '1×', available: true, reason: '', makes: '16 brownies', pan: '8×8 square pan', bake_time: '25 minutes' },
    {
      factor: 2,
      label: '2×',
      available: true,
      reason: '',
      makes: '32 brownies',
      pan: '9×13 rectangular pan',
      bake_time: '30–35 minutes',
    },
  ],
  levels: ['beginner', 'hobbyist', 'expert'],
  untested_warning: '',
  method_sources: [],
  opening_note: '',
  method: [
    {
      number: 1,
      of: 2,
      parts: [{ text: 'Melt the ' }, { text: 'chocolate', kind: 'ingredient' }, { text: '.' }],
      substeps: [
        { number: '1.1', parts: [{ text: 'Stir in the ' }, { text: 'espresso mixture', kind: 'group' }, { text: '.' }] },
      ],
      needs: [
        { amount: '134 g', item: 'dark chocolate' },
        { amount: '½ cup (100 g)', item: 'coconut oil' },
      ],
    },
    {
      number: 2,
      of: 2,
      parts: [
        { text: 'Bake at ' },
        { text: '350°F (180°C)', kind: 'temperature' },
        { text: ' for ' },
        { text: '25 minutes', kind: 'duration', timer: { min: 25, max: 25 } },
        { text: '.' },
      ],
      substeps: [],
      needs: [],
    },
  ],
}
