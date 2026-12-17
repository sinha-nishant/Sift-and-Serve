import { RunView } from 'recipes-web'
import { BEGINNER, DRAFT, EXPERT, noop, resolved, stubTurnstile } from '../samples'

stubTurnstile()

// The Demo's run, as DemoPage draws it below the paste form: nothing but the three Demo stages
// until all have finished (a finished one inverts), then the editor and both levels together.
const stage = (state: 'waiting' | 'running' | 'done', seconds: number | null, progress = '', estimate = 60) => ({
  state,
  progress,
  error: '',
  elapsed_seconds: seconds,
  estimate_seconds: estimate,
  estimate_max_seconds: null,
})
const done = {
  recipe: { ...DRAFT.recipe, id: 0, slug: '', slug_editable: false },
  working_copy: { ...DRAFT.working_copy!, issues: { ...DRAFT.working_copy!.issues, must_fix: [] } },
  lists: DRAFT.lists,
  revisions: { beginner: BEGINNER, expert: EXPERT },
  stages: { processing: stage('done', 38), beginner: stage('done', 112, '', 120), expert: stage('done', 49) },
}
const props = { runId: 'sample', siteKey: 'sample', spent: false, save: resolved(DRAFT), onRewritten: noop, onRefused: noop }

export const AllDone = () => <RunView {...props} run={done} />
export const MidRun = () => (
  <RunView
    {...props}
    run={{
      ...done,
      revisions: null,
      stages: {
        processing: stage('done', 38),
        beginner: stage('running', 21, 'Adding a cue for when the tops are golden\nWarning against overmixing the dough', 120),
        expert: stage('running', 21),
      },
    }}
  />
)
