// Every line of the chat panel's copy (spec-reader-chat §3.1 to §3.3), once. A two-part notice is
// [bold first line, the rest].

export type Notice = readonly [string, string]

export const TITLE = 'Ask about the recipe'
export const PANEL_LABEL = 'Recipe chat'
export const HAS_CHAT = 'Has a chat'
export const CLOSE = 'Close chat'
export const START_OVER = 'Start over'
export const CONFIRM_START_OVER = 'Start over? This clears the chat and your changes to the recipe.'
export const CLEAR_CHAT = 'Clear chat and changes'
export const KEEP = 'Keep'
export const START_OVER_FAILED = 'Couldn’t start over. Try again in a moment.'

export const LOG_LABEL = 'Chat'
export const NOT_SAVED: Notice = ['This chat isn’t saved.', 'It’s gone when you close this tab.']
export const INTRO =
  'Tell me what you don’t have, or ask about the recipe. I can swap equipment and ingredients and change the steps to match.'
export const SUGGESTIONS_LABEL = 'Suggestions'
export const CHOSE = 'Chose: '
export const THINKING = 'Thinking…'
export const OPTIONS_LABEL = 'Options'
export const UPDATING = 'Updating the recipe…'
export const EDITS_LANDED = 'Changes and additions are in sage green on the recipe.'
export const SHOW_ME = 'Show me'

export const switchTo = (scale: string) => `Switch to ${scale}`
export const SWITCH_IS_FREE = 'Doesn’t use a message'
export const switched = (scale: string, pan: string | null | undefined) =>
  pan ? `Switched to ${scale} · ${pan}` : `Switched to ${scale}`

export const EDITS_FAILED: Notice = ['I couldn’t make that change to the recipe.', 'Nothing on the page changed.']
export const TRY_AGAIN = 'Try again'
export const TRY_AGAIN_IS_FREE = 'Trying again doesn’t use a message.'
export const INTERRUPTED = 'The reply was interrupted.'
export const RESTING: Notice = ['Recipe chat is resting for now.', 'Try again later.']
export const BUSY: Notice = ['The chat is busy.', 'Try again in a minute.']
export const CAPTCHA_FAILED = 'The check that you’re not a bot didn’t pass. Try it again.'
export const EXPIRED: Notice = ['This chat has ended.', 'Start over to begin a new one.']

export const CHAT_LIMIT = 10
export const DAY_LIMIT = 15
export const chatLimitReached = (limit = CHAT_LIMIT): Notice => [
  `This chat has used its ${limit} messages.`,
  'Your changes stay. Start over to begin a new chat.',
]
/** "about an hour" for 1, else "about N hours" (as `demo.py`'s `_check_cap` words it). */
export const freeIn = (hours: number) => (hours <= 1 ? 'about an hour' : `about ${Math.round(hours)} hours`)
export const dayLimitReached = (hours: number | null | undefined, limit = DAY_LIMIT): Notice => [
  `You’ve used all ${limit} chat messages for today.`,
  `The next one is free in ${freeIn(Math.max(1, hours ?? 1))}. Your changes stay.`,
]

export const AI_SUGGESTIONS = 'AI suggestions'
export const counter = (chatUsed: number, chatLimit: number, dayUsed: number, dayLimit: number) =>
  `${chatUsed} of ${chatLimit} in this chat · ${dayUsed} of ${dayLimit} today`

export const MESSAGE_LABEL = 'Message'
export const PLACEHOLDER = 'I don’t have a…'
export const SEND = 'Send'
/** At most 500 characters, as the server checks (§11). */
export const MAX_MESSAGE = 500

/** The same words, whichever apostrophe the server or the page used. */
export function sameText(a: string, b: string): boolean {
  const plain = (text: string) => text.replace(/[‘’]/g, "'").trim()
  return plain(a) === plain(b)
}
