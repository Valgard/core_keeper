# Prefabs, sprites and text rendering

This chapter covers the asset side of a Core Keeper mod: when a prefab may be edited by
script and when it must be touched in the Unity Editor, how sprites have to be imported
so they survive the AssetBundle bake, and the rendering traps — on-grid distortion,
Z-sorting ties, mask clipping, self-deactivating text, the font atlas system — that make
a structurally correct prefab render wrong. It closes with how a HUD is mounted at all
and with the one geometric fact that surprises every HUD author: the world and the HUD
are different coordinate spaces. Menu widgets, options entries, keybinds and scrolling
belong to the [UI framework](ui-framework.md). What the game requires of a sprite is covered here; which
program you draw it in is up to you.

## Editing a prefab: script or Editor

The dividing line is **complexity, not convenience**.

| Kind of change | Where |
|---|---|
| A field value on an object the Editor already wrote — a `z`/position, a colour, `m_IsActive`, one serialized field | Script (Python/`Edit` on the YAML) is fine |
| A new GameObject or component, a new hierarchy level, wiring a serialized reference to a hand-made object, sprite/material/sorting setup | Unity Editor, always |

**Why:** hand-authored *new* prefab YAML does not survive Unity's reserialisation.
A `SpriteRenderer` plus its `LinearLayoutUIComponent.background` wiring, both appended
to the YAML by script with the Editor closed, were **silently dropped** by the next
`-batchmode` build — Unity reserialised the prefab to canonical form, the new object
was gone and `background` was back to `{fileID: 0}`. No error, no warning. Plain field
values on objects the Editor has already validated come through unharmed; genuinely
new structure does not. Note that the **build** reserialises too, not only an
interactive Editor session, so "I never opened the Editor" is not a safe harbour.

The practical consequence when you work with an assistant or a script: structural work
gets *described* precisely and then done in the Editor by hand; the script side stays
on code plus read-only prefab inspection.

### A newly added serialized field is zero in every older prefab

**Trap: adding a serialized field silently activates it everywhere.** A new `public`
serialized field is simply **absent** from prefab YAML that was written before the field
existed, so Unity deserialises it to `0`. The C# field initializer does *not* survive —
the serialized value, here the implicit zero, wins.

Pick the sentinel so that `0` means "off / no-op". A non-zero "off" — `float.MaxValue`
for "unbounded", say — turns every prefab authored before the change into an *active
broken* state instead of a neutral one, and mod prefabs ship inside your AssetBundle, so
that includes the ones already in players' hands.

### Put the value in the prefab, not in runtime code

If a value or a structure *can* live in the prefab, it belongs there. A box's sorting
layer, its material, a fixed width, a Z offset — set once in the prefab, consistent
everywhere. Reach for runtime `AddComponent` or per-frame field assignment only for
data that is genuinely dynamic per instance. Copying static properties onto a
`SpriteRenderer` on every `Populate()` is a shortcut around a prefab edit, and it hides
the real layout in code where nobody looks for it.

**The runtime-pool form of the same rule: clone a deactivated template child.** For a HUD
that shows a varying number of like elements, keep one *deactivated* child in the prefab
as the template and instantiate the pool from it. The clone inherits sprite, material,
sorting layer, `sortingOrder` and Unity layer, so the C# has to set no render property
at all. Let the pool **only ever grow**: switch surplus entries off with `sr.enabled =
false` instead of destroying them.

### LinearLayout backgrounds must be a separate child

CK's `LinearLayoutUIComponent.background` must point at a `SpriteRenderer` on a
**child** GameObject — never at a component on the layout GameObject itself.
`UpdateBackground` offsets `background.transform.localPosition` — to `-height/2` on y in
the vertical-layout branch, to `-width/2` on x in the horizontal one; if the background
sits on the layout's own transform, that offset moves the entire layout.

## Nested prefabs and variants

Nested `PrefabInstance`s and prefab **variants** round-trip cleanly through the
Pugstorm `ModBuilder` → AssetBundle pipeline. A prefab that nests variant instances of
a shared chrome prefab loads, renders and responds to clicks in game. You are not
restricted to the older separate-prefab-plus-runtime-instantiation pattern (a
serialized `GameObject` field cloned at runtime).

**Author the nesting in the Editor.** A containing prefab references objects inside a
nested instance through **stripped object stubs** — `--- !u!N &id stripped` with
`m_CorrespondingSourceObject` / `m_PrefabInstance` — whose fileIDs Unity computes on
import. That is precisely what hand-authored YAML gets wrong.

### What a variant can and cannot do

A variant may **add** components and children, and **override** or **deactivate**
inherited ones. It **cannot remove** an inherited component. Design accordingly: the
base chrome must *omit* anything consumer-specific, and each consumer adds its own root
widget component.

**Trap: deleting a deactivated inherited object later strands its override.** If a
variant overrode `m_IsActive: 0` on a base object and that base object is subsequently
deleted, the variant keeps a target-less `m_Modification` that Unity never prunes —
reimport and Force-Reserialize do not help, and the Editor cannot surface it either,
because the Overrides dropdown only lists resolvable targets, so there is no Revert
path. The repair is to strip the entry straight from the variant YAML **with the Editor
closed** (concurrent writes collide with it), then validate by re-parsing the file with
a real YAML parser and running a build. The whole class is avoided by making the base a
pure skeleton and each consumer a clean variant of it.

### Serialized cross-prefab references break on extraction

**Trap:** a serialized reference pointing from a shared chrome component to a
consumer-specific component **nulls out** when the chrome is extracted into its own
prefab — the target has moved into an instance-added component. Wire such references
**at runtime** instead, e.g. in a `Configure` method via `GetComponentsInChildren<T>`.
The Editor's compile pass does not catch this; only running the game does.

To let one shared chrome component drive several different consumer widgets, introduce
a small **interface seam** (`IPopupToggle`-style), type the chrome's reference to the
interface and wire it at runtime. That is usually what lets near-duplicate per-consumer
classes collapse into one.

**Trap: a mod prefab may only reference assets from its own AssetBundle.** A serialized
field pointing at a CK *runtime* asset — `Manager.ui.GetCraftingUITheme(...).slotHoverSprite`,
for instance — has no counterpart in the bundle, so the reference bundles broken and comes
up null. There is no Editor-side fix for this one: either assign it at runtime from
`Manager.ui` (which is sandbox-safe) or ship your own sprite.

### Verify every wire, and do not trust names

**Verify each serialized widget reference against the expected component GUID after
every prefab save** — by tooling, not by eye. A missing wire (a `rowTemplate` left at
`fileID 0`, so the pool builder early-returns and the popup comes up empty) survives a
clean Editor compile *and* a successful build. Trust the field → fileID mapping over
the GameObject's *name*: an object literally named `RowTemplate` turned out to be a
different widget's `checkboxTemplate`, and deleting it by name would have broken that
widget.

Variant YAML also defeats `grep`/`awk` — stripped objects, modification blocks and
added objects do not read linearly. Use a real YAML parser for inspection.

**Renaming the class is prefab-neutral; renaming a serialized field is not.** A prefab
references a script as `m_Script: {fileID: 11500000, guid: <meta guid>}` — the class name
appears **nowhere** in the prefab, so moving the `.cs` together with its `.cs.meta` keeps
every reference intact. A *serialized field* is the opposite case: the prefab stores it
**by key**, so renaming it needs a matching YAML edit in every prefab that carries it, and
a mismatch deserialises silently to null with no compile error and no warning.

### An unreproduced observation: a component-less prefab and ModObjectLoaded

A component-less prefab was once observed to drop out of the mod's set of top-level
loaded objects — becoming a nested dependency only, and never reaching
`IMod.ModObjectLoaded` (see [mod anatomy](mod-anatomy.md)). A later look at the build and
load path found nothing that would cause that: `ModBuilder.BuildAssets` adds every
remaining non-`Editor`/`CodeGen` asset path to the bundle and names each in the manifest,
and the loader dispatches `ModObjectLoaded` for every manifest entry it loads — nothing in
either step filters on component count. The observation has not been reproduced since, and
the mechanism behind it, if any, is unexplained. Route `ModObjectLoaded` by an
explicit **name whitelist** of the objects you actually care about regardless — an
else-register-everything branch is worth avoiding either way.

## Editing a vanilla graphical prefab at bake time

The Editor-or-script rule above is about a mod's own prefab YAML. A vanilla object's
**graphical prefab** — the GameObject the game pools and instantiates for each spawned
entity of that object — is a different case: a mod can reach it during the bake and
change it in memory, and every instance the game spawns afterwards carries the change,
pooled and reused ones included — on one condition. The pools are built from the prefab,
not re-read from it: `MemoryManager` queues `CreatePools()` with
`Manager.RunAfterInitComplete` (`Pug.Other:MemoryManager:Init:5`), and `CreatePools`
takes each pool's component type from the prefab's `IPoolable` root at that moment
(`Pug.Other:MemoryManager:CreatePools:15`, `Pug.Other:MemoryManager:CreatePools:21`) and
pre-allocates its instances. An edit made in the bake lands before that, so the pool is
built from the edited prefab — observed: all 17 pre-allocated arrow instances carried
the swapped root. An edit made after pool creation would miss the instances already
allocated, and a swapped root would no longer match the pool's recorded type. What
follows came out of giving seven vanilla signs a label and an interaction
(`sign-labels`): observed in game across the 1.3.0 hotfixes, the full in-game check on
1.3.0.3 in a singleplayer (hosting) client; line numbers against 1.3.0.4. The same edit
was confirmed on a dedicated server too: a 1.3.0.4 run (2026-09-30, one client) logged
the same five `edited` lines and no `failed` line on the server side. Not yet observed
there: a second client.

### The loaded prefab takes components, not children

`PrefabInfo.GetGraphical()` returns the data block's prefab
(`Pug.Base:PrefabInfo:GetGraphical:5`), or the legacy `prefab` field's object when the
data block does not resolve (`Pug.Base:PrefabInfo:GetGraphical:7`) — in both cases the
asset itself, not an instance of it: `gameObject.scene.IsValid()` is `false`. On that
object, from a converter during the bake:

- `AddComponent` works, and `Object.DestroyImmediate(component, true)` removes a
  component (the `true` is what permits destroying on an asset).
- `Object.Instantiate(x, assetTransform)` does **not** parent. Unity logs *"Cannot
  instantiate objects with a parent which is persistent"* and leaves the new object
  unparented in the scene.

So change only components on the asset, and build any hierarchy per instance — in
`Awake` of a component you put on the root, where the object is a scene object and
takes children normally. Edit each prefab once, keyed by the prefab rather than by
`ObjectID`: several objects can share one graphical prefab (the yellow and the red
warning sign do, and so do the two wooden signs), and the converter that makes the
edit runs once per world.

**The root component can be swapped for a subclass of another type**, which is how an
object that derives from `EntityMonoBehaviour` directly becomes a `WorldLabel`: add the
new component, copy the old one's serialized fields across with
`JsonUtility.FromJsonOverwrite(JsonUtility.ToJson(oldRoot), newRoot)` — fields match by
name, so everything the two declare in common (sprites, shadow, paint options) carries
over — then destroy the old one. That preserves data, not behaviour. It is shown only
for roots whose class body is empty: the five sign prefabs above, whose classes
(`SignArrow`, `SignPostSkull`, `SignPostBrute`, `YellowWarningSign`, `WoodenSign`) add
nothing to `EntityMonoBehaviour`. A root that overrides anything loses it — all three
holoboards play their break effects in their own `OnDeath` (`InfoBoardBroken`
`Pug.Objects:InfoBoardBroken:OnDeath:1`, `InfoBoardLarge`
`Pug.Objects:InfoBoardLarge:OnDeath:1`, `InfoBoardSmall`
`Pug.Objects:InfoBoardSmall:OnDeath:1`), and the small one also picks its sprite variant
in `UpdateGraphicsFromObjectInfo`
(`Pug.Objects:InfoBoardSmall:UpdateGraphicsFromObjectInfo:1`). Read the class body in
`Pug.Objects` before swapping; where it is not empty, the new component belongs beside
the original root, not in its place.

### `interactable` must be set, and on a directional object it must be a child

`EntityMonoBehaviour.interactable` (`Pug.Other:EntityMonoBehaviour:interactable:1`) does
three jobs, and each fails without an error:

- When the graphical object spawns, `CreateGraphicalObjectSystem` copies it into the
  entity's `InteractableObjectReferenceCD`
  (`Pug.Other:CreateGraphicalObjectSystem:OnUpdate:151-155`) — only if it is not null.
  That reference is how the interaction system gets back to the component whose
  `onUseActions` it invokes. Left null, the hover outline flickers on and interacting
  does nothing.
- `OnSpawn` sets `interactable.transform`'s local rotation and position for the object's
  direction whenever the entity has a `DirectionCD`
  (`Pug.Other:EntityMonoBehaviour:OnSpawn:8-11`). Pointed at the root, that rotates the
  whole object (its position is restored right after, its rotation is not): on the arrow
  and the warning signs the sprite and the label turned edge-on to the camera and
  vanished, while the flat shadow stayed. An object without `DirectionCD` tolerates the
  root.
- The hover outline goes through it too: `EntityMonoBehaviour.UpdateOutline`
  (`Pug.Other:EntityMonoBehaviour:UpdateOutline:1`) switches
  `interactable.optionalOutlineController`
  (`Pug.Other:EntityMonoBehaviour:UpdateOutline:18`) and the sprite outlines listed in
  its `subInteractingData`. Outline references copied from another prefab's
  `InteractableObject` point at that prefab's objects, so they have to be replaced with
  the object's own sprite.

`Awake` caches whether the field is set (`Pug.Other:EntityMonoBehaviour:Awake:5`) and, if it is, the
interactable's local position and rotation (`Pug.Other:EntityMonoBehaviour:Awake:27-28`), which
`OnSpawn` later rotates from. So a subclass creates the child, moves the
`InteractableObject` onto it and points `interactable` at it **before** calling
`base.Awake()` — assigning the field alone is not enough. The text sign is the shape to
copy: its `InteractableObject` sits on a child named `Interactable`. A bake-time edit
cannot add a child (above); where the prefab has no suitable child already, the asset
carries the `InteractableObject` on its root — the post converter below needs one
somewhere in the prefab — and each instance moves it onto a new child in `Awake`.

### Interaction triggers need an `InteractableObject` first

`InteractablePostConverter` (`Pug.Other:InteractablePostConverter:1`) runs for every
entity that carries a `TriggerUseInteractionBuffer` or a `TriggerExitInteractionBuffer`
(`Pug.Other:InteractablePostConverter:PostConvert:5`), collects the graphical prefab's
`InteractableObject`s, and takes the first without checking that there is one
(`Pug.Other:InteractablePostConverter:PostConvert:40`). A mod that adds either trigger
buffer to an object whose graphical prefab has no `InteractableObject` makes it throw
there: ECS initialisation failed, and the game hung on its way out. That hang was
observed only on a Wine (CrossOver) host; what the same exception does elsewhere is
**unverified**, but the failed initialisation is not host-specific. Add the trigger
components only once the edit that supplies the `InteractableObject` has verifiably
succeeded, and never speculatively.

That first `InteractableObject` is also where the interaction's shape comes from. The
post converter bakes the per-direction interaction point from its transform
(`Pug.Other:InteractablePostConverter:PostConvert:45`) and its radius and flags into
`InteractableBlobData` (`Pug.Other:InteractablePostConverter:PostConvert:57-64`) — the
component as it sits on the asset at bake time. Moving it onto a child at runtime does
not change what was baked, so its radius and its position on the asset are what decide
where and from how far the object can be used.

The vanilla route to those components, `LocalInteractableAuthoring` →
`LocalInteractableConverter`, adds them only when the first `InteractableObject`'s
`onUseActions` or `onTriggerExitActions` carries a **persistent** UnityEvent call
(`Interaction.Converters:LocalInteractableConverter:HasAnyRegisteredInteraction:5`);
otherwise it logs *"No local interaction events registered on entity"*
(`Interaction.Converters:LocalInteractableConverter:Convert:24`) and adds nothing.
Persistent calls are authored in the Editor. A mod can only obtain them by copying an
existing `InteractableObject`, and the copies still target the source prefab's component
— the text sign's, in this case — not the mod's. So a mod's own `Converter` adds what
that converter would: for a primary use interaction `TriggerUseInteractionBuffer`,
`LocalUseInteractionTriggerCD` (disabled) and `LocalUseInteractionTriggerSubIndexCD {
subIndex = 0 }`, and for an exit action — vanilla adds this pair only when
`onTriggerExitActions` has a persistent call — `TriggerExitInteractionBuffer` and
`LocalExitInteractionTriggerCD` (disabled). Each instance hands the events fresh
`UnityEvent`s and wires its handlers with `AddListener` in `Awake`.

## Sprite import: a PNG is not automatically a Sprite

`ModBuilder` calls `ContentPipeline.BuildAssetBundles(...)` with every asset path under
the mod path (excluding the Editor folder and `.cs`/`.dll`/`.asmdef`). The sprite
importer pipeline runs fully during the bundle bake — **but only for PNGs whose `.meta`
carries sprite settings.**

**Symptom:** `AssetBundle.LoadAsset<Sprite>(canonicalPath)` returns `null` although the
path is listed in `GetAllAssetNames()`. The bundle holds a `Texture2D` at that path, not
a `Sprite`.

**Fix — required in every PNG `.meta`:**

| Field | Value | Meaning |
|---|---|---|
| `textureType` | `8` | Sprite (2D and UI) — **not** `0` (default texture) |
| `spriteMode` | `1` | Single — the right value for the `LoadAsset<Sprite>(path)` route. A sheet atlas referenced from prefab YAML is `2`; see below |

Recommended alongside, matching CK's pixel-art convention:

| Field | Value | Meaning |
|---|---|---|
| `spritePixelsToUnits` | `16` | one 16×16 base tile = 1 world unit |
| `filterMode` | `0` | Point — no anti-aliasing smear |
| `spriteBorder` | `{x: L, y: B, z: R, w: T}` | 9-slice borders; the xyzw order is **left, bottom, right, top**, not XYZW |

**Drawing for that border.** Corners are border-sized and never stretch, so all corner
detail has to fit inside the border. Edges stretch along one axis and must therefore be
constant/tileable along it. The centre stretches both ways and has to stay flat. Sprites
packed into one sheet need a gutter between them, or 9-slice tiling can sample a
neighbour's pixels — that is padding in the sheet layout, not bleed painted into the
sprite by hand. How wide is the packer's call, not the game's: one generator in
use here leaves **2 px**.

**Why the defaults are wrong:** Unity's first import of a PNG in a folder writes
`textureType: 0` / `spriteMode: 2`. In the Editor everything still *looks* right — the
Inspector happily previews a default texture as a sprite — so the bug is invisible
until the mod runs. The bundle only contains what the sprite importer actually
produced, which for `textureType: 0` is nothing.

**Diagnostic loop:** in your mod bootstrap, log `AssetBundle.GetAllAssetNames()` and
check every `LoadAsset` result for `null` with a warning. Without that, a path mismatch
and a missing importer setting look identical from the outside.

**Alternative that sidesteps the trap entirely:** instead of `LoadAsset<Sprite>`, load a
**prefab** (`LoadAsset<GameObject>`) whose components already reference the sprites,
wired in the Editor. The bundle baker then pulls the sprites in as dependencies and
recognises them through the component references. The trade-off is an Editor touch for
every UI element; for code-built UI, setting `textureType: 8` is the pragmatic route.

### Sheet atlases: `spriteMode: 2` is correct on the prefab route

Sheet atlases — the third-party ItemBrowser mod's `ui_icon.png` and `ui_group.png` are
the ones mods pass around — are **multiple-mode**: `textureType: 8`, `spriteMode: 2`,
with named sub-sprites, referenced from prefab YAML as `{fileID: <internalID>, guid:
<atlas guid>, type: 3}`. Those two are a mod's files, not the game's; there is no
`ui_icon.png` anywhere in the shipped assets. So the two modes are not a right-and-wrong
pair: `1` belongs to the `LoadAsset<Sprite>(path)` route, `2` to the prefab-reference
route.

**Never extract a single sprite out of an atlas.** An individually exported PNG loses the
sheet-atlas meta and typically comes back as `textureType: 0`, at which point
`LoadAsset<Sprite>` returns null and the renderer silently shows nothing.

**Corollary for inspection: an atlas GUID in a prefab tells you nothing about the
graphic.** It only proves that *the atlas* is referenced, never which sub-sprite — two
renderers on the same GUID with different `fileID`s show completely different pictures.
Read the `fileID`.

### When you actually want the `Texture2D`

`ModBuilder` packs a PNG left at the default `textureType: 0` as a `Texture2D`, and then
`LoadAsset<Sprite>` returns null — that is the trap above. The reverse case, needing the
raw texture rather than a sprite, therefore does **not** get solved by leaving the
defaults alone. Ship the PNG with the same sprite settings (`textureType: 8`,
`spriteMode: 1`) and take `LoadAsset<Sprite>(path).texture` at runtime.

**Which program you draw in is entirely your choice.** Core Keeper never sees your
source file — it sees the imported PNG, so the only requirements are the import settings
above and the pixel conventions that follow from the game's art: 16 pixels per unit and
point filtering. Any editor that can produce that works. The choice has no bearing on
anything downstream.

## A freshly added SpriteRenderer starts out broken

Two independent traps that co-occur often enough to look like one.

**Trap: the default material is a dummy, not a missing one.** "Add Component →
SpriteRenderer" in this SDK project assigns material `guid 274d4544…`. That GUID is not
dangling: it resolves to `Assets/Materials/Default/UGC Lit Opaque.mat`, whose own shader
GUID (`51ae811a…`) resolves too, to `Assets/Shaders/UGCDummy_Opaque.shader`. The
assignment comes from a project **Preset** (`Assets/Graphics/Presets/SpriteRenderer.preset`),
not a Unity built-in default. The SDK's own note on it explains the rest: these are dummy
preview materials that "during runtime … are swapped out for actual game materials" — the
swap is `ReplaceMaterials` in `PugMod.Loader`, matching **by material name** against
`Resources.Load<MaterialSwapTable>("ModSDK/MaterialSwapTable")`. A renderer left on the
unswapped dummy **draws nothing** — with a valid sprite, correct sorting and a fully
opaque colour, in the Editor as well as in game. The working mod UI renderers examined
here all carry Unity's built-in **Sprites-Default**: `{fileID: 10754, guid:
0000000000000000f000000000000000, type: 0}` — set it on every hand-added renderer. Treat
that as a rule of thumb, not a law: Sprites-Default is by a wide margin the most-used
material across the game's own extracted prefabs, but a good many vanilla renderers run
custom shaders instead, and CK prefabs pulled out with AssetRipper arrive with a
placeholder material of their own (see below). The dummy-by-default assignment is a
property of this SDK project's Preset, not of Unity or the game.

**Trap: the sorting layer is `0`, not `"GUI"`.** A new renderer lands on sorting layer
`0` ("Default"). This is not limited to runtime `AddComponent` — it recurs just as
reliably on prefab children authored in the Editor.

Duplicating an existing, working element inherits both correctly, which is the cheapest
way to avoid the pair altogether.

**Not a third trap, though it looks like one: the lighting flags.** A hand-added
SpriteRenderer arrives with `m_CastShadows`, `m_ReceiveShadows`, `m_LightProbeUsage` and
`m_ReflectionProbeUsage` all at `1`; renderers that came from a CK prefab carry
Pugstorm's `0`. Put the two side by side in a diff and it reads as a missed setting. It
is provenance: `1` is simply Unity's default for a new renderer, and the values are inert
for UI, because Sprites-Default is unlit and gives probes and shadows nothing to act on.
Mod UI has shipped both ways for a long time with no observed difference. Chasing the
mismatch costs more than it buys — unlike the two traps above, which really do stop a
sprite from drawing.

**A copied custom-shader material ignores `SpriteRenderer.m_Color` in the bundle.** If the
sprite has to be tinted at all, put built-in Sprites-Default (`fileID: 10754`) on it.

**Trap: `Shader.Find` returning non-null proves nothing.** CK's gradient shader is
`Amplify/UISpriteColorReplace` — it is the one carrying `_GradientMap` and the
`USE_GRADIENT_MAP` keyword. `Radical/SpritesDefault` *also* exists in the game, so a wrong
guess at the name still yields a real shader: the sprite renders, the keyword is ignored,
nothing is recoloured, and no error anywhere points at the cause. Identify a shader by the
properties and keywords it exposes, never by the lookup having succeeded.

## On-grid distortion of small sprites

Small point-filtered pixel-art `SpriteRenderer` sprites render **distorted** — uneven
pixel doubling, one row or column kicked into the neighbouring cell — when their
position lands **exactly on the 1/16-unit grid** (`x = k/16`, i.e. `x*16` is an
integer). Any tiny off-grid offset, even `+0.005`, makes them crisp again.

At the exact texel boundary the rasteriser's rounding is ambiguous (the `.5` case tips
either way, per axis), so one source texel maps to the wrong screen cell. The effect is
**world/texel based and therefore resolution-independent** — identical across
fullscreen, borderless and windowed at several resolutions. It is not a screen
sub-pixel effect and not a `filterMode` bug.

Measured on a 5×5 icon: `x = 4.0` and `x = 4.125` (both on-grid, 64/16 and 66/16)
distorted; `x = 4.005`, `x = 4.12`, `x = 4.2` (all off-grid) crisp, with sprite, scale
and `filterMode` unchanged throughout.

**How to apply:**

- Never place a small SpriteRenderer sprite at an exact `k/16` local or world position.
  Nudge it off-grid.
- Larger sprites (a 10×10 UI icon, say) are far less sensitive; this bites the small
  ones hardest.
- **Trap:** `CoreLib.Submodule.UserInterface.Component.PixelSnap` snaps `localPosition`
  *onto* the `k/16` grid, i.e. it forces exactly the distorted case for these sprites.
  It is editor-only (`OnDrawGizmos` / `OnValidate`, inert at runtime and in batchmode
  builds), so it will not fight you in the shipped build — but it will silently undo
  your nudge while you are working in the Editor.

### It also hits text, and a computed position can land there by construction

`PugText` glyphs are point-filtered pixel art like any other sprite, so moving the text
transform puts **every glyph at once** at the same offset from the grid. A text scrolled
by an on-grid amount does not merely look soft — individual letters come apart, with pixel
rows displaced into neighbouring cells. It reads as a font or AssetBundle fault rather
than a positioning one.

The dangerous version is a position that is *computed* rather than authored, because every
term can be on-grid without anyone noticing. Measured while building a horizontally
scrolling text field, where the offset was

```
offset = -max(0, caretX - fieldWidth + margin)
```

`fieldWidth` was 21 (= 336/16) and `caretX` comes from `PugText.localCharacterEndPositions`,
which for a pixel font are whole pixels — both on-grid. With `margin = 1.0` every offset
therefore landed exactly on `k/16` and the glyphs fragmented; with an earlier `margin` of
4.2 (= 67.2/16) none of them did. Changing that one constant from a fraction to a whole
number introduced the artefact, and nothing in the change looked like it touched rendering.

**The obvious fix is the wrong one.** Quantising a scroll offset to whole pixels —
`Mathf.Round(x * 16f) / 16f`, the standard recipe for keeping pixel art crisp — forces the
texel boundary on every frame and makes the distortion permanent instead of intermittent.
Here it is the opposite: keep the offset **off** the grid (`1.005f` in place of `1f` was
enough), and let the glyphs' own sub-pixel placement stay as authored.

When a glyph-level artefact appears after a change that only touched a number, check
whether that number made a computed position an integer multiple of `1/16`.

## uiCamera Z-sorting, and the tie that dims a sprite

**Within one sorting layer and one `sortingOrder`, CK's uiCamera resolves transparent
renderers by Z position.** Order is not inert: where it differs on the GUI layer it
decides, which is why lowering a label's `orderInLayer` is the fix for text bleeding
through your own panel — see [Every PugText draws in front of every sprite](#every-pugtext-draws-in-front-of-every-sprite).
Z is what is left when layer and order do not separate two renderers.

**Where exactly the line between the two falls is not mapped.** One case is on record of
chrome sprites at a far lower order still occluding `PugText` glyphs at `orderInLayer`
9999 on the same GUI layer, fixed only by pushing the chrome back in Z (`z += 2`). If an
order change does not produce the result you expect, compute the absolute Z of both
renderers before concluding the order is wrong.

The trap follows from all this: when a sprite and a box or panel **background** end up at the
**same absolute Z**, the sort is a tie, the winner is undefined, and the background
intermittently renders *in front* of the sprite — dimming it to a washed-out grey. It
works whether the background is semi-transparent or opaque.

**It masquerades as a sprite colour bug.** The same icon renders correctly bright in one
layout and grey/desaturated in another, which looks exactly like a near-white colour
losing its saturation. It is not: the sprite pixels are bit-identical in the sheet and
in the built AssetBundle, and the *whole* icon — including frame pixels that are shared
between both variants — measures roughly twice as dark and half as saturated only when
it sits inside the box.

**Why it is layout-dependent:** the tie-break follows instantiation/render order. A
layout that instantiates several rows produces a different order than one that
instantiates a single element, so the tie breaks against the sprite in one layout and
not the other.

**Diagnosis:**

1. Measure the **rendered pixels in an in-game screenshot**, not the sprite in the sheet
   or in the bundle. A whole-icon dim at identical source pixels means render context,
   not sprite.
2. Move the element out of the box (scroll it out, for instance). Bright outside, grey
   inside means something is in front, position-dependent.
3. Compute the **absolute Z of every SpriteRenderer** involved by summing
   `localPosition.z` up the transform-parent chain. Two renderers at the same value —
   e.g. both at exactly `10.000` — is your tie.

**Fix:** give the foreground element a **distinct, smaller Z**. CK UI content sits at
world `z ≈ 0` with the uiCamera at `z = -10`, so a smaller local `z` is nearer the
camera and renders in front; a shift of `0 → -0.5` is enough.

Set it in the **prefab transform**, not in runtime code. It is a layout property, it
survives Editor reserialisation, and typical `SetLocalY`-style runtime positioning code
only writes `.y`, so a prefab-side `.z` persists untouched.

## Clipping with a SpriteMask

CK's `UIScrollWindow` does not clip its content — a scrolling list needs a `SpriteMask`
of your own (the scrolling machinery itself is in the [UI framework](ui-framework.md)).
Adding the mask is only the first of several steps, and every one of the remaining ones
fails *silently*, with a clean build: either a sprite that should be clipped is not, or
a sprite that should be visible is gone.

### A renderer is clipped only when three conditions hold

1. **`maskInteraction = VisibleInsideMask`** — `m_MaskInteraction: 1` on a
   `SpriteRenderer`, `style: maskInteraction` on a `PugText`. The default `0` (None)
   ignores every mask there is.
2. **It sits on the `"GUI"` sorting layer.** A renderer left on the `"Default"` layer it
   starts on (see [a freshly added SpriteRenderer starts out broken](#a-freshly-added-spriterenderer-starts-out-broken) above) is outside every mask range on `"GUI"`, and with `VisibleInsideMask` set that means it is [not drawn at all](#visibleinsidemask-with-no-active-mask-renders-nothing-at-all).
3. **Its sorting order lies inside the mask's custom sorting-layer range.** The range is
   about *capture* — which renderers this mask governs — not about draw order. A mask
   without a custom range (`m_IsCustomRangeActive: 0`) governs every layer and order, so
   the last two conditions do not apply to it.

The corollary is the deliberate exemption: leaving a renderer at `maskInteraction: None`
is how you keep it visible even though it sits inside the range. A mod's own `ScrollBar`
and handle sprites, at orders 46/47/48 inside a 40..55 mask range, needed exactly that,
or the row mask ate them.

### `VisibleInsideMask` with no active mask renders nothing at all

A renderer with `m_MaskInteraction: 1` is invisible whenever no `SpriteMask` covers it.
Two consequences worth knowing before you go hunting:

- **Opening such a prefab in Editor isolation renders blank.** That is expected, not a
  bug. Do not "fix" it by setting `maskInteraction: None` — that breaks the runtime
  clipping.
- **The mask GameObject must stay active for as long as its content is shown.** Never gate
  it on "is the content currently overflowing": a short or collapsed list then vanishes
  entirely. Size the mask to the cap and let it clip only when there is something to clip.

`PugText` glyphs inherit `style.maskInteraction`, so the same rule applies to them —
which is the argument for leaving titles and chrome at `maskInteraction = 0`. They then
never clip, and they need no sorting band of their own.

### Trap: order equal to the mask's back-order is not reliably captured

With a mask band's `m_BackSortingOrder` set to N, renderers at exactly order N render
**invisible**, while N+1…N+4 show. A row background at order 56 against a
`m_BackSortingOrder` of 56 disappeared; lowering the back order to 55 fixed it. Set the
back order **strictly below** the lowest order you want clipped.

The symptom — row backgrounds gone, labels on top of them fine — reads like a sprite or
material bug, and it is a pure off-by-one.

### Mask setup facts

- A `SpriteMask` needs Unity's built-in **Sprites-Mask** material (`fileID: 10758, guid:
  0000000000000000f000000000000000`). Prefabs imported via AssetRipper arrive with a
  placeholder sprite *and* a placeholder material (`0000000deadbeef15deadf00d0000000`) —
  both have to be replaced.
- **The mask's scale *is* its size.** A mask still carrying the calibration for a
  different sprite clips nothing at all, and the whole screen then counts as "inside the
  mask" — which looks like the `maskInteraction` flags being wrong.
- The mask sprite itself is imported with `spritePixelsToUnits: 1`.

## PugText that switches itself off

`PugText.Start()` (`Pug.Other:PugText:Start:1`) is:

```csharp
if (!renderOnStart) { if (!keepEnabledOnStart) { gameObject.SetActive(false); } return; }
```

So a `PugText` with **both** flags at `0` **deactivates its own GameObject** on its first
`Start`. The only thing that brings it back is a `PugText.Render(text, …, activate: true)`
call, which re-activates in `OnProfanityChecked`.

**Trap: that is only safe while every `Render` is unconditional.** An always-on mod HUD
normally change-gates its render, because a per-frame `PugText.Render` rebuilds the glyph
SpriteRenderers. Combine the two and you get a window where the text is off and the gate
withholds the very repaint that would switch it back on — the element stays blank until
the displayed string happens to change.

The reproducible case is a **second world entry in one session**: the HUD is
re-instantiated and rendered inside the same `Update` call stack, Unity runs `Start`
*afterwards* and deactivates the texts, and the gate's cache already holds the current
string. Nothing repaints until the value moves — e.g. until the player crosses a tile
boundary.

**Fix: `keepEnabledOnStart: 1`, leave `renderOnStart: 0`.** `Start` then returns without
deactivating *and* without painting. Do **not** set `renderOnStart: 1` to "solve" it —
that paints the prefab's design-time `textString` once. Clear that field as well, so a
later flip of the flag cannot resurrect a placeholder.

**Where the `0/0` comes from:** a prefab copied out of CK's own UI inherits CK's values,
and CK's own widgets render unconditionally every `LateUpdate`, so the combination never
bites them. Any prefab lifted from the game needs this pair checked.

### A change-gate is not enough: PugText has its own cache

The gate described above — repaint only when the string changed — is necessary, because
`Render` rebuilds every glyph SpriteRenderer. But it is **not** the only cache in the
path, and the second one is easy to miss because it is invisible from the calling side:

```csharp
public void Render(string text, bool rewindEffectAnims = false, bool force = false, …)
{
    if (!HasCorrectGlyphs(text) || rewindEffectAnims || force) { SetText(text); Render(…); }
}

private bool HasCorrectGlyphs(string text)
    => prevLanguage == Manager.prefs.language && textString == text
       && !FormatFieldsAreDifferent() && prevOrderInLayer == style.orderInLayer
       && Math.Abs(prevMaxWidth - maxWidth) < Mathf.Epsilon && glyphs.Count > 0;
```

Language, string, format fields, `orderInLayer`, `maxWidth`. **Anything else you change
about how the text is drawn is not in that list** — alignment above all, which is baked
into each glyph's local offset at draw time (the `right` branch adds to
`preallocSR.transform.localPosition`).

So changing `style.horizontalAlignment` at runtime and then calling `Render` with the
same string does **nothing**. Clearing your own change-gate does not help either: that
only opens the first cache, and PugText's still blocks behind it.

**The symptom is what makes this expensive to diagnose:** the element is not broken, it
is laid out for the *previous* setting, and it corrects itself the moment the string next
changes. On a coordinate readout that means it looks wrong while you stand still and
right as soon as you walk — which reads as a positioning bug, not a caching one.

`Render(text, rewindEffectAnims: false, force: true)` is CK's own escape hatch, and the
only correct fix. Call it once, at the point where you change the property.

### Tinting: set the colour after `Render()`

`PugText.color`'s setter goes through `SetTempColor`, which writes the glyph
`SpriteRenderer`s that `Render(text)` (re)builds. A colour applied **before** the render
call is therefore discarded — order matters, and the wrong order costs nothing at compile
time.

`renderOnStart: 1` adds a second failure on top: such a prefab re-renders once on `Start`
— one frame after a freshly instantiated object first activates — which resets the glyphs
to `style.color` and blanks the tint. `SetTempColor(c, keepColorOnStart: true)` makes it
re-apply `tmpColor` on that start-render.

**The symptom is distinctive:** the tint appears only seconds later on the **first** open
after a world load, and is correct on every subsequent open.

## The font system

CK UI text is `PugText` rendering through `TextManager` / `PugFont`, all in
`Pug.Other.dll`. This matters for any mod with localised labels or a custom font.

**One exception, and it silently defeats everything in this section:** `PugText` has a
second path that builds a `TextMeshPro` child on a `RectTransform` instead of rendering
glyphs itself. It is selected for Thai and for text the user types into, so atlas
replacement and runtime glyph overrides do nothing there.

### Every PugText draws in front of every sprite

`PugText.style.sortingLayer` defaults to `int.MinValue`, which is a **sentinel, not a
layer**: `PugFont.Render` resolves it to the constant `SortingLayerID.GUI` and then
applies `style.orderInLayer` verbatim as the renderer's `sortingOrder`, with no runtime
reset. (`SortingLayer.NameToID("GUI")` is a different code path — it appears only on the
TextMeshPro exception described above.) The default `orderInLayer` is **9999**.

Glyphs and `SpriteRenderer`s therefore share the GUI layer, and at 9999 every `PugText`
draws in front of every sprite. A popup background at order 54 cannot cover a label until
that label's order is lowered — the symptom (text bleeding through your own panel) reads
like a Z-order bug and has no visible cause, because 9999 is not a number anyone guesses.

`orderInLayer` is freely settable in prefab YAML (`style: orderInLayer`), and lowering it
is the correct fix rather than a workaround. Two worked cases: a footer status line
drawing over an open popup was fixed by moving it from 9999 to 50, below the popup
background's 54; the popup's own labels were pulled from 9999 into a 56..63 band so that
the popup's mask could clip them.

### PugText fields that must be set in the prefab

- **`maxWidth` is safe until the wrapper meets a character its face does not map.**
  Vanilla sets it constantly — title text, the whole hover tooltip — and the crash is
  not simple overflow, and not an unbreakable token either: it is an unguarded
  kerning-table lookup inside `PugFont.AddNewLinesToLinesExceedingMaxWidth` that only
  misfires on a character the current face's own glyph table lacks (German `ä/ö/ü/ß` in
  `thinTiny` are the reliable trigger) on a kerning-enabled face. Full mechanism in [text rendering and text input](ui-framework.md#a-non-zero-maxwidth-can-crash-on-a-character-its-face-does-not-map).
  Leaving it `0` sidesteps the question; setting it means owning every translation's
  charset against the face in use.
- **Alignment is a real serialized field, not a transform trick.**
  `PugTextStyle.HorizontalAlignment { left, center, right }` serialises as `0/1/2`, and
  `verticalAlignment` likewise.

### A CK drop-shadow pattern: a second text object

CK's text shadow does **not** come from `outline` — a flag on `PugTextStyle`, not on
`PugText` itself — which is `0` on the widgets that have a shadow. In the one HUD prefab
this was checked against, the shadow is instead a second, black `PugText` carrying the
same string, offset by `0.0625` world units to the right and down (exactly 1 px at 16
pixels per unit) and drawn behind the real one with an `orderInLayer` one lower — but
another shipped prefab builds its shadow differently, so treat this as one observed
convention, not a rule that holds across CK. Reaching for `outline` instead gives you a
visible deviation from the vanilla look.

### Faces and atlases

`PugText.style.fontFace` is a `TextManager.FontFace` enum — a packed bitfield of
`weightMask | sizeFlags`. Each face is a separate `PugFont` ScriptableObject with its own
atlas, resolved via `Manager.text.GetFont(fontFace)`.

| Face | Enum value | Atlas texture | Size | Glyphs |
|---|---|---|---|---|
| `thinTiny` | `16777344` (0x1000080) | `rrs5` | 256×40 | 114 (vanilla) |
| `thinSmall` | `16777232` (0x1000010) | `rrsthin8` | 257×144 | 331 |
| `thinMedium` | `16777264` | `rrs10thin` | 513×192 | 331 |
| `boldSmall` | `67108880` | `rrs8` | 257×144 | 331 |
| `boldMedium` | `67108912` | `rrs10` | 513×192 | 331 |
| `boldLarge` | `67108896` | `rrs12b` | 514×192 | 212 |
| `boldHuge` | `67108928` | `rrs18` | 641×432 | 341 |
| `button` | `134217744` | `buttonfont_new` | 339×161 | 90 |

The atlases live in the `rrs*` family inside `resources.assets` — see [reverse engineering](reverse-engineering.md)
for getting at them. The table is not the complete set: `TextManager.Init2` calls
`InitCodePoints()` on **twelve** faces.

Which charset a face uses differs per face. `thinTiny` carries its own `_customCharset`,
but it does not start at ASCII 33: index 0 is unmapped (`glyphs[0]` carries no `chars`)
and `'!'` sits at index 1 — the charset holds 118 entries for 114 actual codepoints.
`thinSmall` uses the shared static `latinCharset`; the `charset` property
(`Pug.Other:PugFont:charset:1`) picks `_customCharset` whenever it is not null or whitespace.
`thinTiny`'s 114 codepoints are a **true subset** of `thinSmall`'s 331 — the difference
measures empty, so going from one to the other is a pure gain of 217 characters.

### What the atlases do and do not contain

**No CK font maps any whitespace codepoint.** Not `thinSmall` (331), not `thinTiny`
(114), not `boldHuge` (341), not the Chinese font (3891): none of them contains
`U+0020`, `U+00A0` or the typographic spaces `U+2000–U+200A`. CK handles spacing outside
glyph resolution, so space width cannot be defined *in the atlas* — it lives in
`PugFont.spaceWidth` (a public field on the same ScriptableObject a mod already mutates)
and is adjusted per style by `PugTextStyle.extraSpaceWidth` — and an empty-looking rect
slot in an atlas is not a space glyph waiting to be widened.

**Glyph coverage differs per face, so a character can be missing from one atlas only.**
`♦` (U+2666) and `♢` (U+2662) exist **only** in the `boldLarge` atlas; `thinMedium`
renders `?` for them. Reaching them means switching that `PugText`'s `fontFace` at
runtime. When you write such a character in mod source, write it as a Unicode escape
(`'\u2666'`, `'\u2662'`) and keep the source pure ASCII: a literal non-ASCII character is
encoding-unsafe through the [Roslyn sandbox](sandbox.md) compile.

**Some painted cells carry no codepoint and are structurally unreachable by character.**
`PugFont.GetGlyphData` starts at `codePoints.TryGetValue(c, …)`, so a glyph slot without a
codepoint cannot be addressed by a character at all. CK's coloured controller symbols
(A/B/X/Y, `+`, `−`) are exactly that class — CK addresses them internally by glyph
*index*. Characters that do carry codepoints behave normally; the two hearts `♥`/`♡`
(`U+2665`/`U+2661`) are ordinary mapped glyphs. In the vanilla atlases the
painted-but-codepointless indices are `{97, 98}` in `thinTiny` (unmapped `Ç`/`ç`) and
`{2..7, 378..381}` in `thinSmall` — the six controller symbols plus four template orphans
left over from the grid (`adv = 5`, `chars = []`), which are harmless precisely because
nothing can reach them.

### Missing-glyph fallback

`PugFont.GetGlyphData` resolves a character against `this.codePoints` first. On a miss it
walks a chain: `buttonFont → GetFont(style.fontFace) → chineseFont → japaneseFont →
koreanFont`, and only then falls back to `?` plus a `"Font X missing glyph"` warning.

**Trap:** a CJK fallback renders in **CJK metric**, so a Latin glyph missing from a small
Latin face comes out oversized and deformed — and **no warning fires**, because the glyph
*was* found, just in the wrong font. Deformed-looking text in an otherwise fine row is a
missing-glyph symptom, not a layout bug.

### Overriding glyphs at runtime, sandbox-safe

Adding or replacing a single glyph needs no `System.IO` and passes the [Roslyn sandbox](sandbox.md):

```csharp
Manager.text.<face>.codePoints[c] = idx;
Manager.text.<face>.glyphData[idx].volatileSprite = ownSprite;
```

The `codePoints.TryGetValue` branch in `GetGlyphData` wins before any fallback, and
`PugFont.Render` hands the glyph to the pooled renderer as a plain
`spriteRenderer.sprite = gd.volatileSprite` — a `Sprite` carries its own texture and rect,
so the glyph may come from your own bundle's texture.

**Trap: apply the override *after* `InitCodePoints()`, never before.** It runs once at
game boot, but it `Clear()`s `codePoints` and rebuilds `volatileSprite` for every mapped
cell from the atlas, so both halves of the snippet above are wiped if they were written
earlier — and `EarlyInit` is exactly "earlier". A postfix on `TextManager.Init2` is the
natural hook.

### Replacing a whole atlas

For a full-face replacement the swap point is a Harmony **postfix on
`TextManager.Init2`** (called exactly once, from `TextManager.Init()`). It needs no
second call from `IMod.Init()` for a mod that loaded too late: at startup every mod has
finished loading before the game's managers initialise ([ordering details](mod-anatomy.md#ordering-details-that-matter)). The postfix
sets `texture`, clears `_customCharset` so the face falls back to the shared static
`PugFont.latinCharset`, rebuilds `glyphData`, then calls CK's own `InitCodePoints()`.
Patch mechanics are in [Harmony and ECS](harmony-and-ecs.md).

Non-obvious constraints:

- **`latinCharset` is exactly 384 characters = a 32×12 atlas grid.** Charset position,
  `glyphData` index and atlas cell are one and the same coordinate, which is what makes a
  full-atlas rebuild index-stable instead of requiring per-glyph codePoint surgery.
- **`InitCodePoints` discards the bottom row of every source rect** (`rect2 = y+1, h-1`)
  and centres the pivot. The source atlas must therefore hand it a rect **two rows taller
  than the drawn glyph** (`RectH = BoxH + 2`): one row is eaten by the discard, the other
  lands the pivot on vanilla's baseline. `charDims` stays `(8, 10)` regardless — it is a
  layout metric (line advance, reported size), not atlas geometry, and does not track the
  rect inflation.
- **32-column charset atlases end up one to two pixels wider than their cell grid — not
  a fixed 257 px.** `InitCodePoints` widens every rect by `x -= 1; width += 2`, but only
  while `rect2.width + rect2.x + 2 < texture.width`. `thinTiny`'s 256 px grid lands on
  257; the same inflation lands `thinMedium`/`boldMedium` on 513, `boldLarge` on 514 and
  `boldHuge` on 641 — each one to two pixels over its own grid width, not a shared 257.
  When the inflation would overflow the texture it leaves the glyph un-inflated and
  `LogError`s *"you need to make the font texture 1 pixel wider to the right to support
  outlines"*, naming the texture in the message. The same pass **skips** three kinds of
  cell: one already present in `codePoints` — **not silent**: it logs `"<font>: Already
  defined glyph #<i> <char>"` for every duplicate except `§` — one whose charset
  character is a space, and one with a zero-size rect, the encoding for "empty cell".
- **A codepoint-keyed replacement cannot reach index-addressed glyphs.** The slots that
  carry no codepoint (CK's controller symbols, template orphans) will receive your pixels
  and never render them, because character lookup cannot address them at all. Glyphs with
  real codepoints — the hearts, for example — are replaced normally.
- **Kerning must be regenerated, not reused.** Vanilla `thinTiny` (`Font5.asset`) ships
  `enableKerning: 1` with a full 118×118 matrix, but the matrix is index-based and cannot
  survive a charset swap. A working generator derives a 384×384 matrix from glyph ink
  instead: for each shared ink row, `gap = (advance_a - 1 - right_a) + left_b`, take the
  minimum across rows, subtract one so stems can never touch, clamp to 2. Without the
  subtract-one step the table reproduces 97.66 % of vanilla's kerning but lets narrow
  glyphs collide (`l` followed by `t`, for example); with it, agreement with vanilla drops
  to about 84 % *by design* — the correctness criterion is "no collisions", not "matches
  vanilla". A welcome side effect: digit pairs stop kerning altogether, so counters and
  coordinate readouts keep a stable per-digit width.

### Reading a vanilla atlas back

Mapping an atlas cell to its character on the 32×12 `latinCharset` grid — the `thinSmall`
arrangement, so it holds for every face that uses the shared charset and **not** for
vanilla `thinTiny`, which carries its own `_customCharset` on a 256×40 atlas:

```text
col = rect.x // 8
row = 11 - (rect.y // 12)
```

The subtraction is the part that bites: CK's glyph rects are in Unity coordinates with the
origin at the **bottom left**, while a cell grid is read top-down. Miss it and you get a
silent off-by-N-rows error rather than an obviously wrong result.

Metrics of vanilla `thinTiny`, measured against the shipped `rrs5` atlas: cap height 6 px,
digit height 6 px, x-height 4 px, and `C E F L` are 2 px wide. Digit advance is **3**.

**Keep the digit advance when you replace a face.** Identical digit advance means every
counter and coordinate readout in the game keeps its existing width, so no layout that was
tuned around numbers shifts.

### Correction: thinTiny does not render damage numbers

`CombatText.prefab` uses `thinSmall`. Measured usage of `thinTiny` across the shipped
assets is exactly 14 prefabs: the seven inventory/progress slots, `RecipeSlot`,
`RecipeCategorySlot`, `BossStatueRecipeSlot`, `DroppedItem`'s ground stack size,
`ConditionUI`, the score-text prefab and the main-manager prefab.

CK's `isDamageNumber → SetDefaultFont(thinTiny)` branch lives in `CombatText.OnOccupied`,
not `TextManager` — and `SetDefaultFont` itself is a `PugText` method. It is still **dead
code**: rendering reads `style.fontFace`, `SetDefaultFont` only writes
`defaultStyle.fontFace`, and the single copy running in the other direction
(`defaultStyle = style.GetCopy()`) fires once in `Awake` — so a later `SetDefaultFont`
call never reaches anything that renders.

## HUD space and world space are not the same space

CK renders with **three** orthographic cameras, not two: a Game Camera, a UI Camera and a
`creditsCamera` used only for the credits screen — plus narrower-purpose cameras
elsewhere (a bilinear-quad auto-sizer camera, a screenshot camera) that don't figure in
ordinary gameplay rendering. The two below are what a mod's own rendering intersects
with, and they are separate coordinate spaces.

| Camera | Depth | Renders | Plane | Ortho size |
|---|---|---|---|---|
| Game Camera | 0 | the world | top-down **XZ** (`Position.y` is height, ≈0 on the ground) | 8.44 |
| UI Camera | 0.5 | the HUD (layer 27) | its own **XY** | 8.44 |

Neither uses a RenderTexture. The UI camera maps the player's world-Y (≈0) to a constant
viewport Y, so it cannot see the game-world position at all: **there is no clean
projection between world XZ and HUD XY.**

**The Game Camera's ortho size is not a fixed constant — it is recomputed every frame,**
`gameCamera.orthographicSize = m_zoom * 0.5f * (pixelHeight / 16f)`, with `pixelHeight`
coming from the render pipeline, so it tracks zoom and output resolution. At default zoom
and a 270 px output height it happens to land on the same **8.4375** the table shows for
the UI Camera, whose ortho size, by contrast, genuinely is fixed — see below.

**The uiCamera shows a constant world area, so a fixed-size prefab is
resolution-independent.** `Manager.camera.uiCamera.orthographicSize` is exactly
**8.4375** — the 8.44 in the table rounded — so the visible height is `2 × orthoSize =
16.875` world units. That area does not change with resolution (confirmed empirically
across several), and CK exposes no UI-scale option at all. A prefab authored at a fixed
size is therefore "fullscreen with a border" at every resolution, and a mod window needs
**no runtime sizing logic**. For matching the vanilla look, CK's own inventory margin is
0.25 world units.

**The width is constant too — do not compute it from the screen.** The obvious reading
of "orthographic camera" is that the visible width follows `height × aspect` and
therefore the window, which would make any fixed x wrong on a non-16:9 display. It does
not: the `PugCamera` on the same GameObject runs `m_outputMode: 2` = `OutputMode.Fixed`
at `480 × 270`, and PugRP forces the camera's aspect from those numbers rather than from
the screen —

```csharp
// PugRP
camera.aspect = pugCamera.GetPixelWidth(camera) / pugCamera.GetPixelHeight(camera);
```

— where `Fixed` makes those two return `m_outputWidth` and `m_outputHeight` verbatim. The
aspect-adapting branch is a different mode (`MatchAspect`) and is not taken, and nothing
in the game ever assigns `uiCamera.orthographicSize`. **The visible area is always exactly
±15 × ±8.4375 world units**, on every display, which is the 480 × 270 design grid at 16
pixels per unit.

That is what makes CK's own hardcoded HUD positions legitimate, and a mod's equally so:
there is nothing to compute. A mod that reads `uiCamera.aspect` at runtime to place a
corner element gets the same 16:9 back and has merely added a failure mode.

**A fiddlier way to project world → HUD:** `gameCamera.WorldToScreenPoint(...)` →
`uiCamera.ScreenToWorldPoint(...)` (or the viewport variants). Fed a raw absolute ECS
coordinate, this is **not** a categorical dead end so much as a coordinate-space
mismatch: the game camera *does* follow the player — `currentCameraStyle` is
`…FollowPlayer`, and `ApplyCameraPosition` subtracts `RenderOrigo` from whatever
position it is given; `UpdateRenderOrigo()` sets `RenderOrigo =
m_cameraCurrentPosition.RoundToInt()`, which is what everything else renders against.
The camera's own space is **rebased to that origin**, not the world's absolute one. An
unadjusted absolute world position fed straight into `WorldToScreenPoint` therefore
lands wildly outside the rebased frame — observed `screen.x ≈ 6026` on that display,
`viewport.x ≈ 1.66` — and the element simply vanishes off-screen. Subtracting the origin
first, `gameCamera.WorldToScreenPoint(worldPos - (Vector3)Manager.camera.RenderOrigo)`,
projects correctly. This is only visible by logging the actual runtime values; static
reasoning about the camera setup will not reveal it.

**The simpler approach:** put the HUD root at **world origin `(0, 0, 0)`**. The UI camera
renders world-origin near screen centre, and the game camera renders the *player* near
screen centre too — so a HUD element at the root already sits approximately on the player
for free, with no projection. The residual is CK's fixed camera look-offset (the player
renders slightly above centre), absorbed by a constant vertical nudge:

```csharp
const float PlayerHudOffsetX = 0f;
const float PlayerHudOffsetY = 0.6f;   // uiCamera world units
Vector3 ringCenter = new Vector3(PlayerHudOffsetX, PlayerHudOffsetY, 0f);
```

CK tiles are 1 world unit and both cameras are size 8.44, giving a **1:1 tile ↔
uiCamera-unit mapping** — distances and offsets expressed in tiles translate directly
into HUD units. `PlayerHudOffsetY = 0.6` is a calibrated constant of the shared camera
setup, so the same value holds for any mod using this anchor.

**Bearing to a world target** (an arrow pointing from the player at something): the world
is XZ, so

```csharp
float bearing = Mathf.Atan2(target.z - player.z, target.x - player.x);
```

Using `delta.y` gives you height, which is ≈0 and pins the arrow at 0°/180°. World
geometry in general is covered by [world and mechanics](world-and-mechanics.md).

**Gate world-anchored HUD elements on playability.** Use a predicate equivalent to
`isInGame && isSceneHandlerReady && !Manager.load.IsLoading() && !cutsceneIsPlaying`,
not `isInGame && player != null`. The player object already exists at its spawn
(observed at 1.2's `OnOccupied`; not re-measured at 1.3's `OnSpawn`) while the load
screen is up, and it survives the exit transition — a raw player-null check lets a
world-anchored HUD flash over teleport and Save-&-Quit load screens.

## Mounting an always-on HUD

A non-modal HUD is **not** registered through CoreLib's
`UserInterfaceModule.RegisterModUI` — that route belongs to modal windows (see the [UI framework](ui-framework.md)).
The plain route is two steps:

1. In `IMod.ModObjectLoaded`, fish the prefab out of the asset stream **by its GameObject
   name**.
2. In `IMod.Update`, instantiate it lazily under
   `Manager.ui.chestInventoryUI.transform.parent` — the `IngameUI` root — as soon as
   `Manager.ui != null && Manager.ui.chestInventoryUI != null`.

That is the same parent modal CoreLib windows end up under; what differs between a HUD and
a modal window is the layer and the activation path, not the mount point.

**Guard the lazy instantiation against a double-instantiate — two shapes seen in
practice.** One guards on a static `Instance` that the HUD class sets in `Awake`, not in
`Start`: with the assignment in `Start` there is a one-frame window in which the update
loop still sees no instance and instantiates the HUD a second time. Another guards with a
plain `static GameObject` field instead, checked at the point of use, with its own reason
documented in a comment there. Either avoids the double-instantiate; this is not a single
rule with one correct form.

## Placing a HUD element against CK's own UI

Since the visible area is a fixed ±15 × ±8.4375 (above), a corner element is a
constant, not a calculation. What that constant should be is the awkward part: the
useful reference is not the screen edge but whatever vanilla element already sits
there, and those coordinates are not written down anywhere in the game.

These are read off `Global Objects (Main Manager).prefab` in an AssetRipper export,
with the parent chain resolved. Everything below hangs under `IngameUI`, which sits
at the origin with scale 1 — the same parent `Manager.ui.chestInventoryUI.transform.parent`
gives a mod HUD, so the numbers can be used as local positions directly.

| Element | Position | Size | Edge |
|---|---|---|---|
| `miniMapBorder` | `(12.5, 6.0625)` | `4 × 2.25` | right **14.5**, bottom **4.9375**, top **7.1875** |
| `HealthBarBackground` | `(−10.9375, 6.8125)` | `6.375 × 0.46875` | left **−14.125** |
| `PvPEnabledUI` | `(14.4375, 4.875)` | — | see below |
| button hints, row 1 | `y = −7.0625` | icons `1.5 × 1.5` | drawn band `−7.8125 … −6.3125` |
| button hints, row 0 | `y = −5.4375` | — | drawn band `−6.1875 … −4.6875` |

**`PvPEnabledUI` is the most useful of these**, because it is CK placing its own text
against its own frame: it sits exactly **one pixel** (0.0625) below the minimap's bottom
edge and one pixel inside its right edge. That is the clearance vanilla uses, so a mod
element that wants to look native should use the same, not a rounder-looking 0.25.

**Beware two traps in that table.** The health bar's `y` of 6.8125 is *not* where it
appears in game — something moves it at runtime, so treat only the `x` as load-bearing
and verify anything vertical by looking. And the button hints' `container` has **no
renderer of its own** and sits at the origin, so its transform is useless as an anchor;
the serialized `m_Size` on the icon renderers is stale too (`m_DrawMode: 0` is Simple,
which ignores it). Measure the drawn children instead.

### `miniMapBorder.activeInHierarchy` is one signal for three situations

An element anchored below the minimap needs to know when the minimap is not there. One
test covers every case:

```csharp
Manager.ui.mapUI.miniMapBorder.gameObject.activeInHierarchy
```

**It comes from two different methods, which is why reading only one makes it look
wrong.** `MapUI.LateUpdate` deactivates the border's *parent* container when the player
turned the minimap off (`Manager.prefs.showMinimap`, a real options entry backed by
`RadicalOptionsMenuOption_ShowMinimap`) or has an inventory open; `MapUI.UpdateUIScaling`
deactivates the *border itself* for the big map and when the gameplay UI scale collapses.
`activeInHierarchy` sees both, because it walks the parent chain.

Grepping `UpdateUIScaling` alone therefore suggests that no minimap option exists — it
does, the switch just lives in the other method.

CK's own `PvPTextUI` reads the same flag, but note what for: it chooses between two
vertical offsets, **not** its own visibility (that is `pvpMode && !isShowingMap`).

### PvP is a world flag, and it occupies the spot below the minimap

```csharp
public bool pvpMode
    => querySystem.TryGetSingleton<WorldInfoCD>(out var v) && v.pvpEnabled;
```

`WorldInfoCD.pvpEnabled` is a property of the **world**, toggled from the pause menu
("PvP aktivieren" / "PvP deaktivieren"). It has nothing to do with multiplayer: a solo
world can have it on, a multiplayer world can have it off, and it can be switched
mid-session.

When it is on, CK draws its PvP label at `(14.4375, 4.875)` — exactly one pixel below the
minimap and one inside its right edge, i.e. **precisely the spot** a mod element placed
"just under the minimap, the way vanilla does it" will occupy. Verified in game: the two
render on top of each other and both become unreadable.

This is the awkward consequence of calibrating against `PvPEnabledUI`, which is otherwise
the best reference available for that corner. An element that wants to survive PvP being
switched on has to measure the label and step below it — and measure rather than hardcode,
since the text is localised and the flag can change at any moment.

### The button hints are not a fixed block

`InGameButtonHintsUI.LateUpdate` lays out only the buttons that apply right now,
right-to-left from the first one's position (`localPosition -= new Vector3(1.5f, 0, 0)`
per active button), across two rows — and the whole container follows the player's own
setting:

```csharp
container.SetActive(Manager.prefs.showKeyHints);
```

**Two behaviours coexist here, and confusing them leads to the wrong test.** The same
`LateUpdate` calls `UpdateVisuals()` on *every* button but repositions only the active
ones, so whether a button vanishes or merely greys out is up to its own implementation.
Observed in game: some hints genuinely come and go with the context, while the interact
hand stays put and only switches between an active and an inactive look. Walking up to a
chest is therefore a **bad** test — it changes a colour and adds a key label below the
icon, and moves the block's top edge not at all.

The occupied area does change, just not on every context switch. An element that wants to
sit above it has to measure what is actually drawn each frame rather than assume a block. Note the
ordering caveat: two `LateUpdate`s have no defined order without a script execution order
entry, so a measurement can lag CK's layout by one frame. That shows as the element
settling one frame late, never as a wrong resting position.

### Vertical placement: CK's own formula

`PvPTextUI`, the vanilla element below the minimap, converts a target edge into a text
position like this:

```csharp
float y = text.dimensions.height / 2f - text.dimensions.height % 0.0625f;
text.transform.localPosition = defaultPosition - new Vector3(0f, y, 0f);
```

Two things are worth copying and one is worth not misreading.

Copy that the anchor names the text's **top edge** and the half-height is subtracted
separately: that keeps the clearance a clearance instead of a number that silently
carries the font size around with it. Copy also that the height is *measured*
(`PugText.dimensions`, in world units, filled after the first render) rather than
assumed — see the faces section for why a guessed 8 px is wrong for `thinTiny`.

Do **not** read the modulo as a pixel-grid snap. `dimensions.height` is an integer
`charDims.y` over `pixelsPerUnit = 16`, hence always a multiple of 0.0625, so the term
is **always zero** for every CK font. Nor would it snap anything if it could: `h/2 −
(h mod 1/16)` is not a rounding of `h/2`. It is worth keeping only as evidence the
formula is Pugstorm's.

**One asymmetry to plan for:** if the text hangs at a fixed offset below its root — the
usual prefab shape, `root` → `hudRoot` → text — then a mirrored anchor does *not* give
mirrored margins. The offset adds to the bottom gap and subtracts from the top one, so
top and bottom anchors have to be chosen separately if the margins should match.

**The formula also settles what the transform means: it is the vertical *centre* of the
line.** Subtracting half the height from a top edge lands there by construction. That
matters as soon as something is placed beside a text row — a sprite with a centred pivot
matches the text's own y rather than sitting at an offset below it, and reading the
transform as the row's top edge puts it half a line too low.

**Expect the optical centre to sit about a pixel above that box centre for digits.**
Measured against a `thinTiny` row: a marker aligned to the box centre still read as one
pixel low in game and needed `+1/16`. The 10 px line box is not filled symmetrically by
glyphs without descenders, so a value derived from the metrics lands close but not
exactly — this is one to finish by looking, not by arithmetic.

### Horizontal placement: the drawn edge is a measured value

`PugText.dimensions` is a `Rect`, not just the height the formula above uses, and
`PugFont.Render` fills its horizontal bounds **per alignment**
(`Pug.Other:PugFont:Render:254` for left, `Pug.Other:PugFont:Render:259` centre,
`Pug.Other:PugFont:Render:275` right). Where `xMin` ends up:

| `horizontalAlignment` | `dimensions.xMin` lands |
|---|---|
| `left` | at the start of the text |
| `center` | half the drawn width to the left |
| `right` | a full drawn width to the left |

The three expressions share a common offset term, so do not read those as absolute
numbers. What holds in practice — and what makes this useful — is that

```csharp
float leftEdge = text.transform.localPosition.x + text.dimensions.xMin;
```

is the left edge of what is actually on screen, **for any alignment**, without knowing a
single glyph width. CK positions its own text-field caret exactly this way
(`Pug.Other:RadicalMenuOptionTextInput:Update:11`). Verified in game for left- and
right-aligned rows.

**The consequence for anything placed beside a text row.** With right-aligned text the
row grows leftwards, so that left edge moves whenever the string gains a character. An
element anchored to it follows along — correct, and visible. An element that must hold
still has to sit on the *anchor* side of the row instead, where nothing moves. Both are
defensible; the question is whether the element leads the value or frames it, and only
one of the two answers costs a moving part.

### When `dimensions` can be trusted

Three properties decide whether what you read out of it is a measurement or a leftover.

**The draw writes it synchronously.** `PugText.Render` reaches `PugFont.Render` within
the same call, and that assigns `pooledObj.dimensions` before returning
(`Pug.Other:PugFont:Render:295`). There is no deferred layout pass to wait for, which is what makes
the usual ordering sound: a mod's `IMod.Update` renders the string, the element's
`LateUpdate` places against it, and the value read there belongs to this frame.

**It survives hide and show.** `OnDisable` releases the glyphs only when
`freeResourcesOnDisable` is set (`Pug.Other:PugText:OnDisable:8`), and `OnEnable`'s repaint is gated
on `renderOnStart`. With the flags an always-on HUD wants anyway — `renderOnStart: 0`,
`keepEnabledOnStart: 1`, `freeResourcesOnDisable: 0` — both the glyphs and the Rect
outlive every toggle. So the empty-Rect window opens exactly **once per session**, on the
first frame the element is drawn, and not on any later re-show.

**Online, it may be measuring three dots.** This one is invisible in singleplayer,
because the check runs only when the session is not offline
(`Pug.Other:PugText:Render(bool, …):36`):

```csharp
if (checkForProfanity && _needsProfanityCheck && !Manager.networking.OfflineSession)
{
    parentalControlManager.RestrictInput(displayedTextString, delegate(string result) { … });
    if (!gotResult)                       // the callback did not answer synchronously
    {
        displayedTextString = "...";
        OnProfanityChecked(rewindEffectAnims, activate);
    }
    return;
}
```

A `PugText` with `checkForProfanity: 1` hands its string to the platform's parental
control on every *changed* string, and when that does not answer on the spot, CK draws
`"..."` (`Pug.Other:PugText:Render(bool, …):52`) and lays the Rect out for three dots.
Anything positioned against that width lands wrong for as long as the check takes — in
an online session only, so a singleplayer pass over the same UI will never show it.
**Leave `checkForProfanity: 0` on anything a mod generates itself**; the flag exists for
text a player typed, and it is already `0` on the vanilla prefabs a HUD is usually
cloned from.

## Sharing a corner with another mod's HUD

The top-right corner is where always-on mod HUDs collect, because it is the one edge
vanilla leaves free — and the space there is smaller than it looks. **The band between
the minimap's top edge (7.1875) and the screen top (8.4375) is 20 pixels**, and a
`thinTiny` line box is 10 of them, so it holds exactly one row of text with a margin.
Two mods that both want that corner cannot stack; they have to stand side by side, or
one of them lands on the minimap.

That makes a mod HUD a thing to place against, the same way the minimap and the button
hints are — with two differences that both work in your favour.

**Find it as a sibling, not with `GameObject.Find`.** Every always-on mod HUD mounts
under `Manager.ui.chestInventoryUI.transform.parent` ([above](#mounting-an-always-on-hud)), so a mod HUD looking for
another one is looking at its own siblings: a walk over `transform.parent`'s children
comparing names, not a scene scan. Match on a **prefix** — `Object.Instantiate` appends
`(Clone)` and a mod may or may not rename the instance afterwards — and skip your own
transform so a prefix that also matches you cannot shadow the real one.

```csharp
for (int i = 0; i < parent.childCount; i++)
{
    var child = parent.GetChild(i);
    if (child != transform && child.name.StartsWith(prefix, System.StringComparison.Ordinal))
        return child;
}
```

Cache the hit, and **never latch a miss** — the same rule as for CK's own lookups: a miss
can simply mean the other mod has not instantiated its HUD yet, and latching it would park
your element on top of a HUD that appears one frame later. Caching the Transform is enough
on its own; a companion "already searched" flag is worse than nothing here, because Unity's
`==` overload reports a *destroyed* object as null and the flag would then hold a dead
reference for the session.

**But do not let that search run every frame — ask the loader first.** The parent is CK's
whole `IngameUI` root: **41 vanilla children** plus every other mod's HUD. And
`Object.name` is not a field but a marshalling getter that builds a fresh managed string on
every access, so a per-frame walk is ~41 string allocations per frame — permanently, for
every player who does *not* run the neighbour, which is the majority.

```csharp
foreach (var mod in PugMod.API.ModLoader.LoadedMods)
    if (mod != null && mod.Metadata.name == "TheOtherMod")   // Metadata is a STRUCT — never null-check it
        return true;
```

Ask once and remember: the loaded set cannot change while the game runs. **This is not an
optimisation, it is the missing distinction.** A failed sibling search alone cannot tell
*"that mod is not here"* from *"that mod is here and something about it moved"* — a renamed
root, a different parent — and only the second is a defect, whose sole symptom is the two
elements overlapping again exactly as they did before you wrote any of this. The first
belongs in silence; the second deserves one warning, once the delay has ruled out "not
instantiated yet".

**Then measure what it draws, and read nothing else.** Combined `Renderer.bounds` over its
active children is the whole interface, and it needs no assembly reference — which is what
keeps the dependency optional, the only workable arrangement when the neighbour is a
separate mod a player may not have. The measurement also collapses three states that would
otherwise each need their own test: *not installed*, *switched off in its own settings*,
and *hidden right now* all produce zero active renderers, and "no bounds" is already the
signal to fall back to the plain corner.

**Prefer the neighbour's fixed edge.** A left-aligned readout grows at its right end, so
its **left** edge is the one that holds still while its numbers change; anchoring to the
moving end makes your own element jitter as the other mod updates. Which edge is stable
follows from the neighbour's alignment, not from its content.

**Bound what you borrow — twice.** The measurement is only as good as the name that found
it, and that name belongs to someone else. Clamp the result so the step can only move your
element *along* the row and *away* from the neighbour, never past where it would have sat
on its own; and require the measured bounds to actually **overlap your row vertically**
before giving way at all. Without the second test a prefix that later matches a different
object — a mod's other HUD, a tracker, an overlay that follows the player — drags your
element to that object's x while leaving it at your row's y: a position the player never
chose, moving every frame, with nothing in the log. Both tests are one comparison each, and
they turn "step aside for that mod" into the statement you actually meant, which is "step
aside for whatever of it is standing in this row".

Two properties carry over from measuring vanilla UI. The result inherits the neighbour's
**sub-pixel offset**, so snap it back onto the 1/16 grid — away from the neighbour, so the
correction can never eat the gap. And the usual **one-frame lag** applies: the other mod
toggles its container from its own `LateUpdate`, and two `LateUpdate`s have no defined
order without a script execution order entry, so the frame its HUD appears or vanishes may
still measure the previous state.

**The gap between two readouts is not the vanilla clearance.** CK's one pixel is the
distance from a *frame* — what `PvPEnabledUI` leaves under the minimap. Two text readouts
standing side by side need more than that: the separator has to beat the widest gap
*inside* either of them, or the eye groups the wrong halves together. Both mods in this
catalogue put an icon in front of their text, at 6.6 px and 2 px respectively, and 8 px
between the two reads as two groups rather than one run-on line.

## Why a mod HUD stays invisible

Four unrelated mistakes produce the same complaint — "my HUD element exists,
it is active, and I cannot see it". They are distinguishable, and the first
signal to read is `SpriteRenderer.isVisible`.

| Cause | `isVisible` | What is happening |
|---|---|---|
| Wrong layer | `true` | The renderer is fine; the camera is not drawing that layer |
| Wrong Z | `false` | Outside the uiCamera frustum, so it is culled |
| Scaled to nothing | `true` | Drawn at zero size |
| Fully transparent sprite | `true` | Drawn correctly — there is nothing in the pixels |

**`isVisible == false` means culled, not occluded** — if the flag is false, the
element is outside the frustum or on an unrendered layer. Occlusion never
clears it: something drawn *over* your element still reads `isVisible == true`,
which is the branch the Z-tie and `orderInLayer` sections above are about. That
single check isolates the wrong-Z row from all the others.

The last row is the meanest of the four, because *every* diagnostic reads healthy:
a placeholder sprite whose pixels are fully transparent — an empty "frame", say — has
the right layer, the right Z, a non-zero scale and `isVisible == true`, and renders
nothing at all. Open the sprite, not the prefab.

### Layer: the HUD renders on 27, not on 5

During ordinary gameplay the uiCamera draws the **HUD** layer. Layer 5 ("UI") is
*not* in its culling mask then — it is switched on only for the modal UI path.
So a HUD element built like a UI window renders reliably in menus and never
during play.

`CameraManager.ShowHUD(bool)` is the mechanism, and it operates on exactly that
one layer:

```csharp
if (show) uiCamera.cullingMask |=  1 << ObjectLayerID.HUD;
else      uiCamera.cullingMask &= ~(1 << ObjectLayerID.HUD);
```

Put **every** GameObject of the HUD prefab on the HUD layer — in the prefab via the
`m_Layer` field, at runtime via `gameObject.layer = LayerMask.NameToLayer("HUD")`.
`ObjectLayerID` (`Pug.Base`) resolves its layers by name rather than hard-coding
numbers, so use the name and let it resolve; in stock Core Keeper it comes out as 27.

Doing this buys most of a feature for free: because the whole gameplay HUD hangs
off that one layer, `ShowHUD(false)` culls your element along with the rest
wherever the game calls it.

**But it does not cover every hiding case, and the gap is the one you will see
first.** The spawn-from-Core intro cutscene does not go through `ShowHUD` at all
— it calls `FadeOutAllGameplayUI()`, which fades CK's **own registered** gameplay
UI and not arbitrary renderers that merely happen to sit on the HUD layer. Your
element stays visible straight through the cutscene.

So the layer buys you the ordinary cases, and cutscenes still need an explicit
gate on `!sceneHandler.cutsceneIsPlaying` — which the playability predicate
below includes for exactly this reason.

### Z: the parent sits at −10, so content needs local z = 10

`IngameUI` sits at world z = −10, which is outside the uiCamera frustum. A child
left at local z = 0 inherits that position and is never rendered. Give the HUD
content **local z = 10**, bringing it to world z ≈ 0 — the plane the camera
actually renders. That matches CoreLib's default for modal UIs too, though not for the
reason it might look like: `initialInterfacePosition` (default `(0, 0, 10)`) is a
per-prefab serialized field, not a constant, and CoreLib applies it once — in its
`UIManager.Init` postfix — not each time a window opens.

### Never scale a mod HUD with `CalcGameplayUITargetScaleMultiplier`

`Manager.ui.CalcGameplayUITargetScaleMultiplier()` is CK's own idiom — the
vanilla health bar and its siblings assign it to `localScale` every frame.

**Trap: it says nothing about your element.** It takes no arguments and caches
one value per unscaled frame, so every caller in that frame — vanilla health bar
and mod HUD alike — gets the identical vector. What it encodes is global state,
namely whether CK wants its *own* gameplay HUD on:

- x and y collapse to `0` outside the in-game scene, and whenever a non-popup
  `RadicalMenu` is on top (`ActivateTopMenu` → `TemporarilyDisableGameplayUI`).
  The logged value is then `(0, 0, 1)`, not `(0, 0, 0)` — z is unaffected.
- The whole vector is `Vector3.zero` on `Manager.prefs.hideInGameUI`, during a
  fade-out, and while the load fade value is below `0.05`.

Used as a scale source it collapses the element to nothing, while every other
diagnostic still looks healthy.

Drive visibility with an explicit boolean instead of a scale. Which predicate
depends on what the element does: a world-anchored element needs the stricter
playability gate described above, while an element that merely has to stay out
of the way of open interfaces can gate on `!Manager.ui.isAnyInventoryShowing &&
!Manager.menu.IsAnyMenuActive()` in addition. Toggle with `SetActive`, and only
when the value changes.

**But keep one term from that vector: `!Manager.prefs.hideInGameUI`.** Rejecting
`CalcGameplayUITargetScaleMultiplier` as a *scale* is right; dropping what it
encodes is not. Hiding the interface is an ordinary thing for a player to do —
it sits on the regular `PlayerInput.InputType.TOGGLE_UI` keybind as well as an
options entry — and a mod HUD without this term becomes the only thing left on
an otherwise empty screen. Two mods in this catalogue shipped that way
independently, having each derived their gate from the same pattern, which is
the reason it is spelled out here.

It compounds for anything anchored to vanilla UI: CK deactivates its own
elements along with the rest, so an element that measures the minimap or the
button hints also loses its anchor at that moment and jumps to its fallback
position while nothing else is on screen.

**Trap: never put the component that drives visibility on the GameObject it
switches off.** Deactivating that object stops the component's own `LateUpdate`
from running, so it can never switch the display back on — hidden once means
hidden for the rest of the session, with no error anywhere, and only a restart
brings it back. The symptom looks like a random bug ("the HUD is sometimes
gone").

Give the prefab an intermediate level for this — `root` → `hudRoot` → contents.
The driving component sits on the always-active `root`, holds `hudRoot` as a
serialized field, and toggles *that*.

**Trap: `isAnyInventoryShowing` is not a plain vanilla signal once CoreLib is
loaded.** CoreLib patches that aggregate getter and forces it **true whenever
any CoreLib-managed mod window is open — including windows belonging to other
mods** — while the per-UI getters such as `Manager.ui.isPlayerInventoryShowing`
stay unpatched. For a HUD that simply wants to disappear behind open interfaces,
that is exactly right, and it is the reason to prefer this one predicate over
querying the individual UIs: your own window counts as an interface too, and so
does a stranger's, without your knowing anything about it. (All of this holds
only while CoreLib is loaded.) But the same patch makes the aggregate useless as
a window's *own* guard — gate a window on it and the window blocks itself. Read
a per-UI getter when you need to tell "a vanilla menu is open" from "my own
window is open".
