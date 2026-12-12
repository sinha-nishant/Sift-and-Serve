-- Recipe chat (docs/spec-reader-chat.md §6.5): what a signed-in chat's earlier turns are resent
-- as. The prompt resends each earlier turn byte for byte, so the cache reads it: the user turn's
-- "Recipe now" as it was when the Reader sent it, and the model's answer JSON as it wrote it.
-- Neither can be rebuilt later (the copy has moved on, and the answer's `new_refs` and
-- `switch_scale` aren't kept elsewhere). Rewrite turns leave both null.

alter table public.chat_turns
  add column recipe_now text,
  add column answer text;
