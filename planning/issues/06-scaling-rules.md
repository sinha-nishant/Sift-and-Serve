# How does Scaling behave?

Type: grilling
Status: resolved
Blocked by: 05

## Question

What scales and how: multiplier vs target yield, which quantities scale linearly and which don't (eggs, leaveners, pan size, bake time), unit rounding/display (e.g. 1.5 eggs), whether steps containing quantities scale too, and what the Reader control looks like.

## Comments

- (from Recipe data model grilling) Decided by the Author: only **½× and 2×** Scaling are offered, **precomputed**; no custom multiplier yet. Scaling must account for equipment (pan size). Steps that mention part of an ingredient carry a structured reference (e.g. "half the sugar (25g)") so step amounts scale too. Remaining open: how equipment/pan size and bake times change at ½×/2×, non-linear items (e.g. 3 eggs → 1.5), rounding, and whether precomputation is arithmetic or AI-assisted.
- (from Recipe data model) If a scale is extreme enough to change the pan size, the Reader sees an explicit warning that the recipe was not tested at that scale. Pan size lives on Equipment; Steps reference Equipment by name only.

## Answer

Worked through with the Author using the brownie recipe. Terms in `/CONTEXT.md` (Scaling, Standard pan, Untested-scale warning).

**Options & computation**
- Only **½×** and **2×** (plus 1×). No custom scaling. Computed at **publish** by **arithmetic** (no AI) and stored; the Author reviews them before going live.
- Scaling is independent of Expertise Level: Revisions contain References, not literal numbers, so all three levels render scaled amounts from the same stored scale — no extra AI calls per scale.

**Amounts**
- Every ingredient amount and fraction-of-line Reference scales evenly (no per-ingredient factors in v1). Fixed amounts never scale. Yield scales by the same factor.
- Temperatures and durations never scale (unless overridden — below).
- Rounding: grams → whole grams (one decimal below 10 g). tsp/tbsp → nearest ⅛ tsp, switching units when cleaner (3 tsp → 1 tbsp). Cups → nearest ¼ **or** ⅓, whichever is closer; under ¼ cup → tbsp. Fractions displayed as fractions, never decimals.
- Eggs: fractional counts shown with a hint, e.g. "1½ large eggs — whisk 2, use 75 g" (~50 g per large egg). Other countables show the fraction as-is ("½ lemon").

**Equipment**
- Equipment items have a **type**:
  - **Shaped pans** use the 7 Standard pans, in families that never cross: rectangular (8×8, 9×9, 9×13, 13×18 half sheet), round (8", 9"), loaf (9×5).
  - **Count-based** (muffin tin, cookie sheet): multiply pans/batches.
  - **Other** (bundt, tube, springform, Dutch oven…): keep the same item.
- Shaped pans at a scale: target area = factor × base area. Pick the same-family Standard pan within **±10%** area.
  - 2× with no single-pan match → **two of the original pan**.
  - ½× with no match → the scale is **unavailable**.
- **Untested-scale warning** shown when a scale's pan changed. Two of the original pan is not a size change, so no warning (same depth).

**Author overrides (at publish)**
- Per scale, the Author may override pan, bake time, and oven temperature. An overridden scale shows **no** warning, and overriding the pan makes an unavailable scale available.

**Reader control**
- ½× / 1× / 2× choice; an unavailable scale is shown **disabled** with its reason on hover/tap (e.g. "No standard pan fits half this recipe").

Example (brownies, 8×8): 2× → 9×13 (117 in², within 10% of 128) with the warning; ½× → unavailable unless the Author overrides.

## Amendments

**2026-12-05 (Reader page ticket, Pão de Queijo test).** Cookie sheet = 13×18 half sheet (rectangular family; 2× = two sheets). Volumes display in cups/tbsp/tsp, never ml (cups stored when the Author gives both). A weighed ingredient whose volume is below ¼ cup shows tbsp/tsp only. Temperatures stored in °F, °C computed by the app. Ingredient lines and count units carry plural forms from the parse.

**2026-12-05, follow-up.** ½× of a 13×18 half sheet keeps the same sheet with no untested-scale warning (shaped pieces don't depend on pan area). Weighed ingredients shown in spoons round to the nearest ¼ tbsp. The fractional-egg note is dropped when the Author's line already says what the remainder is for.
