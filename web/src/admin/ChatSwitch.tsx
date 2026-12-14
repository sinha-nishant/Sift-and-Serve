import { Description, Field, Label, Switch } from '@headlessui/react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { queryKeys } from '../queryKeys'
import { fetchChatSwitch, setChatSwitch, type ChatSwitchState } from './chatSwitchApi'
import { errorMessage } from './signIn'
import { ErrorText } from './ui'

// The Kitchen's Recipe chat switch (spec-reader-chat §4 Kill switch, §10.6), the Admin's only:
// chat on or off for every published Recipe, with no deploy. Without chat's keys on the server
// chat stays off whatever the switch says, so the switch is disabled.

export function ChatSwitch({ supabase }: { supabase: SupabaseClient }) {
  const queryClient = useQueryClient()
  const read = useQuery({ queryKey: queryKeys.chatSwitch, queryFn: () => fetchChatSwitch(supabase) })
  const [changeError, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const error = changeError || (read.error ? errorMessage(read.error) : '')

  const change = async (enabled: boolean) => {
    setSaving(true)
    setError('')
    try {
      queryClient.setQueryData<ChatSwitchState>(queryKeys.chatSwitch, await setChatSwitch(supabase, enabled))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  return <ChatSwitchView state={read.data} error={error} saving={saving} onChange={(on) => void change(on)} />
}

/** The switch, a line saying whether chat is on, and why it can't be turned on. Nothing while
 * `state` is loading, unless loading failed. */
export function ChatSwitchView({
  state,
  error = '',
  saving = false,
  onChange,
}: {
  state?: ChatSwitchState
  error?: string
  saving?: boolean
  onChange: (enabled: boolean) => void
}) {
  if (!state) return error ? <p className="text-sm text-muted">Recipe chat: unavailable ({error})</p> : null
  return (
    <div className="text-sm">
      <Field disabled={!state.configured || saving} className="flex items-center gap-3">
        <Switch
          checked={state.enabled}
          onChange={onChange}
          className="group relative inline-flex h-6 w-11 shrink-0 items-center rounded-full bg-line-strong transition-colors data-checked:bg-accent data-disabled:cursor-not-allowed data-disabled:opacity-50 data-focus:outline-2 data-focus:outline-offset-2 data-focus:outline-accent"
        >
          <span
            aria-hidden="true"
            className="size-4 translate-x-1 rounded-full bg-card shadow transition-transform group-data-checked:translate-x-6"
          />
        </Switch>
        <div>
          <Label className="font-medium">Recipe chat</Label>
          <Description className="text-muted">
            {!state.configured
              ? 'Not configured on the server.'
              : state.enabled
                ? 'On: Readers can chat about published recipes.'
                : 'Off: Readers don’t see chat.'}
          </Description>
        </div>
      </Field>
      <ErrorText error={error} />
    </div>
  )
}
