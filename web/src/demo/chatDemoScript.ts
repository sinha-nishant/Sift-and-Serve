// The Demo's chat drawing's script (ChatDemo.tsx): the Reader's message, the reply, and the
// frames they play in.
//
// It is what chat really does with this message (the prompt's rule: a Reader who names a workable
// alternative gets the change at once). Its edits are those of the brownie fixture's test
// (`api/tests/test_chat_edits.py`: drop the sieve, add a whisk), with Step 5.1 reworded more briefly; the
// drawing's Parts and marks are what `chat_page` answers for them at Hobbyist.

export const MESSAGE = "I don't have a sieve. Can I use a whisk?"
export const REPLY = 'Yes, a whisk works. Whisking the flour breaks up any clumps, just as sifting would.'
export const WORDS = REPLY.split(' ')

export type Phase = 'intro' | 'typing' | 'thinking' | 'streaming' | 'updating' | 'landed'
export type Frame = { phase: Phase; typed: number; words: number; ms: number }

/** How long each part of the script stays on screen, in ms. */
const TIMING = {
  intro: 2200,
  key: 45,
  sent: 500,
  thinking: 1200,
  word: 130,
  updating: 1400,
  landed: 5500,
  /** With less motion, the message and the reply each show whole for this long. */
  whole: 1800,
}

/** The script, frame by frame: the message typed a letter at a time and the reply a word at a
 * time, or (with less motion) each whole at once. */
export function framesFor(reduced: boolean): Frame[] {
  const all = MESSAGE.length
  const frames: Frame[] = [{ phase: 'intro', typed: 0, words: 0, ms: TIMING.intro }]
  if (reduced) frames.push({ phase: 'typing', typed: all, words: 0, ms: TIMING.whole })
  else {
    for (let n = 1; n <= all; n++) {
      frames.push({ phase: 'typing', typed: n, words: 0, ms: n === all ? TIMING.sent : TIMING.key })
    }
  }
  frames.push({ phase: 'thinking', typed: 0, words: 0, ms: TIMING.thinking })
  if (reduced) frames.push({ phase: 'streaming', typed: 0, words: WORDS.length, ms: TIMING.whole })
  else {
    for (let n = 1; n <= WORDS.length; n++) frames.push({ phase: 'streaming', typed: 0, words: n, ms: TIMING.word })
  }
  frames.push({ phase: 'updating', typed: 0, words: WORDS.length, ms: TIMING.updating })
  frames.push({ phase: 'landed', typed: 0, words: WORDS.length, ms: TIMING.landed })
  return frames
}
