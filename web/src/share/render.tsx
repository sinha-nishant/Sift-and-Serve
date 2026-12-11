// The page `npm run share-cards` photographs (share-cards.html?page=demo): one ShareCard, alone.
// Only the Vite dev server serves it; the build leaves it out.
import '@fontsource-variable/plus-jakarta-sans'
import { createRoot } from 'react-dom/client'
import '../index.css'
import { ShareCard } from './ShareCard'
import { SHARE_CARDS, type SharePage } from './shareCards'

const page = new URLSearchParams(location.search).get('page') as SharePage
const card = SHARE_CARDS[page]
createRoot(document.getElementById('root')!).render(card ? <ShareCard {...card} /> : <p>No card for “{page}”.</p>)
