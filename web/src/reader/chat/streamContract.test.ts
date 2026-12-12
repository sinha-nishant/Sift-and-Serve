// The stream contract (spec-reader-chat §5.3, §14.1): the golden files FastAPI's encoder wrote
// (api/tests/test_chat_stream.py, regenerated with UPDATE_GOLDEN=1) read through the pinned `ai`'s
// own parsing, as `useChat`'s DefaultChatTransport reads the chat routes' responses.
import { parseJsonEventStream, readUIMessageStream, uiMessageChunkSchema } from 'ai'
import type { UIMessage, UIMessageChunk } from 'ai'
import { describe, expect, it } from 'vitest'

const files = import.meta.glob<string>('./fixtures/*.sse', { query: '?raw', import: 'default', eager: true })

function golden(name: string): string {
  const text = files[`./fixtures/${name}`]
  if (text === undefined) throw new Error(`no golden file ${name}`)
  return text
}

// The file's bytes as a response body, cut into small pieces so events arrive split.
function body(text: string, size = 7): ReadableStream<Uint8Array> {
  const bytes = new TextEncoder().encode(text)
  return new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size))
      controller.close()
    },
  })
}

async function chunks(name: string): Promise<UIMessageChunk[]> {
  const parsed = parseJsonEventStream({ stream: body(golden(name)), schema: uiMessageChunkSchema })
  const out: UIMessageChunk[] = []
  for await (const result of parsed) {
    if (!result.success) throw result.error
    out.push(result.value)
  }
  return out
}

async function finalMessage(name: string): Promise<UIMessage> {
  const parsed = await chunks(name)
  const stream = new ReadableStream<UIMessageChunk>({
    start(controller) {
      for (const chunk of parsed) controller.enqueue(chunk)
      controller.close()
    },
  })
  let last: UIMessage | undefined
  for await (const message of readUIMessageStream({ stream })) last = message
  if (last === undefined) throw new Error('no message')
  return last
}

const COUNTS = { chat_used: 3, chat_limit: 10, day_used: 5, day_limit: 15, next_free_in_hours: null }
const FREE = { ...COUNTS, chat_used: 2, day_used: 4 }
const EDITS = {
  lines: { changed: 1, added: 0, removed: 0 },
  equipment: { added: 1, removed: 1 },
  levels: ['hobbyist'],
}

describe('the chat stream, read by ai', () => {
  it('has a golden file for each kind of call', () => {
    expect(Object.keys(files).sort()).toEqual([
      './fixtures/anonymous-first.sse',
      './fixtures/edits-failed.sse',
      './fixtures/error-mid-stream.sse',
      './fixtures/message.sse',
      './fixtures/rewrite.sse',
      './fixtures/tap-with-edits.sse',
    ])
  })

  it('skips the : ping keep-alive comments', async () => {
    expect(golden('message.sse')).toContain('\n: ping\n')
    expect(golden('tap-with-edits.sse')).toContain('\n: ping\n')
    const types = (await chunks('message.sse')).map((c) => c.type)
    expect(types).toEqual([
      'start',
      'text-start',
      'text-delta',
      'text-delta',
      'text-delta',
      'text-end',
      'data-options',
      'finish',
    ])
  })

  it('reads a message: the counts on start, the reply, its Options', async () => {
    const parsed = await chunks('message.sse')
    expect(parsed[0]).toEqual({ type: 'start', messageId: 'msg-1', messageMetadata: COUNTS })
    expect(parsed[2]).toEqual({ type: 'text-delta', id: 'reply', delta: 'You can skip ' })

    const message = await finalMessage('message.sse')
    expect(message.id).toBe('msg-1')
    expect(message.metadata).toEqual(COUNTS)
    expect(message.parts).toEqual([
      {
        type: 'text',
        text: 'You can skip the sieve: whisk the cocoa into the flour.',
        state: 'done',
      },
      { type: 'data-options', data: { options: ['Skip the sieve', 'Use a whisk instead'] } },
    ])
  })

  it('reads a tap with edits: the Scale switch, the edits, and the corrected counts', async () => {
    const types = (await chunks('tap-with-edits.sse')).map((c) => c.type)
    expect(types).toEqual([
      'start',
      'text-start',
      'text-delta',
      'text-delta',
      'text-end',
      'data-switch-scale',
      'data-chat-edits',
      'message-metadata',
      'finish',
    ])
    const message = await finalMessage('tap-with-edits.sse')
    expect(message.metadata).toEqual(FREE)
    expect(message.parts.slice(1)).toEqual([
      { type: 'data-switch-scale', data: { scale: 2 } },
      { type: 'data-chat-edits', data: EDITS },
    ])
  })

  it('reads a Level rewrite: no text, only the edits', async () => {
    const message = await finalMessage('rewrite.sse')
    expect(message.metadata).toEqual(COUNTS)
    expect(message.parts).toEqual([{ type: 'data-chat-edits', data: { ...EDITS, levels: ['beginner'] } }])
  })

  it("reads an anonymous chat's first call: the chat key on start, the blob at the end", async () => {
    const message = await finalMessage('anonymous-first.sse')
    expect(message.metadata).toMatchObject({ chat_used: 1, chat_key: 'k3y-from-the-server' })
    expect(message.parts.map((p) => p.type)).toEqual(['text', 'data-options', 'data-chat-state'])
    expect(message.parts.at(-1)).toEqual({
      type: 'data-chat-state',
      data: { blob: 'eyJjaGF0X2tleSI6Ii4uLiJ9.c2lnbmF0dXJl' },
    })
  })

  it('reads failed edits: the reply stays, the blob still comes', async () => {
    const message = await finalMessage('edits-failed.sse')
    expect(message.parts.map((p) => p.type)).toEqual(['text', 'data-edits-failed', 'data-chat-state'])
    expect(message.metadata).toEqual(FREE)
  })

  it('reads a failure mid-stream: the corrected counts, then the error text', async () => {
    const parsed = await chunks('error-mid-stream.sse')
    expect(parsed.slice(-2)).toEqual([
      { type: 'message-metadata', messageMetadata: FREE },
      { type: 'error', errorText: 'The reply was interrupted.' },
    ])

    const errors: unknown[] = []
    const stream = new ReadableStream<UIMessageChunk>({
      start(controller) {
        for (const chunk of parsed) controller.enqueue(chunk)
        controller.close()
      },
    })
    let last: UIMessage | undefined
    for await (const message of readUIMessageStream({ stream, onError: (e) => errors.push(e) })) last = message
    expect(last?.metadata).toEqual(FREE)
    expect(errors).toHaveLength(1)
    expect(String(errors[0])).toContain('The reply was interrupted.')
  })
})
