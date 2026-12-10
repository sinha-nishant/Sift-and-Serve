import { TourCard, TourEndButton, buttonClass, secondaryButtonClass } from 'recipes-web'
import { noop } from '../samples'

export const FirstStep = () => (
  <TourCard
    title="Start with the test drive"
    text="Paste any recipe here. It’s read into a structured recipe, checked for problems, and rewritten for a beginner and an expert."
    index={0}
    size={6}
  >
    <button type="button" className={buttonClass}>Next</button>
    <TourEndButton onClick={noop} />
  </TourCard>
)
export const MiddleStep = () => (
  <TourCard
    title="Beginner talks you through it"
    text="Beginner adds tips and what to look for at every step. Amounts, times and temperatures stay the same."
    index={3}
    size={6}
  >
    <button type="button" className={buttonClass}>Next</button>
    <button type="button" className={secondaryButtonClass}>Back</button>
    <TourEndButton onClick={noop} />
  </TourCard>
)
export const LastStep = () => (
  <TourCard
    title="Expert keeps it short"
    text="Expert is the short version for confident bakers. Switch any time; the link to the page keeps the Level you picked."
    index={5}
    size={6}
  >
    <button type="button" className={buttonClass}>Done</button>
    <button type="button" className={secondaryButtonClass}>Back</button>
    <TourEndButton onClick={noop} />
  </TourCard>
)
/** On a page the current step doesn't live on: back to where the tour is. */
export const Continue = () => (
  <TourCard title="Choose how much help you want" index={2} size={6}>
    <button type="button" className={buttonClass}>Continue the tour</button>
    <TourEndButton onClick={noop} />
  </TourCard>
)
