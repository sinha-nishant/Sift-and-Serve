import { TimerPill } from 'recipes-web'
import { saveTimers } from '../samples'

const where = { slug: 'sample-bake', title: 'Sample Bake' }
saveTimers([
  { id: 'sample-bake#hobbyist/11/1', ...where, level: 'hobbyist', step: '11', label: '27–30 minutes', low: 27, high: 30, left: 18.7 },
])

// Idle: a tap starts the Step's timer (and doesn't cross the Step off).
export const Idle = () => (
  <p className="max-w-[560px] text-body text-ink">
    Let the dough rest for{' '}
    <TimerPill
      part={{ text: '10 minutes', kind: 'duration', timer: { min: 10, max: 10 } }}
      id="sample-bake#hobbyist/4/1"
      {...where}
      step="4"
    />
    , covered.
  </p>
)

// Running: the same pill counts down while its timer runs.
export const Running = () => (
  <p className="max-w-[560px] text-body text-ink">
    Bake{' '}
    <TimerPill
      part={{ text: '27–30 minutes', kind: 'duration', timer: { min: 27, max: 30 } }}
      id="sample-bake#hobbyist/11/1"
      {...where}
      step="11"
    />
    , test for moist crumbs.
  </p>
)
