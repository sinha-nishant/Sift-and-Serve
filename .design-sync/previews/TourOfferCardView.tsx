import { TourOfferCardView } from 'recipes-web'
import { noop } from '../samples'

// The card is fixed to the bottom right of the page; the box holds it here.
export const Offer = () => (
  <div style={{ position: 'relative', height: 200, transform: 'translateZ(0)' }}>
    <TourOfferCardView onStart={noop} onDismiss={noop} />
  </div>
)
