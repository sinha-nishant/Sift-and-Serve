import { TimerBar } from 'recipes-web'
import { saveTimers } from '../samples'

const here = { slug: 'sample-bake', title: 'Sample Bake', level: 'hobbyist' }
saveTimers([
  // A range's low end has rung: "Check now", with +3 min to run on to the high end.
  { id: 'sample-bake#hobbyist/11/1', ...here, step: '11', label: '27–30 minutes', low: 27, high: 30, left: -0.2 },
  { id: 'sample-bake#hobbyist/6/1', ...here, step: '6', label: '1 hour', low: 60, high: 60, left: 41.5 },
  { id: 'sample-bake#hobbyist/3/1', ...here, step: '3', label: '10 minutes', low: 10, high: 10, left: 4.25, paused: true },
  // Another Recipe's timer links back to it.
  { id: 'focaccia#hobbyist/5/1', slug: 'focaccia', title: 'Rosemary Focaccia', level: 'hobbyist', step: '5', label: '45 minutes', low: 45, high: 45, left: 12 },
])

// The bar is fixed to the bottom of the window; the box holds it here.
export const Running = () => (
  <div style={{ position: 'relative', height: 420, transform: 'translateZ(0)' }}>
    <TimerBar slug="sample-bake" />
  </div>
)
