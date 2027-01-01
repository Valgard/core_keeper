# The UI framework

Core Keeper's interface is not built the way a Unity developer expects. There is
no Canvas, no `RectTransform`, no `Image` in the sprite UI you build — it is
sprites on a dedicated layer, driven by the game's own `UIelement` hierarchy.
This chapter covers the pattern every UI mod follows, how to mount a window and
suppress the gameplay UI behind it, how to show a vanilla item tooltip, when the
sign window reads a label's state, how to add a row to the options menu and a
rebindable key to the controls screen, what the footer hint bar will and will
not let you do, how to get a text field, how to make a scroll window clip its
content and follow the selection, and how to grey out a setting the player may
not change right now.

## Sprite UI, not uGUI

**Do not build with uGUI.** CK's `UIMouse` resolves pointer input with a
**physics raycast into Layer 5** and accepts only a 3D collider whose own
GameObject carries a `UIelement`
(`Pug.Other:UIMouse:UpdateMouseUIInput:107-108`). A uGUI hierarchy has neither,
so it is invisible to it, and to everything downstream. Practice agrees: a May
2026 survey of ten published Core Keeper UI mods found no `Canvas` and no
`RectTransform`, and neither did a count over the asset bundles of the 45 mods
installed on one machine in December 2026.

The canonical shape of an **interactive UI window** — something the player
opens, clicks and navigates. A passive HUD element belongs on a different layer
and follows different rules; see [why a mod HUD stays invisible](prefabs-and-rendering.md#why-a-mod-hud-stays-invisible) before building
one.

| Element | What it must be |
|---|---|
| Layer | `5` (UI) — windows only; a HUD element goes on `27` |
| Renderer | `SpriteRenderer` — never `Image` |
| Transform | plain `Transform`; a `RectTransform` gains nothing without a Canvas |
| Sorting | the `"GUI"` sorting layer plus an explicit `sortingOrder` |
| Root class | `class MyUI : UIelement`, plus CoreLib's `IModUI` when CoreLib mounts the window ([route A](#route-a--corelibs-userinterfacemodule)) |
| Navigation | chain neighbours via `UIelement.bottomUIElements` / `topUIElements` |

The four `UIelement` neighbour lists — `top`, `bottom`, `left` and
`rightUIElements` — feed `UIelement.GetAdjacentUIElement` and nothing else: they
are **directional navigation**. Who follows them depends on the screen. In a
window that is no `RadicalMenu` only a controller does
(`Pug.Other:UIMouse:UpdateMouseUIInput:72`); the arrow keys do not navigate
there at all. In a `RadicalMenu` keyboard and controller both do, but only with
`useUIElementsForNavigation` on — without it the menu walks `menuOptions` by
index and ignores the lists. Where they are followed, an element left out of the
chain still works with the mouse but cannot be reached otherwise. Mouse
reachability is a separate mechanism entirely — see below.

**Wrap-around is a property of the chain, not of the navigation code.** The
index-based path wraps for free (`(selectedIndex + 1) % Count`); the
`useUIElementsForNavigation` path wraps only if the last element names the first
as its neighbour. Vanilla closes the ring in some menus — `CreateWorldMenu` and
`WorldSettingsMenu` are cyclic in **both** directions in their prefabs — and
leaves it open in others: `Join Game Menu` and `Pause Menu` in their prefabs,
`ChooseCharacterMenu` and `SelectWorldMenu` in the code that chains their rows.
No rule behind the choice is visible, and nothing in those loops would prevent
closing the ring. A mod with a dynamic list closes it in the same loop that
builds the chain.

**Trap: there is no `"UI"` sorting layer, and "layer" means two unrelated things
here.** `TagManager.asset` defines no sorting layer named `"UI"` — CK UI sprites
sort on **`"GUI"`** (uniqueID `1241602095`). Unity's *layer 5* is also called
"UI", but that is the GameObject layer: it decides what `UIMouse`'s raycast can
hit and which camera draws the object — the UI camera's culling mask holds
layers 5 and 27 only — and has nothing to do with sorting. Setting one does not
set the other, and both must be right. Watch the round-trip too: an
Editor-authored prefab child has come back with `m_SortingLayerID: 0` while its
GameObject layer 5 was correct.

Inheriting from `UIelement`, reading `Manager.input` and touching
`API.Rendering.UICamera` are all permitted inside the Roslyn sandbox — see [the load-time sandbox](sandbox.md).

### How `UIMouse` picks and selects an element

`UIMouse.UpdateMouseUIInput()` (`Pug.Other:UIMouse:UpdateMouseUIInput:1`) casts
a UI-layer ray through `Manager.physics.RaycastNonAlloc`
(`Pug.Other:UIMouse:UpdateMouseUIInput:101`) on every frame it runs — and it
runs at most once per frame: `hasDoneMouseUpdateThisFrame`
(`Pug.Other:UIMouse:UpdateMouseUIInput:5`) makes a second call return early
without re-running the body, and an open console or an attack in progress
returns before the ray is cast at all. `isMouseShowing`
(`Pug.Other:UIMouse:UpdateMouseUIInput:17`) does not return, it wraps the body:
while it is false there is no ray, no selection and no click, and its `else`
only releases a grabbed item (`Pug.Other:UIMouse:UpdateMouseUIInput:289`). That
is the ordinary state in a menu on a controller, because it is false whenever a
controller is preferred and neither an inventory nor the map is open, unless the
selected element asks for the pointer
(`Pug.Other:UIManager:isMouseShowing:5-11`). Whether the ray then leads to
`TrySelectNewElement` is a separate question, answered by the gate below.
`Manager.ui.currentSelectedUIElement` is nonetheless owned by that raycast: a
selection you assign from code is clobbered as soon as the gate next opens, and
movement is only the most visible way that happens: an assigned element that
stops being visible opens it too, as does a pointer already resting over empty
space.

**A click is dispatched through `Manager.ui.currentSelectedUIElement`, not
through whatever the ray just hit** — but on an ordinary click those are the
same element. The interact press is itself the second disjunct of the gate
below, so `TrySelectNewElement` re-derives the selection from the ray in the
same pass, immediately before the dispatch. For a left click the two come apart
where that re-derive did not happen — `flag2` set that frame, or a prefix of
your own — and where the element's own `OnSelected` selects something else; the
first is what a selection assigned from code is betting on. A right click does
not open the gate, so outside a menu it goes to whatever is selected, even when
the resting pointer is on something else. Which handler receives the click then
depends on what is selected: an `InventorySlotUI` goes through the repair /
trash / lock / move branch (`Pug.Other:UIMouse:UpdateMouseUIInput:159`),
everything else through `Manager.ui.currentSelectedUIElement?.LeftClick(…)`
(`Pug.Other:UIMouse:UpdateMouseUIInput:253`).

**No menu input cooldown stops that click.** `StartMenuInputCooldown` and
`StartMenuActivationInputCooldown` gate `UpdateInputAndApplyToCurrentMenu`
(`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:3`;
`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:8`, which lets the
arrows through): keyboard, controller, the right-click that is Back, and the
sound of a left click. The left click itself is read by `UIMouse`
(`Pug.Other:UIMouse:UpdateMouseUIInput:144`) and takes effect during either. So
when a click puts new rows under the pointer, by a rebuild in place or a menu
pushed on top, the second click of a double-click activates whichever row is
there (read from the source). Let the rows ignore `OnLeftClicked` for a moment
of unscaled time after that; with half a second, a double-click was seen to
change nothing on the page it opened, on 1.3.1.3 on 2026-12-20.

`currentSelectedUIElement` is assigned **unconditionally**
(`UIManager.OnUIElementSelected`, `Pug.Other:UIManager:OnUIElementSelected:7`),
after a deselect branch that runs *before* it and only for a non-`isMenuOption`
predecessor (`Pug.Other:UIManager:OnUIElementSelected:3`). Unlike
`DeselectAnySelectedUIElement` it never calls `DeselectAnyCurrentOption`, so it
never clears `selectedIndex` to `-1` — but it does not leave the index alone
either: an incoming element that reports `isMenuOption` ends in
`Manager.menu.SelectOption` (`Pug.Other:UIManager:OnUIElementSelected:12-15`),
which moves the index onto that option
(`Pug.Other:RadicalMenu:SelectOptionIndex:18`) exactly as hover does. Selection
is assigned first and branched on after, so **being selected and being
highlighted are different things** — and both of those differences turn on one
condition. An option outside the top menu's `menuOptions` becomes the selection
like any other, while `SelectOption` finds no index for it and returns without a
marker or a sound ([a child option that is never registered](#an-unregistered-sub-element-must-not-be-a-radicalmenuoption)); the index it did
not move is then left wherever it was, where the hover path would normally have
cleared it to `-1` on the way in.

**A menu option's highlight is no evidence that this element carries a
collider.** What the option draws follows from `IsSelected()`, which asks only
whether the parent menu's selected option is this one
(`Pug.Other:RadicalMenuOption:IsSelected:1-4`) — the ray appears nowhere in that
answer. What an element needs in order to be selectable *by the pointer* is
listed below.

**The selection is not always re-derived.** `TrySelectNewElement` sits behind
`!flag2 && (six disjuncts)` (`Pug.Other:UIMouse:UpdateMouseUIInput:148`): a
gamepad system, an interact button down this frame, the pointer *moved*, nothing
currently selected, the current selection no longer visible, or no visible
`UIelement` under the ray. The first is not a property of the machine but of the
moment: it reads `!SystemPrefersKeyboardAndMouse()`
(`Pug.Other:UIMouse:UpdateMouseUIInput:23`, inside the `isMouseShowing` branch).
That predicate (`Pug.Other:InputManager:SystemPrefersKeyboardAndMouse:1`) asks
Rewired for the last active *device*, and a keyboard answers it as affirmatively
as a mouse — so the disjunct is off for a keyboard player just as for a mouse
one, and off whenever Rewired reports no last-active controller at all — the
null-conditional chain at
`Pug.Other:InputManager:SystemPrefersKeyboardAndMouse:3` covers a missing player
or controller collection as much as a session in which nothing has been pressed
yet. What makes a device "last active" is Rewired's own bookkeeping and is not
in the decompile. The fallback, `touchpadInUse`, is reached by whatever is
*neither* a keyboard nor a mouse
(`Pug.Other:InputManager:SystemPrefersKeyboardAndMouse:6`) — a gamepad, but
equally any other controller type Rewired reports. `UpdateMouseUIInput` writes
that field itself (`Pug.Other:UIMouse:UpdateMouseUIInput:21`,
`Pug.Other:UIMouse:UpdateMouseUIInput:130`), as does one site outside it
(`Pug.Other:SendClientInputSystem:OnUpdate:87`). The gate is shut when `flag2`
is set, and otherwise only when **all six** fail at once: mouse input, no press
this frame, a pointer that has not moved since the last re-derivation, something
selected, that something still visible, and a visible `UIelement` under the ray.
(`flag2` is the gamepad path's own "already selected this frame" latch, set at
`Pug.Other:UIMouse:UpdateMouseUIInput:79`, and is reachable only while the
system prefers a controller.)

The last three catch people out. A collider that shrinks out from under a
stationary pointer makes the ray miss and opens the gate by itself — the
mechanism behind the backspacing row described under [a text row in a menu](#a-text-row-in-a-menu-radicalmenuoptiontextinput). And
what an element that *appears* under a resting pointer does depends on what was
selected a moment earlier: over empty space the pointer has already been
deselected (`Pug.Other:UIManager:DeselectAnySelectedUIElement:9`), so
`currentSelectedUIElement == null` holds the gate open and the new element is
picked up at once; with some other element still selected and visible, the gate
stays shut, nothing is re-derived, and that older highlight stays where it is.

**Replacing a menu's rows under a resting pointer hands it the selection.** The
row it had selected is destroyed or hidden, so the gate opens without a movement
and the row now under the pointer is selected. It replaces a row your code
selected through `RadicalMenu.SelectOptionIndex`, which moves the menu's index
and leaves `currentSelectedUIElement` on the old row (read from the source).
Selecting yours again each time kept it while the pointer rested, in game on
1.3.1.3 on 2026-12-20. Stop when the pointer moves, the wheel turns or a click
arrives (those ends were not seen). Where the pointer ends it, select the option
under it yourself, as the tested code does: `UIMouse` already counts that row as
selected and will not select it again until the pointer has left it — but only
while the pointer is still over that row, for the reason that follows.

**An arrow key does not end such a hold; it moves it to the option the key
selected.** The key moves only the menu's index, while `UIMouse` keeps its own
selection on the row the pointer entered. When the keys scroll the rows under a
resting pointer, the gate opens as soon as that pointer rests over no
`UIelement` — the space beside a short left-aligned label is enough — or the
row it entered scrolls out of view. Over empty space `TrySelectNewElement(null)`
deselects, which takes the index to `-1`, and the next row whose collider
reaches the pointer then takes the selection from the keys. Seen in game on
1.3.1.3 on 2026-12-24 in a scrolled, left-aligned list; holding the option each
key selected kept the keys' selection there. The same scrolling is why the row
`UIMouse` counts as selected can, when the hold ends, be one the keys moved away
— a wheel turn ends it without moving the pointer — so check that the pointer
still lies over it before adopting it (read from the source).

A second call site skips the gate entirely
(`Pug.Other:UIMouse:UpdateMouseUIInput:78`): the gamepad's own "jump the pointer
to this element" path, which warps `pointer.position` and selects in the same
breath — and sets `flag2`, which disables the gate for the rest of that pass.
The two sites are therefore alternatives rather than a sequence: a mod patching
`TrySelectNewElement` sees **at most one** call per pass. With a keyboard or
mouse preferred, or with `interactDownThisFrame` true, it is the gated one; on a
controller without a press the arguments do not tell the two apart.

**"The pointer moved" is measured in whole design pixels, on the mouse path.**
`pointer.localPosition` is written through
`RoundToPixelPerfectPosition.RoundPosition`
(`Pug.Other:UIMouse:UpdateMouseUIInput:27`, inside the branch taken when
`SystemPrefersKeyboardAndMouse()`), which rounds each axis to 1/16 of a unit —
one design pixel (`Pug.Other:RoundToPixelPerfectPosition:RoundPosition:1`, `ppu
= 16`). A movement that does not cross a design-pixel boundary leaves the value
bit-identical and contributes nothing to the gate. The quantum is a pixel of
CK's internal render target, not of the screen: `GetMouseUIViewPosition` already
divides by 16 (`Pug.Other:UIMouse:GetMouseViewPosition:5`), and the target is
480 × 270 — `m_outputMode: 2` (`Fixed`) on all three cameras in `Global Objects
(Main Manager).prefab`, which no game code changes. The C# defaults read
otherwise: `m_outputHeight` is 270 there too
(`PugRP:PugCamera:m_outputHeight:3`), but `m_outputMode`
(`PugRP:PugCamera:m_outputMode:2`) starts as the first enum member, `Native`
(`PugRP:OutputMode:2-7`). So one design pixel is the smaller of window width /
480 and window height / 270 in screen pixels, four at 1080p, rounded down while
the player has integer scaling on — which is why "nudge the mouse by a pixel" is
not a portable instruction for forcing a re-derive.

There is **no `isSelectable` flag**. What makes an element selectable is a **3D
collider on the same GameObject that carries the `UIelement`** — that is where
`UIMouse`'s `GetComponent<UIelement>()` resolves — on the UI layer, passing
`isVisibleOnScreen` (active + enabled + non-zero lossy scale, unless a class
overrides it). The pointer deselects through `DeselectAnySelectedUIElement`
(`Pug.Other:UIManager:DeselectAnySelectedUIElement:1`), which
`TrySelectNewElement` calls; `UIManager.OnUIElementSelected` only notifies a
predecessor that is not a menu option
(`Pug.Other:UIManager:OnUIElementSelected:3`).

**Trap: it must be a `BoxCollider`, not a `BoxCollider2D`.** The raycast is 3D,
so `!u!65` is hit and `!u!61` never is — and the 2D component is the natural
first choice for a 2D sprite UI. It fails silently.

**Overlapping clickables are arbitrated by Z, front face first.** The ray starts
at `pointer + back * 5`, runs ten units along `Vector3.forward`, and the
smallest-distance hit wins. That distance is to the collider's front face — its
transform's z plus `m_Center.z` minus half of `m_Size.z`. Two colliders whose
front faces coincide are a nondeterministic tie, and at equal centres the deeper
box wins every time; vanilla's scrollbars rely on that, with a handle `1` deep
over a blocker of `0.1`. Move the front face of the one that must win forward,
through `m_Center.z` or its depth. An offset of `-0.1` is enough only between
boxes of about the same depth.

Two consequences worth knowing. Being drawn on top does nothing for the ray: an
open popup keeps hover off the list behind it only where it has a nearer
collider with a `UIelement` of its own, so the gaps between its rows leak unless
its panel carries one too. The game's `BlockingUIElement`, whose callbacks do
nothing, is made for that. And `ScrollBar.UpdateHandleSize` — which runs only
when the handle is dragged or the content height changes — overwrites the handle
collider's `y` whenever it runs, so authoring that value is pointless either
way: `ScrollHeight` — content height minus window height
(`Pug.Other:UIScrollWindow:UpdateScrollHeight:3`) — is 0 until content actually
overflows the window, and below that `ScrollBar.Update` deactivates the whole
scrollbar root and never calls `UpdateHandleSize` at all; once it does overflow,
`UpdateHandleSize` runs on the next frame and overwrites the authored value
anyway.

**Hover, not click, drives selection.** The old option gets `OnDeselected()` on
mere hover, as it does on arrow-key navigation, but from another place: hover
goes through `RadicalMenu.DeselectAnyCurrentOption`, which sets `selectedIndex`
to `-1`, so `SelectOptionIndex` then finds nothing left to deselect. A patch on
`SelectOptionIndex` that waits for the deselect misses the hover case, except
for a pointer that comes out of empty space after an arrow key, so a patch has
to cover both. Moving the mouse off the selected element into empty space takes
the same way, `Manager.ui.DeselectAnySelectedUIElement()`, and has two limits:
the index stays if the selected option's `CanBeDeselected()` returns `false`
(`Pug.Other:RadicalMenu:DeselectAnyCurrentOption:3`), and nothing happens at all
while `currentSelectedUIElement` is null, so an index set by the arrow keys
survives a pointer resting over empty space. What that does to a field the
player is editing is in [text rendering and text input](#text-rendering-and-text-input).

**`TrySelectNewElement` (`Pug.Other:UIMouse:TrySelectNewElement:1`) clears on an
edge and selects through a guard — the second call is reached on every pass with
a target, its effect is not:**

```csharp
if (selectedUIElement == null || selectedUIElement != Manager.ui.currentSelectedUIElement)
    Manager.ui.DeselectAnySelectedUIElement();   // only on a CHANGE — clears selectedIndex to -1
if (selectedUIElement != null)
    selectedUIElement.Select();                   // whenever there is a target; Select() returns early
```

`UIelement.Select()` (`Pug.Other:UIelement:Select:1`) is four lines whose entire
body is that guard: it reaches `Manager.ui.OnUIElementSelected(this)` **only**
when `currentSelectedUIElement` is not already this element, and `Select()` is
that method's only caller in the game. A pointer wandering around inside an
option it has already selected therefore reaches none of the selection
callbacks: no `OnSelected`, no `MenuManager.SelectOption`, no sound. That — not
the 50 ms SFX cooldown — is what makes "the menu sound plays at most once while
the pointer moves within one option" hold. This passage said the opposite until
2026-09-19: it called the second half a level, credited the cooldown with the
throttling, and concluded that per-`OnSelected` work runs every frame, which it
does not.

The cooldown (`Pug.Other:MenuManager:sfxCooldownTimer:1`, a `TimerSimple(0.05f,
unscaled: true)` checked at `Pug.Other:MenuManager:AttemptToPlayMenuSfx:3`)
matters in the opposite direction: two sounds played through
`AttemptToPlayMenuSfx` closer together than 50 ms collapse into one — and since
the timer restarts on every play
(`Pug.Other:MenuManager:AttemptToPlayMenuSfx:6`), a steady stream of triggers is
capped at about twenty a second, not throttled pairwise. (The Back sound goes to
`AudioManager` directly and bypasses it.) An *expected* sound can therefore go
missing. That makes a sound a poor thing to assert in a check — and the
highlight beside it is no better, for the reason given further up: it follows
`selectedIndex`, not the pointer. `unscaled` is why the window elapses at all
while the menu holds the game at `timescale = 0`.

**`MenuManager.SelectOption` (`Pug.Other:MenuManager:SelectOption:1`) is
guarded, but not by the thing you would expect.** It ignores
`SelectOptionIndex`'s return value and sounds regardless
(`Pug.Other:MenuManager:SelectOption:9`-`Pug.Other:MenuManager:SelectOption:10`),
so an option that is already the selected index still sounds when something
calls `SelectOption` directly. What it *does* check is that a top menu exists
and that the option is in that menu's `menuOptions`
(`Pug.Other:MenuManager:SelectOption:4`, `Pug.Other:MenuManager:SelectOption:7`)
— fail either and it returns in silence. Hover reaches it whenever hover moves
the selection onto a **menu option**, which is the ordinary case and the menu
selection sound you hear. What hover does not do is reach it a second time while
the pointer rests on the option it already selected.

**`SelectOptionIndex` never asks whether the option can be selected.** Its only
guards are `CanChangeIndex()` and "the index is already that"
(`Pug.Other:RadicalMenu:SelectOptionIndex:3`,
`Pug.Other:RadicalMenu:SelectOptionIndex:7`); it then sets `selectedIndex` and
calls `OnSelected()` on whatever sits there — inactive, invisible or
`GRAYED_OUT` alike. The directional methods do filter: `SelectIndexInDirection`
and the index walk in `SelectNextIndex`/`SelectPrevIndex` all ask
`IsSelectionEnabled()`. That asymmetry is a trap for any menu whose
`menuOptions` contains entries that are not always reachable: put something
unselectable at either end of the list, and the entry points that address the
list **by index** — `SelectOptionIndex(0)`, `SelectOptionIndex(menuOptions.Count
- 1)`, or your own "enter the list" override — will land on it. The game does it
  without your help: unless the mouse is in use or a remembered index still
  points at an active option, `Activate` opens on the first option that is
  active *or greyed out* (`Pug.Other:RadicalMenu:Activate:14-47`), and on a
  controller the first direction pressed with nothing selected goes to
`DefaultOptionIndex`, `0` unless overridden, in a menu with
`useUIElementsForNavigation`. From then on `GetSelectedMenuOption()` reports it
as the selection. An index-based menu simply walks on from there; one with
`useUIElementsForNavigation` asks *its* neighbour lists, and if those are empty
it is stuck until the pointer selects something, with nothing visibly selected
and no error anywhere. Keep unreachable entries out of `menuOptions`, or make
the index-based entry points walk to the first `IsSelectionEnabled()`.

`SelectOptionIndex` is otherwise the well-behaved half: it returns
`false` when the index is unchanged and plays nothing. CK's own directional
navigation pairs the two correctly — `if (SelectNextIndex()) …Sfx…` — so the
sound follows a real change. Copy that pairing rather than calling
`SelectOption`, which cannot express it.

**A click is a second, separate way out of a text field.** A `TextInputField` is
deactivated by any left click, on itself included, before the ray is cast
(`Pug.Other:UIMouse:UpdateMouseUIInput:96-98`). A `RadicalMenuOptionTextInput`
is deactivated by `TrySelectNewElement`, with a hardcoded `commit: false`, when
the click lands on anything else, empty space included: that line is gated on
its `interactDownThisFrame` argument, which the caller fills with
`WasButtonPressedDownThisFrame(UI_INTERACT)` (inside an active menu with
`Manager.input.IsMenuMouseInteractButtonDown()`) — a real press, never a hover.
Neither discards the text, though this passage said so until 2026-12-20 (the
chat's own field is the class that does):
`RadicalMenuOptionTextInput.Deactivate` ignores its argument, and for a
`TextInputField` it only decides whether `onInputFieldDone` fires
(`Pug.Other:TextInputField:Deactivate:6`). `dontDeactivateOnDeselect`, a field
of `TextInputField` alone, suppresses the hover path and has no effect on this
one.

### Subclassing a CK UI component

**Check whether the method is virtual before overriding it — CK is not
consistent about this.** `SlotUIBase`, `RadicalMenuOption`, `RadicalMenu` and
`ButtonUIElement` declare `protected virtual void Awake()`, so `override` is the
right keyword, and `UIelement.LateUpdate` is virtual too. `UIelement` itself has
no `Awake`, so a class deriving from it directly declares a plain one.

Some are not virtual. `TextInputField` declares a plain `protected void
Awake()`, and there a subclass cannot `override` at all: hide it with `private
new void Awake()` and call `base.Awake()` explicitly. Unity dispatches the
message once, to the most-derived method, so the base body runs only if you call
it — which is also how you correct state a base `Awake` writes.

Others are `private` — `Start` and `LateUpdate` of `RadicalMenu`, `Update` of
`RadicalOptionsMenu`. There is nothing to call: `base.LateUpdate()` does not
compile, and declaring the message yourself replaces the base body without a
word from the compiler. Use another message or a second component.

Grep the decompile for the specific class rather than assuming any of these
shapes. Applying the hiding idiom to a method CK declared virtual compiles
without a warning — `new` is what silences it — and forfeits the override CK
intended you to use.

**Mirror a virtual's signature exactly.** `UIelement.OnDeselected(bool
playEffect = true)`, `GetHoverStats(bool)` — a near-miss compiles as a *new*
method and the override silently never binds, or fails with `CS0115`. Grep the
decompile before writing the override.

**An overridden `UIelement.LateUpdate` should call `base.LateUpdate()`** — CK's
own `ButtonUIElement` calls it first. The base body clears the held-down flags,
`leftClickIsHeldDown` and its three siblings, in the first frame without a held
click (`Pug.Other:UIelement:LateUpdate:1-22`). Without it they stay set after
the first click until the object is disabled, and whatever reads them keeps
seeing a held click.

### Hit-testing without a collider

`Manager.ui.mouse.pointer.transform.position` is the cursor in UI world space.
Comparing its X/Y against a panel's world rect (`popupPanel.position ±
panel.size / 2`, for a centred pivot and world scale 1) is a collider-free hit
test, and the game's own `UIScrollWindow.IsMouseWithinScrollArea` does exactly
that (`Pug.Other:UIScrollWindow:IsMouseWithinScrollArea:3-8`). On a controller
the pointer sits where the game put it, not under a cursor.

**Do not use
`Manager.camera.uiCamera.ScreenToWorldPoint(Input.mousePosition)`**, which this
section recommended until 2026-12-20. It looks equivalent, but it maps the whole
window onto a 16:9 camera and knows nothing of the letterboxing and integer
scaling that `PugCamera.TransformMousePosition` takes out. So it drifts away
from the screen's centre in any window that is not 16:9, and with integer
scaling on in most others; Mod Settings Menu put its caret on the wrong
character that way.

One mechanic solves two problems with it: **click-outside-to-close** (a naive
"any mouse-down closes" also fires on clicks *inside* the popup) and [mouse-wheel ownership](#mouse-wheel-ownership).
Note the direction: reading the cursor in the UI's world is fine and useful; the
dead end that [prefabs and rendering](prefabs-and-rendering.md) warns about is the opposite projection,
world → HUD.

### A menu option's own collider is derived from its text

`RadicalMenuOption` builds its click target out of the rendered label, and it
does so in three places that have to be read together:

```csharp
protected UnityEngine.BoxCollider clickCollider;   // no [SerializeField]

protected virtual void InitClickCollider()         // from Awake
{
    if (labelText == null)
        labelText = gameObject.GetComponent<PugText>();
    if (clickCollider == null && (labelText != null || valueText != null))
    {
        clickCollider = gameObject.AddComponent<BoxCollider>();
        clickCollider.isTrigger = true;
    }
}

protected virtual void UpdateClickCollider()       // from Update, every frame
{
    // sizes from labelText/valueText dimensions, then:
    clickCollider.enabled = GetActiveStateInCurrentScene() == ACTIVE;
}
```

Three consequences for anything that is **not** a text row:

- **The field cannot be authored in a prefab.** It is `protected` with no
  `[SerializeField]`, so Unity does not serialize it — a `BoxCollider` added in
  the Editor is a component the option never looks at. The reference exists only
  at runtime. `UIMouse` does find such a collider, though, which is what the
  last paragraph here rests on.
- **An icon-only option gets no collider from the code**, because
  `InitClickCollider` creates one only when a text is present. Without one in
  its prefab it renders fine and is dead to the mouse. The simplest remedy is a
  `BoxCollider` on the option's own GameObject, on layer 5, and no override at
  all; vanilla's delete buttons (`SaveSlotDeleteOption`,
  `WorldSlotDeleteOption`) work that way. Nothing then switches it off while the
  option is greyed out. Where the size or the state has to follow at runtime,
  create it in an `InitClickCollider` override instead.
- **`base.UpdateClickCollider` then dereferences null.** With `labelText` null
  the branch reaches for `valueText`, so with both null it throws — unreachable
  as long as the field stays null in that case, which an `InitClickCollider`
  override that fills it has just changed. Override it too, do **not** call
  `base`, size from whatever the option actually draws, and set
  `clickCollider.enabled` yourself (that assignment lives in the base body you
  are skipping).

Vanilla's larger graphical options — `SaveSlotPlayOption`,
`WorldSlotPlayOption`, `WorldSlotFromModOption` and `WorldSlotNewWorldOption`
among them — take the prefab route as well: they override **both** methods with
empty bodies and carry a fixed-size collider, which the same `UIMouse` ray hits.

## Mounting a standalone window

There are two established routes. Pick A unless you need something it cannot
express.

### Route A — CoreLib's `UserInterfaceModule`

Load the submodule in `EarlyInit`, register the prefab when the mod's assets are
available, open it on demand:

```csharp
// IMod.EarlyInit
CoreLibMod.LoadSubmodule(typeof(UserInterfaceModule));

// IMod.ModObjectLoaded
UserInterfaceModule.RegisterModUI(go);

// wherever you want it shown
UserInterfaceModule.OpenModUI("MyMod:UIName");
```

The prefab it expects: a `ModUIAuthoring` component on the root GameObject and
your `IModUI` component on that **same** root GameObject. `RegisterModUI` does
`GetComponent<ModUIAuthoring>()` and **returns without a word** when it is
missing. A missing `IModUI` is worse: the `UIManager.Init` postfix instantiates
the prefab, takes the `IModUI` off the instantiated root and registers what it
got, `null` included. `OpenModUI` then does nothing, and CoreLib's hide postfix
throws every time an inventory closes, before it has cleared anything, for every
mod's window (read from CoreLib 5.0.1's source).

What `IModUI.Root` points at is a convention, not a check. It is a `GameObject`
property *you* supply, and CoreLib never inspects its name — the string `"root"`
never appears in code its `UserInterface` module executes, only once, in an XML
doc comment on `IModUI.Root` itself. Item Checklist, the one mod of this family
that registers a window this way, points it at a child GameObject named `root`
holding all the actual UI elements, and the next trap is why that split is worth
keeping. It is not required: StoragePlus returns its own `gameObject`.

What you get for free: the window is mounted under
`UIManager.chestInventoryUI.transform.parent`; it hides automatically when
vanilla runs `TryHideAllInventoryAndCraftingUI` (`HideAllInventoryAndCraftingUI`
before 1.3); and cursor, input capture, pause behaviour and mouse mode all
arrive through a postfix on `isAnyInventoryShowing`, meaning vanilla's own logic
does the work.

**Trap: that auto-hide disqualifies route A for an always-on HUD.**
`RegisterModUI` is meant for **modal** UI, and hiding with the inventories is
the opposite of what a permanent HUD needs. An always-on element is instead
instantiated by the mod itself under
`Manager.ui.chestInventoryUI.transform.parent`; the layer and visibility rules
for that are in [prefabs and rendering](prefabs-and-rendering.md).

**Trap: the `root` child is the visibility carrier; the parent stays active
forever.** CoreLib never changes the active state of the GameObject carrying
your `IModUI` component: it instantiates the prefab once in its `UIManager.Init`
postfix, sets its local position to `ModUIAuthoring.initialInterfacePosition` —
`(0, 0, 10)` by default, so a position authored on the prefab root is lost — and
leaves it at that. Visibility is entirely your own code's job: `ShowUI()` and
`HideUI()` are `IModUI` methods *you* implement, and they enable and disable
`Root`, the **child**. CoreLib only calls them, `ShowUI()` from `OpenModUI` and
`HideUI()` on every registered window, open or not, from its hide postfix. So
any guard meaning "only while the window is open" has to test `root.activeSelf`
(or the interface's own `IsVisible()`, which returns `Root.activeInHierarchy`).
With `Root` as a child, `gameObject.activeSelf` is always true, never gates
anything, and the guarded code — usually a per-frame path — keeps running while
the window is hidden.

**Trap: `OpenModUI` has no toggle, and a bare `HideUI()` freezes the player.**
One key to open and close means toggling yourself, and the close must not be a
direct `HideUI()`. CoreLib's postfix on `TryHideAllInventoryAndCraftingUI` does
two things: it calls `IModUI.HideUI()` on every registered mod UI **and** clears
`UserInterfaceModule.currentInterface` (via `ClearModUIData`). Clearing that
field is what releases the player from menu state, so a bare `HideUI()` leaves
`currentInterface` dangling and **movement stays blocked** — a symptom that
reads as a completely unrelated bug. Close through

```csharp
Manager.ui.TryHideAllInventoryAndCraftingUI(forceClose: false);   // HideAll… before 1.3
```

mirroring `PlayerController.CloseAnyOpenInventory`. It returns `false`, and
leaves vanilla's own windows open, when it only ended the mouse's quick-trash or
locking mode (`Pug.Other:UIManager:TryHideAllInventoryAndCraftingUI:15-18`);
CoreLib's postfix ignores the result and closes yours either way. For the
open-vs-closed decision itself, read *real* visibility
(`Instance.Root.activeSelf`) rather than CoreLib's `currentInterface`. A mod can
read that too, through the public
`UserInterfaceModule.GetCurrentInterface<T>()`, but it goes stale: a bare
`HideUI()` leaves it set.

**CoreLib forces `isAnyInventoryShowing` true for mod UIs — and only that
getter.** The per-UI getters (`Manager.ui.isPlayerInventoryShowing` and
friends) are **not** patched. Two consequences that pull in opposite directions:

- The game now treats your window as an inventory. The keyboard-shortcuts
  panel's **S** toggle key goes live over your window and the HUD's
  inventory-context elements stay up — see [suppressing the gameplay UI](#suppressing-the-gameplay-ui-while-a-modal-window-is-open).
- To distinguish "a vanilla menu is open" from "my own window is open" you must
  read a per-UI getter. The aggregate cannot tell them apart, and gating on it
  makes your own window block itself.

**Trap: `ModUIManager` does not exist.** CoreLib's own README for 3.x shows
`ModUIManager.OpenModUI(...)`. The real type is `UserInterfaceModule`. Read
CoreLib's source, not its docs.

**Trap: check which CoreLib build is installed, not which version a label
names.** mod.io once displayed "4.0.4" while hosting the 4.0.3 build. (Until
2026-12-20 this passage also blamed that for a difference in how texts return to
the pool. The 4.0.3 commit and the 4.0.4 tag differ in the command module and
the version strings only.)

### Route B — hand-mounted with Harmony

Instantiate your prefab yourself and choose the parent. A standalone window goes
under the UI camera, `API.Rendering.UICamera.transform`: `moorowl`'s
`ItemBrowser` mounts its window there from a postfix on
`PlayerController.OnSpawn`. An **in-place extension** of an existing screen
attaches under a specific vanilla path, from a postfix on that screen's `Awake`,
as Map Markers+ does on `MapUI`:

```csharp
Manager.ui.mapUI.transform.Find("container/largeMapBorder")
```

The cost of a standalone window is its Harmony patches for cursor, pause, input,
mouse mode, hotbar and shortcut suppression — ItemBrowser carries thirteen —
plus the maintenance of those patches across game updates. One of the thirteen
is the same postfix on `isAnyInventoryShowing` that route A rests on, so start
with that one and see what is still missing. ItemBrowser is the complete worked
template for such a window — read it for the *pattern*, but see [the warning about reference mods](reverse-engineering.md#every-installed-mod-is-readable-source)
before lifting an identifier out of it: several of its most API-looking types
are its own, not the game's.

### Suppressing the gameplay UI while a modal window is open

Four separate things stay up behind a modal mod window, and each defeats the
naive attempt in its own way:

| What | The call that works |
|---|---|
| The gameplay HUD | `Manager.ui.TemporarilyDisableGameplayUI()` / `EnableTemporarilyDisabledGameplayUI()`, plus the cursor fix below |
| The keyboard-shortcuts panel (`ShortCutsWindow`) | a patch on its `LateUpdate` calling its public `HideUI()` every frame |
| Button hints (`InGameButtonHintsUI`) | a patch on its `LateUpdate` switching its public `container` off: a postfix, or a prefix that returns `false` |
| ESC opening the pause menu | a **postfix** on `MenuManager.IsPauseDisabled` forcing `__result = true` |

**The first row hides your own cursor too.** `UIMouse.LateUpdate` scales the
cursor sprite by the same multiplier whenever no *vanilla* menu is open
(`Pug.Other:UIMouse:LateUpdate:30-35`), and a mod window is none. In a postfix
on `UIMouse.LateUpdate`, while your window is open, set
`Manager.ui.mouse.pointerSR.transform.localScale` back to
`Mathf.Round(currentCursorScaleValue)` in x and y. Item Checklist does this with
a fixed `1`, which ignores a player's larger cursor. A `SlotUIBase` inside your
window takes the multiplier as well (`Pug.Other:SlotUIBase:LateUpdate:9`). And
it is one global switch: closing a vanilla menu over your window turns the HUD
back on.

**Never use `Manager.prefs.hideInGameUI` for the HUD.** It is the player's own
hide-UI toggle: you would overwrite their choice for the session and mark the
prefs file for writing. (The game resets the value at every start, so nothing
lasting is lost.) The `TemporarilyDisableGameplayUI` pair instead flips a
private *runtime* scale-multiplier field; it is CK's own mechanism for opening
any menu but a popup, and some fifty places scale themselves by it.

The shortcuts panel needs the per-frame patch even though
`InventoryShortCutsButton.ShortcutsCanBeToggled()` **does** gate the S keybind
itself: `if (InventoryShortCutsButton.ShortcutsCanBeToggled() &&
!Manager.input.textInputWasActiveThisFrame && …TOGGLE_SHORTCUTS_WINDOW)`. The
gate is not what reopens the panel — `ShortcutsCanBeToggled()` itself reads
`isAnyInventoryShowing`, and CoreLib forcing that getter true is what makes the
predicate pass. The patch does bind: `ShortCutsWindow.LateUpdate` is a
`protected override` declared on the type. `HideUI()` switches off the object
that also holds the player's own choice, so a panel they had open stays closed
afterwards. `InGameButtonHintsUI` needs its patch for a different reason: the
first thing its `LateUpdate` does is `container.SetActive(showKeyHints)`, every
frame, which overwrites a one-shot hide and a prefix that lets the body run
alike.

`IsPauseDisabled` is **not** a flag you can set. It is a private method
computing an expression over `preventPausing`, scene state, the map,
`isAnyInventoryShowing` and two frame latches, so the patch has to name it as a
string — `[HarmonyPatch(typeof(MenuManager), "IsPauseDisabled")]`; the usual
`nameof` form does not reach a private member. The public
`MenuManager.PreventPausing(bool)`, which writes the `preventPausing` field that
expression reads, is the blunter alternative: it is one shared flag, and the
scene loader sets and clears it around every scene change.

The list applies to any modal mod window. On route A the shortcuts panel and the
inventory-context HUD are up because CoreLib forces `isAnyInventoryShowing`
true, and the same getter already blocks the pause menu while the window is
open; Item Checklist patches `IsPauseDisabled` anyway, for a window opened and
closed before `UIManager` has latched the state.

### The first `SetActive(true)` costs more than later ones

The first activation of a prefab instance created from your own AssetBundle
takes longer than every later one. How much longer is a property of the prefab,
the machine and the build, so measure your own. Mod Settings Menu's screen once
took **1039 ms**, about 98 % of it in the `OnEnable` cascade. On 1.3.1.3 on
2026-12-20 the frame of the same mod's first open took 359 ms against 178 to 206
ms for later ones, rows and all test fixtures included, and the full second
could not be reproduced. First-time asset loading and shader variants are the
obvious suspects; what Unity actually does there was never established.

In the older round the cost was **instance-specific, not global**: opening a
vanilla menu that uses the same font beforehand did not warm it, and
pre-instantiating did not help either — `Instantiate` itself was ~1.3 ms. What
worked was a `SetActive(true)` immediately followed by `SetActive(false)` **in
the same frame** at load time: the cost is paid synchronously inside
`SetActive(true)`, so nothing flashes on screen, and the first real open after
that took 15.7 ms. But the cost only moves. It is then paid at every start of
the game, opened or not — about 230 ms in the 1.3.1.3 round, which is why Mod
Settings Menu's development branch dropped it.

### Sprites and pixel alignment

UI sprites are authored at **pixels-per-unit 16**, so a position belongs on a
**1/16 grid**. The layout components and `UIScrollWindow` round to it; nothing
rounds a position your own code sets. CoreLib's `PixelSnap` component rounds a
transform while you edit in Unity, and in the game it destroys itself in
`Awake`. Read the [on-grid distortion trap](prefabs-and-rendering.md) before you round anything yourself,
because a position on the grid is exactly what produces it. The import settings
that decide whether your PNG even arrives as a `Sprite` rather than a
`Texture2D` are covered in [prefabs and rendering](prefabs-and-rendering.md).

### Reuse the vanilla window art

You almost never need to draw a background. CK's crafting UI ships finished
nine-slice backgrounds, retrievable at runtime:

```csharp
background.sprite = Manager.ui
    .GetCraftingUITheme(UIManager.CraftingUIThemeType.Wood)
    .background;
```

`UIManager.CraftingUIThemeType` has five members — `Wood`, `Stone`, `Merchant`,
`UpgradeForge`, `DangerousUsage`
(`Pug.Other:CraftingUIThemeType:DangerousUsage:1`) — and that is the whole set;
all five are configured on 1.3.1.3. `GetCraftingUITheme` walks
`craftingUIThemes` for a match, and for a theme that was never configured it
logs *"Missing crafting ui theme setup for …"* and returns `null`. `Wood`
returns the sprite `crafting_ui_hand_0` and `Stone` `crafting_ui_hand_11`; the
other three come from sheets of their own. The call is sandbox-clean, and the
theme sprite **overrides whatever sprite you assigned in the Editor**, so the
Editor assignment is only a design-time preview.

## Item slots, icons and tooltips

### The vanilla tooltip is selection-driven, not entity-driven

`UIMouse.LateUpdate` passes `Manager.ui.currentSelectedUIElement` to
`UIMouse.UpdateHoverText` (`Pug.Other:UIMouse:LateUpdate:10`), which asks that
element for everything it shows: `GetHoverTitle()`, `GetHoverDescription()`,
`GetHoverStats(bool)` and `GetContainedObject()` for the content, and a dozen
more virtuals for materials, level, durability, width and alignment. **The item
shown needs no live ECS entity.** (The stock stat lines do read the local
player's, where an effect depends on the player.) To show the vanilla tooltip
for an arbitrary catalog item, return a `ContainedObjectsBuffer { objectData =
new ObjectDataCD { objectID = objectID, variation = variation, amount = 1,
variationUpdateCount = 0 }, auxDataIndex = 0 }` from `GetContainedObject()` and
override the other three as well: a plain `UIelement` returns `null` from them
whatever the buffer holds, and only `SlotUIBase` derives them from it. Spawning
an entity, or porting your element onto the slot grid, is the expensive wrong
answer.

**Where the tooltip goes is the element's choice.** `GetHoverWindowAlignment()`
returns `BOTTOM_RIGHT_OF_SCREEN` by default, for a filled item slot too, and
that is a fixed place; `BOTTOM_RIGHT_OF_CURSOR` and `TOP_LEFT_OF_CURSOR` attach
it to the pointer (`Pug.Other:UIMouse:UpdateHoverText:685-697`). The element's
own position enters none of the three, except that a controller puts the pointer
on the selected element. This section called the tooltip cursor-anchored until
2026-12-20, and concluded that an off-screen proxy element works. The element
has to stay *selected*, though, and the raycast deselects whatever has no
collider under the pointer. So override the virtuals on the element the pointer
is over, and let that one ask a helper.

**Stat lines need a `SlotUIBase` instance, and that is the helper.**
`SlotUIBase.GetHoverStats(ContainedObjectsBuffer, bool, bool)`
(`Pug.Other:SlotUIBase:GetHoverStats(ContainedObjectsBuffer, …):1`) is an
**instance** method. A bare `new GameObject().AddComponent<MySlot>()` throws an
NRE inside `SlotUIBase.Awake` on `animator.enabled`; giving the subclass an
empty `Awake` body (see [subclassing a CK UI component](#subclassing-a-ck-ui-component)) fixes it. Override
`GetSlotObject()` to return your buffer, and the inherited title, description
and stats all work without any of the serialized slot fields — verified by
spike: a coin gave title and description and correctly no stats, a Copper Sword
gave `statLines = 2`. `base.world` needs no set-up, since it is always the
client world (`Pug.Other:UIelement:world:1`), but the stats do read it, so this
works only with a world loaded. The helper needs no prefab instantiation at all.

### Icons are not scaled to fit — the slot is sized around them

`Sprite.bounds.size` and `Sprite.rect` always report the **full sprite rect**,
never the tight visible bounding box. Any "fit to visible content" scale
computed from `bounds` therefore shrinks a padded 40×40 icon to a dot. CK's own
inventory slots do not scale at all: slot background and rarity border are
**1.25 u** (20 px at PPU 16), and the icon renders inside at native scale.
(`ItemBrowser`'s `ApplyObjectIconTransform` *does* apply a scale-to-fit; that
half of it is a dead end for padded sprites.)

Position the icon with

```csharp
icon.transform.localPosition = objectInfo.iconOffset;
```

**`iconOffset` is slot-relative**, so the icon transform must be a **child of
the slot**. As a sibling, the assignment discards the slot position and snaps
the icon to the row origin.

## The sign window reads the visibility state once

The window a text sign opens is `SignTextUI` (`Pug.Other:SignTextUI:1`, reachable as
`Manager.ui.signUI`). It edits whatever `WorldLabel` is the local player's
`activeWorldLabel`, and its two halves refresh differently:

- **The text is live.** `LateUpdate` re-reads the label's text every frame while
  the window shows — except while the input field is being typed in, while a
  profanity check is pending, and for a second after the player's own edit — and
  shows new text once the platform's text filter has returned.
- **The visibility toggle is not.** `ShowUI` reads `GetState()` once, when the
  window opens (`Pug.Other:SignTextUI:ShowUI:7`), and sets the toggle from it.
  Nothing in the window reads the state again while it stays open; the text over
  the sign itself follows it every frame.

Setting the toggle and sending the state are separate calls.
`SignStateToggle.SetState(int)` (`Pug.Other:SignStateToggle:SetState:1`) sets
`stateIndex` and swaps the icons, and sends nothing. The RPC comes from
`SignTextUI.SetVisibilityState()`, which sends `SetWorldLabelVisibility` with
the toggle's current `stateIndex` (`Pug.Other:SignTextUI:SetVisibilityState:6`).

A mod that changes a label's state while the window may be open on it —
`signUI.isShowing` and `activeWorldLabel` being that object — therefore has to
set the toggle itself, with `SetState`: calling `SetVisibilityState` would send
the RPC a second time. And it has to do so **after the new state has arrived on
the client**. The RPC goes to the server and the state (`ObjectDataCD.amount`,
see [database and baking](database-and-baking.md#trap-objectdatacdamount-is-not-a-stack-size-everywhere)) comes back by replication, so a window opened between
the send and the answer reads the old state in `ShowUI` and keeps showing it.
Observed on 1.3.0.4: setting the toggle at send time was not enough; watching
`GetState()` until it equals the sent value, then setting the toggle of a window
still open on that object, was. A toggle whose `stateIndex` already differs from
what the window opened with has been changed by the player, and a mod that wants
to respect that choice leaves it alone — that case was reviewed in code, not
observed.

The chest window's label row does the same: `ChestInventoryUI.ShowContainerUI`
reads the state once (`Pug.Other:ChestInventoryUI:ShowContainerUI:7`) — from the
decompile only, not observed.

## Adding an entry to the options menu

There is **no API for this** — not in the SDK, not in CoreLib. You clone
vanilla's own menu objects with Harmony. Three classes matter:

| Class | Role |
|---|---|
| `RadicalMenu` | a menu screen; `Awake()` auto-discovers its rows |
| `RadicalOptionsMenu` | the options screen and its settings sub-screens, scrollable |
| `RadicalMenuOption` | one row; subclass it for your own widgets |

`RadicalMenu.Awake()` (`Pug.Other:RadicalMenu:Awake:1`) collects rows with
`GetComponentsInChildren(includeInactive, menuOptions)`, so any
`RadicalMenuOption` sitting under the menu at `Awake` time is registered
automatically. That single fact dictates *when* you must inject. Note that this
**overwrites** whatever the prefab serialized into `menuOptions`, and that it
takes inactive children too — a template you keep switched off is collected like
a live row, and `Activate` then switches it **on** (see [`INACTIVE` and the phantom row](#inactive-and-the-phantom-row)).

**Collection and routing are two different mechanisms; do not reason from one to
the other.** `menuOptions` decides what gets positioned and what an index can
reach; `isMenuOption` decides who receives selection. A control that overrides
`isMenuOption => false` is still collected here, so it is still subject to the
auto-layout pass — which is the usual reason such a button ends up stacked
somewhere unexpected (see [§ auto-positioning](#a-radicalmenu-positions-its-own-options--switch-that-off)). Note the call uses the list
overload, so grepping for `GetComponentsInChildren<RadicalMenuOption>` finds
nothing: the type appears only in the parameter.

**A row already has a second text field.** `RadicalMenuOption`
(`Pug.Other:RadicalMenuOption:1`) declares `labelText`
(`Pug.Other:RadicalMenuOption:labelText:1`) **and** `public PugText valueText`
(`Pug.Other:RadicalMenuOption:valueText:1`) — the latter is what CK uses for the
right-aligned value of a toggle row. Where it is wired, a value or badge suffix
costs no prefab, no new GameObject and no layout, only a string. Whether it is
wired on a *particular* row is a per-row question: check the extracted prefab
before building on it.

**Do not persist through `PrefsManager` / `PrefsData`.** `PrefsData` is a fixed
`[Serializable]` class of hardcoded vanilla fields with no slot for mods;
anything you write there changes one of the player's own settings. Keep your own
file — see [storing configuration and state](persistence.md).

### The three patches

```text
1. MenuManager.Init          PREFIX   add your entry to the options menu PREFAB
2. MenuManager.Init          POSTFIX  instantiate your own menu screen
3. RadicalMenu.TypeToMenu    PREFIX   resolve your invented menu id to it
```

**Patch 1** clones the vanilla "Go to UI settings" row — a
`RadicalOptionsMenuOption_PushMenu` — out of `MenuManager.optionsMenuPrefab`, and
repoints its `menuToPush` at an id of your own.

**Patch 2** instantiates your own menu screen from your AssetBundle —
`Object.Instantiate(prefab, Manager.camera.uiCamera.transform)`, then
`SetActive(false)`. Mod Settings Menu does it this way, for its settings screen
and, in its development version, for the list screen behind it, rather than
cloning a vanilla menu as HealthBars does. `MenuManager.Init` itself does
`optionsMenu = InstantiateMenu<RadicalMenu>(optionsMenuPrefab)`;
`optionsMenuPrefab` is a public `GameObject` field and `optionsMenu` a public
property with a private setter.

**Patch 3** is the mechanism that makes an invented id work. `MenuType` is a
normal enum, so you cast an integer far outside its range and intercept the
lookup:

```csharp
static bool Prefix(RadicalMenu.MenuType type, ref RadicalMenu __result)
{
    if ((int)type != MyMenuId) return true;   // run the original
    __result = _myMenu;
    return false;
}
```

Pick an id no other mod uses. `1493` (General Mod Config Menu), `19901`
(HealthBars) and `29314`/`29315` (Mod Settings Menu and, in its development
version, its list screen) are known to be taken.

**Trap: patch the prefab, not the live menu.** Adding your row to the already
instantiated `Manager.menu.optionsMenu` in a postfix is too late for the
automatic collection — `RadicalMenu.Awake` has run, your row is not in
`menuOptions`, and it renders as a visible entry with no highlight that no arrow
key reaches. Inject into the *prefab* from the `Init` prefix instead (cloning the row [parentless](#traps-when-cloning-menu-objects)),
or register the live row yourself with `SetParentMenu(menu)` and an entry in
`menu.menuOptions`, at the index it has on screen. NameChests does that on the
UI options screen, with `Add`, because its rows are the last ones there.

### Traps when cloning menu objects

**`Object.Instantiate(gameObject, parent)` cannot clone into a prefab.** When
`parent` belongs to a prefab asset, as in the `optionsMenuPrefab` an `Init`
prefix works on, Unity refuses it, logs `Cannot instantiate objects with a
parent which is persistent. New object will be created without a parent.`, and
puts the clone at the root of the scene. The prefab never gets the row. Measured
2026-12-20 on 1.3.1.3-35bc with a side-loaded probe in a `MenuManager.Init`
prefix. That is the call with which Mod Settings Menu once met a
NullReferenceException. Until 2026-12-20 this passage blamed the overload for
waking the clone before its `PugText` existed. Where the exception itself came
from was not reproduced: the probe destroyed its clone at once. Into an open
live menu the overload does what it says: the same probe got an active clone of
an options row back, with nothing logged during the call; it destroyed that one
in the same frame too, and such a row is not registered with the menu ([above](#adding-an-entry-to-the-options-menu)).
The game clones whole menus with it as well
(`Pug.Other:MenuManager:InstantiateMenu:3`). For a prefab, clone **parentless**
and reparent afterwards:

```csharp
var clone = Object.Instantiate(originalTransform);   // no parent argument
clone.SetParent(targetParent, worldPositionStays: false);
```

When the target is a live menu rather than a prefab, call `SetParentMenu(menu)`
on the row as well: its `Awake` ran before it had a parent, so it never found
its menu.

**On a prefab, use `PugText.SetText`, never `PugText.Render`.** This is the "red
twin". `Render` *builds glyph `SpriteRenderer`s*. Called on the shared
`optionsMenuPrefab` — a prefab asset, `gameObject.scene.IsValid() == false` —
those glyphs are baked into the asset. `MenuManager.InstantiateMenu` then clones
them into the live menu as **orphans**: they are not in the clone's `pt.glyphs`
list, so `PugText.Clear` and every re-render ignore them. They persist forever,
frozen at the language and colour they were rendered with — and because a row
inside a prefab asset is active in no hierarchy, `PugTextEffectMenuOption` takes
it for unselectable and colours it dark red, `UNSELECTABLE_TEXT_COLOR`. While
the mod was unlocalised the frozen glyphs overlapped the fresh render perfectly
and nobody noticed; the moment the live entry rendered a *different* language,
the frozen English copy showed up as a dark red duplicate.

`SetText` only assigns `textString` and creates zero glyphs, leaving the prefab
row an unrendered template. **Every vanilla options row is an unrendered
template with `glyphs.Count == 0` — match them.** Diagnostic note: orphaned
glyphs belong to no live `PugText`, so `FindObjectsByType<PugText>` and
`pt.glyphs.Count` cannot see them. Look at the screen, or for `SpriteRenderer`s
under the row that its `glyphs` list does not name.

**Do not fight the colour.** A menu row's label colour is owned by
`PugTextEffectMenuOption`, which exposes public statics:

| Static | Value |
|---|---|
| `UNSELECTED_TEXT_COLOR` | `(0.5, 0.5, 0.5, 0.725)` |
| `SELECTED_TEXT_COLOR` | `(0.647, 0.792, 0.855, 1)` |
| `SELECTED_VALUE_COLOR` | `(0, 0.502, 1, 1)`, for an effect with `isValueText` set |
| `UNSELECTABLE_TEXT_COLOR` | `#6C2C2F` |

Set your row's resting colour to the `UNSELECTED_TEXT_COLOR` constant (reading
the static is sandbox-legal) and let the effect drive hover.

**Selection reaches an option through `RadicalMenuOption.OnSelected`**
(`Pug.Other:RadicalMenuOption:OnSelected:1`): it fires the element-selected
event, then its `selectionListeners`, then walks `menuOptionEffects`
(`Pug.Other:RadicalMenuOption:OnSelected:8-15`) and calls each effect's own
`OnSelected`, which first stops that effect's deselection wind-down timers
(`Pug.Other:PugTextEffectMenuOption:OnSelected:3-4`; `OnDeselected` is what
starts them, `Pug.Other:PugTextEffectMenuOption:OnDeselected:3-4`) and then
recolours its `PugText` and any `SpriteRenderer`s wired beside it
(`Pug.Other:PugTextEffectMenuOption:OnSelected:5-9`). Note that the recolour
dereferences the text without a guard, so an effect on a component with no
`PugText` throws rather than skipping — and its base class `PugTextEffect`
carries `[RequireComponent(typeof(PugText))]` (`Pug.Other:PugTextEffect:1`).
Hand-edited prefab YAML — which this family does routinely — is one way to reach
it regardless.

**The effect is wired by GameObject, not by `labelText`.** `PugTextEffect.Awake`
binds `_text = GetComponent<PugText>()` (`Pug.Other:PugTextEffect:Awake:3`) —
the text on its *own* GameObject — and `RadicalMenuOption.Awake` collects the
effects with `GetComponentsInChildren<PugTextEffectMenuOption>(includeInactive:
true)` (`Pug.Other:RadicalMenuOption:Awake:4`). Where the option's `labelText` /
`valueText` fields point therefore has no bearing on what is tinted: any text
under the row that carries an effect component is driven, and one that does not
carry it is not, however the fields are wired. The natural assumption — that
`labelText` is the field the effect follows — is wrong in both directions, and
it matters when you build a custom row that keeps its caption somewhere other
than `labelText`. (Those fields do decide something else: whether
`InitClickCollider` builds a click collider at all — see [the text-row section](#a-text-row-in-a-menu-radicalmenuoptiontextinput).)

**The prefab's filename drives the root GameObject's name.** Unity's
`PrefabImporter` syncs the root `m_Name` to the file name on import, so editing
`m_Name` in the YAML is reverted at build time. Rename the *file* (and its
`.meta`, which preserves the GUID). This matters because a prefab named
identically to a vanilla one produces two indistinguishable `Foo(Clone)` objects
under `uiCamera`.

**Auto-layout exists — use it.** `LinearLayoutUIComponent` is CK's stacker,
vertical unless `horizontal` is set: `RenderUIComponent(true)` plus
`GetUIComponentRenderHeight()` replaces hand-rolled box positioning. (With
`renderFrameLate` set the render is queued, and the height is the old one until
it has run.) A scrollable own menu is `: RadicalMenu, IScrollable` with a
`UIScrollWindow` alongside.

**But build and render are two steps, in that order around
`base.Activate()`.** `LinearLayout` skips children that sit in an inactive
hierarchy and computes their heights as `0`. So an own menu screen builds its
structure **before** `base.Activate()` and renders the layouts **after** it,
innermost first. Do it in one pass and every box collapses to zero height.

**Its three spacing fields are in PIXELS, including the two `float` ones.**
`gapBetweenItems` (`int`), `paddingStart` and `paddingEnd` (both `float`) are each
multiplied by `0.0625f` — one sixteenth, the units-per-pixel of CK's UI — before
they reach a position. A `float` field invites reading it as world units, which
would be sixteen times too much.

**A layout sees its direct children only, and only those that are UI
components.** `LinearLayoutUIComponent` spaces what
`GetDirectUIComponentChildren` hands it
(`Pug.Other:LinearLayoutUIComponent:SpaceUIComponentChildren:3`): every active
child that has a `UIComponentMonoBehaviour` on its own GameObject
(`Pug.Other:UIComponentMonoBehaviour:GetDirectUIComponentChildren:7-10`). A
plain GameObject between the layout and a text — a holder made with `new
GameObject()` — takes the text out of the layout: it is neither placed nor
measured, and sits wherever its holder sits. A holder that is meant to take part
needs a UI component of its own: a `WrapperUIComponent`, which reports its fixed
`renderWidthPixels` × `renderHeightPixels`; an
`InheritPlacementFromUIComponent`, which reports the size of the component it
references, such as the text it holds
(`Pug.Other:InheritPlacementFromUIComponent:GetUIComponentRenderWidth:1-8`), and
counts as depending on its children
(`Pug.Other:InheritPlacementFromUIComponent:IsUIComponentRenderingDependentOnChildren:1-4`),
so a resize keeps travelling through it; or a nested `LinearLayoutUIComponent`,
which measures what it holds. Switching content off re-flows nothing by itself
under any of them: `OnDisable` leaves a plain dirty mark, which nothing polls
(`Pug.Other:UIComponentMonoBehaviour:OnDisable:3`). Call
`MarkUIComponentAsDirty(render: true)` on the layout afterwards, and switch off
the holder rather than the text in it, because a hidden text still reports its
old size. Switching a text back *on* does travel where `freeResourcesOnDisable`
is set, since it then renders itself. Read from the source.

**A resize travels upwards over the same chain and stops at the same gap.** A
`PugText` that renders calls `MarkUIComponentAsDirty(render: true)`
(`Pug.Other:PugText:OnProfanityChecked:36`), which passes the mark from parent
to parent for as long as each is a component whose rendering depends on its
children — a `LinearLayoutUIComponent`, a `ScrollableUIComponent` or an
`InheritPlacementFromUIComponent`, but not a `WrapperUIComponent` — and
re-renders the last one it reaches
(`Pug.Other:UIComponentMonoBehaviour:MarkUIComponentAsDirty:11-17`). A text set
to an *empty* string marks its parents before it resets its own size
(`Pug.Other:PugText:Render(bool, …):29-34`), so the layout keeps the old gap
until something renders it again. Under a plain GameObject the mark ends at the
text itself, so no layout re-flows when that text changes size, and an overlay
hung under a plain GameObject inside a menu re-flows none of the menu's UI
components either.

The menu's own option layout is a separate mechanism that holders do not stop:
`RadicalMenu.Awake` collects every `RadicalMenuOption` below it, inactive ones
included (`Pug.Other:RadicalMenu:Awake:3`), and `Activate` repositions them
through `UpdatePosition` while `autoPositioning` is on
(`Pug.Other:RadicalMenu:Activate:48-51`). So a menu option inside an overlay
that exists when the menu wakes is positioned with the menu's options, holder or
not, and moves within its overlay. Naming the menu's real rows in
`autoPositioningOverride` keeps it out of that
(`Pug.Other:RadicalMenu:GetAllCurrentlyActiveMenuOptions:4`).

A component stranded under a plain holder is not forgotten entirely: a
`RadicalMenu` with `shouldRenderDescendants` renders every active component
below it whose parent carries none, through `RenderUIComponentOrphans`
(`Pug.Other:UIComponentMonoBehaviour:GetAllUIComponentChildren:4`,
`Pug.Other:UIComponentMonoBehaviour:RenderUIComponentOrphans:5`), when it starts
and whenever it is re-enabled (`Pug.Other:RadicalMenu:Start:3-6`,
`Pug.Other:RadicalMenu:OnEnable:4-8`). All of this is read from the source, not
seen in game.

**Since 1.3 a vertical layout places its children's `x` too, from pivots.** In
1.2.1.5 a vertical `LinearLayoutUIComponent` wrote each child's `y` and left the
`x` authored in the prefab alone. The exception was a `reversed` layout, which
zeroed it, because `UIManager.PositionElementAbove` tests its `setXToZero` flag
the wrong way round. The 1.3 rewrite writes `x` for every active child. The
cross-axis start comes from `LinearLayoutUIComponent`'s new `pivotPosition`
field: `…Left` puts it at `0`, `…Center` at minus half the widest child,
`…Right` at minus the widest child. Each child is then shifted by its own
`GetUIComponentPivotPosition()`. A `…Center` child moves right by half its width
and a `…Right` child by all of it. A `Middle…` child moves down by half its
height and a `Bottom…` child by all of it. A child with `centerInParent` is
re-placed afterwards on the cross axis, which in 1.2.1.5 happened in horizontal
layouts only. Positions are rounded to 1/16. The vertical half of the same field
places the whole stack: `Top…` hangs it below the layout's origin, `Middle…`
centres it on the origin, `Bottom…` stands it on the origin
(`Pug.Other:LinearLayoutUIComponent:SpaceUIComponentChildren:59-75`).

So an `x` offset kept on a layout child in the prefab is silently overwritten.
A prefab without the new field gets `TopLeft` and every child starts at `x = 0`,
the layout's own origin. In both prefabs this was found in, that origin was a
centre. A settings box's headings moved from its left edge to its middle, and a
list editor's rows, authored ten units left of the screen's centre, started on
it, which put the buttons at their right end past the edge of the view.
Changes that arrived with it:

- **`PivotPosition` grew from `{ TopLeft, MiddleLeft }` to nine members**, in
  row-major order (`TopLeft, TopCenter, TopRight, MiddleLeft, …, BottomRight`).
  Unity stores an enum as its number, so a serialized `pivot: 1` that meant
  `MiddleLeft` now means `TopCenter`, and no warning says so. `MiddleLeft` is `3`
  now. Re-check every serialized `pivot` and `pivotPosition` a pre-1.3 prefab
  carries; the row templates of both prefabs above had `pivot: 1`.
- **`reversed` is gone.** Such a layout grew upwards from its origin, last child
  lowest; in 1.3 the same children in the same order hang below it, and the
  stale field in the prefab does nothing. A `Bottom…` `pivotPosition` stands the
  stack on its origin again. Swap `paddingStart` and `paddingEnd` with it: the
  old branch put `paddingStart` at the bottom.
- **The layout's width now positions things.** The widest child already set a
  vertical layout's width in 1.2.1.5. In 1.3 that width also drives the
  cross-axis placement above, under a `…Center` or `…Right` layout pivot (for a
  `centerInParent` child under `…Left` or `…Right`), and the `background`
  sprite's `x`, under a `…Left` or `…Right` one: a `…Center` layout puts its
  background at `x = 0` whatever its width
  (`Pug.Other:LinearLayoutUIComponent:UpdateBackground:22`,
  `Pug.Other:LinearLayoutUIComponent:UpdateBackground:27`). The background is
  then offset by the new `backgroundImagePivot`, which defaults to
  `MiddleCenter` (centred on the layout) and is what a prefab without the field
  gets. Only the main-axis size of the background is set, never its cross-axis
  size. A `WrapperUIComponent` with `renderWidthPixels: 0` reports zero width,
  so, unless it sets `centerInParent`, it neither centres itself nor widens its
  container. Give the wrapper the width the row is meant to have, and the pivot
  that matches where its content sits: `…Center` for content centred on its
  origin, `…Left` for content that starts at it. Under a `…Center` layout that
  centres the row only if it is the widest; a narrower one starts at the widest
  child's left edge, whatever its pivot.
- **A layout reports its own `pivotPosition` to its parent**, where it used to
  inherit the base class's `TopLeft`. So a nested layout's pivot matters twice.
- **`PugText` reports a pivot from its style** (`horizontalAlignment` ×
  `verticalAlignment`), where it used to return `MiddleLeft` unconditionally,
  and it measures `width`/`height` from `dimensions` instead of from its glyph
  renderers. What it draws and what it reports can disagree. Single-line text is
  always *rendered* vertically centred, whatever the style says, but the pivot
  it *reports* still follows `style.verticalAlignment`. So a one-line `PugText`
  styled `top` tells the layout it is a `Top…` child while drawing as a
  `Middle…` one, and sits half its height off — read from the source
  (`Pug.Other:PugText:RenderDynamicText:17`), not yet seen in game. Style a
  layout child's text `center` vertically.

**When a child's real width would not put it where it belongs, a layout child's
width can be chosen to place it rather than to measure it.** Under a vertical
`…Center` layout every child starts at minus half the widest active child's
width (`Pug.Other:LinearLayoutUIComponent:SpaceUIComponentChildren:17`,
`Pug.Other:LinearLayoutUIComponent:GetCrossAxisPosition:32`). A `…Left` child
stays there, a `…Center` child moves right by half its own width
(`Pug.Other:LinearLayoutUIComponent:AdjustForChildPivot:10`), and a child with
`centerInParent` is placed again afterwards. So the widest child, pivoted
`…Left`, puts its own point `c` on the layout's centre line by reporting a width
of `2c`, and a `…Center` sibling that reports `2f` lands with its centre `f` to
the right of that child's origin. Seen on 1.3.1.3 in one mod's list editor: a
row drawn from half a unit left of its origin, reporting twice the centre of its
field and buttons, came out centred to within a pixel of the screen recording,
and an add button reporting twice the field's centre sat under the field, though
its own content is centred and its drawn width is smaller. The start follows the
widest *active* child: with every row deleted, the add button was the widest and
moved to the centre line, which the same recording showed. The layout reports
the placement value as its own width too
(`Pug.Other:LinearLayoutUIComponent:SpaceUIComponentChildren:29`), to its parent
and to whatever is wired to its `onResized`
(`Pug.Other:UIComponentMonoBehaviour:CheckForResize:9`); under this `…Center`
pivot its background ignores it.

**A child taller than its layout slot overhangs it, and only the ends of the
list notice.** Slot heights usually come from measured content (a text height),
while a decoration drawn in that slot — a frame, a background — has its own
fixed size. If the decoration is the taller one it spills past the slot. For a
decoration anchored like its child, the spill is symmetric when the child's
pivot is a `Middle…` one, downward only for a `Top…` one, and upward only for a
`Bottom…` one. Between children the spill lands in `gapBetweenItems` and is
invisible as long as it fits there. At the **first and last** child there is no
gap but the edge of the scroll viewport's [`SpriteMask`](#clipping-with-a-spritemask), so with
`paddingStart`/`paddingEnd` at their default `0` the outermost pixels are
clipped away.

With `Middle…` rows the symptom is therefore *the first row's top and the last
row's bottom look cut off, while every row between them is fine*; with `Top…` or
`Bottom…` rows only one of the two ends shows it. There are two cures: padding
at the container's two ends, or reporting the decoration's height as the slot
height. The second moves every row apart, which is what you want where the
decoration is what the player sees as the row. This passage ruled it out until
2026-12-20; the list editor it was written from has since changed over to it,
from padding.

### Reusing CK's "restart required" dialog

CK's own confirm dialog, localised in every language and wired to a real
relaunch, is reachable without shipping a dialog or a translation of your own:

```csharp
Manager.menu.centerPopUpText.StartNewDisplaySequence(
    "Menu/RestartToApplyModChanges",
    /* … */
    localize: true,
    TextManager.FontFace.boldMedium,
    response => { if (response.IsConfirm) Manager.platform.Restart(); },
    new List<string> { "cancelDialogue", "yes" },
    /* … */);
```

**Trap: this is a menu-stack push, and pushing out of a pop orphans the
buttons.** `StartNewDisplaySequence` → `ShowPopUpMenu` → `PushMenu(POP_UP)`.
Called from inside `RadicalMenu.Deactivate` it runs *within* the pop, and the
pop then takes the popup off the stack instead of your screen
(`Pug.Other:MenuManager:PopMenu:4-5`). The popup never gets its `Deactivate`, so
its Cancel/Yes buttons survive across every later menu, all the way into the
main menu, while your closed screen stays on the stack. The build reports
nothing; it shows only in the running game. CK itself defers with
`Invoke("RestartToApplyModChanges", 0.1f)`; the delay is the whole point, and a
frame countdown out of `IMod.Update` does the same job.

**Trap: the call can be refused, and it returns `void`.**
`StartNewDisplaySequence` opens with

```csharp
if (_priority > priority && textBackground.gameObject.activeSelf) return;
```

(`Pug.Other:PopUpText:StartNewDisplaySequence:3`), so a dialog already on screen
with a higher priority swallows yours whole — no dialog, no callback, no log
line, and nothing at the call site that could notice. `priority` defaults to
`0`, and equal priorities are not refused. On 1.3.1.3 no dialog of the game's
own can do this to you: every call that can be reached runs at `0`, and the two
warnings that would pass 999 and 1000 have no caller. Only another mod's dialog
can refuse yours. What the game's dialogs do instead is take yours over.

The same single `centerPopUpText` is shared by every popup in the game, the
controls screen's own apart: a second sequence that is not refused while yours
is unanswered takes it over. Your callback is overwritten and never called, not
even with a cancel (`Pug.Other:PopUpText:StartNewDisplaySequence:8`), and the
yes button gets the newcomer's hold-to-confirm and pops-all-menus settings. In a
running world the game raises two of its own without a click of the player's,
both about the network connection, and any other mod can raise one at any time.
So treat a dialog as something that *may not be answered*, and never make it the
only route to an action the player has already asked for.

- **With a callback of its own**, text and callback are the new ones, but the
  captions on screen can stay yours: `UpdateOptionTexts` stores the new ones
  without drawing them (`Pug.Other:RadicalPopUpMenu:UpdateOptionTexts:18`), and
  the redraw that follows compares the stored caption with itself and skips
  (`Pug.Other:PugText:HasCorrectGlyphs:3-6`), except in Thai, whose text has no
  glyph sprites to find. Seen in game on 2026-08-30, before 1.3: confirming on a
  "delete" button restarted the game.
- **Without one**, the new text fades out by itself after `staticTime`
  (`Pug.Other:PopUpText:Co_FadeIn:8-18`) and your buttons stay, bare; pressing
  one closes the popup and tells nobody (read from the source).

**The screen underneath is never told the dialog is there.** The shared popup,
`Pop Up Menu` under `Pop Up Text` (`Global Objects (Main Manager).prefab`),
carries `popsOtherActiveMenus: 0` against a default of `true`
(`Pug.Other:RadicalMenu:popsOtherActiveMenus:1`). `PushMenu` deactivates the
menu below only when the pushed one has the flag; otherwise it calls
`OnMenuEnabled`, whose body is empty
(`Pug.Other:MenuManager:PushMenu(RadicalMenu):9-16`,
`Pug.Other:MenuManager:OnMenuEnabled:1-3`). `PopMenu` mirrors it and re-activates
the menu below only after one that has the flag
(`Pug.Other:MenuManager:PopMenu:6-8`). So a screen that raises the dialog gets
no `Deactivate` when it opens and no `Activate` when it closes: it stays active
underneath, and whatever its `Deactivate` would tear down stays up.

**Closing the dialog is not neutral either, but it leaves the game's HUD
hidden.** The popup's `Deactivate` override calls the base one first
(`Pug.Other:RadicalPopUpMenu:Deactivate:3`), and that calls
`Manager.camera.ShowHUD(show: true)` (`Pug.Other:RadicalMenu:Deactivate:3-5`),
the counterpart of the `ShowHUD(false)` that `RadicalMenu.Activate` runs
(`Pug.Other:RadicalMenu:Activate:9`). Every other game menu's override calls
that base directly; `SelectSessionMenu`'s reaches it through a helper, and not
at all while a session refresh it started is still running
(`Pug.Other:SelectSessionMenu:RefreshSessions:3-7`,
`Pug.Other:SelectSessionMenu:ClearMenuOptions:8`). A mod's override reaches it
only by calling the base. `ShowHUD` does nothing but add or remove the `HUD`
layer in the UI camera's culling mask (`Pug.Other:CameraManager:ShowHUD:3-9`).
It is not what keeps the game's HUD hidden while a menu is open; that is the
scale multiplier of [the modal-window section](#suppressing-the-gameplay-ui-while-a-modal-window-is-open). `ActivateTopMenu` sets it for
every menu that is not a `RadicalPopUpMenu`
(`Pug.Other:MenuManager:ActivateTopMenu:5-7`), and `DeactivateTopMenu`, which
the dialog's `PopMenu` runs before the pop (`Pug.Other:MenuManager:PopMenu:4`),
restores it only while at most one menu is on the stack
(`Pug.Other:MenuManager:DeactivateTopMenu:5-7`), which the screen below rules
out. Only an option that pops every menu brings the HUD back, since
`PopAllMenus` restores the multiplier unconditionally
(`Pug.Other:MenuManager:PopAllMenus:11`) — and it empties the whole menu stack,
the screen included (`Pug.Other:MenuManager:PopAllMenus:12`).
Consistent with that on 1.3.0.6-6e73 under CrossOver: with a mod's settings
screen underneath, no HUD showed after either answer, confirm or cancel, in a
full-window recording of each — though that screen's own opaque, full-view
background would have hidden the HUD too, so the recordings do not tell the two
causes apart. What `ShowHUD(true)` alone reaches is content on the `HUD` layer
that nothing else holds back; read from the source, not seen in game.
`RadicalMenu.Deactivate` also calls `EnableDefaultMapCategory`, whose coroutine
checks once, a tenth of a second later, and does nothing if a menu is still on
the stack (`Pug.Other:MenuManager:EnableDefaultMapCategoryCoroutine:4-7`). And a
dialog opened with `secondOptionPopsAllMenus` closes the screen too when that
option is pressed: `OnPopupActivated` follows its `PopMenu` with `PopAllMenus`
(`Pug.Other:PopUpText:OnPopupActivated:5-8`).

**React to the answer in the callback, but push or pop no menu from inside it.**
On an option the callback runs before the dialog is popped: `OptionPressed`
invokes it (`Pug.Other:PopUpText:OptionPressed(PopupResponse):9`) and only then
comes `PopMenu` (`Pug.Other:PopUpText:OnPopupActivated:3-4`). That `PopMenu`
removes whatever the callback has just put on top: a menu pushed there closes at
once and the answered dialog's buttons come back, and a second dialog — the same
popup, already open — gets an immediate cancel. On Back the callback runs inside
the pop, from `RadicalPopUpMenu.Deactivate`
(`Pug.Other:RadicalPopUpMenu:Deactivate:3-6`), which is the trap above. Defer
either the same way. Updating the screen's own state there is fine. Read from
the source, not checked in game.

### Leaving a world closes every menu twice

`LoadManager.ExitGame` pops all menus while the world is still there
(`Pug.Other:LoadManager:ExitGame(CameraSceneFader.FadeSettings):12`). After the
fade, the unload of the old scene
(`Pug.Other:LoadManager:UnloadCurrentScene:21`) fades out the shared popup and
pops all menus again (`Pug.Other:MenuManager:OnSceneUnload:3-4`). An open dialog
goes with the first pass, one raised in between and not answered by then with
the second — and one put off until after a menu's `Deactivate`, as [the trap above](#reusing-cks-restart-required-dialog)
advises, is raised exactly there. Its callback gets a `PopupResponse` whose
`IsCancel` is true, just as when the player cancels
(`Pug.Other:RadicalPopUpMenu:Deactivate:4-6`). After a network error the same
popup then shows the reason, once the title scene is loaded
(`Pug.Other:LoadManager:ImmediateSceneLoadCompleted:3-6`). Entering a world
closes the menus twice as well (`Pug.Other:LoadManager:LoadMainScene:3-7`).

That much is read from the source. Seen on 1.3.1.3 on 2026-12-20, with a
dedicated server stopped under a client with a mod's menu open: all menus closed
at once, with and without a sub-menu on top. A dialog the mod had put off by a
few frames appeared once each time; in the run with the sub-menu it was gone
when the message about the connection came.

**To have a dialog follow that message instead, raise it only once the shared
popup is free and no scene change is under way — on top of the few frames that
take it off the `Deactivate` call stack.** Four conditions mark the stretch;
they overlap, and after a dropped connection each takes over before the one
before it lets go, in this order. The exit flag: in a world, `ExitGame` sets
`SceneHandler.playerWantsToExitToTitle` right after its `PopAllMenus`
(`Pug.Other:LoadManager:ExitGame(CameraSceneFader.FadeSettings):19`), and
`UpdateExitingToTitle` clears it as it queues the title scene
(`Pug.Other:SceneHandler:UpdateExitingToTitle:17-23`) — not while the player is
dead outside hardcore or teleporting, which keeps it standing
(`Pug.Other:SceneHandler:UpdateExitingToTitle:12-15`). The queue:
`LoadManager.IsLoading` is true while a scene is queued
(`Pug.Other:LoadManager:IsLoading:3`). The black screen: the queue is emptied
when the old scene is unloaded, before the new one has loaded
(`Pug.Other:LoadManager:LateUpdate:5-9`,
`Pug.Other:LoadManager:ProcessLoadingQueueAndLoadNextScene:3-4`), while the
screen stays black until the new scene is ready
(`Pug.Other:LoadManager:LoadSceneImmediately:6-7`,
`Pug.Other:LoadManager:LateUpdate:11-15`) — and the reason for the drop is
raised in exactly that stretch, a frame after the load
(`Pug.Other:LoadManager:ImmediateSceneLoadCompleted:3-6`). A check of the queue
alone lets a dialog in ahead of the message, which then takes it over.
`IsScreenBlack` covers the stretch and `IsScreenFadingOut` does not: a fade from
black to black ends at the next update
(`Pug.UnityExtensions:Fader:UpdateFadeValue:8-10`), and its direction then reads
`None`. The game's own `IsScreenFadingOutOrBlack`
(`Pug.Other:LoadManager:IsScreenFadingOutOrBlack:3-5`) covers this and the fade
before it. Last, the message itself: a dialog with buttons sits in the menu
stack as `POP_UP` until it is answered
(`Pug.Other:PopUpText:StartNewDisplaySequence:12-19`,
`Pug.Other:MenuManager:ShowPopUpMenu:10`), which
`MenuManager.HasMenuInStack(RadicalMenu.MenuType.POP_UP)` reads. A message
without buttons pushes no menu and is not held for; a dialog raised over it
takes it over, unless the priority check above refuses it.

**Whether the game or the player cancelled is not in the response, and where
else it shows depends on the pass.** Both arrive as the same cancel — when the
game's arrives at all: a dialog under a menu with `popsOtherActiveMenus` is
cleared without one, as the next paragraph shows. The first pass's arrives
inside `PopAllMenus`, before the exit flag is set
(`Pug.Other:LoadManager:ExitGame(CameraSceneFader.FadeSettings):12-19`). After a
dropped connection `Manager.networking.connectionFailed` is already set by then
(`Pug.Other:LoadManager:ExitGameOnNetworkError(string, …):10-11`); otherwise the
callback sees nothing yet, and when the game leaves a world, the flag stands or
the title is queued by the next frame. The second pass's cancel arrives from the
unload while the scene is still queued, and the queue is emptied later in the
same `LateUpdate` (`Pug.Other:LoadManager:LateUpdate:8-9`): the callback sees
it, a frame later nothing is left. A dialog held as above is never open in that
pass, the first having closed it. Entering a world through `LoadMainScene` reads
like the first pass, since its scene is queued right after its own `PopAllMenus`
(`Pug.Other:LoadManager:LoadMainScene:3-7`). Accepting an invitation at the
title screen does not: it closes all menus and joins without queuing anything
(`Pug.Other:NetworkingManager:Update:3-9`), so its cancel reads as the player's.
A check that re-raises a dialog after such a cancel therefore looks a frame
later for the first pass and in the callback for the second. A player's cancel
just as a scene change begins is taken for the game's, which costs one more
question.

Seen on 1.3.1.3 on 2026-12-21, again with a dedicated server stopped under a
client: a dialog held this way — and then given the usual few frames — appeared
on the title screen only after the player had answered the message about the
connection, both when it had been put off and when it was already open as the
connection dropped: closed then by the first pass, recognised as the game's a
frame later and raised again. Each hold first met the queued scene; which
condition held it in which later frame was not recorded, so the black screen's
own share is read from the source, not seen.

**`PopAllMenus` does not deactivate every menu it removes.** It stops after the
first menu from the top with `popsOtherActiveMenus`, the default, and clears the
rest of the stack (`Pug.Other:MenuManager:PopAllMenus:3-12`). The menus there
got `Deactivate(pop: false)` if one with that flag covered them
(`Pug.Other:MenuManager:PushMenu(RadicalMenu):9-11`), and none gets `pop: true`,
so cleanup a screen does only then is skipped while its sub-menu is open.

### The confirm dialog has two independent hardening levels

`StartNewDisplaySequence` guards a destructive answer twice over, and the two
are easy to confuse because both read as "make it harder to confirm":

- **`accidentalInputBlockDuration`**, default **1 second**. While the block
  runs, the yes-option reports `CanBeActivated() == false`, so the momentum of
  the click that opened the dialog cannot confirm it; the cancel option has a
  fixed 0.2 seconds of its own. **Your argument takes effect one dialog late.**
  The option starts its timer in `OnEnable`, when the popup opens
  (`Pug.Other:PopUpText:StartNewDisplaySequence:19`), and the new duration is
  stored only afterwards (`Pug.Other:PopUpText:StartNewDisplaySequence:48`). So
  yours runs with the value of whoever came before, and five of the game's own
  dialogs pass `0`, its reset-to-defaults one among them: the next dialog after
  one of those opens unprotected. Read from the source, not tried in game.

  > ⚠️ **`CanBeActivated()` does not gate the mouse.** It is consulted by the
  > input poll (`MenuManager.UpdateInputAndApplyToCurrentMenu`, `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:1`), which
  > is what keyboard and controller activation runs through. A click takes the
  > other path: `UIMouse` → `UIelement.LeftClick` (`Pug.Other:UIelement:LeftClick:1`) →
  > `RadicalMenuOption.OnLeftClicked` (`Pug.Other:RadicalMenuOption:OnLeftClicked:1`), whose entire body is
  > `OnActivated();` — no `CanBeActivated()` anywhere. So overriding it to false
  > silences the sound and drops the footer hint, and the control still fires
  > when clicked. Anything that must not happen needs its own guard **inside**
  > `OnActivated`. CK guards its own dialog that way: `PopUpOption.Activate`
  > asks the same timer again before it answers (`Pug.Other:PopUpOption:Activate:3-21`).
- **`holdToConfirm`**, default `false`, changes what the yes-option's
  `OnActivated` does: instead of firing, it starts a **one-second hold** with a
  progress bar (`_exitContainer` becomes visible, `_exitMaskBarPivot` scales
  from 0 to 1). Releasing runs the bar back down. It is **not** device-specific:
  the poll accepts `IsMenuInteractButtonPressed() ||
  IsMenuMouseInteractButtonPressed()`, so keyboard, controller and mouse all
  hold the same way. The hold counts `Time.deltaTime`
  (`Pug.Other:PopUpOption:Update:5`), so in a paused world it never finishes and
  the dialog cannot be confirmed: in singleplayer pass `pauseGame: false` with
  it. The world then runs on behind the dialog, even over a screen that had
  paused it. Read from the source; the game's own uses are all on the title
  screen.

`holdToConfirm` does **not** replace the dialog — the popup still appears with
its options, and the flag affects the second one only. In a one-option dialog it
does nothing.

**Where vanilla draws the line is worth copying.** CK passes `true` for the two
unrecoverable losses of playtime, deleting a character (`SaveSlotDeleteOption`)
and deleting a world (`WorldSlotDeleteOption`), and for two notices on the title
screen. Resetting a world's generation settings (`Menu/ResetToDefaultsDialog`)
passes `false`. A destructive action that the player can redo in a minute
belongs in the second group.

### Localising menu strings

Menu labels come from `TextDataBlock` assets, one per term with every language
in it, and `PugText` resolves terms out of them — but the game-wide CSV shadows
them at runtime, so editing a `TextDataBlock` and seeing no change is the
expected outcome rather than a bug; see [localisation](localisation.md). In code the lookup is:

```csharp
API.Localization.GetLocalizedTerm(term) ?? term
```

Two behaviours to know about, because they pull in opposite directions:

- **The cloned options-menu entry relocalises natively.** It inherits `localize
  = true` from the vanilla row it was cloned from, and the language option, a
  row of the same menu, re-renders every active localised text at once
  (`Pug.Other:RadicalOptionsMenuOption_Language:NextLanguage:8-13`); a text that
  is inactive then renders anew when it is next switched on. No
  `OnLocalizeEvent` hook is needed.
- **What a menu of your own re-populates on every open should not.** There,
  screen title, section hints and widget values are best rendered with `localize
  = false` and a pre-resolved string, because widget values are computed strings
  rather than single terms. A menu built only once needs the native route, or it
  keeps the old language: HealthBars renders its title as a term for that
  reason.

The inherited `localize = true` also means a **missing term renders as `missing:
<term>`**. The file format and merge behaviour that decide whether a term exists
at all are in [localisation](localisation.md).

## Text rendering and text input

### A non-zero `maxWidth` can crash on a character its face does not map

`PugFont.Render` enters `AddNewLinesToLinesExceedingMaxWidth` only when
`maxWidth > 0f`. Inside it, the kerning lookup at
`Pug.Other:PugFont:AddNewLinesToLinesExceedingMaxWidth:63-75` (`kerning[cp]`) is
unguarded — neither `num5 < glyphData.Length` nor `cp < kerning.Length` is
checked, unlike the twin lookup inside `PugFont.Render` itself
(`Pug.Other:PugFont:Render:162-174`), which carries both guards. `cp`/`num5`
land outside the current face's tables when the character is one the face does
not itself map — `thinTiny`'s 118-cell charset has no German `ä/ö/ü/ß`, for
instance — and the lookup falls through to a **fallback font**'s glyph data
(`GetGlyphData`, `Pug.Other:PugFont:GetGlyphData:1-49`) at an index the current
face's arrays were never sized for. It only bites a **kerning-enabled** face:
`Font5.asset` is one of only three shipped faces with `enableKerning: 1`.
Neither "overflow" nor "one unbreakable token with no preceding break" survives
a code read as the trigger — the no-preceding-break case is exactly the branch
the method handles (`num3 == 0` and `num2 == num` take the `text.Insert(i,
"\n")` branch; `text[num3 - 1]` is reached only once `num3 >= 1`). The code path
is verified, and the exception has been seen in game, in Item Checklist: from a
real ellipsis (U+2026) in a `thinTiny` hint, which fits this trigger, and on
every frame while typing in a search field, where the input was not recorded.
The fix: `PugText.maxWidth = 0f` on every single-line label, **before**
`Render`.

**The symptom points nowhere near the cause.** The throw happens inside
`ShowUI()`, so CoreLib never reaches the point where it sets `currentInterface`:
the window opens but cannot be closed with ESC or E, and world input leaks
through it.

### Destroying a text that still holds glyphs drains the shared pool

Every pooled `PugText` in the game draws its glyphs from one pool, created with
a ceiling of 10,240 (`Pug.Other:TextManager:Init2:17`). The glyph `SpriteRenderer`s are not
copies: `PugFont.Render` takes them from that pool (`Pug.Other:PugFont:Render:134`), parents
each one under its line container (`Pug.Other:PugFont:Render:183`), and the containers
**under the `PugText` itself** (`Pug.Other:PugFont:Render:71`). So they share the text's
fate. Destroy the GameObject while it still holds them and they die with it,
while the pool goes on counting them as in use. Once the ceiling is reached,
`GetFreeComponent` returns null, the render loop `break`s (`Pug.Other:PugFont:Render:137`),
and from then on text is missing in **every** menu and HUD in the game — not in
the screen that caused it — until a restart.

**The line containers are the smaller pool.** They come from one of their own
with a ceiling of 2,048 (`Pug.Other:TextManager:Init2:22`). A pooled text with
anything to draw takes one per line, however short the line is, and a text that
gets none draws nothing (`Pug.Other:PugFont:Render:62`). So a leak of many short
texts runs out of containers while thousands of glyphs are still free, and a
glyph count alone does not show how close the end is.

Only two paths give glyphs and containers back. `PugText.OnDestroy` is not one
of them; it releases a material and nothing else
(`Pug.Other:PugText:OnDestroy:1`).

- **`OnDisable`, when `freeResourcesOnDisable` is set**
  (`Pug.Other:PugText:OnDisable:8`). It does not free on the spot: it queues the
  glyphs (`Pug.Other:PugText:OnDisable:10`), and `TextManager` frees the queue
  in its next `LateUpdate` (`Pug.Other:TextManager:LateUpdate:8`). A text that
  is disabled *because* it is being destroyed queues glyphs that are gone by the
  time the queue is read, and `TextManager` can only log it
  (`Pug.Other:TextManager:LateUpdate:12`).
- **`Clear()`** frees immediately (`Pug.Other:PugText:Clear:11`), and unless called with
  `temporaryClear` or `bypassSetActive` it also deactivates the text's
  GameObject (`Pug.Other:PugText:Clear:22`).

**The trap: detaching a doomed object can wake it up.** A screen that rebuilds
its rows on every open, and detaches the old ones with `SetParent(null)` before
the deferred `Destroy` so the layout stops counting them this frame, does so
while the menu is still inactive. The old rows are `activeSelf`; once they are
roots they are active in the hierarchy again. Each of their `PugText`s receives
`OnEnable`, which with `renderOnStart` set re-renders
(`Pug.Other:PugText:OnEnable:4-6`) and takes a fresh set of glyphs from the
pool. End of frame: the `Destroy` lands, `OnDisable` queues those glyphs, and
the same destruction removes them. The glyphs the rows held before were freed
correctly when the menu closed (`RadicalMenu.Deactivate`,
`Pug.Other:RadicalMenu:Deactivate:4`); it is the re-render the detach caused
that leaks.

Measured in Mod Settings Menu 1.2.0 on CK 1.3.0.4: 1,211 glyphs lost on every
open, the pool full on the seventh, and on each open exactly as many lines of:

~~~
Glyph was destroyed while waiting to be freed.
~~~

followed, once the ceiling is hit, by `Pool<TextGlyph>: Couldn't allocate 1
objects because max capacity (10240) exceeded!`
(`Pug.Other:PoolSystem:CheckAdditionalAllocationSize:6`). Those two lines are
the diagnosis; the visible symptom points at whichever screen happens to render
next. The rate scales with how much text the screen draws, which is why the same
leak takes a handful of opens with many entries and dozens with few. Containers
lost this way log `Container was destroyed while waiting to be freed.`, and
their empty pool reports itself as `Pool<TextLine>`.

**A text with `freeResourcesOnDisable` off leaks without that warning.** It
queues nothing when it is switched off or destroyed, so there is nothing for
`TextManager` to find missing, and the log stays silent until a pool is empty
and every further attempt writes its `Couldn't allocate`. From the code, a text
rendered under an inactive parent is as silent with the flag on, because it is
never enabled and so gets no `OnDisable`. A missing `was destroyed while
waiting` therefore rules nothing out.

Measured on 2027-01-01 on CK 1.3.1.3: Item Browser 1.9 builds its whole screen
each time the local player spawns and destroys it when the player despawns
(`ItemBrowserAPI.cs:ItemBrowserAPI:UninitBrowserUI`), and every `PugText` in its
bundle has the flag off. Leaving a world cost 324 containers and 1,024 glyphs,
the same three times in one launch, all of them under its screen. In an earlier
launch with the same mods the container pool ran dry when a world was entered
for the sixth time, and text was then missing in every menu. A language change
inside a world rebuilds the screen the same way.

In the detach trap above, with the flag on, either cure closes it, and both were
measured flat over 36 and more opens. For texts with the flag off only the
second does, because switching such a text off returns nothing:

- `old.SetActive(false)` before the detach, so the row never becomes active
  again and has nothing to re-render.
- `Clear()` on every `PugText` in the row before the detach
  (`GetComponentsInChildren<PugText>(includeInactive: true)`), which frees the
  glyphs and deactivates each text as a side effect.

**Neither helps a text with the flag on that was switched off earlier in the
same frame.** Its glyphs already sit in `Manager.text.glyphsAwaitingFree`
(`Pug.Other:PugText:OnDisable:10`), where `Clear()` does not see them, and they
die with the row. Mod Settings Menu lost 4,845 of the 10,240 in one pass that
way on 1.3.1.3, by building its screen twice in one frame. Call `Clear()` while
the texts still hold their glyphs, that is before anything switches them off.
Where that is too late, free what is in that public queue and in
`containersAwaitingFree` yourself, and then `Clear()` the texts that are still
on.

To measure a suspected leak, log `Manager.text.glyphPool.InUseCount` and
`Manager.text.containerPool.InUseCount` at the same point of each round: at the
start of each open for a screen, some seconds after each departure for something
built per world. Not at close — the glyphs are only queued then, so every close
would read as a leak.

To find out **whose** leak it is, store for each container
(`PugText.pooledTransforms`) the hierarchy path of the text holding it, as a
string, and look again later which containers have been destroyed. The text
itself is gone by then, so its path cannot be read afterwards. A pool takes its
objects back and hands them out again, so a destroyed one is a loss, and the
stored path says where it hung. That named the mod in one launch, without
switching off one mod after another.

### Text input: `TextInputField`

CK ships `TextInputField : UIelement, InputManager.TextInputInterface`
(`Pug.Other.dll`). **uGUI's `InputField` is the wrong abstraction and unusable
here.** Subclassing `TextInputField` inherits PugText rendering (`pugText` /
`hintText`), the blinking caret (a `CharacterMarkBlinker` whose single
serialized field `sr` is the caret `SpriteRenderer`), click-to-focus
(`OnLeftClicked` calls `Manager.input.SetActiveInputField(this)`) and WASD
suppression.

Five details you must handle yourself:

| Detail | Why |
|---|---|
| **set** the serialized `trim` to `0` — CK's default is `true` | `AppendString` runs `s.Trim()` over the frame's `Input.inputString`, so with the default a typed space is trimmed to nothing and never arrives at all |
| set `dontDeactivateOnDeselect = true` | CK selection is hover-based, so the moment the cursor leaves the collider `OnDeselected` → `Deactivate` fires and typing stops |
| call `Deactivate(false)` when you close | otherwise **WASD stays blocked after the window is gone** |
| clear `maxWidth` from code, not the prefab | `Awake` sets `pugText.maxWidth = maxWidth + (dontAllowNewLines ? 1 : 0)`, forcing the crash path above — a prefab `maxWidth = 0` stays `0` (a no-op) only while `dontAllowNewLines` is off; with it on, `Awake` turns `0` into `1` |
| put the caret `SpriteRenderer` on a **child** GameObject | `Update()` recomputes `characterMarkBlinker.transform.position` from the text's position, its dimensions and the caret index (world X/Y, Z preserved) every frame, clobbering any offset on the caret GameObject itself; a child at a constant `localPosition` inherits the per-frame position and adds the nudge |

Because [hover drives selection](#how-uimouse-picks-and-selects-an-element), three further rules apply to any field inside a
menu:

- **Never commit the value from `OnDeselected`** — it fires on mere hover. The
  usable signal is the transition of `Manager.input.activeInputField`.
- **A guard in `OnLeftClicked` is too late to protect the edit that was open
  before the click**: CK has already set `activeInputField` to null by then
  (verified with `Debug.Log` against the running game), unless the click lands
  on the `RadicalMenuOptionTextInput` row being edited. Refusing *focus* there
  works; General Mod Config Menu and ItemBrowser do it.
- Moving the mouse into empty space sets `selectedIndex = -1`, and
  `PugTextEffectMenuOption` then greys the row out **while it is still being
  edited**. Two things prevent that. `CanBeDeselected()` returning `false` while
  the row holds `activeInputField` keeps the index over empty space, but not
  cleanly: hovering another row still makes it the current element, and a click
  there then opens it with the index left on the old one (read from the source,
  not tried). A prefix on `UIMouse.TrySelectNewElement` returning `false` in the
  same state is the sounder one, and Mod Settings Menu's development version has
  it; it also means that a click elsewhere leaves the field open. (This said
  until 2026-12-20 that no override could.)

### A text row in a menu: `RadicalMenuOptionTextInput`

Inside a `RadicalMenu` you do not need `TextInputField` directly.
`RadicalMenuOptionTextInput` is CK's own base class for editable menu rows — the
same one `CharacterCustomizationOption_NameInput`, the character-name field,
uses. Deriving from it gives you the on-screen keyboard for controller sessions,
focus and blink handling, an inherited `readOnly` field, `GetInputText()`, and
`OnActivated → Manager.input.SetActiveInputField(this)` — no input plumbing of
your own. Its `trim` defaults to `true` as well, so set it to `0` here too, or
no space can be typed.

**Trap: never shadow the inherited `public bool readOnly`.** A same-named field
of your own compiles (with `CS0108`), but CK's internals read the *base* field
and your shadow copy stays `false` forever.

**Trap: `RadicalMenuOptionTextInput.Update()` does not call `base.Update()`.**
So `RadicalMenuOption.UpdateClickCollider()` never runs, and a text row with
`labelText` or `valueText` set keeps the collider CK added at Unity's default
size — 1×1×1, centred on the origin — no matter what it contains. Call it
explicitly, or do as CK's own text rows do: all eleven leave both fields empty,
get no collider from the code, and rely on the one in their prefab.

**Then widen what it produces.** `UpdateClickCollider()` sizes the collider to
the *rendered width* of `labelText` and `valueText`. Where one of them is the
text being typed, backspacing shrinks the collider out from under a stationary
mouse and CK's hover system reacts as though the pointer had left the row. Size
the collider to the maximum row width instead. This second half applies to every
`RadicalMenuOption` whose label changes, not only to text-input rows.

**And beware the empty string, which measures as nothing.** `PugText.Render`
returns early on `string.IsNullOrEmpty(textString)` after setting `dimensions =
Rect.zero` (`Pug.Other:PugText:Render(bool, …):29`), so anything derived from
text metrics collapses for a blank row: a text-sized collider becomes unhittable
by `UIMouse`'s raycast, and a `renderHeightPixels` computed from
`dimensions.height` gives the row no height in a `LinearLayoutUIComponent`, so
the next one lands on top of it. Keyboard and controller still reach it, so an
in-game check that does not deliberately click the blank row will not find this.
If blank rows are a legitimate state in your UI, size from a frame sprite or a
constant rather than from the text.

**On a controller, text entry goes through the on-screen keyboard — when the
keyboard actually opens.** `HandleTypingInput` enters the OSK block whenever
`!SystemPrefersKeyboardAndMouse()`. While the keyboard is showing, and for one
second after it has closed, the block returns `true` at once
(`Pug.Other:MenuManager:HandleTypingInput:5-8`). Past that it returns only on
success: it asks `Manager.platform.platformImpl.GetControllerTextInput(…)` and
returns `true` only if that returns `true`
(`Pug.Other:MenuManager:HandleTypingInput:13-17`). On `false` there is **no
`else`** — execution falls out of the block at
`Pug.Other:MenuManager:HandleTypingInput:18` and continues into the ordinary
keyboard chain, reaching `AppendString`, the arrow keys and
`Deactivate(!IsMenuBackButtonDown())` at
`Pug.Other:MenuManager:HandleTypingInput:59`, all while
`SystemPrefersKeyboardAndMouse()` is still false.

**That is not a theoretical branch.** Both shipped implementations return
`false` in reachable situations: the Steam one when
`SteamUtils.ShowGamepadTextInput` fails, e.g. with the overlay unavailable
(`Pug.Other:SteamPlatform:GetControllerTextInput:11-13`), and the fallback
platform's **unconditionally**
(`Pug.Other:StandalonePlatform:GetControllerTextInput:1`). So a mod that gates
behaviour on the input device — "this only matters for keyboard players, the
controller path is handled elsewhere" — silently excludes controller players
whose keyboard never appeared, while vanilla goes on treating their input as
keyboard input. Gate on what the code path does, not on which device is plugged
in. (Found 2026-09-19 building MSM-12 in `mod-settings-menu`, after an earlier
version of this very paragraph said "ALL text entry" and a design was built on
that word.)

Where the keyboard does open, its result arrives **without a frame boundary**:
`AppendString` is never reached, and the result handler,
`MenuManager.TrySetInputText` (`Pug.Other:MenuManager:TrySetInputText:1`), does
both of these in **one synchronous callback**:

```csharp
Manager.input.activeInputField.SetInputText(input);
Manager.input.activeInputField.Deactivate(success);
```

Any logic that watches for "the text changed *while* this field was active" will
therefore never fire **on this path**: while the keyboard is open the text does not
move, and in the frame it does, `activeInputField` is already null. Watch the
previous frame's ownership as well, or the field silently behaves as read-only for
every controller player while looking editable. Note the scope: *this path*, not
"on a controller" — where the keyboard fails to open, the same player types
through the ordinary chain (above) and that logic fires normally. Both halves have
to work, and neither is the controller case on its own.

Two details that make this hard to notice: **cancelling** the keyboard is a
different path (no `SetInputText` runs at all, so cancel-shaped tests pass), and
`SetInputText`/`Deactivate` are interface members of
`InputManager.TextInputInterface` implemented **non-virtually** on
`RadicalMenuOptionTextInput` — CK calls them through the interface, so a member
that merely shadows them on your subclass is never dispatched.

**Naming the interface again is what makes it dispatch.** `class MyRow :
RadicalMenuOptionTextInput, InputManager.TextInputInterface` re-implements the
interface, and CK's calls then reach your `public new void Deactivate(bool
commit)`, flag included; members you do not redeclare keep the base body, and
calls the base class makes to itself do not go through the interface:
`ResetText()` still runs the base `SetInputText`. That is a C# rule, checked in
a small program of the same shape, not yet in the game. Until 2026-12-20 this
section said that only a patch could intercept these calls.

**`Deactivate(bool commit)` throws its own parameter away.** The implementation
is two lines and never reads it
(`Pug.Other:RadicalMenuOptionTextInput:Deactivate:1`):

```csharp
public void Deactivate(bool commit)
{
    Manager.input.SetActiveInputField(null);
    characterMarkBlinker.gameObject.SetActive(value: false);
}
```

CK's own callers do pass an intent — Escape arrives as
`Deactivate(!IsMenuBackButtonDown())` — and it is discarded on the way in. Two
consequences follow for a row that does not re-implement the interface:

- **Escape is not a cancel.** Backing out of a field keeps whatever is typed,
  exactly like Enter. (With an IME selected Escape does nothing at all:
  `Pug.Other:MenuManager:HandleTypingInput:45-55`.) A cancel has to come from
  the re-implementation above, where the flag is also false for Tab and for a
  click elsewhere, or from a patch on `MenuManager.HandleTypingInput`: its
  prefix still sees `IsMenuBackButtonDown()`, and its postfix runs in the same
  call, after the body has cleared the field — so the row can be put back before
  anything reads it. The patch was measured working on game 1.2.1.5. Give the
  prefix `Priority.First` and note the row there: BetterTextInput's prefix on
  the same method answers Escape by deactivating the field.
- **A transition-based commit cannot see intent.** Where the only "the user is
  done" signal you watch is `activeInputField` moving away from your row, the
  flag saying *why* is gone by then, and every ending looks the same from inside
  the row.

The back key in a menu text field is Rewired action 6, which
`IsMenuBackButtonDown()` reads
(`Pug.Other:InputManager:IsMenuBackButtonDown:5`). The binding lives in Rewired
asset data rather than in the decompile, so it was measured: one Escape press
while a field was active produced exactly one hit (2026-09-19). Worth stating
because a wrong id never raises anything. `Manager.input.GetButtonDown(int)`
returns **`false` silently** for one that is in neither of CK's two action sets
(`Pug.Other:InputManager:GetButtonDown:3-11`), which is indistinguishable from a
feature that is wired up wrongly.

**`UIManager.TryHideAllInventoryAndCraftingUI` ends an edit by blanking it**
(`Pug.Other:UIManager:TryHideAllInventoryAndCraftingUI:50`;
`HideAllInventoryAndCraftingUI` before 1.3):

```csharp
if (Manager.input.textInputIsActive)
{
    Manager.input.activeInputField.SetInputText("");
    Manager.input.activeInputField.Deactivate(commit: false);
}
```

That is the same shape as the on-screen keyboard's result handler above — text
set, then deactivated, in one callback with no frame between — but it means the
opposite, so no timing rule can separate them. The flag does, for a row that
re-implements the interface as above: the keyboard passes `true` after setting a
text, this method `false`. Any other row has only the source of the call to go
by. The method has twenty call sites, and which of them can hit you depends on
where your field lives. Most belong to world objects — `Chest`, `Cattle`,
`VendingMachine`, `CraftingBuilding`, `SignText` — and act only while the player
has *that* object's window open, so they threaten a field inside such a window:
another player or a mob destroying the object wipes it mid-edit. A field in a
pause-menu screen is out of their reach, because that menu does not open over an
inventory. What reaches it is the player's own death (the world runs on in
multiplayer) and the ending, which another player can trigger. If a blanked
field would cost data, prefix that method and commit first — committing also
clears `activeInputField`, so CK's own `textInputIsActive` guard then finds
nothing and the blanking never runs.

**While a field is active, the menu is deaf.** `HandleTypingInput` returns
`true` as long as the field stays active, and its caller returns immediately
when it does (`Pug.Other:MenuManager:Update:21`) — so all menu navigation and
activation input is swallowed for as long as `Manager.input.activeInputField` is
set. Two endings with keyboard and mouse return `false` instead, and the menu
then sees that same key press: Enter with an IME selected, and Enter or Back in
a field the game opened by itself as long as nothing has been typed into it
(`Pug.Other:MenuManager:HandleTypingInput:49-53`,
`Pug.Other:MenuManager:HandleTypingInput:58-63`). Useful in both directions: no
other row can be selected or activated by keyboard or controller during an edit
(the mouse is a separate path and is *not* covered), so a rebuild triggered from
a menu option cannot destroy the row that currently holds the field.

**A collider you put in the prefab is NOT the one the option uses.**
`RadicalMenuOption.InitClickCollider()` only ever *creates* one:

```csharp
if (clickCollider == null && (labelText != null || valueText != null))
{
    clickCollider = gameObject.AddComponent<BoxCollider>();
    clickCollider.isTrigger = true;
}
```

Nothing in the chain looks for an existing collider, and `clickCollider` is
`protected` with no `[SerializeField]`, so the Inspector cannot fill it either.
With `labelText` or `valueText` set, an authored collider therefore leaves the
field null, a second one gets added beside it, and `UpdateClickCollider` sizes
only the runtime one. There are three ways to keep an authored collider as the
one in use:

- **Leave `labelText` and `valueText` empty**, with no `PugText` on the option's
  own GameObject. CK then adds nothing. That is what the text fields in `Join
  Game Menu.prefab` do; only its two join buttons set `labelText` and run with
  two colliders. In the Editor, mind that `RadicalMenuOption.OnValidate` fills
  both fields from children named `Label` and `Value`.
- **Override both methods empty**, which is what `SaveSlotPlayOption` and the
  large `WorldSlot*` tiles do: they stop CK from adding or resizing anything
  while keeping the texts.
- **Assign it to the protected field yourself** in an `InitClickCollider`
  override, and override `UpdateClickCollider` as well: the base resizes
  whatever the field holds to the text every frame, and throws if both texts are
  empty. Read from the source; no mod here does it with an authored collider.

In the first two the base no longer switches the collider off while the option
is not `ACTIVE`, so do that yourself where it matters.

**The automatic path is gated on `labelText`/`valueText` being set.** An option
whose caption lives anywhere else gets no collider from CK, and without one in
its prefab it is silently unreachable by mouse while keyboard and controller
still work. `InitClickCollider` tries `GetComponent<PugText>()` on the option's
own GameObject as a fallback, which does not help when the text sits on a child.

**Trap: the row's `maxWidth` is a capacity, and a prefab `PugText.maxWidth` at
or below it silently disables it.** The two fields share a name and do opposite
things:

| Field | Effect |
|---|---|
| `RadicalMenuOptionTextInput.maxWidth` | **capacity** — `AppendString` re-measures after inserting and restores the previous string if the text now exceeds it, and `Update` strips trailing characters until it fits, all in one frame |
| `PugText.maxWidth` | **wrapping** — `Render` runs `AddNewLinesToLinesExceedingMaxWidth`, inserting line breaks |

**Neither is a character count.** Both values are a **rendered width** in the
text's own units, which are world units at scale 1. The capacity checks measure
`pugText.dimensions.width`; the wrap adds up glyph widths itself. Each glyph
advances by its own width, and on the three faces with `enableKerning` by a
correction for the character before it. How many characters fit is therefore a
property of the string, not of the limit: a row of `1`s and a row of `W`s reach
the same width at very different lengths, and a measurement taken with digits
does not transfer to letters. Size a field by measuring the widest realistic
value, never by counting characters.

So once the PugText wraps at or below the capacity, the rendered width no longer
exceeds it (spaces at the end of a line aside), the capacity comparison does not
become true, and the row grows *downward* instead of refusing input —
overflowing whatever frame or layout slot it sits in, with no error anywhere.

**Unlike `TextInputField`, this class never propagates its `maxWidth` to the
PugText.** The rule is therefore the exact inverse of the one in the table
above: here the PugText keeps the value its prefab gives it, so leave it at `0`.
In `Join Game Menu.prefab` every field's `text` and `hint` PugText does, while
the capacity lives on the component (`sessionId` 14.5, `sessionIP` 22,
`sessionPort` 2.1, `password` 16). The one exception is harmless:
`sessionPort`'s text wraps at 5, above its capacity. A prefab adapted from a
display-only row is the likely place to inherit a lower value by accident.

Keeping it at `0` also avoids the [kerning crash](#a-non-zero-maxwidth-can-crash-on-a-character-its-face-does-not-map) above, which only exists on the
wrapping path.

**Consequence: this class refuses an over-long value instead of scrolling it.**
With wrapping off there is no viewport — `localCharacterEndPositions` only
places the caret, and no offset is ever applied to the text — so a value wider
than the capacity is turned away keystroke by keystroke, without any feedback.
`Shake()` is there to call yourself; CK uses it only for an empty world name.
The chat input does scroll, and is the code to port:
`ChatWindow.AdjustInputFieldPosition` shifts the text under a mask by whatever
exceeds it, following its end
(`Pug.Other:ChatWindow:AdjustInputFieldPosition:3-7`). ItemBrowser's search bar
does the same on a `TextInputField`.

**The capacity can be lifted, but not by clearing it.** `maxWidth` is enforced
**twice, asymmetrically**: the trim in `Update` is gated on `maxWidth > 0f`
(`Pug.Other:RadicalMenuOptionTextInput:Update:23`), while the rejection at the
end of `AppendString` is not
(`Pug.Other:RadicalMenuOptionTextInput:AppendString:41`, plain `if
(pugText.dimensions.width > maxWidth)`). Set `maxWidth = 0` and that comparison
is true for every non-empty string: the field then refuses every typed or pasted
character, which reads as a broken row rather than an uncapped one.

A row that scrolls therefore needs three pieces:

- **A width limit that never triggers.** Both checks only compare against the
  field, so a very large `maxWidth` switches both off at once (read from the
  source, not tried in game). Mod Settings Menu went the long way, with `0` plus
  a replacement for `AppendString`, and this list demanded that until
  2026-12-20.
- **A viewport of your own** — a second `SpriteMask` clipping the glyphs
  horizontally, subject to [the combination rule below](#two-masks-over-one-renderer-combine-as-or-not-and), and an offset on the text
  transform that follows the caret.
- **A length cap of your own.** That width rejection is the *only* limit on the
  keyboard path, paste included: `HandleTypingInput` hands
  `GUIUtility.systemCopyBuffer` straight to `AppendString`
  (`Pug.Other:MenuManager:HandleTypingInput:78-80`), so lifting the limit
  without replacing it leaves an accidental Ctrl+V writing unbounded text into
  the field. `MaxCharactersForOnScreenKeyboard` (`[field: SerializeField]`,
  default `255`, 11 to 13 on the game's name and seed rows,
  `Pug.Other:RadicalMenuOptionTextInput:MaxCharactersForOnScreenKeyboard:1-2`)
  is what the on-screen-keyboard path already enforces, and the natural value to
  reuse.

### Glyph positions are not string positions

`PugText.localCharacterEndPositions`
(`Pug.Other:PugText:localCharacterEndPositions:2`) is a list of **glyph** end
positions, and it is what places the caret: `Update` offsets the blinker by
`localCharacterEndPositions[currentCharIndex - 1].x`
(`Pug.Other:RadicalMenuOptionTextInput:Update:12`). Recovering an index from a
position — the nearest entry to where the caret sits — and then using that
number as a **string** index assumes the two counts agree. They need not, and no
error says so when they stop; at best the log carries a warning about a missing
glyph or a full pool.

`PugFont.Render` empties the list (`Pug.Other:PugFont:Render:30`) and adds one
entry per character at the bottom of its loop (`Pug.Other:PugFont:Render:223`).
Four paths through that loop never reach the add, or reach it having consumed
more than one character — and a fifth that looks like one of them is not:

| In the string | What the list gets | Line |
|---|---|---|
| a character that none of the faces tried has, in a face without a `?` of its own | nothing — `GetGlyphData` fails and the iteration `continue`s before the add, so every index from there on sits one too low | `Pug.Other:PugFont:Render:128-130` |
| a colour tag, while `style.supportColorTags` is on | one entry for the three characters of `[/]` (`i += 2`), or for the eleven of `[#RRGGBBAA]` (`i += 10`) | `Pug.Other:PugFont:Render:116`, `Pug.Other:PugFont:Render:122` |
| a pause sign (a backtick or `*`, while `usePauseSigns` is on) | nothing | `Pug.Other:PugFont:Render:107-109` |
| more text than the container pool or the glyph pool can serve | nothing, and the loop `break`s — every later character is missing too | `Pug.Other:PugFont:Render:62`, `Pug.Other:PugFont:Render:137` |
| `\r` | one entry, then `continue` — the count does **not** shift | `Pug.Other:PugFont:Render:90-92` |

The first row is rarer than it looks. A character missing from the *current*
face is drawn from the button, Chinese, Japanese or Korean face, or else as the
face's own `?`, and gets its entry either way
(`Pug.Other:PugFont:GetGlyphData:15-60`); of the shipped faces only the button
font has no `?`.

The last row is worth stating precisely because it looks like it would shift:
the carriage return leaves the iteration early, but it adds its entry first.

**The count can also come out too high.** The loop walks the processed text, not
yours: a line break inserted for `maxWidth` inside a long word, a `textSuffix`
or a filled format field each add entries your string has no character for.

**The dynamic-font path may not touch the list at all.** There the list is
emptied and filled only under `trackDynamicTextCharacterEndPositions`
(`Pug.Other:PugText:RenderDynamicText:40`), and even inside that gate a prefix
whose `TMP_TextInfo` reports no characters adds nothing
(`Pug.Other:PugText:RenderDynamicText:47`). With the flag off, a text that never
rendered in a pixel face has an empty list: a nearest-entry search returns 0 for
every query, and every insertion silently goes to the **front** of the string. A
text that switched over while being typed into keeps the entries of its last
pixel render, and the search answers for a string that is gone.

**Two doors lead to that path, and only one of them is about language.**
`PugText.SetFont` tests `isWrittenToByUser` first
(`Pug.Other:PugText:SetFont:7`). If it is set, the face comes from
`TextManager.GetFontToUseForString` (`Pug.Other:PugText:SetFont:9`), which picks
whichever font matches the most characters of the current string, five pixel
faces first — and hands back the Thai *unicode* font, i.e. `SetDynamicFont`
(`Pug.Other:PugText:SetDynamicFont:1`), whenever that one matches strictly more
than the best of them (`Pug.Other:TextManager:GetFontToUseForString:81-94`). The
Thai setting is not consulted, so this door is open in **any** locale. It takes
a typed character that the Thai font has and none of those five does: Thai
letters, and going by the exported character tables also the euro, pound and
cent signs or an opening curly single quote (in `thinTiny` the closing one as
well). Only with the flag off does control reach `ShouldUseDynamicFont`
(`Pug.Other:PugText:SetFont:19`), whose test is `Manager.prefs.language == "th"`
(`Pug.Other:TextManager:ShouldUseDynamicFont:8`) — and which returns `false`
before ever getting there for text with `localize` off
(`Pug.Other:TextManager:ShouldUseDynamicFont:3-6`). The same line skips the call
for a text that lists the current language in `languagesToForceLatinFont`.

That last early return has an ironic consequence: a row that turns localisation
off for an entirely unrelated reason is thereby shut off from the Thai door too.
The protection is real, invisible in play, and easy to remove by accident.

**`Clear` never empties the list either.** It frees the pooled containers and
glyph renderers and clears `glyphs`, `glyphTransforms`, `glyphColorOverrides`
and `displayedTextString`, and in neither mode does it touch the list
(`Pug.Other:PugText:Clear:1-25`). Only the two render paths empty
`localCharacterEndPositions`, `PugFont.Render` and `RenderDynamicText` under its
flag, and `PugText.Render` returns early on an empty string
(`Pug.Other:PugText:Render(bool, …):29-33`) before either. So a field the player
has just emptied still carries the previous render's entries: `Count > 0` while
the text length is `0`. Any soundness check comparing the two counts has to
special-case empty text, or it reports a fault on every row that has been
emptied.

**Both caret-carrying input classes already insert at the caret**, not at the
end (`Pug.Other:RadicalMenuOptionTextInput:AppendString:37`; `TextInputField`
does the same, the chat's `AppendString` appends) — so a replacement has to
carry the insertion point over, or typing into the middle of a value starts
appending at its end instead. `currentCharIndex` itself is `private`
(`Pug.Other:RadicalMenuOptionTextInput:currentCharIndex:1`), but no reflection
is needed: `GetMarkerPosition()` returns it
(`Pug.Other:RadicalMenuOptionTextInput:GetMarkerPosition:3`) and
`MoveCharMarker(delta)` moves it, clamped to the text
(`Pug.Other:RadicalMenuOptionTextInput:MoveCharMarker:3-4`). Both are public
members of `TextInputInterface`. A mod that instead derives the index from the
caret's position trades an authoritative counter for one recomputed from glyph
metrics, which is what makes every divergence above load-bearing.

### The caret's x has a basis, and the render path sets it

The blinker's x is a basis plus a glyph offset, and the basis is three summands
rather than one: `Update` computes `pugText.transform.position.x +
pugText.dimensions.xMin + 1f / 32f` and only then adds the glyph end position
(`Pug.Other:RadicalMenuOptionTextInput:Update:11-12`). That addend is guarded:
outside `0 < currentCharIndex <= localCharacterEndPositions.Count` it
contributes `0f`. So an empty list collapses the caret onto the bare basis for
every index, indistinguishable from a caret genuinely at the far left. A list
that is merely short does so only past its end, and a stale one is worse to
spot: within its length it answers with the previous render's positions.

So anything recovering a caret index from a position has to subtract the whole
basis back off, and anything compared against a caret-derived number — a scroll
offset, a clamp, a hit test — has to stay in that same basis or the two quietly
disagree. This is not one screen's quirk: `TextInputField.Update`
(`Pug.Other:TextInputField:Update:1-9`) builds the same x basis for the other input class.

**`dimensions.xMin` is not zero by nature, and of the four paths a render can
take only one computes it from the alignment.** `PugText.Render` branches three
ways (`Pug.Other:PugText:OnProfanityChecked:3-21`), and an empty string
short-circuits before all of them with `dimensions = Rect.zero`
(`Pug.Other:PugText:Render(bool, …):32`). On the pooled pixel path
`PugFont.Render` sets `xMin` per horizontal alignment: `0 + rightToLeftXOffset`
for `left` (`Pug.Other:PugFont:Render:254`), `round(-width / 2) +
rightToLeftXOffset` for `center` (`Pug.Other:PugFont:Render:259`), `-width +
rightToLeftXOffset` for `right` (`Pug.Other:PugFont:Render:275`). On the dynamic
path `RenderDynamicText` takes it from TMP mesh bounds instead
(`Pug.Other:PugText:RenderDynamicText:39`), where the alignment enters through
the rect's pivot and TMP's own alignment rather than through a formula. And in
the non-pooled branch `pooledObj` is null, so the write at
`Pug.Other:PugFont:Render:293-296` never happens at all and `dimensions` keeps
whatever the previous render left in it.

A bound written as `dimensions.width - w` and one written as `dimensions.xMin +
dimensions.width - w` are therefore the same number for left-aligned text on the
pixel path, and different numbers otherwise — which is what makes a left-aligned
bench prove nothing about the general case. Whether a given `PugText` takes the
dynamic or the pixel path is decided by the two doors described under [glyph positions](#glyph-positions-are-not-string-positions);
pooled or not is its own `usePooledResources`, which every shipped text has on.

**No shipped language is right-to-left, and that is the whole of what keeps the
RTL machinery inert.** `rightToLeftXOffset` is added only while
`LocalizationManager.IsRight2Left && localized`
(`Pug.Other:PugFont:Render:12-14`). `UpdateStyleOverrides` separately mirrors
the alignment, `left` to `right` and `right` to `left`, on `IsRight2Left` alone
— a text with `localize` off is flipped too — for a text with
`invertHorizontalAlignment` set
(`Pug.Other:PugText:UpdateStyleOverrides:16-26`); 21 of the 149 prefabs in the
1.3.1.3-35bc export that carry the field set it. `IsRight2Left` is I2's, tested
against a 21-entry list (`ar-*`, `fa`, `he`, `ur`, `ji`), and none of the
thirteen shipped languages is on it (`en`, `de`, `fr`, `pt-BR`, `it`, `ja`,
`ko`, `ru`, `es`, `uk`, `zh-CN`, `zh-TW`, `th` — the codes of
`I2Languages.asset`; the export does not carry those of the language blocks the
next paragraph is about).

**Do not read the set as fixed.** The importer calls `ClearAllData()` — which
empties `mLanguages` — and rebuilds it from the `LanguageDataBlock`s in the
object database (`Pug.Other:I2TextDataBlockImporter:TryImport:57-60`), so the
asset's own thirteen are discarded first. `AddLanguage(name, code)` then writes
whatever code it is handed for a name it does not have yet, with no whitelist —
and a mod can reach it today, because CoreLib's localisation module calls
exactly that (`LocalizationModule.cs:LocalizationModule:AddTerm_Internal:4` in
the CoreLib source), on a source of its own that I2 merges into the list the
game offers. The flag follows the language in use
(`I2:LocalizationManager:SetLanguageAndCode:16`), so nothing changes until a
player selects an `ar`, `he`, `fa` or `ur` that some mod added. From then on
every authored `left` row with `invertHorizontalAlignment` is a `right` one, and
its `xMin` moves from `0` to `-width` without a prefab changing anywhere. The
inertness is a property of what happens to be installed and selected, not of the
code — see also [the localisation table's format](localisation.md).

**The flip follows the style a text woke up with, not the one it has.**
`UpdateStyleOverrides` runs on every `Render` before a glyph is laid out
(`Pug.Other:PugText:Render(bool, …):27`), and it tests three things. First, a
`styleOverrides` entry for the current language replaces `style` wholesale with
a copy of that entry's style (`Pug.Other:PugText:UpdateStyleOverrides:4-15`),
one that leaves out `wrapAtComma`, `outline`, `outlineColor` and
`supportColorTags` (`Pug.Other:PugTextStyle:GetCopy:3-20`). None of the 1,498
`PugText`s in the 1.3.1.3-35bc asset export carries such an entry, but a filled
list would undo every edit to `style` while that language is active. The flip's
two tests then read `defaultStyle`, the copy of `style` that `Awake` takes
(`Pug.Other:PugText:Awake:6`). A clone that woke up `left` or `right` with
`invertHorizontalAlignment` set — and an active clone wakes inside `Instantiate`
— is therefore re-mirrored from that value on every render, whatever its
`style.horizontalAlignment` says by then, and clearing
`style.invertHorizontalAlignment` stops nothing. One that woke up `center` is
never flipped.

Two kinds of edit do count. One is made before the clone wakes: kept inactive,
with neither `Render` nor `SetFont` called on it, since both run a missing
`Awake` themselves (`Pug.Other:PugText:Render(bool, …):18-20`,
`Pug.Other:PugText:SetFont:3-5`). The other is made on `defaultStyle` itself.
`PugTextStyle` is a class (`Pug.Other:PugTextStyle:2`), so the private field
holds the live object the flip reads, and the loader's checked reflection
reaches it: CoreLib fetches it through its `GetValue<T>` extension, a wrapper
around `API.Reflection.GetValue`, to colour a chat line
(`ChatWindowPatch.cs:ChatWindowPatch:SetColor:4-6`; see [resolving a private member](sandbox.md#reaching-a-private-member-resolving-it-is-only-half-the-job)).
Read from the source; no shipped language exercises it.

### The typing path repeats keys on a timer of its own

`Input.GetKeyDown` is an edge: one frame per press. CK's typing path is not.
While a field is active, `MenuManager.HandleTypingInput` polls its keys through
`MenuManager.IsKeyDown` (`Pug.Other:MenuManager:IsKeyDown:1-10`), which is a key-repeat:

```csharp
if (Input.GetKeyDown(keyCode) || (!checkOnlyOnPressedDown && Input.GetKey(keyCode) && (typingInputCooldown.isTimerElapsed || !typingInputCooldown.isRunning)))
{
    typingInputCooldown.Start(Input.GetKeyDown(keyCode) ? 0.3f : 0.05f);
    return true;
}
```

A held key therefore fires on the press, then again every 0.05 s after a 0.3 s
delay. Backspace, Delete, Tab and the two arrow keys all go through it
(`Pug.Other:MenuManager:HandleTypingInput:35`,
`Pug.Other:MenuManager:HandleTypingInput:39`,
`Pug.Other:MenuManager:HandleTypingInput:66`,
`Pug.Other:MenuManager:HandleTypingInput:70`,
`Pug.Other:MenuManager:HandleTypingInput:74`); Return and KeypadEnter pass
`checkOnlyOnPressedDown: true` (`Pug.Other:MenuManager:HandleTypingInput:43`),
which suppresses the repeat for them alone.

**So a patch on the typing path that triggers on plain `Input.GetKeyDown` fires
once while vanilla keeps going.** Hold the arrow key and the caret walks the
whole value while the mod's reaction to it happens a single time. Switching to
`Input.GetKey` is not the fix either: that fires *every* frame while vanilla
moves only on its own ticks, so anything the patch does to compensate for
vanilla's action is now wrong on all the frames in between.

**Carrying an equivalent timer is the obvious answer, and `typingInputCooldown`
is one field rather than one per key**
(`Pug.Other:MenuManager:typingInputCooldown:1`). Whichever *key* fires restarts
that same timer — not whichever branch, which is the tempting shorthand and is
wrong: `Start` sits inside `IsKeyDown`'s `if`
(`Pug.Other:MenuManager:IsKeyDown:6`), so a call returning false restarts
nothing, and the paste branch (`Pug.Other:MenuManager:HandleTypingInput:78`),
the `Input.inputString` branch (`Pug.Other:MenuManager:HandleTypingInput:82`)
and `Pug.Other:MenuManager:HandleTypingInput:43` reached through
`IsMenuBackButtonDown()` all claim a frame without any `Start` running. A
private copy receives none of those resets, so it drifts once a second key takes
a turn, and the two intervals become literals in the mod with nothing tying them
to the game's.

**The timer can be read instead of reproduced.** It is private, but Harmony
injects it: a patch parameter `TimerSimple ___typingInputCooldown` is loaded by
value, so reading `isTimerElapsed`, whose getter ticks the timer forward
(`Pug.UnityExtensions:TimerSimple:elapsedTime:1-8` and
`Pug.UnityExtensions:TimerSimple:Update:1`), leaves the game's own field alone.
Outside a patch, `API.Reflection` reaches it inside the sandbox (see [resolving a private member](sandbox.md#reaching-a-private-member-resolving-it-is-only-half-the-job))
and hands back a boxed *copy* as well. The copy belongs to the **route**, not to
the field: with `ref TimerSimple ___typingInputCooldown` the same injection
gives you the game's own field, where no such guarantee holds. A shipping
third-party mod, HealthBars, turns the reflection route's copy into a feature —
it reads the menu-selection cooldown of `InputManager`, fast-forwards the local,
and writes it back with `SetValue`, which is only necessary because the read was
a copy.

**Read it in a prefix.** Once an `IsKeyDown` call has returned `true`,
everything after it in that frame sees the post-`Start` state — `timer = 0f`,
`isRunning = true` (`Pug.UnityExtensions:TimerSimple:Start(bool):1-10`) — so
`isTimerElapsed || !isRunning` is false there whether or not it *had* been ready. A
prefix on `HandleTypingInput` reads it before any branch consumes it. That is
not the only workable shape: `IsKeyDown` is an ordinary private method with a
single declaration (`Pug.Other:MenuManager:IsKeyDown:1`), so a postfix on it
carries vanilla's own per-key verdict in `__result` and needs no timer at all.
That route has since been measured; it is described below, along with what a
foreign mod can do to the guarantee it rests on.

**What a prefix captures is only half of vanilla's condition, and dropping the
other half puts the bug back.** `Pug.Other:MenuManager:IsKeyDown:4` leads with
`Input.GetKeyDown(keyCode)`, which fires irrespective of the timer — so a patch
acting on the captured value alone goes silent on a press edge that lands while
another key's `Start` is still running, which is exactly the failure being
fixed. The mod's own test has to be `Input.GetKeyDown(key) || (captured &&
Input.GetKey(key))`.

That combination equals vanilla's per-key condition, and is an over-set of the
frames in which vanilla acts on that key, because a prefix cannot know which
branch will claim the frame: it reports ready in frames where Backspace
(`Pug.Other:MenuManager:HandleTypingInput:35`), Delete
(`Pug.Other:MenuManager:HandleTypingInput:39`), the Return branch
(`Pug.Other:MenuManager:HandleTypingInput:43`) or Tab
(`Pug.Other:MenuManager:HandleTypingInput:66`) takes it and no arrow moves at
all. Whether the surplus is harmless is a property of the patch and not of the
game — it is, for one that recomputes an absolute target from the current state;
it is not for one that steps relative to a remembered value, appends, plays a
sound, or sends anything, where a spurious fire at 20 Hz is its own defect.

**The postfix route removes that surplus for a vanilla install, and it has been
measured.** The chain holds seven `IsKeyDown` calls on six lines —
`Pug.Other:MenuManager:HandleTypingInput:35`,
`Pug.Other:MenuManager:HandleTypingInput:39`,
`Pug.Other:MenuManager:HandleTypingInput:43` twice, since Return and KeypadEnter
share a branch, `Pug.Other:MenuManager:HandleTypingInput:66` for Tab,
`Pug.Other:MenuManager:HandleTypingInput:70` and
`Pug.Other:MenuManager:HandleTypingInput:74` — and those are the only calls in
the assembly. So once Backspace claims the frame the arrows are never asked
about, and no arrow verdict exists to be surplus. What reading could not settle
is whether a private method this small survives the JIT: inlining is a known
Harmony pitfall, and a patch on an inlined callee binds cleanly and never fires.
Measured in game rather than argued, on 1.2.1.5 on 2026-09-06 — a postfix on
`Pug.Other:MenuManager:IsKeyDown:1` does fire, first observed call `Backspace ->
False`. The body is the same on 1.3.1.3, where the measurement has not been
repeated, but Mod Settings Menu's development version rests on that postfix
there. No other mod in the installed corpus patches it.

**"In the assembly" is the load-bearing qualifier, and a mod can break it.**
BetterTextInput ships an accessor assembly and calls `MenuManager.IsKeyDown`
from its own `HandleTypingInput` *prefix*, ahead of the chain that would have
short-circuited — for thirteen key codes, the two arrows among them. A postfix
cannot tell whose call it is answering, so with such a mod loaded an arrow
verdict can exist in a frame the game itself never asks about arrows. Whether a
clearing prefix runs after that probe is decided by Harmony priority, and by
load order only where both are equal: BetterTextInput declares none, so
`[HarmonyPriority(Priority.Low)]` on the clearing prefix settles it. That has to
be a prefix of its own: the one that notes the row for [Escape](#a-text-row-in-a-menu-radicalmenuoptiontextinput) needs
`Priority.First`. Mod Settings Menu keeps a single prefix at `First` and sorts
the stray verdicts out in its postfix.

**What comes back is far smaller than what the chain removes**, and the
difference is one argument: every one of those arrow probes passes
`checkOnlyOnPressedDown: true`, which gates off the `GetKey`-and-timer disjunct
at `Pug.Other:MenuManager:IsKeyDown:4` — the same opt-out Return and KeypadEnter
use. So they answer `true` on a press edge only: two stray verdicts, both in the
one frame of the physical press, against the 20 Hz repeat stream a held key
produces. Reading the two surpluses as the same thing overstates the hazard.

**The larger foreign hazard is not the postfix's at all — it is the shared
timer.** `typingInputCooldown` is one field
(`Pug.Other:MenuManager:typingInputCooldown:1`), and a foreign probe that
returns `true` restarts it through `Pug.Other:MenuManager:IsKeyDown:6`.
BetterTextInput probes `Escape`, `Home`, `End`, both vertical arrows, `A`, `C`
and `X`, none of which vanilla's chain asks about, so the timer is restarted in
frames it otherwise would not be — which moves the repeat schedule under a
**prefix** reading that same field just as much as under a postfix. It also
cancels vanilla's body outright on several of those branches, and its postfix
makes `HandleTypingInput` return `true` on every call. So a mod that reaches
into this path is a hazard to either shape; the qualifier above is about which
guarantee it breaks, not about which route is exposed.

**What the postfix does not give up is the press/repeat distinction**, which is
worth saying because the verdict looks like it must. `IsKeyDown` returns `true`
for the press edge and for every repeat through the same `return`
(`Pug.Other:MenuManager:IsKeyDown:7`), so `__result` on its own does not
separate them — but a postfix holds `keyCode` and runs inside the same
`MenuManager.Update()` frame, so `Input.GetKeyDown(keyCode)` there is vanilla's
own first disjunct and separates them exactly. The 0.3f/0.05f written at
`Pug.Other:MenuManager:IsKeyDown:6` is a second route to the same answer — it
lands in `TimerSimple.lifespan`, which is a public field
(`Pug.UnityExtensions:TimerSimple:lifespan:1`, assigned at
`Pug.UnityExtensions:TimerSimple:Start(float, …):3`) — but a narrower one than
it looks: the write sits inside the `if`, so it says nothing after a `false`
return, and the shared field may still carry another key's value. The keyCode
route has neither problem and needs no extra parameter.

So both shapes can reach both halves, and between them the press/repeat question
is about which is cheaper to ask rather than which is answerable. That is not a
claim that the two are equally precise: the prefix's verdict remains the over-set
described above, true of the frame rather than of a key, and that difference is
untouched by any of this.

**`IsKeyDown` also has a side effect worth knowing.** It sets
`typingActionWasClicked` from `GetKeyUp || GetKeyDown || GetKey`
(`Pug.Other:MenuManager:IsKeyDown:3`), and that flag gates the two branches at
the bottom of `HandleTypingInput` that reach `AppendString` at all — paste
(`Pug.Other:MenuManager:HandleTypingInput:78`) and `Input.inputString`
(`Pug.Other:MenuManager:HandleTypingInput:82`). So while any of those keys is
held, typed characters and paste are suppressed for that frame; the flag is
reset at the top of each call (`Pug.Other:MenuManager:HandleTypingInput:20`).

### Putting a line of your own into the chat

`ChatWindow.AddInfoText` renders a line in the local chat without the network,
but it takes a `MessageTextType` from a fixed enum and the prefab behind each
value holds the text. The overloads with a `string[]` can put words of yours
into that text's placeholders — `New item: {0}` — but no value gives you an
empty line to write freely. A value outside the enum fails in `AllocPugText`,
which indexes two private dictionaries by type
(`Pug.Other:ChatWindow:AllocPugText:3`, `Pug.Other:ChatWindow:AllocPugText:18`),
and `AddPugText` then indexes a third (`Pug.Other:ChatWindow:AddPugText:4`) —
all three filled by `Awake` from the prefab list
(`Pug.Other:ChatWindow:Awake:5-7`). Registering the value is enough to make it
work, and it needs no reflection:

~~~csharp
const ChatWindow.MessageTextType Mine = (ChatWindow.MessageTextType)29314;

[HarmonyPatch(typeof(ChatWindow), "AllocPugText"), HarmonyPrefix]
static void Prefix(ChatWindow.MessageTextType type,
    Dictionary<ChatWindow.MessageTextType, GameObject> ___textPrefabLookup,
    Dictionary<ChatWindow.MessageTextType, Queue<PugText>> ___activePools,
    Dictionary<ChatWindow.MessageTextType, Queue<PugText>> ___freePools)
{
    if (type != Mine || ___textPrefabLookup.ContainsKey(type)) return;
    ___textPrefabLookup[type] = ___textPrefabLookup[ChatWindow.MessageTextType.Received];
    ___activePools[type] = new Queue<PugText>();
    ___freePools[type] = new Queue<PugText>();
}

[HarmonyPatch(typeof(ChatWindow), "AllocPugText"), HarmonyPostfix]
static void Postfix(ChatWindow.MessageTextType type, ref PugText __result)
{
    if (type != Mine) return;
    __result.localize = false;            // the string is already final
    __result.localizePlaceholders = false;
    __result.SetText(text);               // before AddInfoText renders it
}
// then: Manager.ui.chatWindow.AddInfoText(Mine);
~~~

Private fields are injected by the `___name` parameter convention, so the
sandbox's ban on `AccessTools` costs nothing here. The line is rendered by the
vanilla path (`Pug.Other:ChatWindow:AddInfoText(string[], Rarity, …):6`), so it
stacks, wraps and fades like any other. Measured 2026-10-17 on 1.3.0.6-6e73:
four probe lines appeared and wrapped correctly in a locally started game; on a
client of a dedicated server a single line was sent, and it appeared. The
patched method is in `Pug.Other`, which the loader admits (see [the sandbox](sandbox.md)).

There is a shorter way that needs reflection instead of patches: the private
`ChatWindow.RenderText(string)` renders a finished string through the same path
(`Pug.Other:ChatWindow:RenderText:3-7`), and SceneBuilder calls it with
`API.Reflection.Invoke`. It also writes the text to the log, and what follows
below applies to it as well. Not tried here.

**A line added on joining is wiped before anyone sees it.** `ChatWindow.Update`
returns early while any menu is active (`Pug.Other:ChatWindow:Update:3`), and
character select counts as one. Its first update in the world finds the new
session's `NetworkCommSystem` and calls `ClearAll`
(`Pug.Other:ChatWindow:Update:24`), which removes every line already rendered.
So a mod reacting to the join — a sync arriving during character select — logs
its line and shows nothing. Measured 2026-10-20 on 1.3.0.6-6e73 against a
dedicated server: the line went missing every time. What worked was to queue
the text and add it from a postfix on `Update` once the private `commSystem`
(`___commSystem`) equals the client world's `NetworkCommSystem` and
`messageTextParent` is active. At that point `ClearAll` has already run. A line
queued for a session that has already ended should be dropped, or it surfaces
on the next join.

**Colouring that line is not simple: the obvious method fails once CoreLib's
command module is loaded.** Setting `style.color` (to `Color.yellow` and to an
amber) in the `AllocPugText` postfix produced **white** text in both cases,
against expectation: the fade effect reads `style.color` every frame
(`Pug.Other:PugTextEffectMaxFade:PugTextEffectLateUpdate:4`) and applies it
(`Pug.Other:PugTextEffectMaxFade:PugTextEffectLateUpdate:15`). The code points
at CoreLib, not at vanilla. CoreLib's command module patches the same method
with a postfix that turns every new chat line white
(`ChatWindowPatch.cs:ChatWindowPatch:OnAllocPugText:6`): its `style.color`
(`ChatWindowPatch.cs:ChatWindowPatch:SetColor:3`), the private `defaultStyle`,
and the glyphs (`ChatWindowPatch.cs:ChatWindowPatch:SetColor:8`). CoreLib
applies that patch when a mod loads the module
(`CommandModule.cs:CommandModule:SetHooks:3`). Refill Ore Boulders, installed in
the measured setup, loads it in `EarlyInit`, and the loader calls the first
`EarlyInit` only after it has compiled and patched every mod
(`PugMod.Loader:Loader:LoadScripts:84`, `PugMod.Loader:Loader:Reload:110`).
Harmony runs postfixes of equal priority in the order they were applied
(`0Harmony:PatchInfoSerialization:PriorityComparer:10`), so CoreLib's ran after
the probe's, and its white is the colour that stayed. That the run loaded the
module is inferred, not read: the mod was installed and switched on, but the
run's log was not kept.

Read from the code, vanilla on its own keeps a colour set there. The chat line's
prefab carries no per-language style (`ChatMessageText.prefab:92`), so
`UpdateStyleOverrides`, which `Render` calls before it lays out any glyph
(`Pug.Other:PugText:Render(bool, …):27`), leaves `style` as it is, and the
glyphs take their colour from it. The `AddInfoText` overload the recipe calls is
no cause either: it passes `setColorFromRarity: false`, so the rarity colour
that the long overload writes never comes into play.

The way round CoreLib is to colour the line after `AddInfoText` returns, the way
the long overload applies the rarity colour after the render — `style.color`,
then `SetTempColor`
(`Pug.Other:ChatWindow:AddInfoText(string[], Rarity, …):10-11`) — and the way
CoreLib colours its own replies
(`ChatWindowPatch.cs:ChatWindowPatch:SendMessage:8`). `AddInfoText` returns
nothing, so keep the `PugText` your `AllocPugText` postfix receives as
`__result`. Set a colour on every line, white included: a line comes back from
its pool with the style it last had (`Pug.Other:ChatWindow:AllocPugText:12`),
and without the command module nothing resets it. Measured 2026-12-20 on
1.3.1.3-35bc with a side-loaded probe in a local world, with CoreLib's command
module loaded: a line coloured this way stayed yellow in its style and its first
glyph for the three seconds the probe read them, and on a screenshot taken while
it faded, while the probe's uncoloured second line came out white.

The inline tag `[#RRGGBBAA]text[/]` does colour its span, but only when
`style.supportColorTags` is set on the instance
(`Pug.Other:PugFont:Render:118`), which the chat prefab leaves off
(`ChatMessageText.prefab:88`). The coloured span **stayed fully visible after
the rest of the line had faded out** — observed once, in one screenshot. The
code explains the observation: the fade applies its alpha through
`SetTempColor`, which skips every glyph a tag has coloured
(`Pug.Other:PugText:SetTempColor:18`), so a tagged glyph carries its own colour
and alpha and never fades. Treat that as read, not as seen: only the persisting
span was observed. The same skip applies to any pixel-font `PugText` with
`supportColorTags`, so a tag can also defeat a tint or dimming applied through
`SetTempColor` on a menu row. Core Keeper has no yellow option state to reuse:
`OptionActiveState` is `INACTIVE`, `ACTIVE`, `GRAYED_OUT`. Vanilla does have
yellow text: the chat's own talent-point line takes it from its prefab's style
(`ChatMessageTextNewTalentPoint.prefab:85`), the rebinding dialogs use the
inline tag, and elsewhere it is mostly plain `Color.yellow`, through
`SetTempColor` or as a tooltip line's colour.

## Rebindable keybinds

CoreLib's `ControlMappingModule` puts a real, rebindable action into **Options →
Controls → Mods**. It is a submodule: request it first, in `EarlyInit`, or every
call below throws.

### Always create your own category

```csharp
CoreLibMod.LoadSubmodule(typeof(ControlMappingModule));
int catId = ControlMappingModule.AddNewCategory("MyMod");   // != "Mods"
ControlMappingModule.AddKeyboardBind(
    keyBindName:     "MyMod-ToggleThing",
    defaultKeyCode:  KeyboardKeyCode.F1,
    /* modifiers … */
    categoryId:      catId);
```

**Trap: `categoryId: -1` gives you a header-less row.** `-1` is CoreLib's
default "Mods" bucket, and that one gets no sub-header, for two reasons. CoreLib
switches its name off: `AddNewCategory_Internal` sets `_showActionCategoryName =
(categoryName != "Mods")`. And the game never draws a label, name or
description, for the first section of a tab
(`Pug.ControlMapping:ControlMappingMenu:ChangeCategory:128`), which "Mods"
always is, because CoreLib registers it before anything else. The consequence
for you is a loose row at the top of the tab with no mod name and no
description. Any named category other than `"Mods"` gets the header.

Switching later works as far as the action goes: when your `AddKeyboardBind`
passes another category than the persisted one, CoreLib moves the action with
`ChangeActionCategory`. Its JSON keeps the old category, so this repeats on
every launch. Whether a key the player had already rebound survives the move is
**unverified**: Rewired keeps bindings per map category, and the new category
has a map of its own with the default key in it.

Actions created this way get an id `>= 1000` and live in your own action
category, which CoreLib tags `player`. Poll them by name:

```csharp
ReInput.players.GetPlayer(0).GetButtonDown("MyMod-ToggleThing");
```

`AddControllerBind` and `AddMouseBind` with the same name **and the same
`categoryId`** extend that one action onto other devices. Leave the id out and
the call moves the whole action into the "Mods" bucket, header-less row
included.

**Such a key is for gameplay, not for a menu.** CoreLib tags the matching map
category `gameplay`, and `RadicalMenu.Activate` switches every map with that tag
off while a world is loaded
(`Pug.Other:MenuManager:DisableDefaultMapCategory:3-10`), until the last menu
has closed. So inside a menu the poll above answers on the title screen only. Measured 2026-12-20 on 1.3.1.3-35bc with a side-loaded probe, keyboard and mouse only: in the title screen's options menu the action answered and its map was on; in a world's pause menu its map was off and the action stayed silent. What to use in a menu, and how to switch the map back on, is [below](#which-input-actions-you-can-use-inside-a-menu).

**Trap: do not mirror the key into your own config file.** Storing a
`KeyboardKeyCode` / `ModifierKey` in a `.cfg` just to seed
`ControlMappingModule.AddKeyboardBind(...)` looks tidy and is an anti-pattern:
after the seeding, the Controls menu (Rewired) is the sole authority. The moment
the player rebinds there, the config value has no effect at all — a silent
contradiction between two surfaces the player can both see. Pass the literal
straight to `AddKeyboardBind` and keep the key out of the config; QuickToolSwap
does it that way.

### The localisation terms CK derives

`ControlMappingMenu.GetCategoryLabelLocaKey(name, getName)` returns
`"ControlMapper/" + name + (getName ? "Category" : "Description")`. So for a
category named `MyMod` you ship three terms under a `ControlMapper:` namespace:

| Term | Renders as |
|---|---|
| `ControlMapper/MyModCategory` | the section header |
| `ControlMapper/MyModDescription` | the section subtitle |
| `ControlMapper/MyMod-ToggleThing` | the action's row label |

The menu looks the plain action name up first and falls back to the same term
with `PC` appended, whatever the device; either one will do. Note that the
description is a **category-level** label (CoreLib's own reads "Core Library
Commands"), not per-action — it stays correct as you add more binds.

### An unbound default renders the literal "None"

`AddKeyboardBind` always calls `keyboardMap.AddNewActionElementMap(..., keyCode:
defaultKeyCode)`; there is no branch that skips it for `KeyboardKeyCode.None`.
So a bind you registered as "unbound" still owns an `ActionElementMap`, and CK
renders that map's `elementIdentifierName`, which in game reads `"None"`. A
genuinely unbound CK action has **no map at all**: its row is drawn as usual and
the key cell stays blank.

The fix is to delete the forced None-map from the player's live maps in a
handler on `ControlMappingModule.rewiredStart`, which CoreLib invokes once
Rewired has started (subscribe with `+=` in `EarlyInit`). It has to run on every
launch, because your own `AddKeyboardBind` call seeds the map again each time:

```csharp
var action = ReInput.mapping.GetAction("MyMod-ToggleThing");
var maps = new System.Collections.Generic.List<ActionElementMap>();
rewiredPlayer.controllers.maps.GetElementMapsWithAction(action.id, false, maps);
foreach (var aem in maps)
    if (aem.controllerMap != null
        && aem.controllerMap.controllerType == ControllerType.Keyboard
        && aem.keyCode == KeyCode.None)   // UnityEngine.KeyCode, NOT Rewired.KeyboardKeyCode
        aem.controllerMap.DeleteElementMap(aem.id);
```

**Trap: `ActionElementMap.keyCode` is a `UnityEngine.KeyCode`.** Rewired's
`KeyboardKeyCode` is a *different* type; comparing the two is a `CS0019` compile
error. The `Keyboard` + `keyCode == None` guard never removes a real rebinding:
a real keyboard bind has a non-`None` keyCode, and a mouse or controller
rebinding is a different `controllerType`.

### What is stored where, and by whom

Three independent layers make a CoreLib bind work, all under CoreLib's
`ControlMapping/`:

1. The action and its `ActionElementMap` go into **Rewired's `UserData`** —
   this is what makes the bind functional and rebindable.
2. A `CategoryLayoutData` entry is appended to CoreLib's shared
   `modCategoryLayout` — the data behind a *visible* section, added only when
   the category is newly created.
3. A Harmony **prefix on `ControlMappingMenu.Initialize`** injects
   `modCategoryLayout` into CK's `_mappingLayoutData`.

The patch target and the layout field are still there under the same names on
1.3.1.3. All of it writes private game fields by reflection, though, and CoreLib
had to follow one rename between its last two installed builds, so after a game
update check the CoreLib version first. Of the two symptoms, a missing *header*
is the rule above. A missing *row* means the action is not user-assignable, i.e.
your `AddKeyboardBind` call did not run this launch.

CoreLib persists its own registries as JSON in the game config filesystem under
`mods/CoreLib/`:

| File | Contents |
|---|---|
| `KeyBindsCategories.json` | `{"Mods":[100,100],"CoreLib":[101,101],…}` |
| `KeyBindsActions.json` | `{"MyMod-ToggleThing":[actionId, categoryId], …}` |

Renaming an action leaves an orphan entry under the old name. It stays
invisible, because CoreLib re-creates persisted actions as not user-assignable
and only a mod's own call enables them. The log follows the same order (`[Core
Library - Control Mapping]`): from the second launch on, every persisted
category and action is first logged as `Added New Category/Action: …
(Disabled)`, and the mod that owns it then logs `Enabled Category: …` / `Enabled
Action: …`. The suffix alone is normal; for your own category or action a
missing `Enabled` line is the fault. Entries of removed mods, and the "Mods"
bucket while nobody uses it, never get one.

## The menu hint bar

The footer strip that reads "Navigate / Select / Back" is `MenuHelperButtons`, a
singleton on the menu manager. It is **not** the gameplay `InGameButtonHintsUI`.
Its list comes from `RadicalMenu.GetHelpButtonsToShow()`, asked **every frame**
while an option is selected or the menu sets `UseCustomHelpButtons`, and the bar
is redrawn when the answer changes — so an override of yours can make it
contextual per row. The base implementation already is: it drops SELECT while
the selected option cannot be activated. CK's own overrides vary by other state,
`RadicalPopUpMenu` by the number of options, `ControlMappingMenu` by the input
device. The hooks are:

- `RadicalMenu.UseCustomHelpButtons` — override to `true`
- `RadicalMenu.GetHelpButtonsToShow()` — return the set to display
- `RadicalMenu.OnSelectedOptionChanged()` — an empty `protected virtual`, yours
  to use; it also runs when the selection is cleared, with `selectedIndex` at
  `-1`

**Trap: the vocabulary is a closed enum and you cannot extend it.**

```csharp
enum HelpButtonTypes { NAVIGATE, SELECT, BACK, REFRESH, OPENPROFILE, RESET_DEFAULTS, CALIBRATE }
```

Each of the seven maps to a serialized GameObject slot carrying a **baked
per-platform glyph**. There is no clean way to add an eighth.

**One of the seven is close to unclaimed.** `RESET_DEFAULTS` is fully wired:
`MenuHelperButtons.Awake` registers it in `helpButtonToGameObject`
(`Pug.Other:MenuHelperButtons:Awake:8`) with a complete `HelpButton` — a `root`
GameObject, an `InputDependentSprite` and a `description` `PugText` carrying
`textString: Menu/Reset` with `localize: 1`, a term that exists in
`I2Languages.asset`. (The slot no vanilla menu shows at all is `OPENPROFILE`,
whose keyboard glyph is an ESC cap.) So if your prompt *means* what the slot is
named, request it and take the per-platform glyphs and the translation for free.
The glyphs are fixed artwork, though: an `R` key cap on the keyboard, the
Y/Triangle button on a pad. Your menu has to react to exactly those two.

**Two vanilla menus request it, and no C# file says so.** The only two mentions
of `RESET_DEFAULTS` in any assembly are the enum member and that registration —
which is why this passage used to call the slot unused. It is not:
`ControlMappingMenu` returns it from `GetHelpButtonsToShow()`
(`Pug.ControlMapping:ControlMappingMenu:GetHelpButtonsToShow:1-9`), which hands
back two `[SerializeField]` lists verbatim, and the values live in the prefab
(`ControlMappingMenu.prefab:2459-2460`):

```
_helpButtonList:           0600000005000000000000000100000002000000
_helpButtonListNoJoystick: 05000000000000000100000002000000
```

As little-endian int32 that is `[6,5,0,1,2]` and `[5,0,1,2]` — CALIBRATE,
**RESET_DEFAULTS**, NAVIGATE, SELECT, BACK. The calibration menu it opens
carries the first list as well (`ControlMappingMenu.prefab:4578`). The Controls
screen really does show a reset prompt, and it acts on it
(`Pug.ControlMapping:ControlMappingMenu:ResetDefaults:1-4`).

**The general lesson is worth more than the correction.** A grep across every
decompiled assembly is the right test for "is there a code path?" and still does
not answer "is this used?" — anything set through a serialized field, public or
`[SerializeField]`, is invisible in a decompile and lives only in prefab, asset
or scene YAML. The same shape appears elsewhere in this chapter:
`DropdownUIElement`'s `ToggleDropdownList()` has no C# caller either and is
reached solely through a prefab `onLeftClick` UnityEvent. When a decompile says
"nobody calls this", check the prefabs before believing it. (Scenes are not part
of the extraction, so a miss there proves nothing.)

Using the slot in your own menu remains fine — the screens are separate, and
`GetHelpButtonsToShow()` is per-menu. What the correction removes is only the
idea that the slot is free real estate.

When no slot fits your prompt — "[Y] Toggle view" and the like — **roll your own
hint object**: a `PugText` plus a sprite, parented under your own menu, toggled
with `SetActive` from `OnSelectedOptionChanged`. (No mod here has built one in a
menu yet; ItemBrowser draws its own in its window.) What you must not do is
repurpose a slot whose label means something else: the label object is one for
all menus, so a text you put there also shows up on every vanilla screen that
requests the slot.

**Trap: never call `base.GetHelpButtonsToShow().Add(...)`.** The base
implementation returns `Manager.menu.defaultHelpButtons` only when
`CanActivateCurrentOption()` is true — a **public field on the menu-manager
singleton**, and the very list instance every menu without an override of its
own is handed — and the menu's own private `helpButtonsNoSelect` otherwise. An
`Add` on the shared list therefore mutates global state permanently, and because
the override runs every frame, the list grows by one or two entries a frame
while an activatable row is selected. The damage outlives your menu: the pause
menu and the options menu are handed the same list, and at the next redraw the
duplicates push its prompts out of place, off the screen by the arithmetic of
`AlignActiveButtons` (read from the source). Copy whichever list you get before
you touch it. `MenuHelperButtons.UpdateShowingButtons` stores the reference it
is handed and compares the next frame's list against it with `SequenceEqual`, so
an in-place edit is invisible to that check and the bar stops refreshing as
well.

### Never rewrite a list you have handed to `GetHelpButtonsToShow()`

The bar is refreshed every frame, so returning a freshly allocated `List` from
that override looks wasteful and the obvious fix is one reused field that you
refill. **That fix silently freezes the bar.**

`MenuHelperButtons.UpdateShowingButtons`
(`Pug.Other:MenuHelperButtons:UpdateShowingButtons:1`) keeps the list it is
handed **by reference** — `currentButtonsToShowing = buttonsToShow`
(`Pug.Other:MenuHelperButtons:UpdateShowingButtons:8`) — and its early-out asks:

```csharp
if (… && currentButtonsToShowing.SequenceEqual(buttonsToShow) && …)
    return;
```

Hand back the same instance and that comparison asks whether a list equals
itself, which it does however much was written into it meanwhile. The footer
then keeps what it last drew until something else in that condition changes. Two
buffers used alternately fail as well, seen in game on 2026-08-30: CK stores
only the list it actually *redraws* from, so a change that lands on that
buffer's turn is missed — and with `UseCustomHelpButtons` set and an option
selected the override runs twice a frame, which hands the bar the same buffer
every time.

So either allocate — it is a handful of enum values, and `UpdateShowingButtons`
builds its own `List<HelpButton>` on every real update anyway
(`Pug.Other:MenuHelperButtons:UpdateShowingButtons:20`) — or keep one unchanging
list per state and hand over whichever applies, as `ControlMappingMenu` does.

**Why this hides so well:** the bar corrects itself now and then. The same
early-out also compares `systemPrefersKeyboard`, which changes between a
controller on one side and keyboard or mouse on the other; and when the pointer
clears the selection, a menu without `UseCustomHelpButtons` is handed
`defaultHelpButtons`, whose contents may differ. Either can force a redraw, so a
frozen bar looks like it is tracking the input rather than being stuck. It was
diagnosed twice wrongly on that basis (2026-08-30) before the buffering was
ruled out, and it only becomes visible at all once two rows of one menu produce
*different* prompts; while every row asks for the same set, a frozen bar is
indistinguishable from a working one.

### Placing something against the bar

The bar hangs off the UI camera itself. `MenuHelperButtons` is a direct child of
`UI Camera` at local `(0, 0, 10)` — world `z = 0`, with the camera at `z = −10` —
and its `container` sits at local `y = −7`, so the bar's centre line runs 7
units below the centre of a screen ±8.4375 high (`Global Objects (Main
Manager).prefab`). Each button is a root at `y = 0` in that container, with its
glyph centred on the root and its label to the right.

**The right end stays near `x = 13` and the bar grows leftwards.**
`UpdateShowingButtons` puts every shown root at `x = 13`
(`Pug.Other:MenuHelperButtons:UpdateShowingButtons:31`); `AlignActiveButtons`
then walks the list from its last entry to its first and moves each root left
by its own half glyph and label plus everything after it, with 0.875 between
buttons, in 1/16 steps (`Pug.Other:MenuHelperButtons:AlignActiveButtons:35-45`).
So even the last root leaves `x = 13`, and it is the last label that ends near
there. The last entry of the list the bar is handed is the right-most button.
That list is the top menu's `GetHelpButtonsToShow()` only when the menu sets
`UseCustomHelpButtons` or has an option selected, and `defaultHelpButtons`
otherwise (`Pug.Other:MenuManager:UpdateHelperButtons:14`,
`Pug.Other:MenuManager:UpdateHelperButtons:21`); with no menu open it is
`Manager.sceneHandler.helpButtonsToShow`
(`Pug.Other:MenuManager:UpdateHelperButtons:27`). Where the left end lands
depends on that list and on how long its translated labels are.

**The top edge is set by the glyphs, and the prefab does not say how tall they
are.** An `InputDependentSprite` picks each glyph per input device, in one of
two kinds. Every controller glyph, and the keyboard's Navigate glyph, is a 20 ×
23 px sprite drawn at native size (`Simple`) — 1.4375 units, so its top is at
`−7 + 0.71875 = −6.28125`. Every other keyboard glyph is a key cap:
`UpdateTextInsideButton` switches its renderer to `Sliced` and sizes it to the
key's label plus `(0.5, 0.25)`
(`Pug.Other:InputDependentSprite:UpdateTextInsideButton:19-20`), which with the
shipped fonts stays below the 23-px glyphs. The serialised `m_Size` matches
neither kind: it reads `1.375 × 1.875` on the Navigate renderer and `1 × 1` on
the others. At runtime a key cap overwrites it, and every `Simple` glyph —
Navigate included — gets `1 × 1` written back
(`Pug.Other:InputDependentSprite:UpdateTextInsideButton:29-30`). Drawing ignores
that value; the spacing above does not, because `AlignActiveButtons` takes each
half glyph from `size.x` (`Pug.Other:MenuHelperButtons:AlignActiveButtons:38`,
`Pug.Other:MenuHelperButtons:AlignActiveButtons:44`), so a 20-px glyph is spaced
as if it were 16 px wide. Taking the serialised 1.875 as the glyph height puts
the edge at `−6.0625`, 3.5 px above anything drawn. Read the renderers instead —
`sprite.bounds` for a `Simple` one, `size` for a `Sliced` one.

**All of it is public, so no reflection is involved.**
`Manager.menu.menuHelperButtons` (`Pug.Other:MenuManager:menuHelperButtons:1`)
holds one `HelpButton` per slot in the public fields `navigate`, `activate`,
`back`, `refresh`, `openProfile`, `resetDefaults` and `calibrate`
(`Pug.Other:MenuHelperButtons:31-43`); `HelpButton` is a public nested class
whose `root`, `inputDependentSprite` and `description` are public fields
(`Pug.Other:HelpButton:4-8`); and `InputDependentSprite.GetSpriteRenderer()` is
public as well (`Pug.Other:InputDependentSprite:GetSpriteRenderer:1`).

**Every refresh the bar does not skip costs it a frame.**
`MenuManager.LateUpdate` refreshes it (`Pug.Other:MenuManager:LateUpdate:3`),
and `UpdateShowingButtons` skips only when the list, `showKeyHints`, the
language, keyboard-versus-controller and the Select variation all match the
previous call (`Pug.Other:MenuHelperButtons:UpdateShowingButtons:3`). Otherwise
`AlignActiveButtons` switches every shown root off, waits for the end of the
frame and switches them back on
(`Pug.Other:MenuHelperButtons:AlignActiveButtons:7-15`), then waits up to five
more frames for every label to have a width before it moves anything
(`Pug.Other:MenuHelperButtons:AlignActiveButtons:16-33`). A menu opening with
other buttons than the last one showed, a selection moving onto a row that asks
for other buttons or onto an on/off toggle, a switch between keyboard and
controller, a language change — each costs one frame without a bar, and a
measurement of the *active* renderers gives the previous state before that
`LateUpdate` and none after it.

Measuring all seven glyphs, shown or not, gets past the empty frame, but a
hidden glyph is not kept current. Its sprite and size are refreshed by
`InputDependentSprite.Update` (`Pug.Other:InputDependentSprite:Update:3`), which
an inactive root does not get, and by `UpdateShowingButtons` for the listed
buttons only (`Pug.Other:MenuHelperButtons:UpdateShowingButtons:31-32`), so a
hidden glyph keeps the device it was last refreshed under, which can be as old
as the one at start-up, or the prefab's default. The edge still comes out at `y
= −6.28125` in the camera's frame on either device, because Navigate's glyph is
a 23-px sprite in every setting, the prefab's default included, and no glyph is
taller. The blink is read from the source. The edge was checked in game only
coarsely: on 1.3.0.6-6e73 under CrossOver, a box whose lower edge sat 0.25 above
the edge measured this way cleared the bar on two different menus, in one mod.
That shows the bar's top lies below the box and no more — 0.25 is wider than the
0.21875 between `−6.28125` and `−6.0625`, so it does not tell the two apart.

## Which input actions you can use inside a menu

**Take `OpenProfile`, Rewired action id `223`.** Of the menu face-button actions
it is the only one vanilla never evaluates anywhere. The id appears twice: its
`RewiredConsts` definition (`Pug.Other:Action:OpenProfile:2`), which is how you
reach it, and a single evaluation inside
`InputManager.IsOpenProfileButtonDown()`
(`Pug.Other:InputManager:IsOpenProfileButtonDown:5`) — and *that* method has
zero callers in the whole decompile. So no vanilla code reacts to it. Another
mod can (Mod Settings Menu does, on its own screen only), and the same button
also raises `220` and `300`.

**`MenuSecondaryActivate`, action id `221`, is the fallback.** It is free inside
a normal settings menu, but not unpolled: `ModIOBrowserInputCapture` reads it
(`Pug.Other:ModIOBrowserInputCapture:HandleInputReceiver:8-10`) to fire
`InputReceiver.OnAlternate()` while the mod.io browser has focus. Use it when
223 is taken.

Both are category `"Menu"` and both are `RewiredConsts.Action` constants in
`Pug.Other`; `221` is additionally mirrored as
`CoreKeeperInput.Action.MenuSecondaryActivate` in `PugMod.SDK.Runtime`. Both are
bound by default to a controller face button, and polled the same way:

```csharp
Manager.input.GetButtonDown(223);
```

For 223 the public `IsOpenProfileButtonDown()` is the better call: it also
respects `systemEnabled`, the switch CK uses to silence menu input, which
`GetButtonDown` ignores.

**The position is fixed, the label is not.** Both joystick maps of the shipped
Rewired Input Manager asset bind `221` to element 7 and `223` to element 8 of
the same gamepad template. What is printed there depends on the brand — on a
PlayStation pad in game, 223 was Triangle and 221 Square. So a hint that names a
face button ("[Y] Toggle view") is only right for one brand; use a per-platform
glyph, or read the element back at runtime rather than hardcoding it.

**No keyboard default, and no way for the player to add one.** `223` is
controller only; `221` is also in the asset's mouse map, on the button after
left and right, so a wheel click should raise it too. The Controls screen lists
only the action categories named in its layout assets, and `Menu`, `Debug` and
`ControlMapperUI` are in none of them. Those three are the ones tagged `system`;
everything it does list is tagged `player`, so "only `player`-tagged categories
are rebindable" holds in effect, though the screen never reads the tag. You
*can* write a keyboard default onto 221 directly through Rewired's `UserData`,
but the result is invisible, non-rebindable, global and of uncertain
persistence.

**The maps behind these actions are always on.** The asset gives Rewired's
System player maps of `Menu` (`_id: 1`), `Debug` (`_id: 2`) and
`ControlMapperUI` (`_id: 4`), all enabled, and
`Manager.input.GetButtonDown(int)` asks that player for every action in a
`system` category (`Pug.Other:InputManager:GetButtonDown:7-9`). What an open
menu switches off inside a world is `Default` and the maps tagged `gameplay`
(`Pug.Other:MenuManager:DisableDefaultMapCategory:7-10`), and these three carry
no such tag. Two things follow:

- A poll on 221 or 223 also answers with **no** menu open. Gate it on your own
  screen being the top menu.
- `ResetDefaults = 300` is not out of reach by its category, as this section
  said until 2026-12-20. It sits in `ControlMapperUI`, and vanilla polls it on
  the Controls screen
  (`Pug.ControlMapping:ControlMappingMenu:PollForInput:1-19`) and in the
  calibration menu only. But it answers in an ordinary menu too, on the `R` key
  and, by the asset, on the pad button 223 uses — which is what the
  `RESET_DEFAULTS` glyphs draw, and it has the keyboard default 223 lacks.
  Measured 2026-12-20 on 1.3.1.3-35bc with a side-loaded probe, keyboard and
  mouse only: `R` raised 300 in the title screen's options menu and in a world's
  pause menu; the pad button was not tried. Vanilla uses it for resets only, of
  every binding on the Controls screen and of one axis in the calibration menu,
  so keep it for a reset of your own.

**A rebindable key in your own menu needs its map switched back on.** A CoreLib
action is visible and rebindable in Controls, but its map is tagged `gameplay`,
so a menu opened inside a world switches it off ([above](#always-create-your-own-category)); until 2026-12-20 this
section recommended the action without saying so. By the source,
`Manager.input.EnableControlMap("MyMod")`
(`Pug.Other:InputManager:EnableControlMap:1`) after `base.Activate()` turns that
one map back on; it is the call the game itself uses once the last menu has
closed. Measured 2026-12-20 on 1.3.1.3-35bc with a side-loaded probe, keyboard
and mouse only: in a world's pause menu the probe's own map was off and its
action silent; after the call the map was on and the action answered. That it
stays on when another menu opens above yours was not tried, and from the source
it does not. Mod Settings Menu's development version reads
`Input.GetKeyDown(KeyCode.R)` instead, and action 223 for the pad, gated on its
screen being the top menu. That works, and the key is neither shown nor
rebindable in Controls.

## Redirecting menu input — how a "mode" is possible

A mod screen sometimes needs directional input to mean something other than
"move the selection" for a while: grab a row and move it, nudge a value, aim
something. That is a **mode**, and it is reachable without a Harmony patch —
but only on the keyboard/controller path, and only because of how CK routes
input.

**`MenuManager.UpdateInputAndApplyToCurrentMenu`
(`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:1`) leaves the meaning
of an input to the menu.** It reads the input, applies its cooldowns, lets an
open dropdown have Back, and hands every other case to a method on the top menu
— `SelectNextIndex()`, `SelectPrevIndex()`, `SkimLeft()`, `SkimRight()`,
`OnCloseMenuRequest()`, `CanActivateCurrentOption()`. Whoever owns the menu
therefore owns the input, and a `RadicalMenu` subclass can reinterpret it by
overriding what the dispatcher calls. What is reachable:

| Lever | Where | Reachable from a mod |
|---|---|---|
| `RadicalMenu.SelectNextIndex` / `SelectPrevIndex` | `Pug.Other:RadicalMenu:SelectNextIndex:1` / `Pug.Other:RadicalMenu:SelectPrevIndex:1` | **`public virtual`** — override to reinterpret ↑/↓ (←/→ in a menu with `placeOptionsHorizontally`) |
| `RadicalMenu.OnCloseMenuRequest` | `Pug.Other:RadicalMenu:OnCloseMenuRequest:1` | **`public virtual`** — return `false` to swallow Back (Escape, Backspace, B, the right mouse button) and Start without popping |
| `RadicalMenuOption.CanBeDeselected` | `Pug.Other:RadicalMenuOption:CanBeDeselected:1` | **`public virtual`**, default `true`, **no override anywhere in the game** |
| `RadicalMenu.SkimLeft` / `SkimRight` | `Pug.Other:RadicalMenu:SkimLeft:1` / `Pug.Other:RadicalMenu:SkimRight:1` | `internal`, not virtual — **unreachable**; they forward to the *option*'s `OnSkimLeft/Right`, which is the way in, after neighbour navigation where `useUIElementsForNavigation` is on |
| `RadicalMenu.CanChangeIndex` | `Pug.Other:RadicalMenu:CanChangeIndex:1` | `protected`, not virtual — callable, not overridable |

**Returning `false` from `OnCloseMenuRequest` skips the sound and the activation
cooldown along with the pop**
(`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:31-35`). An override
that handles Back itself, say from a page to a list in the same screen, has to
add both to behave like vanilla (used on 1.3.1.3 on 2026-12-20; Esc was seen to
lead back, the sound was not noted):

```csharp
AudioManager.SfxUI(SfxID.FIXME_menu_select, 0.4f, reuse: false, 1f, 0f, playOnGamepad: true);
Manager.input.StartMenuActivationInputCooldown();
```

**Vanilla does this itself.** Since 1.3 `ModListMenu` is the model: while a row
is grabbed by activating it, its `SelectNextIndex`/`SelectPrevIndex` overrides
move the row instead of the selection
(`Pug.Other:ModListMenu:SelectNextIndex:3-5`), and its `OnCloseMenuRequest` ends
the drag and returns `false` (`Pug.Other:ModListMenu:OnCloseMenuRequest:3-6`).
`RadicalCreditsMenu` returns `false` from both directional methods
(`Pug.Other:RadicalCreditsMenu:SelectNextIndex:1`,
`Pug.Other:RadicalCreditsMenu:SelectPrevIndex:1`), so that up and down scroll
the credits instead of selecting. The pattern is CK's, not an exploit of it.

**The text field and the dropdown are built differently.** They sit outside the
menu. `MenuManager.Update` hands everything to a focused
`InputManager.activeInputField` (`Pug.Other:InputManager:activeInputField:1`)
before it calls the dispatcher at all (`Pug.Other:MenuManager:Update:21`), and
the dispatcher lets an open `activeDropdown`
(`Pug.Other:InputManager:activeDropdown:1`) have Back before it asks the menu.
Both are `{ get; private set; }` properties with public setters beside them,
`SetActiveInputField` and `SetActiveDropdown`, so you can register an object of
your own — CoreLib and StoragePlus do, with text fields that implement
`InputManager.TextInputInterface`. What a mod cannot do is add a third such
channel; the override route above is its replacement, and it lands one step
later in the same dispatcher.

**`CanBeDeselected` is the one lever nothing in the game uses.** It gates
`CanChangeIndex()`, which `SelectNextIndex`, `SelectPrevIndex`,
`SelectOptionIndex` and `DeselectAnyCurrentOption` call first, so a row
returning `false` keeps the menu's `selectedIndex` against arrows and pointer
alike. It does not hold the pointer: a hovered row still becomes
`currentSelectedUIElement`, sounds, and is activated by a left click.
`SkimLeft`/`SkimRight` do not ask it and still reach the row. Note what that
does *not* do: it makes `SelectNextIndex` return early, so the mode gets no
input from it either — useful as a second lock, not as the mechanism.

### CK's own mode idiom: `handleNavigationInternally`

The overrides above are one way in. **CK's own is a public flag on the option**
— `RadicalMenuOption.handleNavigationInternally`
(`Pug.Other:RadicalMenuOption:handleNavigationInternally:1`). While it is set,
`SelectIndexInDirection` (`Pug.Other:RadicalMenu:SelectIndexInDirection:1`)
hands the direction to that option's `NavigateInternally(Direction.Id)` instead
of moving the selection. The base implementation
(`Pug.Other:RadicalMenuOption:NavigateInternally:1`) returns `false`, so an
option that sets the flag and overrides nothing simply **swallows** navigation —
which is a usable mode all by itself.

`RadicalOptionsMenuOption_Slider`
(`Pug.Other:RadicalOptionsMenuOption_Slider:1`) is the worked example, and it is
a grab mode in everything but name: a serialized
`_requiresActivationForAdjustment`, and `OnActivated` toggling `_isActive` →
`handleNavigationInternally = true`, plus a colour change for feedback. Activate
to enter, activate again to leave; the flag then goes back to the value `Awake`
stored in `_originalInternalNavigation`. It also leaves when the option is
*deselected* (`Pug.Other:RadicalOptionsMenuOption_Slider:OnDeselected:4`), the
part a copy must not leave out, since the pointer can take the selection away.
←/→ keeps working because `SkimLeft/Right` fall through to the option after
`NavigateInternally` declines.

To move a *sub-element* rather than swallow input, copy the player list
(`Pug.Other:ListConnectedPlayers:NavigateInternally:1`): ask
`GetAdjacentUIElement` on the currently selected child and call `Select()` on
the result.

**Redirecting focus onto a child is something you do yourself, in
`OnSelected()`.** The player list calls `Select()` from its own `OnSelected()`
override (`Pug.Other:ListConnectedPlayers:OnSelected:1-19`): on a button of its
first row, or, when the option being left answers `GetInternalOption()`, as
another player list does, of the row nearest to that
(`Pug.Other:ListConnectedPlayers:OnPreSelected:1-20`). To return to the *last*
child, store it yourself and select that one. There is no framework hook that
asks an option "who should get focus now?" on the way in.

> **`GetInternalOption()` is not that hook**, and it reads exactly as if it
> were. It has one production call site in the whole game
> (`RadicalMenu.SelectOptionIndex`, `Pug.Other:RadicalMenu:SelectOptionIndex:14`), and it is asked of the option
> being **left**, not the one being entered:
>
> ```csharp
> previousInternalOption = menuOptions[selectedIndex].GetInternalOption();  // leaving
> ...
> menuOptions[index].OnPreSelected(previousInternalOption);                 // entering
> ```
>
> `RadicalMenuOption.OnPreSelected` (`Pug.Other:RadicalMenuOption:OnPreSelected:1`) is an empty virtual, so unless
> the entering option overrides it the value is computed and thrown away. Its
> real purpose is positional: the player list uses the previous element's
> `transform.position` to enter at the nearest row. Override
> `GetInternalOption()` expecting it to steer focus on entry and you get code
> that runs, looks reasonable and does nothing.

**`SelectOptionIndex` runs `OnSelected()` before `OnSelectedOptionChanged()`**
(`Pug.Other:RadicalMenu:SelectOptionIndex:1-21`), which decides where
per-transition state can live. Anything `OnSelected()` clears is gone before the
screen-level hook sees it; anything the screen wants an entering row to know has
to be handed over **before** `Select()` is called on it, not afterwards.

Where a "which child was I on" memory *can* live is the other half: the player
list caches on the option itself, which works only because its rows survive. A
screen that tears its rows down and rebuilds them (see [long lists](#long-lists-the-recycler-to-copy-is-craftingselectorui)) has to keep
the value one level up, on the screen, and write it onto the fresh option
**before** selecting it — the row is gone by the time it could remember
anything.

### An unregistered sub-element must not be a `RadicalMenuOption`

The vanilla sub-elements this pattern comes from are `ButtonUIElement`s
(`Pug.Other:ButtonUIElement:1`) — plain `UIelement`s. That is load-bearing,
because `UIelement.Select()` ends in `UIManager.OnUIElementSelected`, which
routes on one property (shortened;
`Pug.Other:UIManager:OnUIElementSelected:8-14`):

```csharp
if (!currentSelectedUIElement.isMenuOption) currentSelectedUIElement.OnSelected();
if (currentSelectedUIElement.isMenuOption)  Manager.menu.SelectOption(currentSelectedUIElement);
```

`UIelement.isMenuOption` is `false` (`Pug.Other:UIelement:isMenuOption:1`);
`RadicalMenuOption` overrides it to `true`
(`Pug.Other:RadicalMenuOption:isMenuOption:1`), and it is the only override in
the game. `MenuManager.SelectOption` (`Pug.Other:MenuManager:SelectOption:1`)
looks the element up in the **top menu's** `menuOptions` and, when it is not
there, does nothing at all — silently, no log.

So a `RadicalMenuOption` created as a child of a row after the menu's `Awake`,
and never added to `menuOptions`, can be `Select()`ed all day:
`currentSelectedUIElement` moves to it, and **`OnSelected()` never fires**.
Selection markers stay hidden and any state that override was meant to record is
never written, while navigation looks like it is working. Either derive such a
child from `UIelement`, override `isMenuOption => false` on it and say in a
comment why, or register it and let it be an option in its own right. One that
is already in the prefab is registered whether you want it or not:
`RadicalMenu.Awake` collects it, and it becomes an entry of the menu's own.

> ⚠️ **This path is only reachable when the menu has
> `useUIElementsForNavigation: 1`.** `SelectNextIndex`/`SelectPrevIndex` consult
> `SelectIndexInDirection` only then; on the index-based path the flag is never
> read. Fifteen shipped prefabs set it, among them the pause, join-game, world
> and character menus and `ControlMappingMenu` — and **`UISettings.prefab` is not
> one of them**, nor does any of its options set `handleNavigationInternally`. A
> screen cloned from the options menu therefore starts on the index path and has
> to be switched over deliberately, which also changes how every existing row is
> reached (see § "Options that exist but cannot be changed right now" for the
> skip that stops working there).
>
> The slider's activation flag is likewise switched on in exactly one shipped
> prefab, `ControlMappingMenu.prefab` — so the mode exists in the game, but not
> in the options menu whose rows the class is named after.

**The hint bar follows a mode for free.** `MenuManager.UpdateHelperButtons`
(`Pug.Other:MenuManager:UpdateHelperButtons:1`) runs from `LateUpdate` **every
frame** and asks `topMenu.GetHelpButtonsToShow()` as long as an option is
selected or the menu sets `UseCustomHelpButtons`, so a screen that reports
different hints while a mode is active sees them appear immediately, with
nothing to notify. Set the flag, or the mode's hints vanish when the pointer
clears the selection. (The `SELECT` hint's own caption is not free: its
`SelectButtonVariation` is derived from `selectedMenuOption.isOnOffToggle` and
`IsOn()`, not settable by the menu.)

**Hold-to-act is an established menu gesture — for both input kinds.**
`PopUpOption` (`Pug.Other:PopUpOption:1`) keeps a `_isHoldingToConfirm` flag,
shows an `_exitContainer` from the press until the progress has run back to
zero, and polls `IsMenuInteractButtonPressed() ||
IsMenuMouseInteractButtonPressed()` (`Pug.Other:PopUpOption:Update:3`) —
controller and mouse in the same branch. `IsMenuMouseInteractButtonPressed`
(`Pug.Other:InputManager:IsMenuMouseInteractButtonPressed:1`) is the held state,
`…ButtonDown` (`Pug.Other:InputManager:IsMenuMouseInteractButtonDown:1`) the
edge.

**The mouse travels this path with its right button only, which is Back.** Hover
and left-click run through `UIMouse` (`Pug.Other:UIMouse:1`), which drives
`Manager.ui.currentSelectedUIElement` from hover (§ "How `UIMouse` picks and
selects an element") and re-derives that selection whenever its gate opens —
pointer movement is the usual trigger, but an interact press, a selection that
has gone or stopped being visible, and a ray that hits nothing each open it with
the pointer standing still. So a mode built out of the levers above is
controller/keyboard only; giving it a mouse equivalent means a **second,
separate path** — read the held state, read CK's hover selection as the target,
act on release — that meets the first one at the operation, not at the input.
Budget for two paths, not one.

**Count the whole bill before choosing this shape.** Opting a control out of
CK's routing is one decision with a long tail, and the items arrive one at a
time — each looking like an isolated bug rather than the next instalment.
Measured on one drill-in screen with three icon buttons per row, in the order
they surfaced: `OnSelected` never fires (the `isMenuOption` override itself);
keyboard activation must be forwarded from the row; directional input must be
intercepted (`handleNavigationInternally`); which control has focus becomes
state you own and must not let leak; the hover clears `selectedIndex`, which
silently disables CK's activation sound *and* makes the next arrow press start
over — from the first option downwards and the last but one upwards on the index
path, and for the keyboard not at all with `useUIElementsForNavigation`; and
finally that state needs a "did this come from the pointer or the keyboard?"
test, for which no reliable flag exists (see `SystemIsUsingMouse` below). The
icon buttons' click collider has to be built by hand as well, but that is the
price of having no text and stays on either path.

The trap inside the trap: restoring the focused control from your own state
inside `OnSelected` looks like the obvious fix and is **unstable**: the row is
selected (sound), your code redirects to the button while the ray still points
at the row, so the next time the gate opens the row is no longer the current
selection and is selected again (sound) — and the redirect fires again.
`Select()`'s guard does not stop it — the redirect is what makes the row differ
from the current selection each time. A literally motionless pointer settles
after one round *if* the redirect target stays visible — hide or disable it, as
a row rebuild does, and the fifth disjunct keeps the fight going with the mouse
standing still. On a controller the fight cannot start in a menu: without an
open inventory or map `isMouseShowing` is false, and `UIMouse` reaches neither
ray nor gate (`Pug.Other:UIMouse:UpdateMouseUIInput:17`).

**CK ships a hover redirect that cannot start that fight — but it does not solve
this case.** `ButtonUIElement.optionToSelectOnHover`
(`Pug.Other:ButtonUIElement:optionToSelectOnHover:1`) is read in that class's
own `OnSelected` and calls `Manager.menu.SelectOption(…)`
(`Pug.Other:ButtonUIElement:OnSelected:9`), which moves the *menu index*. On the
base path that is all it does, so `Select()`'s guard still holds on the hovered
element and nothing re-selects it — a property of the base rather than a
guarantee, since `SelectOptionIndex` goes on to call the option's own
`OnSelected` (`Pug.Other:RadicalMenu:SelectOptionIndex:19`) and that is virtual:
vanilla's `ListConnectedPlayers` overrides it and calls `Select()` from there
(`Pug.Other:ListConnectedPlayers:OnSelected:1`,
`Pug.Other:ListConnectedPlayers:OnSelected:19`), which does write
`currentSelectedUIElement`. Two things keep it from being the answer above. The
field is on `ButtonUIElement` (`Pug.Other:ButtonUIElement:1`), a **sibling** of
`RadicalMenuOption` (`Pug.Other:RadicalMenuOption:1`) rather than a base of it,
so a control in the shape this section describes does not have it. And
`SelectOption` looks its target up with `GetIndexForOption` and acts only on a
hit (`Pug.Other:MenuManager:SelectOption:6-7`), so that target must be a
registered menu option — exactly what the opted-out control is not. It redirects
the other way: from a plain button *to* a real option. That does settle one item
of the bill: a `ButtonUIElement` child pointing the field at its own row puts
`selectedIndex` back in the same hover, so the activation sound and the arrow
keys keep working (read from the source, not tried).

None of these is unsolvable, and together they are a re-implementation of CK's
selection model. **When a control needs to be navigable in its own right,
`useUIElementsForNavigation` is the cheaper answer** — neighbour wiring instead
of remembered state, with hover, sound and activation coming from CK. Reserve
the non-`menuOption` shape for elements that are genuinely *not* navigation
targets, or be ready to do what CK does where it uses it for navigation: the
player list and the dropdown wire and move the selection themselves.

### Three menu sounds share one `SfxID`, and none belongs to the click

`MenuManager` and `RadicalMenu` play a single sound effect,
`SfxID.FIXME_menu_select`, from eight call sites; other classes play the same id
directly. Pitch is what separates the three things it means here:

- **Selection**, pitch 1.0 — `MenuManager.SelectOption`
  (`Pug.Other:MenuManager:SelectOption:10`) and the four directional-navigation
  branches (`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:52`,
  `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:59`,
  `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:66`,
  `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:73`).
- **Activation**, pitch **0.6** with `reuse: false` —
  `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:15`, inside
  `UpdateInputAndApplyToCurrentMenu`
  (`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:1`), and
  `RadicalMenu.Activate` for a menu that sets `playSoundOnActivate`
  (`Pug.Other:RadicalMenu:Activate:6`).
- **Back**, pitch **0.4**, only when it pops the menu —
  `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:33`.

The activation branch is the one worth reading closely:

```csharp
bool flag = Manager.input.IsMenuInteractButtonDown();
if (topMenu.CanActivateCurrentOption())
{
    if ((flag || Manager.input.IsMenuMouseInteractButtonDown()) && !topMenu.PlayCurrentOptionCustomSfx())
        AttemptToPlayMenuSfx(SfxID.FIXME_menu_select, 0.6f, 0f, reuse: false);
    if (flag) { ActivateSelectedOption(); return true; }
}
```

**The mouse activates nothing here** — that runs through `UIMouse` and the
element's own `OnLeftClicked`. It appears in this block solely in the sound
branch. The sound is therefore a receipt for the *button press*. Apart from the
cooldowns it depends on `CanActivateCurrentOption()`
(`Pug.Other:RadicalMenu:CanActivateCurrentOption:1`) — whether
`menuOptions[selectedIndex]` is activatable
(`Pug.Other:RadicalMenu:GetSelectedMenuOption:1`) — and, since 1.3, on that
option's `PlayCustomSfx()` returning `false`
(`Pug.Other:RadicalMenuOption:PlayCustomSfx:1`). It says nothing about what the
pointer was over, and nothing about whether the click reached anything.
`PlayCustomSfx()` is a public virtual, so it is also the way to give a row a
sound of its own, or none: play yours there and return `true`.

Two consequences when building controls of your own:

- **Hovering a sub-element that is not a `menuOption` disarms the activation
  sound for the click that follows.** `UIMouse.TrySelectNewElement` calls
  `DeselectAnySelectedUIElement`
  (`Pug.Other:UIManager:DeselectAnySelectedUIElement:1`) before every hover
  change, and where an element was selected there, that runs
  `MenuManager.DeselectAnyCurrentOption` → `selectedIndex = -1`
  (`Pug.Other:RadicalMenu:DeselectAnyCurrentOption:9`). The `Select()` that
  follows only restores the index for a real menu option, through
  `SelectOption`; for anything else it merely calls `OnSelected()`. So the
  pointer leaves the menu with **no selected option**,
  `CanActivateCurrentOption()` is false, and neither the selection sound nor the
  activation receipt can fire. A keyboard activation of the same control still
  sounds, because no hover change happened and the index still names whatever
  was selected — which is how a control ends up audible on Enter and silent on
  click. CK's own dropdown open button behaves exactly this way. The exception
  is a pointer coming out of empty space after an arrow key: there is nothing to
  deselect, the index stays on the old row, and the click does sound.

  `ActivateSelectedOption` has nothing to act on either, which is why such an
  element needs its own click path (`OnLeftClicked`) rather than CK's
  activation.

  **The hint bar does not report this state, and cannot be used to diagnose
  it.** `RadicalMenu.GetHelpButtonsToShow` does consult
  `CanActivateCurrentOption()`
  (`Pug.Other:RadicalMenu:GetHelpButtonsToShow:3`), but `MenuManager.UpdateHelperButtons`
  (`Pug.Other:MenuManager:UpdateHelperButtons:14`) only calls that method when
  an option is actually selected — or
  when the menu sets `UseCustomHelpButtons`. With no selection and without that
  flag, the footer falls back to `defaultHelpButtons`, which carry SELECT. So a
  menu whose selection the pointer just cleared shows an unchanged footer,
  hint included. Tested in game after predicting the opposite.
- **`AttemptToPlayMenuSfx` (`Pug.Other:MenuManager:AttemptToPlayMenuSfx:1`)
  discards calls inside a 50 ms unscaled cooldown**
  (`Pug.Other:MenuManager:sfxCooldownTimer:1`) and reports nothing. Two sounds
  that both go through it and belong to one gesture collapse into one, so the
  same control can sound one time and not the next without anything about it
  having changed — which makes "it made no sound" a weak single observation.

## A `RadicalMenu` positions its own options — switch that off

`RadicalMenu.Activate()` ends with:

```csharp
if (autoPositioning)
    UpdatePosition();
RenderUIComponent();
```

`UpdatePosition()` walks `GetAllCurrentlyActiveMenuOptions()` — the entries of
`autoPositioningOverride` instead of `menuOptions`, if that list is filled
(`Pug.Other:RadicalMenu:GetAllCurrentlyActiveMenuOptions:4`) — and **writes
`transform.localPosition` on every one of them**: a stack with
`menuEntryVirtualHeight` per entry, plus `extraVerticalSpacing` and extra label
lines, *centred* on `menuEntryStartPositionY`
(`Pug.Other:RadicalMenu:UpdatePosition:22`). So the first entry moves up as
entries are added. It is CK's layout for a plain list of menu entries, vertical
or, with `placeOptionsHorizontally`, horizontal. `autoPositioning` defaults to
**`1`** on the component, and 21 of the 30 shipped menus, every settings screen
among them, set it to `0`.

**A screen that lays itself out — a `LinearLayoutUIComponent`, a hand-written
`RenderContent` — must set `autoPositioning: 0` in its prefab.** Otherwise two
layouts write the same transforms in the same frame, and whichever runs last
wins: yours if it runs after `base.Activate()` or is rendered by the
`RenderUIComponent()` at its end, CK's if it runs before.

**Why that stays invisible for a long time.** While every option is a top-level
row and your layout runs last, it simply overwrites CK's: both order the same
set in the same sequence, so the bug is present and has no symptom. It surfaces
the moment a row contains options **of its own**, because CK's stack treats
those as further entries of the same list while your layout only knows about
rows. The tell is in the nested options' `localPosition.y`, which is what CK
writes: siblings differ by exactly `menuEntryVirtualHeight`, and the same child
of the next row by that value times the number of options each row contributes,
the row itself included if it is one.

Two details make it hard to catch:

- **Only the first activation misbehaves**, if the options list is rebuilt per
  open. `Awake` collects everything under the screen, including the options
  inside freshly created rows; a later `menuOptions.Clear()` plus a rebuild
  leaves only the rows behind, and from the second open the stack is harmless.
  "Wrong once, then right" is the signature.
- **The prefab, the bundle and the asset all read `y = 0`.** The write happens
  at activation, so every static check of the artefact says the geometry is
  correct. Measure inside the running screen — and after the layout has run, not
  in the code that creates the rows.

## Scrolling

### Wiring a scroll window

`UIScrollWindow` handles **scrolling only — not clipping.** Rows will render
past the window edge until you add a `SpriteMask` yourself — see [clipping with a `SpriteMask`](#clipping-with-a-spritemask).

**Trap: `UIScrollWindow.scrollable` is the public serialized field.** Do not
confuse it with the private `_scrollable`. `UIScrollWindow.Awake()` reads
`scrollable` directly and copies it into `_scrollable` itself. If the object
does not implement `IScrollable`, null included, it logs an error that names the
cause and sets `base.enabled = false`; `_scrollable` then stays null and every
scroll call returns early. Wire your `IScrollable` implementor into that slot in
the Editor, or in the prefab YAML as `scrollable: {fileID: <your MonoBehaviour
id>}`. Setting the private field later via reflection is not enough on its own,
because the component is disabled by then; you would have to switch it back on
as well. And because `Awake` does that copy, a mod has no need to write
`_scrollable` once the window has been active: the older three-call pattern
(reflect `_scrollable` into place, `UpdateScrollHeight`, `SetScrollValue`)
collapses to two calls. Before the first activation `Awake` has not run, so
`SetScrollValue` does nothing and `UpdateScrollHeight` throws; make the two
calls after activating, or write the field first, as ItemBrowser does.

**`UpdateScrollHeight` is private, and must run before you reposition.** It sets
`ScrollHeight` to the full content height minus `windowHeight`, never below 0
(`Pug.Other:UIScrollWindow:UpdateScrollHeight:3`), and it is private, so a mod
invokes it via `API.Reflection.Invoke` over a member resolved through
`GetMembersChecked()`/`GetNameChecked()` — the sandbox-legal reflection surface,
detailed in [the load-time sandbox](sandbox.md). After **any** change to what your
`IScrollable` reports — row count, row height — the sequence is
`UpdateScrollHeight` **first**, then the reposition. The staleness is not
lasting: `UIScrollWindow.LateUpdate` calls `UpdateScrollHeight()` itself every
frame, immediately before `UpdateScroll()`. But it lasts for the frame your own
call runs in, and everything that reads `ScrollHeight` in that frame works off
the old content height — `SetScrollValue(t)` for every `t` except `1`, the
bottom (`t = 0`) most of all, `MoveScroll`'s clamp to `[minScrollPos,
ScrollHeight]`, and the scrollbar's `VisibleRatio`. `ResetScroll()` is the one
call that does not care: it is `SetScrollValue(1f)`, and the lerp lands on
`minScrollPos` whatever the height says. A virtualising list changes its
reported height on every open, so this sits on the hot path.

**Trap: `SetScrollValue(t)` runs backwards from expectation.** It is a lerp
anchor where `t = 0f` is scroll-**bottom** (`ScrollHeight`) and `t = 1f` is
scroll-**top** (`minScrollPos`, a prefab field, `0` by default). `ResetScroll()`
is the explicit reset API and calls `SetScrollValue(1f)`.

**`windowHeight` must equal the mask's height.** `windowHeight` is the scroll
*mathematics* view of the viewport (`ScrollHeight = GetCurrentWindowHeight() −
windowHeight`); the mask is the *visual* clip. When they disagree the list
scrolls too far or not far enough at the end. Flush edges need both: align the
mask's top edge with row zero's top edge (that is the mask's *position*, not
`windowHeight`), and set `windowHeight = maskHeight` for the bottom. Growing a
centred mask upward only means `scale.y += X` **and** `localPos.y += X/2`.

A working scrollbar is pure prefab wiring — no code beyond instantiating the
components:

| Component | Required fields |
|---|---|
| `ScrollBar : UIelement` | `scrollWindow`, `root` (GameObject, self-shown), `background` (the track `SpriteRenderer`), `handle` |
| `ScrollBarHandle : ButtonUIElement` | `handleSpriteRenderer`, `handleCollider` (a `BoxCollider` for the click), `handleSpritesToResize`, and the event `onLeftClick` → `ScrollBar.OnHandleLeftClick` |

Without that event the bar shows and cannot be dragged: `OnHandleLeftClick` is
the only thing that starts a drag, no C# code calls it, and all 17 scrollbar
handles in the shipped prefabs wire it. `ScrollBar.Update()` does the rest
itself: shows `root` while `ScrollHeight > 0`, converts a drag to
`scrollWindow.SetScrollValue`, and sizes the handle to `max(VisibleRatio *
background.size.y, MIN_HANDLE_SIZE)` with `MIN_HANDLE_SIZE = 0.625`.
**`UIScrollWindow.scrollBar` must point back at the component**, or the handle
does not follow wheel, stick or code scrolls and `autoHideScrollbar` has no
effect; showing and dragging still work. `autoHideScrollbar` deactivates the
bar's GameObject at `VisibleRatio >= 1`, where `root` is hidden either way. The
optional arrow slots (`arrowUp`, `arrowUpInactive`, `arrowDown`,
`arrowDownInactive`) may stay at `fileID: 0`. Mouse-wheel scrolling works
without any scrollbar at all — the bar is purely the visible affordance.

**Trap: `ButtonUIElement.LateUpdate` toggles GameObject *activity* every
frame**, and the wrong list makes your button vanish. Everything in
`spritesShownUnpressed` is set active while `!leftClickIsHeldDown ||
!canBeClicked`, everything in `spritesShownPressed` while it is held and
`canBeClicked` — and the pressed loop runs **last and wins**. A GameObject
listed in *both* is therefore visible only while the button is held down; at
rest the button appears to have no sprite, with no diagnostic signal whatsoever.
For a single always-visible sprite leave **both lists empty** and let the owning
component render it, and put a hover/selection border in
`optionalSelectedMarker` instead, toggled by `OnSelected` / `OnDeselected`. This
holds for `ScrollBarHandle` and for every other `ButtonUIElement` subclass.

### Clipping with a `SpriteMask`

Clipping in CK's sprite UI is a `SpriteMask`, nearly always with a **Custom
Sorting-Layer Range** on the `"GUI"` layer. Five preconditions, each of which
silently breaks the clip when violated — the first by clipping nothing, the next
three by making the renderer disappear, since `VisibleInsideMask` with no mask
governing it draws nothing, and the last by clipping almost everything:

| Precondition | What goes wrong |
|---|---|
| every renderer has `maskInteraction = VisibleInsideMask` | the default `None` ignores every mask there is — see [when a renderer is clipped](prefabs-and-rendering.md#a-renderer-is-clipped-only-when-three-conditions-hold) |
| every renderer in the region is already on `"GUI"` | one left on `"Default"` is not drawn at all |
| every renderer's `sortingOrder` falls inside the band | outside the band it is not drawn |
| `PugText` needs `style.orderInLayer` set; `sortingLayer` defaults to a sentinel that already resolves to `"GUI"` | the prefab keys are `sortingLayer:` / `orderInLayer:` — **not** `m_SortingLayer` / `m_SortingOrder`, which are `SpriteRenderer` keys and are silently ignored on a `PugText` |
| a 1×1 mask sprite needs `spritePixelsToUnits: 1` in its `.meta`, if its Transform scale is to be its size in units | at the usual 16 it is 0.0625 units, so a Transform scale of (11, 6) yields a 0.69 × 0.375 mask, which clips almost everything |

A mask **without** a custom range (`m_IsCustomRangeActive: 0`) covers every
layer and order, and rows two to four do not apply to it. Ten shipped prefab
files have such a mask, `UISettings.prefab` among them, and so does a screen
cloned from it. The warning below about revealing other people's art applies to
it in full.

`PugText` has a `SetOrderInLayer` method but **no** sorting-layer setter —
assign `style.sortingLayer` directly, it is a public field. Both take effect at
the next `Render`, not on glyphs already drawn. On a text that has never been
active or rendered `SetOrderInLayer` throws, because it also writes the copy of
the style that `Awake` makes; set `style.orderInLayer` there.

Building the mask sprite at runtime with `Texture2D` + `Sprite.Create` does not
get you out of the layer requirement: the sprite is not the problem, the render
domain is.

**A mask clips sprites, never colliders.** A row scrolled out of the viewport
still hover-selects from the surrounding chrome if its collider reaches past the
visible area, so a viewport check has to be explicit. CK's own hook for it is
`UIelement.isVisibleOnScreen`, which the mouse raycast asks: override it with
`scrollWindow.IsShowingPosition(...)`, as the character-stats rows do
(`Pug.Other:StatTextUIElement:isVisibleOnScreen:1`). Override `uiScrollWindow`
along with it, as they do: neighbour navigation skips a row that is not visible
and shares no scroll window with the current element. Read from the source.

### Two masks over one renderer combine as OR, not AND

Overlapping masks do not intersect. A renderer carrying `VisibleInsideMask` is
drawn wherever **either** mask covers it, so adding a second mask never narrows
what the first one shows — it widens it. Measured against game 1.2.1.5 on
2026-08-25: a wide screen mask and a narrow per-row mask over the same glyphs
produced full-width text *inside* the screen mask and text cut to the narrow
mask only *outside* it — both halves visible in one frame.

The consequence is that clipping on two axes independently — a list vertically,
a field inside it horizontally — cannot be done by nesting masks. The two need
**disjoint custom ranges**, so that each governs a different set of renderers and
the one to be narrowed falls in the inner mask's range alone. Core Keeper uses
this itself: `WorldSlot.prefab` carries masks with `[-1, 1]` and `[22, 24]`.

Three traps sit in that arrangement, and all three fail the same silent way —
the renderer drops out of *both* masks, and `VisibleInsideMask` with nothing
covering it renders nothing. The symptom is indistinguishable from a mask that
was never built.

- **The lower bound is exclusive.** A range starting exactly on the target's
  `sortingOrder` excludes it: measured twice in game, a back order of 9999 left
  the text at 9999 invisible where 9998 worked, and 56 did the same to 56. Leave
  headroom below.
- **A custom range is an interval over (SortingLayer, Order) pairs**, so the two
  layer ids matter as much as the two orders: `frontSortingLayerID` and
  `backSortingLayerID`, with `isCustomRangeActive` on. Set only the orders and
  the range addresses layer 0 while the UI sits on `"GUI"`, excluding
  everything. The mask's *own* `sortingLayerID` does not count; every shipped
  mask leaves it at 0.
- **Read the target's layer and order off a live glyph, not the prefab.**
  `PugFont.Render` copies `style.orderInLayer` onto every glyph renderer at
  render time (`Pug.Other:PugFont:Render:180`, with `maskInteraction` on the
  next line), and code can change the style after load, with `SetOrderInLayer`
  for one, which makes the serialized value a poor witness. Text in a dynamic
  font has no glyph renderers; read the `MeshRenderer` on its `DynamicText`
  child.

The fourth trap is the opposite one, and it fails loudly somewhere else instead
of silently here. **Bound the range above as tightly as below: a mask reaching
to `32767` reveals other people's art.** A custom range is not scoped to the
prefab that declares it — it governs every renderer in that band, and Core
Keeper's own UI sits in the same band. Since masks combine as OR, one mask that
reaches too far is enough to reveal something CK meant to keep hidden, and CK's
own mask over it then decides nothing.

The failure looks like a bug in the vanilla element rather than in your prefab.
Measured on 2026-08-30: the confirmation dialogue's hold-to-confirm bar showed
as already full while the hold still had to be completed. That bar is a mask
reveal, not a fill — `PopUpOption.Update` (`Pug.Other:PopUpOption:Update:1`)
scales `_exitMaskBarPivot` — so a foreign mask covering it simply showed all of
it.

Two properties made it hard to read. The mask belonged to a **row template**, so
a list of twenty rows was twenty such masks, and the odds of one lying over the
dialogue grew with the list. And masks have gaps between them, so the fault
appeared at four entries, vanished at five and returned at six: the bar landed
alternately on a mask and in a gap. A defect that switches on and off with a
count is worth suspecting as geometry rather than logic.

**A mask parented to a scrolling row scrolls with it**, and keeps clipping after
the row has left the viewport. That shows up as text standing outside the list
with no frame around it — the frame is still governed by the outer mask, the
text no longer is. Re-fit such a mask every frame to the intersection of its own
rectangle with the viewport bounds. An empty intersection may simply disable it:
with no mask left, the renderer disappears on its own.

**Size such a mask from the text's own origin, not from the row frame.** A frame
sprite is usually centred on the row, so a 22-unit frame at local x 10.5 spans
`[-0.5, 21.5]` while the text starts at 0 — a mask given the frame's width and
position sits half a unit off and lets the text render *past* the frame it is
supposed to stay inside. Read the mask's authored transform instead, and read it
**once**: re-fitting moves it every frame, so after the first fit its live
transform no longer witnesses the rectangle it was authored with.

**A caret that shares the glyphs' sorting order needs the same mask interaction
as they do.** `CharacterMarkBlinker` ships with `maskInteraction: None`, so a
field whose text is clipped will still show its caret wandering outside the
field while scrolling — clipped text, unclipped cursor.

**And where your own code moves the text, keep the offset off the texel grid.**
In a horizontally scrolled field an offset that landed on `k/16` fragmented
every glyph at once; quantising it to whole pixels makes that permanent rather
than fixing it. `UIScrollWindow` does quantise: it rounds its content to 1/16 on
every write unless `dontForcePixelPerfect` is set
(`Pug.Other:UIScrollWindow:SetScrollablePosition:3-6`), and a
`LinearLayoutUIComponent` rounds its children as well. Vanilla's lists live with
both; if glyphs in your own list do break up, nudge the text inside its row. See [on-grid distortion](prefabs-and-rendering.md#it-also-hits-text-and-a-computed-position-can-land-there-by-construction).

### Mouse-wheel ownership

`UIScrollWindow.UpdateScroll` — called from its own `LateUpdate` — reads the
wheel **independently**, via `Manager.input.GetScrollValue()`. Whether the
cursor's position matters at all is gated by a serialized
`cursorMustBeInsideWindowToScroll` field that **defaults to false**, and every
prefab in this family ships it off — so by default the window consumes the wheel
no matter where the cursor is, which makes the prefix below *more* necessary,
not less. Turning the flag on is no cure for a menu. It asks for two things: the
cursor inside `IsMouseWithinScrollArea()`, a `Rect.Contains` test, **and** a
`scrollable` that is a `UIelement` and showing
(`Pug.Other:UIScrollWindow:UpdateScroll:25`). A `RadicalMenu` is no `UIelement`,
so with the flag on its list ignores the wheel altogether. An overlay your mod
draws on top of a scroll window therefore scrolls the list underneath as well.

Take the wheel with a Harmony **prefix on `UIScrollWindow.UpdateScroll`**
returning `false` for the frames your overlay owns it, and compute that
condition fresh inside the prefix so no `LateUpdate` ordering can make it stale.
The prefix runs for every `UIScrollWindow`: if your overlay scrolls with one
itself, let that `__instance` through. A `ScrollableUIComponent` reads the wheel
on its own and is not affected. The patch is sandbox-clean; what the sandbox
denies from HarmonyLib is in [its list](sandbox.md). A collider-free way to decide whether the
cursor is over your overlay is in [hit-testing without a collider](#hit-testing-without-a-collider).

### Following the selection

`RadicalMenu` moves `selectedIndex` through `menuOptions` on navigation but does
**not** scroll. Every vanilla scrollable menu wires that itself, and so must
yours. Three hooks:

- **In the prefab**: set `invokeSelectionEvents` on the row and point its
  `onElementSelectedEvent` at `ScrollIntoViewIfNotUsingMouse()` of the row's UI
  component. That is how the vanilla settings screens do it, and it needs no
  code.
- **Central**: override `protected virtual
  RadicalMenu.OnSelectedOptionChanged()`, which is called from
  `SelectOptionIndex` immediately after `menuOptions[i].OnSelected()`. One
  override covers every option type — prefer this where you build the rows in
  code; no vanilla menu uses it for scrolling. `DeselectAnyCurrentOption` calls
  it too, with `selectedIndex` at `-1`, so go through `GetSelectedMenuOption()`
  and return on null.
- **Per-option**: override `UIelement.OnSelected()` and call
  `scrollWindow.MoveScrollToIncludePosition(pos, padding)`. This is what
  vanilla's character select, world select, cookbook, dropdowns and stats
  screens do.

**The position is the row's position in `contentRoot` (scrollingContent) local
space, pivot-corrected.** CK's canonical
`UIComponentMonoBehaviour.ScrollIntoView` computes `transform.position.y -
scrollingContent.position.y` — a world delta, valid while the content is at
scale 1, which a gameplay window is not while it fades in — and then, if
`GetUIComponentPivotPosition() == PivotPosition.TopLeft`, subtracts `height / 2`
to arrive `UIComponentMonoBehaviour`. Each component type answers
`GetUIComponentPivotPosition()` itself: a `WrapperUIComponent` from its `pivot`
field (list rows tend to be `TopLeft`, ordinary rows `MiddleLeft`), a `PugText`
from its style, and a `LinearLayoutUIComponent` from its `pivotPosition`. Since
1.3 the enum has nine members, and its numbers moved (see the auto-layout notes
under [Traps when cloning menu objects](#traps-when-cloning-menu-objects)). The test is still `== TopLeft`, though,
so every other pivot is taken as already centred. That is right only for
`Middle…` rows. For a `TopCenter` or `TopRight` row the scroll aims half a row
above the row's centre, and for a `Bottom…` row half a row below it. This is
read from the source and not yet observed in game. Under a `UIScrollWindow`,
give a row that scrolls into view a `Middle…` pivot or `TopLeft`. The
`ScrollableUIComponent` path applies no pivot correction at all. It takes the
row's position, relative to the content's pivot, as the row's leading edge
measured from the content's start, so it is right when row and content both have
a `Top…` pivot (a `…Left` one in a horizontal list).

The world delta holds for **nested** rows as well — row inside box inside
section inside `contentRoot`. Summing `localPosition.y` up the parent chain
gives the same number at scale 1. If the window may be scaled, use
`contentRoot.InverseTransformPoint(row.position).y`.

Coordinates to keep straight:

| Quantity | Convention |
|---|---|
| Content `y` | `0` at the top (`minScrollPos`), `+ScrollHeight` when scrolled down |
| Window top | `0` |
| Window bottom | `-windowHeight` |

**Gate the whole thing on the mouse.** Skip the scroll when
`Manager.input.SystemIsUsingMouse()` returns true — this is what CK's own
`ScrollIntoViewIfNotUsingMouse` does, and without it hover-selection jumps the
page under the player's cursor. Keyboard and controller navigation leave the
flag false. `MoveScrollToIncludePosition` self-gates internally to keyboard
menu-up/down and controller input, but a direct `MoveScroll` does not — gate it
explicitly. How long the flag itself can lag behind the mouse is two paragraphs
down.

**Read that self-gate before relying on it, because it is narrower than its
name.** The full condition (`Pug.Other:UIScrollWindow:MoveScrollToIncludePosition:3`) is

```csharp
if (!SystemPrefersKeyboardAndMouse() || (SystemIsUsingKeyboard() && (IsMenuDownButtonPressed() || IsMenuUpButtonPressed())))
```

so on a keyboard-and-mouse system it acts only while the input mode is keyboard
**and** an up/down button is **held** — `IsMenuDownButtonPressed` is
`GetButton`, the held state, not the edge. CK calls it mostly from `OnSelected`,
which also runs on hover and when a menu opens; the gate is what makes those
calls do nothing. Call it from anywhere else — a selection restored after a
rebuild, a jump to a search hit, anything a frame after a confirmation — and it
returns having done nothing, with no error. Outside that one context call
**`ScrollToInclude(pos, padding)`**, the same arithmetic without the gate
(`Pug.Other:UIScrollWindow:ScrollToInclude:1`). It is public since 1.3; on 1.2
do the arithmetic and call `MoveScroll` yourself.

**But know what that flag actually answers.** It reports the input *mode* the
system is currently in — Rewired's last active controller, a sticky state that
changes on device events — not whether the thing happening right now came from
the pointer, and it can say "not the mouse" while a hover is selecting. Measured
2026-12-20 on 1.3.1.3-35bc with a side-loaded probe, keyboard and mouse only:
`SystemIsUsingMouse()` was already `false` when the game reached the title
screen, since it returns `false` while no device has been active
(`Pug.Other:InputManager:SystemIsUsingMouse:3-8`). It stayed `false` through 15
hover selections in the title screen's options menu and 21 in a world's pause
menu, so moving the mouse did not flip it there. It turned `true` twice, each
time with the mouse at rest just before a menu closed; the probe did not log
clicks, so what flipped it is not known. So the flag lags behind the mouse, not
only after the keyboard: in that run it answered "not the mouse" from the start
until something other than movement changed it. It is the wrong instrument for
"was this particular `OnSelected` caused by a hover?", and using it that way
produces a bug that a test which only moves the mouse does not tell apart from
correct behaviour. When you need that distinction, carry it yourself: set a flag
around your own `SelectNextIndex`/`SelectPrevIndex` overrides, where the calling
path is known for certain, instead of asking the input system to guess. With
`useUIElementsForNavigation` left and right move the selection too, through
`SkimLeft`/`SkimRight` (up and down in a menu with `placeOptionsHorizontally`),
and those two cannot be overridden: patch them, or take the direction in the
option's `NavigateInternally`.

### Rows taller than the window

`MoveScrollToIncludePosition(centre, height / 2)` includes an element **fully —
but only if it fits the window.** It keeps the given point inside
`[-windowHeight + padding, -padding]`. A padding larger than `windowHeight / 2`
**inverts** that band, and the scroll overshoots, pushing the very label you
wanted to show off screen.

So for a row taller than the viewport — a large list widget, say — pin its top
edge just under the window top with a direct `MoveScroll` instead:

```csharp
float delta = -margin - (contentRoot.localPosition.y + topEdge);
scrollWindow.MoveScroll(delta);
```

**Better still: do not build a row taller than the viewport.** CK's menu
navigation works per option, not per pixel — one step brings one edge of the row
into view and the next is already the next *setting*, so part of an over-tall
row is unreachable by D-pad. A controller player has to know to use the scroll
stick. The cause is architectural: a collection value pressed into CK's
two-column, single-value row model. CK's own idiom for a collection is a
**pushed, scrollable sub-menu** — the controls/keybinding screen is exactly that
— with its own `MenuType` id, resolved in the same `RadicalMenu.TypeToMenu`
prefix you already have. The price is that every additional screen brings its
own [first-enable cost](#the-first-setactivetrue-costs-more-than-later-ones).

**Red herring: `IScrollable.IsTopElementSelected` / `IsBottomElementSelected`
have nothing to do with selection-follow.** Both are used only in
`UpdateScroll`'s controller analog-stick free-scroll path, guarded by `flag =
!SystemPrefersKeyboardAndMouse()`. Stubbing them with `return false` is fine; it
costs the left stick the last bit of scroll above the first and below the last
option.

**`UpdateContainingElements` is not in that group.** `SetScrollablePosition`
calls it unconditionally, and every scroll write reaches it — from
`UpdateScroll`, `SetScrollValue` and `MoveScroll` alike. CK's own
`ControlMappingMenu` leaves it empty because its list is fully built; a list
that virtualises its viewport has to do its work here, and stubbing it means
nothing ever updates as the user scrolls.

### Long lists: the recycler to copy is `CraftingSelectorUI`

`UIScrollWindow.SetScrollablePosition(S)` rounds `S` to 1/16 (unless
`dontForcePixelPerfect`), sets `scrollingContent.localPosition.y` to it and then
calls `_scrollable.UpdateContainingElements(S)` **every frame**. That callback
is the docking point for viewport virtualisation. Most vanilla lists leave it
empty, but two virtualise in it: `CraftingSelectorUI`
(`Pug.Other:CraftingSelectorUI:UpdateList:1-28`) and
`CraftingSelectorFilterCategoryUI`. They keep a fixed pool two to three rows
larger than the window, start it one row above the first visible one
(`floor(scroll / spread) - 1`), and rebind and reposition it on every scroll
write. Unless the mouse is in use they also re-select the *pool slot* that was
selected one call earlier; after a one-row step that slot holds the entry just
reached, after a free scroll it holds another, so track the entry's own index if
the selection has to stay on it. Until 2026-12-20 this section said that CK
ships no recycler; both were there in 1.2.1.5 already. The code is tied to item
slots, so copy the technique: compute `firstIndex = floor(S / RowHeight)`, with
a spare row at either end of the pool, reposition your pooled rows to
`localPos.y = -(idx * RowHeight)` (they are children of `scrollingContent`) and
rebind them. Guard the per-frame cost with `if (firstIndex == _lastFirstIndex)
return`, and force a rebind by setting `_lastFirstIndex = -1` on non-scroll
triggers (opening the window, data change) — otherwise reopening at the same
index keeps stale bindings.

A virtualising list must report the **full** list height from
`GetCurrentWindowHeight()` (`count * RowHeight`, not the pool size) so the
scrollbar and scroll range reflect the whole data set.

**Trap: `CookBookUI` is not a recycler**, despite looking like the obvious
template. `ItemSlotsUIContainer.InstantiateItemSlots` builds a *fixed* pool of
`MAX_ROWS × MAX_COLUMNS` (the cookbook's is 50 × 5 = 250) once, `UpdateFilter`
bails out at `num >= itemSlots.Count`, and scrolling just slides the entire pool
under the clip mask. Nothing is ever recycled. That is fine up to a few hundred
entries and useless for tens of thousands.

## A menu with no options throws, rather than opening empty

A `RadicalMenu` whose `menuOptions` is empty is not a degenerate-but-safe state.
CK indexes that list unguarded in two places, and both can be defended from a
subclass. This matters for any menu built from data — a list that filters to
nothing, a screen whose rows all failed to wire.

**1. `Activate()` itself, before any input.** With `rememberSelectedIndex` set
on the prefab, which is the default (`Pug.Other:RadicalMenu:Activate:29-42`):

```csharp
if (selectedIndex != MathUtilities.Clamp(selectedIndex, 0, menuOptions.Count - 1))
    SelectOptionIndex(num);
else if (menuOptions[selectedIndex].GetActiveStateInCurrentScene() == …)
```

The guard reads like a range check and is not one here. **`MathUtilities.Clamp`
is not `Mathf.Clamp`** (`Pug.UnityExtensions:MathUtilities:Clamp:1`): it is two
*sequential* ifs,

```csharp
if (x < low)  x = low;
if (x > high) x = high;
```

so with an empty list (`high = -1`) `Clamp(-1, 0, -1)` walks `-1` up to `0` and
back down to `-1` and returns **-1** — equal to `selectedIndex`, so the "in
range" branch runs and dereferences `menuOptions[-1]`. This fires on keyboard
too, not just on a gamepad: `SystemIsUsingMouse`
(`Pug.Other:InputManager:SystemIsUsingMouse:1`) compares the *last active*
controller, and opening a menu with Enter makes that the keyboard.

**2. Any direction, with `useUIElementsForNavigation`.** All four directions
then go through `SelectIndexInDirection`
(`Pug.Other:RadicalMenu:SelectIndexInDirection:3-7`), which on a controller with
nothing selected calls `SelectOptionIndex(DefaultOptionIndex)`, `0` by default,
with no count check. The `menuOptions.Count <= 0` test in
`SelectNextIndex`/`SelectPrevIndex` (`Pug.Other:RadicalMenu:SelectNextIndex:11`)
stands *behind* that return. On the index path an empty menu is safe in every
direction.

**So guard the entry, not the symptoms.** Refuse to push the menu when it would
have nothing to show. If it has to open empty, set `rememberSelectedIndex =
false` before calling `base.Activate()` and let the `protected virtual`
`DefaultOptionIndex` return `-1` while the list is empty. Both hold only with
`selectedIndex` at `-1`, and nothing resets it when a menu closes or its last
row goes, so set it yourself in either case: `SelectOptionIndex(-1)` then
returns before any read. Mod Settings Menu's development version does the first;
the rest is read from the source. (This section counted three places until
2026-12-20, and called two of them out of a subclass's reach.)

### With nothing selected and nothing selectable, an arrow key hangs the game

That count check does not cover a menu whose options are all inactive or greyed
out. `SelectNextIndex` and `SelectPrevIndex` (up and down, or left and right
with `placeOptionsHorizontally`) step on until they reach a selectable option or
the one they started from (`Pug.Other:RadicalMenu:SelectNextIndex:15-19`,
`Pug.Other:RadicalMenu:SelectPrevIndex:15-19`), and with `selectedIndex == -1`
there is none they started from. That is the initial value, which stays when a
menu opens with every option inactive; the mouse brings it back, on opening
(`Pug.Other:RadicalMenu:Activate:25-28`) and whenever the pointer leaves the
options. Override both and return `false` while no option reports
`IsSelectionEnabled()`. `useUIElementsForNavigation` returns before the loop.
Read from the source, not provoked in game.

### A shrinking list with a remembered index throws

`CanChangeIndex` reads `menuOptions[selectedIndex]` for every index but -1, with
no range check (`Pug.Other:RadicalMenu:CanChangeIndex:3-6`).
`SelectOptionIndex`, `DeselectAnyCurrentOption` and the two methods above ask it
first, and `Activate` gets there on each of its branches, the one for an index
out of range included (`Pug.Other:RadicalMenu:Activate:25-47`). `SkimLeft` and
`SkimRight` throw at a read of their own
(`Pug.Other:RadicalMenu:SkimLeft:10-12`). Before a rebuild with fewer rows, set
`selectedIndex = -1` in your subclass, or call the public
`DeselectAnyCurrentOption` while the old rows are still listed. The latter does
nothing, silently, while the selected option's `CanBeDeselected()` returns
`false`. Read from the source.

## Options that exist but cannot be changed right now

CK has a shipped convention for this: the whole row — label *and* value — in a
dull red, skipped by navigation, unclickable, but still visible and still
occupying its place in the layout. Vanilla uses it for "Frame rate target" while
V-Sync is on, and for the title-menu-only settings ("Season override",
"Multiplayer connectivity") seen from an in-game pause menu.

```csharp
enum OptionActiveState { INACTIVE, ACTIVE, GRAYED_OUT }
```

It is returned per row from the **virtual**
`RadicalMenuOption.GetActiveStateInCurrentScene()`. One override, one return
value, and four independent effects follow for free:

| Effect | Mechanism |
|---|---|
| Navigation skips the row | `RadicalMenu.SelectNextIndex` / `SelectPrevIndex` walk on while `!IsSelectionEnabled()` — the base implementation is `enabled && gameObject.activeInHierarchy && !ShouldBeGrayedOut()`, not merely the last term |
| The mouse cannot click it | `UpdateClickCollider` enables the collider CK added only for `ACTIVE`; one you authored in the prefab stays on |
| It keeps its place in the layout | `GetAllCurrentlyActiveMenuOptions` and `Activate` accept `ACTIVE \|\| GRAYED_OUT`; only `INACTIVE` gets `SetActive(false)` |
| The row turns red | `PugTextEffectMenuOption.UNSELECTABLE_TEXT_COLOR` (`#6C2C2F`), chosen via `IsSelectionEnabled(visualOnly: true)`, applied to the text *and* the effect's `spriteRenderers` |

**The lock has a gap: a row that is already selected.** Opened by keyboard or
controller with no remembered row to return to, a menu selects its first row
that is `ACTIVE` *or* `GRAYED_OUT` (`Pug.Other:RadicalMenu:Activate:14-47`), and
a row can also turn `GRAYED_OUT` while it is selected. Nothing asks again after
that: Enter tests only `CanBeActivated()`, left and right call
`OnSkimLeft`/`OnSkimRight` directly. So a greyed-out row holds the selection and
its value can be changed. Where that can happen, return `false` from
`CanBeActivated()` and refuse in the two skim methods as well. That a greyed-out
first row holds the selection was seen in game; that it can then be changed is
read from the source.

Two routes in:

- **Imperative** — override the method and consult live state. Vanilla's
  `RadicalOptionsMenuOption_TargetFrameRate` does exactly this against
  `Manager.prefs.vsync`.
- **Declarative** — the prefab flag `visibleButNotSelectableWhenInactive`, which
  makes a scene-mismatched row grey out instead of vanishing.

**Make the red land immediately.** State that changes on a *neighbouring* row
does not repaint the locked row: its colour changes only when that row itself is
selected, deselected or re-rendered, and navigation now skips it. Vanilla's
V-Sync row calls `ResetEffects()` by hand on its neighbour's label *and* value.

**Ship the reason with the lock.** The player should be told *why*, not just
that they are locked out. CK has a small component for it,
`SettingsNotAvailableNote`: it switches a `PugText`'s GameObject on exactly
while a named option is `GRAYED_OUT`
(`Pug.Other:SettingsNotAvailableNote:Update:3`). Put it on an object that stays
active, not on the text itself, or it switches off its own `Update`. No prefab
in the 1.3.1.3 export uses it.

### `INACTIVE` and the phantom row

**Trap: a deactivated GameObject is still a menu row.** `RadicalMenu.Awake`
collects its options with `GetComponentsInChildren(includeInactive: true,
menuOptions)`, so a disabled prefab **template** row is registered like any
other. The base `GetActiveStateInCurrentScene()` looks at scene and platform
flags and never at the GameObject, so it reports the template `ACTIVE`, and
`Activate()` switches it back **on** (`Pug.Other:RadicalMenu:Activate:13-19`):
an extra row nobody filled, which the player can navigate onto. Under a parent
that stays off it remains invisible and navigation skips it, but it can still be
the row selected on opening, and it takes a slot in the stack.

The sturdier remedy is not to register templates at all: override `Awake`, call
the base, and put back only the rows you built. The other is to override
`GetActiveStateInCurrentScene()` and report the row's real visibility, which
does not stop a direct `SelectOptionIndex`.

**Which test you use decides whether the remedy works.** `activeSelf` is right
only when the option *is* the object being switched off — a template row that
disables itself. It is wrong for any option that sits **inside** something else
that gets switched off: a child keeps its own `activeSelf == true` while its
parent is disabled, so it reports `ACTIVE` while being nowhere on screen.
`activeInHierarchy` is the test that holds in both cases:

```csharp
public override OptionActiveState GetActiveStateInCurrentScene() =>
    gameObject.activeInHierarchy ? base.GetActiveStateInCurrentScene() : OptionActiveState.INACTIVE;
```

Asking `base` keeps the scene and platform flags and the grey-out. **The test
latches, though:** `Activate()` calls `SetActive(false)` on every `INACTIVE`
option, and an option that is off reports `INACTIVE` from then on. That hits an
option inside a hidden container, which stays off when the container is shown
again, and equally one that `base` ruled out for the current scene. Switch such
options back on before `base.Activate()`. Read from the source.

The difference only surfaces once a row contains options of its own — per-row
buttons beside a field, say. Until then both tests agree, which is exactly why
the weaker one gets copied into the case where it breaks. What it costs there is
above all a **moved** row: with `autoPositioning` on, `UpdatePosition()` ([above](#a-radicalmenu-positions-its-own-options--switch-that-off))
gives a phantom option a slot like any other, and the real rows make room for
it.

One caveat when switching a whole screen over: `activeInHierarchy` is false
while the screen itself is inactive. Anything that queries the state *before*
`Activate()` has run `SetActive(true)` — a `Populate()`-style build step, for
instance — then sees every row as `INACTIVE`. Query it after activation, or keep
that path from asking.

The mirror case: an option cloned from an **in-game-only** entry reports
`INACTIVE` on the title screen. A mod widget that should work there needs the
public field `activeInTitle` set, or an override that returns `ACTIVE` — but
gated on the row actually being bound to something, otherwise the phantom row is
straight back.

### Three traps

**`visualOnly` splits optics from control.** `IsSelectionEnabled(visualOnly:
true)` answers "which colour?"; `IsSelectionEnabled()` answers "may navigation
land here?". The base method ignores the parameter, so the two differ only where
an override makes them. Vanilla's popup buttons, the one class that does,
exploit the gap deliberately — input-dead during the anti-misclick timer,
visually normal.

**The skip exists only on the index-based navigation path.** With
`useUIElementsForNavigation`, `SelectIndexInDirection` asks
`GetAdjacentUIElement` *before* the state filter runs, so a locked neighbour
yields no match and navigation **stalls** at the boundary instead of stepping
over it. If your menu navigates via `UIelement` links, the skip is not there and
you must handle it yourself.

**The red comes only from `PugTextEffectMenuOption`.** A menu that hand-tints
its value texts — anything with its own effect paths — gets a half-red row, the
label correctly dull red and the value still in its normal colour, unless it
sets `UNSELECTABLE_TEXT_COLOR` on the value itself.

### `GRAYED_OUT` is not "read-only"

It means *"normally editable, just not right now"*: contextual, and the red
deliberately signals something withheld. A row that is permanently non-editable
— an informational value, a list entry that only exists to be read — is a
different question, and greying it out both lies to the player and makes it
unreachable by navigation. Keep permanently read-only values `ACTIVE` so they
stay navigable. A separator or a heading is neither: leave it out of
`menuOptions` altogether, as a plain `MonoBehaviour`.
