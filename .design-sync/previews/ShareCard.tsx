import type { ReactNode } from 'react'
import { ShareCard } from 'recipes-web'

// The card is 1200×630; shown at half size, as a chat app or Slack would show it.
const Half = ({ children }: { children: ReactNode }) => (
  <div style={{ width: 600, height: 315, overflow: 'hidden', borderRadius: 12 }}>
    <div style={{ transform: 'scale(0.5)', transformOrigin: 'top left' }}>{children}</div>
  </div>
)

export const Home = () => (
  <Half>
    <ShareCard headline="Bake something good today." line="Clear, tested recipes with every step explained." />
  </Half>
)
export const Demo = () => (
  <Half>
    <ShareCard headline="Test-drive the recipe editor" line="Paste any recipe. Get it structured, checked and rewritten." />
  </Half>
)
export const Join = () => (
  <Half>
    <ShareCard headline="Publish your own Recipes" line="Authors are invited. Ask to join." />
  </Half>
)
