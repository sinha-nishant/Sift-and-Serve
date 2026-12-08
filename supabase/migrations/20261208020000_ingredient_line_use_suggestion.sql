-- Processing's suggestion for an Ingredient line that no Step uses: which Step should use it and
-- how. Review shows it as a one-line suggestion on the line's Must fix, with Accept (the Step
-- takes `step_text`, `{new}` becoming a Reference to the whole line), Edit steps and Remove from
-- list. `was` is the Step's text when the suggestion was made: once the Step changes, the
-- suggestion is no longer offered.
--
-- {"step_number": 3, "suggestion": "Whisk the salt in with the flour",
--  "step_text": "Whisk the {r3} and {new}.", "was": "Whisk the {r3}."}

alter table public.ingredient_lines add column use_suggestion jsonb;

comment on column public.ingredient_lines.use_suggestion is
  'Processing''s suggestion for using this line when no Step does: step_number, suggestion, step_text (with {new}), was. Null when none.';
