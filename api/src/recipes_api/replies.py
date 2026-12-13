"""What the API's JSON replies look like, for the OpenAPI document the web app's types are
generated from (`api/scripts/openapi.py`, `web/src/api-types.ts`).

The routes build their replies as dicts and return them in a JSONResponse, which FastAPI sends
as it is: these models only describe them (`response_model=`), they never reshape one. The tests
hold them to the replies: every JSON reply a test gets is checked against its route's model
(tests/conftest.py), and `extra="forbid"` makes a key the model doesn't name a failure too.

A key a reply sometimes leaves out is `X | SkipJsonSchema[None] = None`: optional in the schema,
never null.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from recipes_api.recipes import RecipeState


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- errors ----------


class ApiError(Reply):
    """Every refusal: `detail` in words (a list only from FastAPI's own validation of a request),
    and with some refusals what goes with it."""

    detail: str | list[dict[str, Any]]
    # Publish refused (409): each thing still blocking it.
    reasons: list[str] | SkipJsonSchema[None] = None
    # A Review edit refused, with the fix it suggests.
    suggestion: str | SkipJsonSchema[None] = None
    # The Processing allowance used up (429): when it resets (ISO).
    resets_at: str | SkipJsonSchema[None] = None

    model_config = ConfigDict(extra="allow")


# For a router's `responses=`: what any of its routes answers when it refuses.
ERRORS: dict[int | str, dict[str, Any]] = {"default": {"model": ApiError, "description": "Refused"}}


# ---------- small replies ----------


class RecipeId(Reply):
    id: int


class Photo(Reply):
    """The photo's two public URLs: the 1600 px square and the 600 px one."""

    large: str
    small: str


# ---------- the draft page (recipe_view.py) ----------


class ErrorLink(Reply):
    label: str
    url: str


class ProcessingStage(Reply):
    state: Literal["waiting", "running", "done", "failed"]
    progress: str
    error: str | None
    error_link: ErrorLink | None
    can_retry: bool
    started_at: str | None
    elapsed_seconds: int | None
    estimate_seconds: int
    estimate_max_seconds: int | None


class ReferenceLabel(Reply):
    """A Reference's label, keyed by its placeholder ("r3")."""

    kind: str
    label: str


class Reference(ReferenceLabel):
    target: str
    fraction: float
    min: float
    max: float
    convection: float
    unit: str


class Measure(Reply):
    kind: Literal["weight", "volume", "count"]
    min: float
    max: float
    unit: str
    unit_plural: str
    text: str
    source: str | None
    note: str | None


class LookedUp(Reply):
    text: str
    source: str | None
    note: str


class Line(Reply):
    id: str
    item: str
    item_plural: str
    brand: str
    amount: str
    prep_note: str
    substitution_note: str
    optional: bool
    looked_up: list[LookedUp]
    no_measure_phrase: str
    primary: str
    measures: list[Measure]


class Group(Reply):
    id: str
    name: str
    lines: list[Line]


class EquipmentItem(Reply):
    id: str
    name: str
    size: str
    type: str
    new: bool
    is_base_pan: bool
    proposed: bool
    linked_from: list[str]


class YieldValue(Reply):
    quantity: float
    unit: str
    unit_plural: str
    kind: str


class CategoryChoice(Reply):
    name: str
    is_new: bool


class RecipeTime(Reply):
    minutes: float | None
    text: str


class RecipeTimes(Reply):
    active: RecipeTime
    total: RecipeTime


class Step(Reply):
    number: int
    text: str
    substeps: list[str]


class IssueTarget(Reply):
    field: str
    id: str | SkipJsonSchema[None] = None
    number: int | SkipJsonSchema[None] = None


IssueAction = Literal["accept", "remove_line", "edit_steps", "edit_ingredients", "add_to_list"]


class Issue(Reply):
    text: str
    target: IssueTarget
    actions: list[IssueAction]
    name: str


class Issues(Reply):
    must_fix: list[Issue]
    check: list[Issue]
    fyi: list[Issue]


class RecipeContent(Reply):
    """A Recipe's content as Review lays it out; a Version's, which has no Issues."""

    title: str
    headnote: str
    yield_: str = Field(alias="yield")
    yield_value: YieldValue | None
    category: CategoryChoice
    times: RecipeTimes
    equipment: list[EquipmentItem]
    no_pan: bool
    groups: list[Group]
    method: list[Step]
    references: dict[str, Reference]


class WorkingCopy(RecipeContent):
    issues: Issues


class ListedCategory(Reply):
    id: int
    name: str


class ListedEquipment(Reply):
    id: int
    name: str
    type: str
    sizes: list[str]


class Lists(Reply):
    categories: list[ListedCategory]
    equipment: list[ListedEquipment]


class ChosenPan(Reply):
    name: str
    size: str
    count: Literal[1, 2]


class BakeTimeRange(Reply):
    min: float
    max: float


class SavedOverrides(Reply):
    pan: ChosenPan | None
    bake_time: BakeTimeRange | None
    oven_temperature: float | None
    stale: list[Literal["pan", "bake_time", "oven_temperature"]]


class ScaledLine(Reply):
    item: str
    amount: str
    hint: str


class ScaledGroup(Reply):
    name: str
    lines: list[ScaledLine]


class Scale(Reply):
    factor: float
    label: str
    available: bool
    reason: str
    untested_warning: bool
    pan: str | None
    opening_note: str
    yield_: str = Field(alias="yield")
    bake_time: str
    oven_temperature: str
    groups: list[ScaledGroup]
    # Null at 1×.
    overrides: SavedOverrides | None


class PanOption(Reply):
    name: str
    size: str


class Scales(Reply):
    scales: list[Scale]
    pan_options: list[PanOption]
    no_pan: bool


class Source(Reply):
    url: str
    title: str


class Revision(Reply):
    method: list[Step]
    new_references: list[str]
    references: dict[str, ReferenceLabel]
    sources: list[Source]
    checks: list[str]
    stale: bool


class Revisions(Reply):
    """The Revisions written so far, by level."""

    beginner: Revision | SkipJsonSchema[None] = None
    expert: Revision | SkipJsonSchema[None] = None


class RevisionNote(Reply):
    id: int
    text: str


class RevisionNotes(Reply):
    beginner: list[RevisionNote]
    expert: list[RevisionNote]


class PublishChangesStatus(Reply):
    state: Literal["rewriting", "needs_attention"]
    levels: list[Literal["beginner", "expert"]]
    reasons: list[str]


class DraftRecipe(Reply):
    id: int
    title: str
    slug: str
    state: RecipeState
    slug_editable: bool
    first_published_at: str | None
    pending_changes: bool


class Draft(Reply):
    """A Recipe as the draft page shows it (`recipe_view.admin_recipe`)."""

    recipe: DraftRecipe
    admin_changed: bool
    locked: bool
    version: str | None
    processing: ProcessingStage | None
    weight_lookups: ProcessingStage | None
    working_copy: WorkingCopy | None
    beginner: ProcessingStage | None
    expert: ProcessingStage | None
    revisions: Revisions | None
    revision_notes: RevisionNotes
    lists: Lists | None
    scales: Scales | None
    publish_changes: PublishChangesStatus | None


# ---------- the Kitchen's other replies (admin.py) ----------


class Me(Reply):
    user_id: str
    email: str | None
    byline: str
    is_admin: bool


class Allowance(Reply):
    used: int
    # Null for the Admin.
    allowance: int | None


class Category(Reply):
    id: int
    name: str
    recipes: int
    published: int


class CategoryList(Reply):
    categories: list[Category]


class RenamedCategory(Reply):
    category: Category


class Editable(Reply):
    editable: Literal[True]


class VersionSummary(Reply):
    number: int
    published_at: str
    title: str
    by_the_admin: bool


class VersionRecipe(Reply):
    id: int
    title: str
    slug: str
    state: RecipeState
    pending_changes: bool


class VersionList(Reply):
    recipe: VersionRecipe
    versions: list[VersionSummary]


class VersionNumber(Reply):
    number: int
    published_at: str


class Version(Reply):
    version: VersionNumber
    content: RecipeContent
    revisions: Revisions
    scales: list[Scale]
    photo: Photo | None


# ---------- the Recipes list and its state moves (recipe_list_api.py) ----------


class ListedRecipe(Reply):
    id: int
    title: str
    slug: str
    state: RecipeState
    first_published_at: str | None
    created_at: str
    byline: str
    locked: bool
    admin_changed: bool
    pending_changes: bool
    progress: Literal["processing", "ready_to_review", "ready_to_publish", "needs_attention"] | None


class RecipeList(Reply):
    recipes: list[ListedRecipe]
    # How many are archived (listed only behind the "Archived" filter).
    archived: int


class MovedRecipe(Reply):
    recipe: ListedRecipe


# ---------- photos (photo_api.py) ----------


class RecipePhoto(Reply):
    photo: Photo | None


class StorageUsed(Reply):
    used_bytes: int
    limit_bytes: int
    warn: bool


# ---------- the Admin's Authors page (authors_admin.py) ----------


class ListedAuthor(Reply):
    user_id: str
    byline: str
    is_admin: bool
    removed_at: str | None
    recipes: int


class Invitation(Reply):
    id: int
    email: str
    byline: str
    invited_at: str


class WaitlistRequest(Reply):
    id: int
    email: str
    name: str
    requested_at: str


class AuthorsPage(Reply):
    authors: list[ListedAuthor]
    invitations: list[Invitation]
    waitlist: list[WaitlistRequest]


class SentInvitation(Reply):
    invitation: Invitation


class RevokedInvitation(Reply):
    revoked: int


class RemovedAuthor(Reply):
    removed: str
    # How many of their Recipes were archived.
    archived: int


class DeclinedRequest(Reply):
    declined: int


# ---------- the Reader's pages (home.py, reader.py) ----------


class RecipeCard(Reply):
    slug: str
    title: str
    # The 600 px photo's URL; null without a photo.
    photo: str | None
    makes: str
    time: str
    category: str | None
    byline: str


class RecipeCards(Reply):
    recipes: list[RecipeCard]
    # The Showcase Recipe's slug (CONTEXT.md), or null.
    showcase: str | None


class Timer(Reply):
    """A wait's length in minutes, for a step's timer: the low end rings first (spec §8)."""

    min: float
    max: float


class Part(Reply):
    """Step text: plain words, or a Reference's label with its kind."""

    text: str
    kind: str | SkipJsonSchema[None] = None
    # A duration that is a wait, not an offset ("2 minutes earlier") or a storage time.
    timer: Timer | SkipJsonSchema[None] = None


class ReaderLine(Reply):
    amount: str
    item: str
    brand: str
    prep_note: str
    substitution_note: str
    optional: bool
    looked_up: bool


class ReaderGroup(Reply):
    name: str
    lines: list[ReaderLine]


class Need(Reply):
    amount: str
    item: str


class Substep(Reply):
    number: str
    parts: list[Part]


class ReaderStep(Reply):
    number: int
    of: int
    parts: list[Part]
    substeps: list[Substep]
    needs: list[Need]


class LineSource(Reply):
    name: str
    url: str | None


class SourcesOf(Reply):
    item: str
    sources: list[LineSource]


Level = Literal["beginner", "hobbyist", "expert"]
# ½×, 1× or 2× (a float can't be a Literal).
Factor = Annotated[float, Field(json_schema_extra={"enum": [0.5, 1, 2]})]


class ScaleChoice(Reply):
    factor: Factor
    label: str
    available: bool
    reason: str
    makes: str
    pan: str | None
    bake_time: str


class ReaderRecipe(Reply):
    """A published Recipe's page at the Reader's choices (`reader.reader_recipe`)."""

    slug: str
    level: Level
    factor: Factor
    grams: bool
    title: str
    headnote: str
    photo: Photo | None
    makes: str
    time: str
    category: str
    byline: str
    pan: str | None
    equipment: list[str]
    groups: list[ReaderGroup]
    sources: list[SourcesOf]
    scales: list[ScaleChoice]
    levels: list[Level]
    untested_warning: str
    method_sources: list[Source]
    opening_note: str
    method: list[ReaderStep]


class AuthConfig(Reply):
    """What supabase-js needs to sign in; all public."""

    supabaseUrl: str
    supabasePublishableKey: str
    turnstileSiteKey: str | SkipJsonSchema[None] = None


# ---------- the demo (demo.py) and the Waitlist (waitlist.py) ----------


class DemoConfig(Reply):
    available: bool
    siteKey: str | None
    used: int
    limit: int
    # Whether Recipe chat is on (spec-reader-chat §10.6), so the page shows its chat graphic.
    chat: bool


class DemoStarted(Reply):
    id: str
    used: int
    limit: int


class DemoStage(Reply):
    state: Literal["waiting", "running", "done", "failed", "skipped"]
    progress: str
    error: str
    elapsed_seconds: int | None
    estimate_seconds: int
    estimate_max_seconds: int | None


class DemoStages(Reply):
    processing: DemoStage
    beginner: DemoStage
    expert: DemoStage


class DemoRecipe(Reply):
    id: int
    title: str
    slug: str
    state: RecipeState
    slug_editable: bool


class DemoRun(Reply):
    """A run: its stages, and once Processing is done the recipe as Review shows it, in the
    draft's shape."""

    stages: DemoStages
    recipe: DemoRecipe | None
    working_copy: WorkingCopy | None
    lists: Lists | None
    revisions: Revisions | None


class DemoRewriting(DemoRun):
    used: int
    limit: int


class JoinConfig(Reply):
    available: bool
    siteKey: str | None


class JoinRequested(Reply):
    requested: Literal[True]


# ---------- Recipe chat: the switch and config (chat_api.py, chat_admin.py) ----------


class ChatAvailability(Reply):
    """`GET .../chat/config`, for everyone: whether chat shows on this Recipe, Turnstile's site
    key when it does, and the caller's calls today. The counts are null for the Admin."""

    available: bool
    siteKey: str | None
    day_used: int | None
    day_limit: int | None
    next_free_in_hours: int | None


class ChatSwitch(Reply):
    """The Kitchen's Recipe chat switch: on or off, and whether the server has chat's keys."""

    enabled: bool
    configured: bool


# ---------- Recipe chat: the chat page (chat_page.py) ----------

ChatMark = Literal["added", "changed", "removed"]


class ChatPart(Part):
    """A Step's Part on the chat page: `changed` where the word diff against the Original marked
    it (spec-reader-chat §8), `removed` on a Reference to a line or Equipment item the chat
    dropped (shown with its Original label, struck through)."""

    changed: bool | SkipJsonSchema[None] = None
    removed: bool | SkipJsonSchema[None] = None


class ChatSubstep(Substep):
    parts: list[ChatPart]  # type: ignore[assignment]


class ChatNeed(Need):
    chat: ChatMark | None


class ChatStep(ReaderStep):
    parts: list[ChatPart]  # type: ignore[assignment]
    substeps: list[ChatSubstep]  # type: ignore[assignment]
    needs: list[ChatNeed]  # type: ignore[assignment]


class ChatLineMarks(Reply):
    """A changed line's fields as Parts, the words the chat wrote `changed`."""

    amount: list[ChatPart]
    item: list[ChatPart]
    prep_note: list[ChatPart]


class ChatLine(ReaderLine):
    chat: ChatMark | None
    # Only on a changed line (an added line is sage whole, a removed one struck through).
    marks: ChatLineMarks | None


class ChatGroup(ReaderGroup):
    lines: list[ChatLine]  # type: ignore[assignment]


class VersionStamp(Reply):
    number: int
    published_at: str


class ChatRecipe(ReaderRecipe):
    """`GET .../chat/page`: the Recipe page from the chat's Version, as the Original or with the
    chat's changes, marked (spec-reader-chat §5.2)."""

    groups: list[ChatGroup]  # type: ignore[assignment]
    method: list[ChatStep]  # type: ignore[assignment]
    # Parallel to `equipment`: each tile's mark.
    equipment_chat: list[ChatMark | None]
    version: VersionStamp
    live_version: VersionStamp
    # The chat's state, so an anonymous tab (no `GET .../chat`) knows whether the toggle shows
    # and which Levels get the Level rewrite bar (§3.4, §3.7).
    has_edits: bool
    level_states: dict[str, Literal["none", "own_edits", "rewritten", "stale"]]


# ---------- Recipe chat: the signed-in chat (chat_api.py) ----------


class ChatUIMessage(Reply):
    """One message of a chat as the AI SDK's `UIMessage` (`useChat`'s initial messages): the
    Reader's text, or the reply's text with the data parts the stream sent."""

    id: str
    role: Literal["user", "assistant"]
    parts: list[dict[str, Any]]


class ChatCounts(Reply):
    """The counter's numbers (spec-reader-chat §3.3); all null for the Admin."""

    chat_used: int | None
    chat_limit: int | None
    day_used: int | None
    day_limit: int | None
    next_free_in_hours: int | None


class ChatState(Reply):
    level: Level
    has_edits: bool
    level_states: dict[str, Literal["none", "own_edits", "rewritten", "stale"]]
    counts: ChatCounts


class ChatMessages(Reply):
    """`GET .../chat`: a signed-in person's open chat on the Recipe, to restore the panel and the
    page (spec-reader-chat §5.2)."""

    messages: list[ChatUIMessage]
    version: VersionStamp
    live_version: VersionStamp
    state: ChatState
