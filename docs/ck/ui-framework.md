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

**Do not build with uGUI.** A May 2026 survey of ten published Core Keeper UI
mods — roughly 43,000 lines of prefab YAML — found zero occurrences of `Canvas`
or `RectTransform`. That is not a stylistic preference, and the mechanism is
what makes it a rule rather than a headcount: CK's `UIMouse` resolves pointer
input with a **physics raycast into Layer 5** and therefore only ever finds a
`SpriteRenderer` with a `Collider`. A uGUI hierarchy is invisible to it, and to
everything downstream.

The canonical shape of a modded UI object:

This shape describes an **interactive UI window** — something the player opens,
clicks and navigates. A passive HUD element belongs on a different layer and
follows different rules; see [why a mod HUD stays invisible](prefabs-and-rendering.md#why-a-mod-hud-stays-invisible) before building one.

| Element | What it must be |
|---|---|
| Layer | `5` (UI) — windows only; a HUD element goes on `27` |
| Renderer | `SpriteRenderer` — never `Image` |
| Transform | plain `Transform` — never `RectTransform` |
| Sorting | the `"GUI"` sorting layer plus an explicit `sortingOrder` |
| Root class | `class MyUI : UIelement, IModUI` — inheritance *and* interface |
| Navigation | chain neighbours via `UIelement.bottomUIElements` / `topUIElements` |

The four `UIelement` neighbour lists — `top`, `bottom`, `left` and
`rightUIElements` — feed `UIelement.GetAdjacentUIElement` and nothing else: they
are **directional keyboard and controller navigation**. An element left out of
the chain still works with the mouse but cannot be reached with a D-pad or the
arrow keys. Mouse reachability is a separate mechanism entirely — see below.

**Wrap-around is a property of the chain, not of the navigation code.** The
index-based path wraps for free (`(selectedIndex + 1) % Count`); the
`useUIElementsForNavigation` path wraps only if the last element names the first
as its neighbour. Vanilla does exactly that where the screen is a real vertical
pick-list — `CreateWorldMenu` and `WorldSettingsMenu` are cyclic in **both**
directions in their prefabs — and leaves the chain open on forms (`Join Game
Menu`) and short button rows (`Pause Menu`). Don't read the code-side examples
as evidence against it: `ChooseCharacterMenu` and `SelectWorldMenu` chain
linearly because they are wiring rows that do not exist until the screen opens,
which is a limit of when they run, not a decision about wrapping. A mod with a
dynamic list closes the ring in the same loop that builds the chain.

**Trap: there is no `"UI"` sorting layer, and "layer" means two unrelated
things here.** `TagManager.asset` defines no sorting layer named `"UI"` — CK UI
sprites sort on **`"GUI"`** (uniqueID `1241602095`). Unity's *layer 5* is also
called "UI", but that is a tag-layer used for `Physics.Raycast` filtering, an
entirely separate axis. Setting one does not set the other, and both must be
right. Watch the round-trip too: an Editor-authored prefab child has come back
with `m_SortingLayerID: 0` while its tag-layer 5 was correct.

Inheriting from `UIelement`, reading `Manager.input` and touching
`API.Rendering.UICamera` are all permitted inside the Roslyn sandbox — see [the load-time sandbox](sandbox.md).

### How `UIMouse` picks and selects an element

`UIMouse.UpdateMouseUIInput()` (`Pug.Other:UIMouse:UpdateMouseUIInput:1`) casts
a UI-layer ray through `Manager.physics.RaycastNonAlloc`
(`Pug.Other:UIMouse:UpdateMouseUIInput:101`) on every frame it runs — and it
runs at most once per frame: `hasDoneMouseUpdateThisFrame`
(`Pug.Other:UIMouse:UpdateMouseUIInput:5`) makes a second call return early
without re-running the body, and several conditions below it return before the
ray is cast at all. `isMouseShowing` (`Pug.Other:UIMouse:UpdateMouseUIInput:17`)
is not one of them — it wraps the body, and its `else` releases a grabbed item
(`Pug.Other:UIMouse:UpdateMouseUIInput:289`). Whether it then calls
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
same pass, immediately before the dispatch. The two come apart only where that
re-derive did not happen — `flag2` set that frame, or a prefix of your own — and
that is what a selection assigned from code is betting on. Which handler
receives the click then depends on what is selected: an `InventorySlotUI` goes
through the repair / trash / lock / move branch
(`Pug.Other:UIMouse:UpdateMouseUIInput:159`), everything else through
`Manager.ui.currentSelectedUIElement?.LeftClick(…)`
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
marker or a sound ([a child option that is never registered](#a-sub-element-must-not-be-a-radicalmenuoption)); the index it did
not move is then left wherever it was, where the hover path would have cleared
it to `-1` on the way in.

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
1.3.1.3 on 2026-12-20. Stop when the pointer moves, the wheel turns, a click
arrives or an arrow key is pressed, as the tested code does (those ends were not
seen); without the last, the arrow keys do nothing.

A second call site skips the gate entirely
(`Pug.Other:UIMouse:UpdateMouseUIInput:78`): the gamepad's own "jump the pointer
to this element" path, which warps `pointer.position` and selects in the same
breath — and sets `flag2`, which disables the gate for the rest of that pass.
The two sites are therefore alternatives rather than a sequence: a mod patching
`TrySelectNewElement` sees **at most one** call per pass, and cannot tell from
inside the patch which site it came from.

**"The pointer moved" is measured in whole design pixels, on the mouse path.**
`pointer.localPosition` is written through
`RoundToPixelPerfectPosition.RoundPosition`
(`Pug.Other:UIMouse:UpdateMouseUIInput:27`, inside the branch taken when
`SystemPrefersKeyboardAndMouse()`), which rounds each axis to 1/16 of a unit —
one design pixel (`Pug.Other:RoundToPixelPerfectPosition:RoundPosition:1`, `ppu
= 16`). A movement that does not cross a design-pixel boundary leaves the value
bit-identical and contributes nothing to the gate. The quantum is a pixel of
CK's internal render target, not of the screen: `GetMouseUIViewPosition` already
divides by 16 (`Pug.Other:UIMouse:GetMouseViewPosition:5`), so the ratio between
the window and that render height decides how far the mouse has to travel — and
that height is a serialized setting, not a constant. `PugRP` initializes
`m_outputHeight` to 270 (`PugRP:PugCamera:m_outputHeight:3`), but whether it is
used at all hangs on `m_outputMode` (`PugRP:PugCamera:m_outputMode:2`), whose C#
default is the first enum member, `Native` (`PugRP:OutputMode:2-7`). The ratio
therefore cannot be read off the code, which is itself why "nudge the mouse by a
pixel" is not a portable instruction for forcing a re-derive.

There is **no `isSelectable` flag**. What makes an element selectable is a **3D
collider on the same GameObject that carries the `UIelement`** — that is where
`UIMouse`'s `GetComponent<UIelement>()` resolves — on the UI layer, passing
`isVisibleOnScreen` (active + enabled + non-zero lossy scale). Deselection runs
through `DeselectAnySelectedUIElement`
(`Pug.Other:UIManager:DeselectAnySelectedUIElement:1`) via
`UIManager.OnUIElementSelected` (`Pug.Other:UIManager:OnUIElementSelected:1`).

**Trap: it must be a `BoxCollider`, not a `BoxCollider2D`.** The raycast is 3D,
so `!u!65` is hit and `!u!61` never is — and the 2D component is the natural
first choice for a 2D sprite UI. It fails silently.

**Overlapping clickables are arbitrated by Z.** The ray starts at `pointer +
back * 5` along `Vector3.forward` and the smallest-distance hit wins. Two
colliders both at z-centre `0` are a nondeterministic tie; pull the one that
must win forward via `m_Center.z` (`-0.1` was enough in two cases, `-0.5` in
another). The collider's `z` extent is raycast depth (`4` in the shipped
scrollbar handle). Two consequences worth knowing: an open popup drawn over a
list does **not** leak hover to the elements behind it, so a guard for that is
dead weight; and `ScrollBar.UpdateHandleSize` — which runs only when the handle
is dragged or the content height changes — overwrites the handle collider's `y`
whenever it runs, so authoring that value is pointless either way:
`ScrollHeight` — content height minus window height
(`Pug.Other:UIScrollWindow:UpdateScrollHeight:3`) — is 0 until content actually
overflows the window, and below that `ScrollBar.Update` deactivates the whole
scrollbar root and never calls `UpdateHandleSize` at all; the moment it does
overflow, `UpdateHandleSize` runs that same frame and overwrites the authored
value anyway.

**Hover, not click, drives selection.** `RadicalMenu.SelectOptionIndex` fires
`OnDeselected()` on mere hover exactly as it does on arrow-key navigation.
Moving the mouse into empty space calls
`Manager.ui.DeselectAnySelectedUIElement()` and sets `selectedIndex = -1`
regardless of any override of yours. What that does to a field the player is
editing is in [text rendering and text input](#text-rendering-and-text-input).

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
matters in the opposite direction: two menu sounds closer together than 50 ms
collapse into one — and since the timer restarts on every play
(`Pug.Other:MenuManager:AttemptToPlayMenuSfx:6`), a steady stream of triggers is
capped at about twenty a second, not throttled pairwise. An *expected* sound can
therefore go missing. That makes a sound a poor thing to assert in a check — and
the highlight beside it is no better, for the reason given further up: it
follows `selectedIndex`, not the pointer. `unscaled` is why the window elapses
at all while the menu holds the game at `timescale = 0`.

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
`GRAYED_OUT` alike. Only `SelectIndexInDirection` filters on
`IsSelectionEnabled()`. That asymmetry is a trap for any menu whose
`menuOptions` contains entries that are not always reachable: put something
unselectable at either end of the list, and the entry points that address the
list **by index** — `SelectOptionIndex(0)`, `SelectOptionIndex(menuOptions.Count
- 1)`, or your own "enter the list" override — will land on it. From then on
`GetSelectedMenuOption()` reports it as the selection, directional navigation
asks *its* neighbour lists, and if those are empty the menu is stuck with
nothing visibly selected and no error anywhere. Keep unreachable entries out of
`menuOptions`, or make the index-based entry points walk to the first
`IsSelectionEnabled()`.

`SelectOptionIndex` is otherwise the well-behaved half: it returns
`false` when the index is unchanged and plays nothing. CK's own directional
navigation pairs the two correctly — `if (SelectNextIndex()) …Sfx…` — so the
sound follows a real change. Copy that pairing rather than calling
`SelectOption`, which cannot express it.

**Clicking a *different* element is a second, separate path — and it discards.**
`TrySelectNewElement` opens with a hardcoded
`Manager.input.activeInputField.Deactivate(commit: false)`, but that line is
gated on its `interactDownThisFrame` argument, which the caller fills with
`WasButtonPressedDownThisFrame(UI_INTERACT)` (inside an active menu, that value
is replaced with `Manager.input.IsMenuMouseInteractButtonDown()` before the
call — a press either way) — a real click, never a hover. So
hover-deactivation and click-deactivation are two mechanisms with two different
remedies; only the first one is what `dontDeactivateOnDeselect` suppresses.

### Subclassing a CK UI component

**Check whether the method is virtual before overriding it — CK is not
consistent about this.** Most UI base classes declare `protected virtual void
Awake()`, so `override` is the right keyword: `SlotUIBase`, `RadicalMenuOption`,
`RadicalMenu`, `ButtonUIElement`, and `UIelement.LateUpdate` are all virtual.

Some are not. `TextInputField` declares a plain `protected void Awake()`, and
there a subclass cannot `override` at all: hide it with `private new void
Awake()` and call `base.Awake()` explicitly. Unity dispatches the message once,
to the most-derived method, so the base body runs only if you call it — which is
also how you correct state a base `Awake` writes.

Grep the decompile for the specific class rather than assuming either shape.
Applying the hiding idiom to a method CK declared virtual produces a `new`-hiding
warning and forfeits the override CK intended you to use.

**Mirror a virtual's signature exactly.** `UIelement.OnDeselected(bool
playEffect = true)`, `GetHoverStats(bool)` — a near-miss compiles as a *new*
method and the override silently never binds, or fails with `CS0115`. Grep the
decompile before writing the override.

**An overridden `UIelement.LateUpdate` must call `base.LateUpdate()`** — CK's
own `ButtonUIElement` calls it first. The base implementation runs CK's
UI-element tracking; without it input blocking and other housekeeping quietly
stop working.

### Hit-testing without a collider

`Manager.camera.uiCamera.ScreenToWorldPoint(Input.mousePosition)` gives the
cursor position in world space, and because the uiCamera is **orthographic** the
resulting world X/Y are z-independent — no z calibration, no near-plane
fiddling. Comparing that against a panel's world rect (`popupPanel.position ±
panel.size / 2`) is a complete, collider-free hit test. `Manager.camera` is
sandbox-safe.

One mechanic solves two problems with it: **click-outside-to-close** (a naive
"any mouse-down closes" also fires on clicks *inside* the popup) and [mouse-wheel ownership](#mouse-wheel-ownership).
Note the direction: screen → uiCamera world is fine and useful; the dead end
that [prefabs and rendering](prefabs-and-rendering.md) warns about is the opposite projection, world → HUD.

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
  `[SerializeField]`, so Unity does not serialize it — adding a `BoxCollider` in
  the Editor gives you a component the option never looks at. The reference
  exists only at runtime.
- **An icon-only option gets no collider at all**, because `InitClickCollider`
  creates one only when a text is present. It renders fine and is dead to the
  mouse. Such an option must create its own in an `InitClickCollider` override.
- **`base.UpdateClickCollider` dereferences null on it.** With `labelText` null
  the branch reaches for `valueText`, so with both null it throws — today
  unreachable only because no collider exists in that case, which the previous
  point has just changed. Override it, do **not** call `base`, size from
  whatever the option actually draws, and set `clickCollider.enabled` yourself
  (that assignment lives in the base body you are skipping).

Vanilla does the same thing for its own graphical options: `SaveSlotPlayOption`,
`WorldSlotFromModOption` and `WorldSlotNewWorldOption` override **both** methods
with empty bodies and carry their collider in the prefab, hit-tested by other
means.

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
your `IModUI` component on that **same** root GameObject. Those two are what
CoreLib actually looks for — `RegisterModUI` does `GetComponent<ModUIAuthoring>()`
and **returns without a word** when it is missing, and the `UIManager.Init`
postfix instantiates the prefab and takes its `IModUI` off the instantiated
root.

The third part is a convention, not a check. `IModUI.Root` is a `GameObject`
property *you* supply, and CoreLib never inspects the name of what it points
at — the string `"root"` never appears in code its `UserInterface` module
executes, only once, in an XML doc comment on `IModUI.Root` itself. Every
mod in this family points it at a child GameObject named `root` holding all the
actual UI elements, and the next trap is why that split is worth keeping.

What you get for free: the window is mounted under
`UIManager.chestInventoryUI.transform.parent`; it hides automatically when
vanilla runs `HideAllInventoryAndCraftingUI`; and cursor, input capture, pause
behaviour and mouse mode all arrive through a postfix on
`isAnyInventoryShowing`, meaning vanilla's own logic does the work.

**Trap: that auto-hide disqualifies route A for an always-on HUD.**
`RegisterModUI` is meant for **modal** UI and hides it at
`HideAllInventoryAndCraftingUI` — the opposite of what a permanent HUD needs. An
always-on element is instead instantiated by the mod itself under
`Manager.ui.chestInventoryUI.transform.parent`; the layer and visibility rules
for that are in [prefabs and rendering](prefabs-and-rendering.md).

**Trap: the `root` child is the visibility carrier; the parent stays active
forever.** CoreLib never touches the GameObject carrying the `Window` /
`UIelement` / `IModUI` component: it instantiates the prefab once in its
`UIManager.Init` postfix and leaves it active for the window's whole life.
Visibility is entirely your own code's job — `ShowUI()` and `HideUI()` are
`IModUI` methods *you* implement, and they enable and disable `Root`, the
**child**; CoreLib only calls `HideUI()` from its
`HideAllInventoryAndCraftingUI` postfix. So any guard meaning "only while the
window is open" has to test `root.activeSelf` (or the interface's own
`IsVisible()`, which returns `Root.activeInHierarchy`).
`gameObject.activeSelf` is always true, never gates anything, and the guarded
code — usually a per-frame path — keeps running while the window is hidden.

**Trap: `OpenModUI` has no toggle, and a bare `HideUI()` freezes the player.**
One key to open and close means toggling yourself, and the close must not be a
direct `HideUI()`. CoreLib's postfix on `HideAllInventoryAndCraftingUI` does two
things: it calls `IModUI.HideUI()` on every registered mod UI **and** clears
`UserInterfaceModule.currentInterface` (via `ClearModUIData`). Clearing that
field is what releases the player from menu state, so a bare `HideUI()` leaves
`currentInterface` dangling and **movement stays blocked** — a symptom that
reads as a completely unrelated bug. Close through

```csharp
Manager.ui.HideAllInventoryAndCraftingUI(forceClose: false);
```

mirroring `PlayerController.CloseAnyOpenInventory`. For the open-vs-closed
decision itself, read *real* visibility (`Instance.Root.activeSelf`) rather than
`currentInterface` — which is `internal static` in CoreLib's
`UserInterfaceModule`, unreachable from a mod assembly at all, not merely prone
to going transiently stale.

**CoreLib forces `isAnyInventoryShowing` true for mod UIs — and only that
getter.** The per-UI getters (`Manager.ui.isPlayerInventoryShowing` and
friends) are **not** patched. Two consequences that pull in opposite directions:

- The game now treats your window as an inventory. The keyboard-shortcuts
  panel's **S** toggle key goes live over your window and the HUD's
  inventory-context elements stay up — see [suppressing the gameplay UI](#suppressing-the-gameplay-ui-while-a-modal-window-is-open).
- To distinguish "a vanilla menu is open" from "my own window is open" you must
  read a per-UI getter. The aggregate cannot tell them apart, and gating on it
  makes your own window block itself.

**Trap: `ModUIManager` does not exist.** CoreLib's official v3 and v4 docs show
`ModUIManager.OpenModUI(...)`. The real type is `UserInterfaceModule`. Read
CoreLib's source, not its docs.

**Trap: CoreLib's version label has diverged from the code it ships.** mod.io
has displayed "4.0.4" while hosting the 4.0.3 build, with the real 4.0.4 only on
GitHub as a tag. The two differ in measurable UI-pool behaviour — a
`PugText.Clear()` before `Object.Destroy` that fixes text vanishing on repeated
opens under one build does nothing under the other, and the changelog does not
mention UI at all. Verify pool behaviour against the build that is actually
installed rather than deducing it from the release tag's source.

### Route B — hand-mounted with Harmony

Instantiate your prefab yourself from a Harmony postfix on a vanilla UI's
`Awake`, and mount it under a specific vanilla path. This is also the route for
**in-place extensions** of an existing screen rather than a standalone window,
where you attach to something like:

```csharp
Manager.ui.mapUI.transform.Find("container/largeMapBorder")
```

The cost is roughly a dozen extra Harmony patches for cursor, pause, input,
mouse mode, hotbar and shortcut suppression — everything route A inherits from
vanilla — plus the maintenance of those patches across game updates. `moorowl`'s
`ItemBrowser` is the complete worked template for this route — read it for the
*pattern*, but see [the warning about reference mods](reverse-engineering.md#every-installed-mod-is-readable-source) before lifting an identifier
out of it: several of its most API-looking types are its own, not the game's.

### Suppressing the gameplay UI while a modal window is open

Four separate things stay up behind a modal mod window, and each defeats the
naive attempt in its own way:

| What | The call that works |
|---|---|
| The gameplay HUD | `Manager.ui.TemporarilyDisableGameplayUI()` / `EnableTemporarilyDisabledGameplayUI()` |
| The keyboard-shortcuts panel (`ShortCutsWindow`) | a per-frame `LateUpdate` **prefix** calling its public `HideUI()` |
| Button hints (`InGameButtonHintsUI`) | a `LateUpdate` **prefix** forcing its public `container` inactive |
| ESC opening the pause menu | a **postfix** on `MenuManager.IsPauseDisabled` forcing `__result = true` |

**Never use `Manager.prefs.hideInGameUI` for the HUD.** It `SetDirty()`s to the
player's prefs on disk — the same class of damage as writing through
`PrefsData`. The `TemporarilyDisableGameplayUI` pair instead flips a private
*runtime* scale-multiplier field; it is CK's own mechanism for opening a
`RadicalMenu`, and roughly 51 HUD elements self-scale to zero from it.

The shortcuts panel needs the per-frame prefix even though
`InventoryShortCutsButton.ShortcutsCanBeToggled()` **does** gate the S keybind
itself:
`if (InventoryShortCutsButton.ShortcutsCanBeToggled() &&
!Manager.input.textInputWasActiveThisFrame && …TOGGLE_SHORTCUTS_WINDOW)`. The
gate is not what reopens the panel — `ShortcutsCanBeToggled()` itself reads
`isAnyInventoryShowing`, and CoreLib forcing that getter true is what makes the
predicate pass. The patch does bind: `ShortCutsWindow.LateUpdate` is a
`protected override` declared on the type, and `HideUI()` is public.
`InGameButtonHintsUI` needs its own prefix for a different reason: its
`LateUpdate` re-asserts `container.SetActive(showKeyHints)` every frame, so a
one-shot hide is simply overwritten.

`IsPauseDisabled` is **not** a flag you can set. It is a private method
computing an expression over `preventPausing`, scene state,
`isAnyInventoryShowing` and two frame latches, so the patch has to name it as a
string — `[HarmonyPatch(typeof(MenuManager), "IsPauseDisabled")]`; the usual
`nameof` form does not reach a private member. The public
`MenuManager.PreventPausing(bool)`, which writes the `preventPausing` field that
expression reads, is the blunter alternative.

The list applies to any modal mod window. On route A, *why* the shortcuts panel
and the inventory-context HUD are up at all is CoreLib forcing
`isAnyInventoryShowing` true.

### The first `SetActive(true)` can cost a second

The first time you activate a prefab instance created from your own AssetBundle,
about 98 % of the time goes into the `OnEnable` cascade — first-time asset
loading and shader-variant compilation. One measured prefab took **1039 ms**;
slower machines take longer. Treat the magnitude as "expect something on the
order of a second for a UI prefab of comparable size", not as a constant — the
figure comes from a single menu prefab on one machine.

The cost is **instance-specific, not global**: opening a vanilla menu that uses
the same font beforehand does not warm it. Pre-instantiating does not help
either — `Instantiate` itself is ~1.3 ms. The lever is a `SetActive(true)`
immediately followed by `SetActive(false)` **in the same frame** at load time:
the cost is paid synchronously inside `SetActive(true)`, so no frame is rendered
in between and nothing flashes on screen. The first real open after that
measured 15.7 ms.

### Sprites and pixel alignment

UI sprites are authored at **pixels-per-unit 16**, and every position snaps to a
**1/16 grid**. CoreLib ships a `PixelSnap` component to enforce it — but read
the [on-grid distortion trap](prefabs-and-rendering.md) before using it, because rounding a position onto
the grid is exactly what produces it. The import settings that decide whether
your PNG even arrives as a `Sprite` rather than a `Texture2D` are covered in [prefabs and rendering](prefabs-and-rendering.md).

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
`GetCraftingUITheme` walks `craftingUIThemes` for a match and logs *"Missing
crafting ui theme setup for …"* when a theme was never configured. The returned
sprites are named `crafting_ui_hand_NN`; `Stone` is `11`. The call is
sandbox-clean, and the theme sprite **overrides whatever sprite you assigned in
the Editor**, so the Editor assignment is only a design-time preview.

## Item slots, icons and tooltips

### The vanilla tooltip is selection-driven, not entity-driven

`UIMouse.UpdateHoverText` (`Pug.Other:UIMouse:UpdateHoverText:1`) reads
`Manager.ui.currentSelectedUIElement` and calls four `UIelement` virtuals on it:
`GetHoverTitle()`, `GetHoverDescription()`, `GetHoverStats(bool)` and
`GetContainedObject()`. **No live ECS entity appears anywhere in that path.** To
show the vanilla tooltip for an arbitrary catalog item, a `UIelement` need only
return a `ContainedObjectsBuffer { objectData = new ObjectDataCD { objectID =
objectID, variation = variation, amount = 1, variationUpdateCount = 0 },
auxDataIndex = 0 }`. Spawning an entity, or porting your element onto the slot
grid, is the expensive wrong answer.

The tooltip is positioned relative to the `pointer` transform
(`Pug.Other:UIMouse:UpdateHoverText:711`) — it is **cursor-anchored**, so the
selected element's own transform position is irrelevant and an off-screen proxy
element works.

**Stat lines need a `SlotUIBase` instance.**
`SlotUIBase.GetHoverStats(ContainedObjectsBuffer, bool, bool)`
(`Pug.Other:SlotUIBase:GetHoverStats(ContainedObjectsBuffer, …):1`) is an
**instance** method. A bare `new GameObject().AddComponent<MySlot>()` throws an
NRE inside `SlotUIBase.Awake` on `animator.enabled`; giving the subclass an
empty `Awake` body (see [subclassing a CK UI component](#subclassing-a-ck-ui-component)) fixes it, and the helper
then returns title, description and stats correctly **without** `base.world` and
without any of the serialized slot fields — verified by spike: a coin gave title
and description and correctly no stats, a Copper Sword gave `statLines = 2`. The
helper needs no prefab instantiation at all.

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
  window opens (`Pug.Other:SignTextUI:ShowUI:7`), and sets the toggle from it. Nothing reads
  the state again while the window stays open.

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
| `RadicalOptionsMenu` | the options screen specifically |
| `RadicalMenuOption` | one row; subclass it for your own widgets |

`RadicalMenu.Awake()` (`Pug.Other:RadicalMenu:Awake:1`) collects rows with
`GetComponentsInChildren(includeInactive, menuOptions)`, so any
`RadicalMenuOption` sitting under the menu at `Awake` time is registered
automatically. That single fact dictates *when* you must inject. Note that this
**overwrites** whatever the prefab serialized into `menuOptions`, and that it
takes inactive children too — a template you keep switched off is collected
like a live row.

**Collection and routing are two different mechanisms; do not reason from one
to the other.** `menuOptions` decides what gets positioned and what an index
can reach; `isMenuOption` decides who receives selection. A control that
overrides `isMenuOption => false` is still collected here, so it is still
subject to the auto-layout pass — which is the usual reason such a button ends
up stacked somewhere unexpected (see [§ auto-positioning](#a-radicalmenu-positions-its-own-options--switch-that-off)). Note the
call uses the list overload, so grepping for `GetComponentsInChildren<RadicalMenuOption>`
finds nothing: the type appears only in the parameter.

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
writing to it risks corrupting the player's `prefs.json`. Keep your own file —
see [storing configuration and state](persistence.md).

### The three patches

```text
1. MenuManager.Init          PREFIX   add your entry to the options menu PREFAB
2. MenuManager.Init          POSTFIX  instantiate your own menu screen
3. RadicalMenu.TypeToMenu    PREFIX   resolve your invented menu id to it
```

**Patch 1** clones the vanilla "Go to UI settings" row — a
`RadicalOptionsMenuOption_PushMenu` — out of `MenuManager.optionsMenuPrefab`, and
repoints its `menuToPush` at an id of your own.

**Patch 2** instantiates the mod's own AssetBundle prefabs — the settings screen
and the list-detail screen, each via `Object.Instantiate(prefab,
Manager.camera.uiCamera.transform)` then `SetActive(false)` — rather than
cloning a vanilla menu. The title is not set here; the screen renders it later,
itself, from `Populate()`. `MenuManager.Init` itself does `optionsMenu =
InstantiateMenu<RadicalMenu>(optionsMenuPrefab)`; `optionsMenuPrefab` is a
public `GameObject` field and `optionsMenu` a public property with a private
setter.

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
(HealthBars) and `29314` are known to be taken, and `29314`/`29315` (a settings
menu and its drill-in screen).

**Trap: patch the prefab, not the live menu.** Adding your row to the already
instantiated `Manager.menu.optionsMenu` in a postfix is too late —
`RadicalMenu.Awake` has run, your row is not in `menuOptions`, and it renders as
a visible but unselectable entry. Inject into the *prefab* from the `Init`
prefix instead.

### Traps when cloning menu objects

**`Object.Instantiate(gameObject, parent)` threw an NRE when cloning a menu
option row.** The likely explanation: the two-argument overload activates the
clone mid-clone inside `Internal_CloneSingleWithParent`, so `OnEnable` and
`PugTextEffectMenuOption.ResetEffect` would fire before the row's `PugText`
component has been cloned. That internal call sequence is not checkable from
the decompile, and CoreLib itself uses this same overload without trouble, so
treat it as a hazard observed on this row shape rather than a blanket property
of the overload. Clone **parentless** and reparent afterwards, which sidesteps
it either way:

```csharp
var clone = Object.Instantiate(originalTransform);   // no parent argument
clone.SetParent(targetParent, worldPositionStays: false);
```

**On a prefab, use `PugText.SetText`, never `PugText.Render`.** This is the
"red twin". `Render` *builds glyph `SpriteRenderer`s*. Called on the shared
`optionsMenuPrefab` — a prefab asset, `gameObject.scene.IsValid() == false` —
those glyphs are baked into the asset. `MenuManager.InstantiateMenu` then clones
them into the live menu as **orphans**: they are not in the clone's `pt.glyphs`
list, so `PugText.Clear` and every re-render ignore them. They persist forever,
frozen at the language and colour they were rendered with — and because
`PugTextEffectMenuOption` had not yet coloured them, that colour is the dark red
`UNSELECTABLE_TEXT_COLOR`. While the mod was unlocalised the frozen glyphs
overlapped the fresh render perfectly and nobody noticed; the moment the live
entry rendered a *different* language, the frozen English copy showed up as a
dark red duplicate.

`SetText` only assigns `textString` and creates zero glyphs, leaving the prefab
row an unrendered template. **Every vanilla options row is an unrendered
template with `glyphs.Count == 0` — match them.** Diagnostic note: orphaned
glyphs belong to no live `PugText`, so `FindObjectsByType<PugText>` and
`pt.glyphs.Count` cannot see them. Only looking at the screen reveals them.

**Do not fight the colour.** A menu row's label colour is owned by
`PugTextEffectMenuOption`, which exposes public statics:

| Static | Value |
|---|---|
| `UNSELECTED_TEXT_COLOR` | `(0.5, 0.5, 0.5, 0.725)` |
| `SELECTED_TEXT_COLOR` | `(0.647, 0.792, 0.855, 1)` |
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

**Auto-layout exists — use it.** `LinearLayoutUIComponent` is CK's vertical
stacker: `RenderUIComponent(true)` plus `GetUIComponentRenderHeight()` replaces
hand-rolled box positioning. A scrollable own menu is `: RadicalMenu,
IScrollable` with a `UIScrollWindow` alongside.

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
`renderWidthPixels` × `renderHeightPixels`; an `InheritPlacementFromUIComponent`,
which reports the size of the component it references, such as the text it
holds (`Pug.Other:InheritPlacementFromUIComponent:GetUIComponentRenderWidth:1-8`),
and counts as depending on its children
(`Pug.Other:InheritPlacementFromUIComponent:IsUIComponentRenderingDependentOnChildren:1-4`),
so a resize keeps travelling through it; or a nested `LinearLayoutUIComponent`,
which measures what it holds.

**A resize travels upwards over the same chain and stops at the same gap.** A
`PugText` that renders calls `MarkUIComponentAsDirty(render: true)`
(`Pug.Other:PugText:OnProfanityChecked:36`), which passes the mark from parent
to parent for as long as each is a component whose rendering depends on its
children — a `LinearLayoutUIComponent`, a `ScrollableUIComponent` or an
`InheritPlacementFromUIComponent`, but not a `WrapperUIComponent` — and
re-renders the last one it reaches
(`Pug.Other:UIComponentMonoBehaviour:MarkUIComponentAsDirty:11-17`). Under a
plain GameObject it ends at the text itself, so no layout re-flows when that
text changes size, and an overlay hung under a plain GameObject inside a menu
re-flows none of the menu's UI components either. The menu's own option layout
is a separate mechanism that holders do not stop: `RadicalMenu.Awake` collects
every `RadicalMenuOption` below it, inactive ones included
(`Pug.Other:RadicalMenu:Awake:3`), and `Activate` repositions them through
`UpdatePosition` while `autoPositioning` is on
(`Pug.Other:RadicalMenu:Activate:48-51`). An overlay that carries a menu option
and exists when the menu wakes is laid out with the menu's options, holder or
not. A component stranded under a plain holder is not forgotten entirely: a
`RadicalMenu` with `shouldRenderDescendants` renders every active component
below it whose parent carries none, through `RenderUIComponentOrphans`
(`Pug.Other:UIComponentMonoBehaviour:GetAllUIComponentChildren:4`,
`Pug.Other:UIComponentMonoBehaviour:RenderUIComponentOrphans:5`), when it starts
and whenever it is re-enabled (`Pug.Other:RadicalMenu:Start:3-6`,
`Pug.Other:RadicalMenu:OnEnable:4-8`). Read from the source, not seen in game.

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
layouts only. Positions are rounded to 1/16.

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
- **`reversed` is gone.** A layout that stacked bottom-up in 1.2.1.5 now stacks
  top-down, and the stale field in its prefab does nothing.
- **The layout's width now positions things.** The widest child already set a
  vertical layout's width in 1.2.1.5. In 1.3 that width also drives the
  cross-axis placement above, under a `…Center` or `…Right` layout pivot, and
  the `background` sprite's `x`, under a `…Left` or `…Right` one: a `…Center`
  layout puts its background at `x = 0` whatever its width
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
fixed size. If the decoration is the taller one it spills past the slot. The
spill is symmetric when the child's pivot is a `Middle…` one, downward only for
a `Top…` one, and upward only for a `Bottom…` one. Between children the spill
lands in `gapBetweenItems` and is invisible. At the **first and last** child
there is no gap but the edge of the scroll viewport's [`SpriteMask`](#clipping-with-a-spritemask), so with
`paddingStart`/`paddingEnd` at their default `0` the outermost pixels are
clipped away.

The symptom is therefore *the first row's top and the last row's bottom look cut
off, while every row between them is fine* — and the fix is padding, not a taller
slot: the overhang is normal, the missing breathing room at the container's edge
is not. Enlarging every slot to contain its decoration would stretch the whole
list to solve a problem that exists at two rows.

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
Called from inside `RadicalMenu.Deactivate` it runs *within* the pop: the popup
never pops, and its Cancel/Yes buttons then survive across every later menu, all
the way into the main menu. An Editor build does not show this — only the game
does. CK itself sidesteps it with `Invoke("RestartToApplyModChanges", 0.1f)`;
the delay is the whole point, and a frame countdown out of `IMod.Update` does
the same job.

**Trap: the call can be refused, and it returns `void`.**
`StartNewDisplaySequence` opens with

```csharp
if (_priority > priority && textBackground.gameObject.activeSelf) return;
```

(`Pug.Other:PopUpText:StartNewDisplaySequence:3`), so a dialog already on screen
with a higher priority swallows yours whole — no dialog, no callback, no log
line, and nothing at the call site that could notice. Passing `priority: 0`, as
most mod code does, loses every such race. In a menu this is rare but not
impossible: world events raise popups while the options screen is open, and in
multiplayer another player can trigger one. Treat a dialog as something that
*may not appear*, and never make it the only route to an action the player has
already asked for.

The same single `centerPopUpText` is shared by every popup in the game, which is
the other half of this: a second sequence that is not refused while yours is
unanswered takes it over. Your callback is overwritten and never called, not
even with a cancel (`Pug.Other:PopUpText:StartNewDisplaySequence:8`), and the
yes button gets the newcomer's hold-to-confirm and pops-all-menus settings.

- **With a callback of its own**, text and callback are the new ones, but the
  captions on screen can stay yours: `UpdateOptionTexts` stores the new ones
  without drawing them (`Pug.Other:RadicalPopUpMenu:UpdateOptionTexts:18`), and
  the redraw compares the stored caption with itself and skips
  (`Pug.Other:PugText:HasCorrectGlyphs:3-6`, 1.3.1.3). Seen in game on
  2026-08-30, before 1.3: confirming on a "delete" button restarted the game.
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

**React to the answer in the callback, but push or pop no menu from inside
it.** On an option the callback runs before the dialog is popped: `OptionPressed`
invokes it (`Pug.Other:PopUpText:OptionPressed(PopupResponse):9`) and only then
comes `PopMenu` (`Pug.Other:PopUpText:OnPopupActivated:3-4`). On Back it runs
inside the pop, from `RadicalPopUpMenu.Deactivate`
(`Pug.Other:RadicalPopUpMenu:Deactivate:3-6`). Either way a menu pushed or popped
from the callback re-enters the stack mid-pop, which is the trap above; defer it
the same way. Updating the screen's own state there is fine. Read from the
source, not checked in game.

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

**`PopAllMenus` does not deactivate every menu it removes.** It stops after the
first menu from the top with `popsOtherActiveMenus`, the default, and clears the
rest of the stack (`Pug.Other:MenuManager:PopAllMenus:3-12`). The menus there
got `Deactivate(pop: false)` if one with that flag covered them
(`Pug.Other:MenuManager:PushMenu(RadicalMenu):9-11`), and none gets `pop: true`,
so cleanup a screen does only then is skipped while its sub-menu is open.

### The confirm dialog has two independent hardening levels

`StartNewDisplaySequence` guards a destructive answer twice over, and the two
are easy to confuse because both read as "make it harder to confirm":

- **`accidentalInputBlockDuration`**, default **1 second**, applies to *every*
  dialog. The yes-option reports `CanBeActivated() == false` while it runs, so
  the momentum of the click that opened the dialog cannot confirm it. Free, and
  the reason a dialog that appears under the cursor is not a hazard.

  > ⚠️ **`CanBeActivated()` does not gate the mouse.** It is consulted by the
  > input poll (`MenuManager.UpdateInputAndApplyToCurrentMenu`, `Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:1`), which
  > is what keyboard and controller activation runs through. A click takes the
  > other path: `UIMouse` → `UIelement.LeftClick` (`Pug.Other:UIelement:LeftClick:1`) →
  > `RadicalMenuOption.OnLeftClicked` (`Pug.Other:RadicalMenuOption:OnLeftClicked:1`), whose entire body is
  > `OnActivated();` — no `CanBeActivated()` anywhere. So overriding it to false
  > silences the sound and drops the footer hint, and the control still fires
  > when clicked. Anything that must not happen needs its own guard **inside**
  > `OnActivated`. CK gets away with it here because the dialog is modal and its
  > own timer is short.
- **`holdToConfirm`**, default `false`, changes what the yes-option's
  `OnActivated` does: instead of firing, it starts a **one-second hold** with a
  progress bar (`_exitContainer` becomes visible, `_exitMaskBarPivot` scales
  from 0 to 1). Releasing runs the bar back down. It is **not** device-specific:
  the poll accepts `IsMenuInteractButtonPressed() || IsMenuMouseInteractButtonPressed()`,
  so keyboard, controller and mouse all hold the same way.

`holdToConfirm` does **not** replace the dialog — the popup still appears with
both options, and the flag only affects the yes-option behind it.

**Where vanilla draws the line is worth copying.** CK passes `true` in exactly
two places, both unrecoverable losses of playtime: deleting a character
(`SaveSlotDeleteOption`) and deleting a world. Its own settings reset
(`Menu/ResetToDefaultsDialog`) passes `false`. A destructive action that the
player can redo in a minute belongs in the second group.

### Localising menu strings

Menu labels come from `TextDataBlock` assets, one per language, and `PugText`
resolves terms out of them — but the game-wide CSV shadows them at runtime, so
editing a `TextDataBlock` and seeing no change is the expected outcome rather
than a bug; see [localisation](localisation.md). In code the lookup is:

```csharp
API.Localization.GetLocalizedTerm(term) ?? term
```

Two behaviours to know about, because they pull in opposite directions:

- **The cloned options-menu entry relocalises natively.** It inherits
  `localize = true` from the vanilla row it was cloned from, and CK re-renders
  it on language change by itself. No `OnLocalizeEvent` hook is needed.
- **Everything inside your own menu should not.** Screen title, section hints
  and widget values are best rendered with `localize = false` and a
  pre-resolved string, because the menu re-populates on every open anyway and
  widget values are computed strings rather than single terms.

The inherited `localize = true` also means a **missing term renders as
`missing: <term>` in red**. The file format and merge behaviour that decide
whether a term exists at all are in [localisation](localisation.md).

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
is verified; a runtime crash was not reproduced this round. The fix stands
regardless: `PugText.maxWidth = 0f` on every single-line label, **before**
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

Only two paths give glyphs back. `PugText.OnDestroy` is not one of them; it
releases a material and nothing else (`Pug.Other:PugText:OnDestroy:1`).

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
leak takes a handful of opens with many entries and dozens with few.

Either cure closes it, and both were measured flat over 36 and more opens:

- `old.SetActive(false)` before the detach, so the row never becomes active
  again and has nothing to re-render.
- `Clear()` on every `PugText` in the row before the detach
  (`GetComponentsInChildren<PugText>(includeInactive: true)`), which frees the
  glyphs and deactivates each text as a side effect.

To measure a suspected leak, log `Manager.text.glyphPool.InUseCount` at the
start of each open. Not at close — the glyphs are only queued then, so every
close would read as a leak.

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
| put the caret `SpriteRenderer` on a **child** GameObject | `Update()` re-asserts `characterMarkBlinker.transform.position = pugText.position` (world X/Y, Z preserved) every frame, clobbering any offset on the caret GameObject itself; a child at a constant `localPosition` inherits the per-frame position and adds the nudge |

Because [hover drives selection](#how-uimouse-picks-and-selects-an-element), three further rules apply to any field inside a
menu:

- **Never commit the value from `OnDeselected`** — it fires on mere hover. The
  usable signal is the transition of `Manager.input.activeInputField`.
- **A guard in `OnLeftClicked` is structurally too late**: CK has already set
  `activeInputField` to null by then (verified with `Debug.Log` against the
  running game).
- Moving the mouse into empty space sets `selectedIndex = -1`, and
  `PugTextEffectMenuOption` then greys the row out **while it is still being
  edited**. No override of yours prevents that.

### A text row in a menu: `RadicalMenuOptionTextInput`

Inside a `RadicalMenu` you do not need `TextInputField` directly.
`RadicalMenuOptionTextInput` is CK's own base class for editable menu rows — the
same one `CharacterCustomizationOption_NameInput`, the character-name field,
uses. Deriving from it gives you the on-screen keyboard for controller sessions,
focus and blink handling, the visual read-vs-edit split, an inherited `readOnly`
field, `GetInputText()`, and `OnActivated → Manager.input.SetActiveInputField(this)`
— no input plumbing of your own.

**Trap: never shadow the inherited `public bool readOnly`.** A same-named field
of your own compiles (with `CS0108`), but CK's internals read the *base* field
and your shadow copy stays `false` forever.

**Trap: `RadicalMenuOptionTextInput.Update()` does not call `base.Update()`.**
So `RadicalMenuOption.UpdateClickCollider()` never runs, and every text row keeps
Unity's default `BoxCollider` — 1×1×1, centred on the origin — no matter what it
contains. Call it explicitly.

**Then widen what it produces.** `UpdateClickCollider()` sizes the collider to
the *rendered text width*, so backspacing shrinks it out from under a stationary
mouse and CK's hover system reacts as though the pointer had left the row. Size
the collider to the maximum row width instead. This second half applies to every
`RadicalMenuOption` whose text changes, not only to text-input rows.

**And beware the empty string, which measures as nothing.** `PugText.Render`
returns early on `string.IsNullOrEmpty(textString)` after setting `dimensions =
Rect.zero` (`Pug.Other:PugText:Render(bool, …):29`), so anything derived from
text metrics collapses for a blank row: a text-sized collider becomes unhittable
by `UIMouse`'s raycast, and a `renderHeightPixels` computed from
`dimensions.height` makes a `LinearLayout` swallow the row entirely. Keyboard
and controller still reach it, so an in-game check that does not deliberately
click the blank row will not find this. If blank rows are a legitimate state in
your UI, size from a frame sprite or a constant rather than from the text.

**On a controller, text entry goes through the on-screen keyboard — when the
keyboard actually opens.** `HandleTypingInput` enters the OSK block whenever
`!SystemPrefersKeyboardAndMouse()`, but that block returns only on success: it
asks `Manager.platform.platformImpl.GetControllerTextInput(…)` and returns
`true` only if that returns `true`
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
`RadicalMenuOptionTextInput` — CK calls them through the interface, so a shadowing
member on your subclass is never dispatched and cannot be used to intercept them.

**`Deactivate(bool commit)` throws its own parameter away.** The implementation is
two lines and never reads it (`Pug.Other:RadicalMenuOptionTextInput:Deactivate:1`):

```csharp
public void Deactivate(bool commit)
{
    Manager.input.SetActiveInputField(null);
    characterMarkBlinker.gameObject.SetActive(value: false);
}
```

CK's own callers do pass an intent — Escape arrives as
`Deactivate(!IsMenuBackButtonDown())` — and it is discarded on the way in. Two
consequences follow, and neither has a workaround inside your subclass, because
`Deactivate` is a non-virtual interface member (above):

- **Escape is not a cancel.** For every mod built on this base class, backing out
  of a field commits whatever is typed, exactly like Enter. If you need a cancel,
  it has to come from a patch, not from an override. A patch on
  `MenuManager.HandleTypingInput` can supply one: its prefix still sees
  `IsMenuBackButtonDown()`, and its postfix runs in the same call, after the body
  has cleared the field — so the row can be put back before anything reads it.
  Measured working on game 1.2.1.5.
- **The back key in a menu text field is Rewired action 6**, which
  `IsMenuBackButtonDown()` reads
  (`Pug.Other:InputManager:IsMenuBackButtonDown:5`). The binding lives in
  Rewired asset data rather than in the decompile, so it was measured rather
  than read: one Escape press while a field was active produced exactly one hit
  (2026-09-19). Worth stating because `Manager.input.GetButtonDown(int)` returns
  **`false` silently** for an action outside the active map — a wrong id never
  raises anything, it only makes the key appear to do nothing, which is
  indistinguishable from a feature that is wired up wrongly.
- **A transition-based commit cannot see intent.** Since the only usable "the user
  is done" signal is `activeInputField` moving away from your row, and the flag
  saying *why* is gone by then, every ending looks the same from inside the row.

**`UIManager.HideAllInventoryAndCraftingUI` ends an edit by blanking it**
(`Pug.Other:UIManager:TryHideAllInventoryAndCraftingUI:50`):

```csharp
if (Manager.input.textInputIsActive)
{
    Manager.input.activeInputField.SetInputText("");
    Manager.input.activeInputField.Deactivate(commit: false);
}
```

That is the same shape as the on-screen keyboard's result handler above — text set,
then deactivated, in one callback with no frame between — but it means the
opposite, so no timing rule can separate them; only the source of the call can.
This matters because the method has a dozen call sites and most are **world
objects**, not menu actions: `Chest`, `Cattle`, `VendingMachine`, `CraftingBuilding`,
`SignText`, `InstrumentUI`, plus `PlayerController.FadeOutAndLockPlayer` and
`CloseAnyOpenInventory`. In multiplayer the simulation keeps running while a player
sits in a menu, so **another player or a mob can wipe a field mid-edit**. If a
blanked field would cost data, prefix that method and commit first — committing
also clears `activeInputField`, so CK's own `textInputIsActive` guard then finds
nothing and the blanking never runs.

**While a field is active, the menu is deaf.** `HandleTypingInput` returns
`true` on every path (`Pug.Other:MenuManager:HandleTypingInput:1`), and its
caller returns immediately when it does (`Pug.Other:MenuManager:Update:21`) — so
all menu navigation and activation input is swallowed for as long as
`Manager.input.activeInputField` is set. Useful in both directions: no other row
can be selected or activated by keyboard or controller during an edit (the mouse
is a separate path and is *not* covered), so a rebuild triggered from a menu
option cannot destroy the row that currently holds the field.

**A collider you put in the prefab is NOT the one the option uses.**
`RadicalMenuOption.InitClickCollider()` only ever *creates* one:

```csharp
if (clickCollider == null && (labelText != null || valueText != null))
{
    clickCollider = gameObject.AddComponent<BoxCollider>();
    clickCollider.isTrigger = true;
}
```

There is no `GetComponent` anywhere in the chain, and `clickCollider` is
`protected` with no `[SerializeField]`, so the Inspector cannot fill it either. An
authored collider therefore leaves the field null, a second one gets added beside
it, and `UpdateClickCollider` sizes only the runtime one. Two consequences worth
knowing before copying what the vanilla prefabs appear to do:

- **The vanilla prefabs are not the counter-example they look like.** Every
  interactive option in `Join Game Menu.prefab` ships a collider — and every one of
  those classes (`RadicalMenuOptionTextInput`, `RadicalEnterTextMenu_EnterButtonOption`)
  takes the automatic path, so each of them runs with two. Leftovers, not a
  convention.
- **The real opt-out is overriding both methods empty**, which is what
  `SaveSlotPlayOption` and the `WorldSlot*Option`s do: they carry a hand-sized
  collider for a large tile whose hit area has nothing to do with text metrics, and
  they stop CK from adding or resizing anything. That is the only shape in which an
  authored collider is actually the one in use.

**The automatic path is gated on `labelText`/`valueText` being set.** An option
whose caption lives anywhere else gets **no collider at all** and is silently
unreachable by mouse while keyboard and controller still work. `InitClickCollider`
tries `GetComponent<PugText>()` on the option's own GameObject as a fallback, which
does not help when the text sits on a child.

**Trap: the row's `maxWidth` is a capacity, and a prefab `PugText.maxWidth`
silently disables it.** The two fields share a name and do opposite things:

| Field | Effect |
|---|---|
| `RadicalMenuOptionTextInput.maxWidth` | **capacity** — `AppendString` re-measures after inserting and restores the previous string if the text now exceeds it, and `Update` strips one trailing character per frame while it does |
| `PugText.maxWidth` | **wrapping** — `Render` runs `AddNewLinesToLinesExceedingMaxWidth`, inserting line breaks |

**Neither is a character count.** Both values are a **rendered width in world
units**, and both checks measure `pugText.dimensions.width` — the width the text
actually occupies on screen. `PugFont` carries a per-glyph `kerning` byte array
and an `enableKerning` flag, so the advance depends on the character *and* on the
one before it. How many characters fit is therefore a property of the string, not
of the limit: a row of `1`s and a row of `W`s reach the same width at very
different lengths, and a measurement taken with digits does not transfer to
letters. Size a field by measuring the widest realistic value, never by counting
characters.

Both checks above test `pugText.dimensions.width`. So once the PugText wraps, the
rendered width can never exceed the wrap limit, the capacity comparison never
becomes true, and the row grows *downward* instead of refusing input — overflowing
whatever frame or layout slot it sits in, with no error anywhere.

**Unlike `TextInputField`, this class never propagates its `maxWidth` to the
PugText.** The rule is therefore the exact inverse of the one in the table above:
here the prefab is the only place the PugText's value comes from, and it must be
`0`. CK does this consistently — in `Join Game Menu.prefab` every field's `text`
and `hint` PugText carries `maxWidth: 0` while the capacity lives on the component
(`sessionId` 14.5, `sessionIP` 22, `sessionPort` 2.1, `password` 16). A prefab
adapted from a display-only row is the likely place to inherit a non-zero value by
accident.

Keeping it at `0` also avoids the [kerning crash](#a-non-zero-maxwidth-can-crash-on-a-character-its-face-does-not-map) above, which only exists on the
wrapping path.

**Consequence: vanilla refuses an over-long value instead of scrolling it.** With
wrapping off there is no viewport — `localCharacterEndPositions` only places the
caret, and no offset is ever applied to the text — so a value wider than the
capacity is turned away keystroke by keystroke; `Shake()` (inherited, with
`shakeDuration` / `shakeMagnitude` / `shakesPerSecond` already serialized) is the
feedback CK provides for exactly that.

**That is a vanilla limit, not a structural one — but clearing one field is not
how it is lifted.** `maxWidth` is enforced **twice, asymmetrically**: the
per-frame trim in `Update` is gated on `maxWidth > 0f`
(`Pug.Other:RadicalMenuOptionTextInput:Update:23`), while the rejection at the
end of `AppendString` is not
(`Pug.Other:RadicalMenuOptionTextInput:AppendString:41`, plain `if
(pugText.dimensions.width > maxWidth)`). Set `maxWidth = 0` on its own and that
comparison is true for every non-empty string: the field then accepts nothing at
all, which reads as a broken row rather than an uncapped one.

A row that scrolls therefore needs three pieces, not one:

- **`maxWidth = 0` *plus* a replacement for `AppendString`.** The first stops the
  trim, the second removes the width rejection that would otherwise reject
  everything.
- **A viewport of your own** — a second `SpriteMask` clipping the glyphs
  horizontally, subject to [the combination rule below](#two-masks-over-one-renderer-combine-as-or-not-and), and an offset on the text
  transform that follows the caret.
- **A length cap of your own.** That width rejection is the *only* limit on the
  keyboard path, paste included: `HandleTypingInput` hands
  `GUIUtility.systemCopyBuffer` straight to `AppendString`
  (`Pug.Other:MenuManager:HandleTypingInput:78-80`), so removing the check
  without replacing it leaves an accidental Ctrl+V writing unbounded text into
  the field. `MaxCharactersForOnScreenKeyboard` (`[field: SerializeField]`,
  `255` on a stock row, `Pug.Other:RadicalMenuOptionTextInput:44-45`) is what
  the on-screen-keyboard path already enforces, and the natural value to reuse.

### Glyph positions are not string positions

`PugText.localCharacterEndPositions`
(`Pug.Other:PugText:localCharacterEndPositions:2`) is a list of **glyph** end
positions, and it is what places the caret: `Update` offsets the blinker by
`localCharacterEndPositions[currentCharIndex - 1].x`
(`Pug.Other:RadicalMenuOptionTextInput:Update:12`). Recovering an index from a
position — the nearest entry to where the caret sits — and then using that
number as a **string** index assumes the two counts agree. They need not, and
nothing announces when they stop.

`PugFont.Render` empties the list (`Pug.Other:PugFont:Render:30`) and adds one
entry per character at the bottom of its loop (`Pug.Other:PugFont:Render:223`).
Four paths through that loop never reach the add, or reach it having consumed
more than one character — and a fifth that looks like one of them is not:

| In the string | What the list gets | Line |
|---|---|---|
| a character the current face has no glyph data for | nothing — `GetGlyphData` fails and the iteration `continue`s before the add, so every index from there on sits one too low | `Pug.Other:PugFont:Render:128-130` |
| a colour tag | one entry for three characters (`i += 2`), or for eleven (`i += 10`) | `Pug.Other:PugFont:Render:116`, `Pug.Other:PugFont:Render:122` |
| a pause sign (a backtick or `*`, while `usePauseSigns` is on) | nothing | `Pug.Other:PugFont:Render:107-109` |
| more text than the container pool or the glyph pool can serve | nothing, and the loop `break`s — every later character is missing too | `Pug.Other:PugFont:Render:62`, `Pug.Other:PugFont:Render:137` |
| `\r` | one entry, then `continue` — the count does **not** shift | `Pug.Other:PugFont:Render:90-92` |

The last row is worth stating precisely because it looks like it would shift: the
carriage return leaves the iteration early, but it adds its entry first.

**The dynamic-font path may not populate the list at all.** There the list is
filled only under `trackDynamicTextCharacterEndPositions`
(`Pug.Other:PugText:RenderDynamicText:40`), and even inside that gate a prefix
whose `TMP_TextInfo` reports no characters adds nothing
(`Pug.Other:PugText:RenderDynamicText:47`). With the flag off, nothing on that
path ever writes an entry — and an empty list makes a nearest-entry search
return 0 for every query, so every insertion silently goes to the **front** of
the string.

**Two doors lead to that path, and only one of them is about language.**
`PugText.SetFont` tests `isWrittenToByUser` first
(`Pug.Other:PugText:SetFont:7`). If it is set, the face comes from
`TextManager.GetFontToUseForString` (`Pug.Other:PugText:SetFont:9`), which picks
whichever font matches the most characters of the current string — and hands
back the Thai *unicode* font, i.e. `SetDynamicFont`
(`Pug.Other:PugText:SetDynamicFont:1`), whenever the pixel faces match fewer
(`Pug.Other:TextManager:GetFontToUseForString:81-94`). No language is consulted
anywhere in it, so this door opens for **any** locale the moment a typed
character is one the pixel face does not map. Only with the flag off does
control reach `ShouldUseDynamicFont` (`Pug.Other:PugText:SetFont:19`), whose
test is `Manager.prefs.language == "th"`
(`Pug.Other:TextManager:ShouldUseDynamicFont:8`) — and which returns `false`
before ever getting there for text with `localize` off
(`Pug.Other:TextManager:ShouldUseDynamicFont:3-6`).

That last early return has an ironic consequence: a row that turns localisation
off for an entirely unrelated reason is thereby shut off from the Thai door too.
The protection is real, invisible in play, and easy to remove by accident.

**`Clear` never empties the list either.** It frees the pooled containers and
glyph renderers and clears `glyphs`, `glyphTransforms`, `glyphColorOverrides`
and `displayedTextString` — and stops there, in both modes
(`Pug.Other:PugText:Clear:1-25`). Emptying `localCharacterEndPositions` is
`PugFont.Render`'s doing alone, and `PugText.Render` returns early on an empty
string (`Pug.Other:PugText:Render(bool, …):29-33`) long before it gets that far.
So a field the player has just emptied still carries the previous render's
entries: `Count > 0` while the text length is `0`. Any soundness check comparing
the two counts has to special-case empty text, or it reports a fault on every
blank row.

**Vanilla's own `AppendString` already inserts at the caret**, not at the end
(`Pug.Other:RadicalMenuOptionTextInput:AppendString:37`) — so a replacement has
to carry the insertion point over, or typing into the middle of a value starts
appending at its end instead. `currentCharIndex` itself is `private`
(`Pug.Other:RadicalMenuOptionTextInput:currentCharIndex:1`). It is still
reachable, through the SDK's checked reflection rather than `System.Reflection`
(see [resolving a private member](sandbox.md#reaching-a-private-member-resolving-it-is-only-half-the-job)); a mod that instead derives the index from the
caret's position trades an authoritative counter for one recomputed from glyph
metrics, which is what makes every divergence above load-bearing.

### The caret's x has a basis, and the render path sets it

The blinker's x is a basis plus a glyph offset, and the basis is three summands
rather than one: `Update` computes `pugText.transform.position.x +
pugText.dimensions.xMin + 1f / 32f` and only then adds the glyph end position
(`Pug.Other:RadicalMenuOptionTextInput:Update:11-12` — the method itself opens
at `Pug.Other:RadicalMenuOptionTextInput:Update:1`, so this is its third
statement, not its first). That addend is guarded: outside `0 < currentCharIndex
<= localCharacterEndPositions.Count` it contributes `0f`, so a stale or empty
list collapses the caret onto the bare basis for every index, indistinguishable
from a caret genuinely at the far left. The divergences described above are
exactly what leaves a list in that state.

So anything recovering a caret index from a position has to subtract the whole
basis back off, and anything compared against a caret-derived number — a scroll
offset, a clamp, a hit test — has to stay in that same basis or the two quietly
disagree. This is not one screen's quirk: `TextInputField.Update`
(`Pug.Other:TextInputField:Update:1-9`) builds the same x basis for the other input class.

**`dimensions.xMin` is not zero by nature — but only one of four writers sets it
per alignment.** `PugText.Render` branches three ways
(`Pug.Other:PugText:OnProfanityChecked:3-22`), and an empty string
short-circuits before all of them with `dimensions = Rect.zero`
(`Pug.Other:PugText:Render(bool, …):32`). On the pooled pixel path
`PugFont.Render` sets `xMin` per horizontal alignment: `0 + rightToLeftXOffset`
for `left` (`Pug.Other:PugFont:Render:254`), `round(-width / 2) +
rightToLeftXOffset` for `center` (`Pug.Other:PugFont:Render:259`), `-width +
rightToLeftXOffset` for `right` (`Pug.Other:PugFont:Render:275`). On the dynamic
path `RenderDynamicText` builds it from TMP mesh bounds instead
(`Pug.Other:PugText:RenderDynamicText:39`), where alignment enters only through
the pivot. And in the non-pooled branch `pooledObj` is null, so the write at
`Pug.Other:PugFont:Render:293-296` never happens at all and `dimensions` keeps
whatever the previous render left in it.

A bound written as `dimensions.width - w` and one written as `dimensions.xMin +
dimensions.width - w` are therefore the same number for left-aligned text on the
pixel path, and different numbers otherwise — which is what makes a left-aligned
bench prove nothing about the general case. Which path a given `PugText` takes
is decided by the two doors described under [glyph positions](#glyph-positions-are-not-string-positions).

**No shipped language is right-to-left, and that is the whole of what keeps the
RTL machinery inert.** `rightToLeftXOffset` is added only while
`LocalizationManager.IsRight2Left && localized`
(`Pug.Other:PugFont:Render:12-14`). `UpdateStyleOverrides` separately mirrors
the alignment, `left` to `right` and `right` to `left`, on `IsRight2Left` alone
— a text with `localize` off is flipped too — for a text with
`invertHorizontalAlignment` set (`Pug.Other:PugText:UpdateStyleOverrides:16-26`);
21 of the 145 prefabs in the 1.3.0.6-6e73 export that carry the field set it.
`IsRight2Left` is I2's, tested against a 21-entry list (`ar-*`, `fa`, `he`,
`ur`, `ji`), and none of the thirteen languages that reach it (`en`, `de`, `fr`,
`pt-BR`, `it`, `ja`, `ko`, `ru`, `es`, `uk`, `zh-CN`, `zh-TW`, `th`) is on that
list.

**Do not read those thirteen off `I2Languages.asset`, and do not read them as
fixed.** The importer calls `ClearAllData()` — which empties `mLanguages` — and
rebuilds the set from the `LanguageDataBlock`s in the object database
(`Pug.Other:I2TextDataBlockImporter:TryImport:57-60`). The asset's own thirteen
are discarded first; that the same thirteen come back is a result, not a
guarantee. `AddLanguage(name, code)` then writes whatever code it is handed,
with no whitelist — and a mod can reach it today, because CoreLib's localisation
module calls exactly that
(`LocalizationModule.cs:LocalizationModule:AddTerm_Internal:4` in the CoreLib
source). An `ar`, `he`, `fa`, `ur` or `ji` from any mod therefore flips
`IsRight2Left`, turns an authored `left` row into a `right` one, and moves its
`xMin` from `0` to `-width` without a prefab changing anywhere. The inertness is
a property of what happens to be installed, not of the code — see also [the localisation table's format](localisation.md).

**The flip follows the style a text woke up with, not the one it has.**
`UpdateStyleOverrides` runs on every `Render` before a glyph is laid out
(`Pug.Other:PugText:Render(bool, …):27`), and it tests three things. First, a
`styleOverrides` entry for the current language replaces `style` wholesale with
a copy of that entry's style (`Pug.Other:PugText:UpdateStyleOverrides:4-15`).
None of the 1,492 `PugText`s in the 1.3.0.6-6e73 asset export carries one, but a
filled list would undo every edit to `style` while that language is active. The
flip's two tests then read `defaultStyle`, the copy of `style` that `Awake`
takes (`Pug.Other:PugText:Awake:6`). A clone that woke up `left` or `right` with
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

**The timer can be read instead of reproduced.** It is private, which
`API.Reflection` reaches inside the sandbox (see [resolving a private member](sandbox.md#reaching-a-private-member-resolving-it-is-only-half-the-job)),
and that route hands back a boxed *copy* of the struct — so reading
`isTimerElapsed`, whose getter ticks the timer forward
(`Pug.UnityExtensions:TimerSimple:elapsedTime:1-8` and
`Pug.UnityExtensions:TimerSimple:Update:1`), leaves the game's own field alone.
The copy belongs to the **route**, not to the field: Harmony's `ref ___field`
injection reaches the same kind of private `TimerSimple` by *reference*, where
no such guarantee holds. A shipping third-party mod turns that difference into a
feature — it reads one of these cooldowns through `API.Reflection`,
fast-forwards the local, and writes it back with `SetValue`, which is only
necessary because the read was a copy.

**Read it in a prefix.** Anything downstream of `IsKeyDown` sees the
post-`Start` state — `timer = 0f`, `isRunning = true`
(`Pug.UnityExtensions:TimerSimple:Start(bool):1-10`) — so `isTimerElapsed ||
!isRunning` is false there whether or not it *had* been ready. A prefix on
`HandleTypingInput` reads it before any branch consumes it. That is not the only
workable shape: `IsKeyDown` is an ordinary private method with a single
declaration (`Pug.Other:MenuManager:IsKeyDown:1`), so a postfix on it carries
vanilla's own per-key verdict in `__result` and needs no timer at all. That
route has since been measured; it is described below, along with what a foreign
mod can do to the guarantee it rests on.

**What a prefix captures is only half of vanilla's condition, and dropping the
other half puts the bug back.** `Pug.Other:MenuManager:IsKeyDown:4` leads with
`Input.GetKeyDown(keyCode)`, which fires irrespective of the timer — so a patch
acting on the captured value alone goes silent on a press edge that lands while
another key's `Start` is still running, which is exactly the failure being
fixed. The mod's own test has to be `Input.GetKeyDown(key) || (captured &&
Input.GetKey(key))`.

That combination is an over-set of vanilla's per-key condition, because a prefix
cannot know which branch will claim the frame: it reports ready in frames where
Backspace (`Pug.Other:MenuManager:HandleTypingInput:35`), Delete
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
Measured in game rather than argued — a postfix on
`Pug.Other:MenuManager:IsKeyDown:1` does fire, first observed call `Backspace ->
False`. No mod in the installed corpus had patched it before.

**"In the assembly" is the load-bearing qualifier, and a mod can break it.**
BetterTextInput ships an accessor assembly and calls `MenuManager.IsKeyDown` from
its own `HandleTypingInput` *prefix*, ahead of the chain that would have
short-circuited — for thirteen key codes, the two arrows among them. A postfix
cannot tell whose call it is answering, so with such a mod loaded an arrow
verdict can exist in a frame the game itself never asks about arrows, and whether
a clearing prefix runs after that probe is Harmony's load order rather than a
guarantee.

**What comes back is far smaller than what the chain removes**, and the
difference is one argument: every one of those arrow probes passes
`checkOnlyOnPressedDown: true`, which gates off the `GetKey`-and-timer disjunct
at `Pug.Other:MenuManager:IsKeyDown:4` — the same opt-out Return and KeypadEnter
use. So they answer `true` on a press edge only, at most one stray verdict per
physical press, against the 20 Hz repeat stream a held key produces. Two
surpluses two orders of magnitude apart, and reading them as the same thing
overstates the hazard.

**The larger foreign hazard is not the postfix's at all — it is the shared
timer.** `typingInputCooldown` is one field
(`Pug.Other:MenuManager:typingInputCooldown:1`), and a foreign probe that
returns `true` restarts it through `Pug.Other:MenuManager:IsKeyDown:6`.
BetterTextInput probes `Escape`, `Home`, `End`, both vertical arrows, `A`, `C`
and `X`, none of which vanilla's chain asks about, so the timer is restarted in
frames it otherwise would not be — which moves the repeat schedule under a
**prefix** reading that same field just as much as under a postfix. It also
cancels vanilla's body outright on several of those branches and forces its own
postfix result to `true`. So a mod that reaches into this path is a hazard to
either shape; the qualifier above is about which guarantee it breaks, not about
which route is exposed.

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
return and the shared field may still carry another key's value, and
`typingInputCooldown` itself is private, so reaching it still costs the
reflection route described above. The keyCode route needs none of that.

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
value holds the text, so the call cannot carry free text on its own. A value
outside the enum fails in `AllocPugText`, which indexes two private
dictionaries by type (`Pug.Other:ChatWindow:AllocPugText:3`,
`Pug.Other:ChatWindow:AllocPugText:18`), and `AddPugText` then indexes a third
(`Pug.Other:ChatWindow:AddPugText:4`) — all three filled by `Awake` from the
prefab list (`Pug.Other:ChatWindow:Awake:5`). Registering the value is enough to make it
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
client of a dedicated server a single line was sent, and it appeared. Both patch
targets are in `Pug.Other`, which the loader admits (see [the sandbox](sandbox.md)).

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

**Colouring that line is not simple, and the working method is a trap.** Setting
`style.color` (to `Color.yellow` and to an amber) in the `AllocPugText` postfix
produced **white** text in both cases, against expectation: the fade effect reads
`style.color` every frame
(`Pug.Other:PugTextEffectMaxFade:PugTextEffectLateUpdate:4`) and applies it
(`Pug.Other:PugTextEffectMaxFade:PugTextEffectLateUpdate:15`). The code points
at CoreLib, not at vanilla. CoreLib's command module patches the same method with
a postfix that turns every new chat line white
(`ChatWindowPatch.cs:ChatWindowPatch:OnAllocPugText:6`): its `style.color`
(`ChatWindowPatch.cs:ChatWindowPatch:SetColor:3`), the private `defaultStyle`,
and the glyphs (`ChatWindowPatch.cs:ChatWindowPatch:SetColor:8`). CoreLib
applies that patch when a mod loads the module
(`CommandModule.cs:CommandModule:SetHooks:3`). Two mods installed in the measured
setup load it, Drill Faster and Refill Ore Boulders, both in `EarlyInit`, and the
loader calls the first `EarlyInit` only after it has compiled and patched every
mod (`PugMod.Loader:Loader:LoadScripts:84`, `PugMod.Loader:Loader:Reload:110`).
Harmony runs postfixes of equal priority in the order they were applied
(`0Harmony:PatchInfoSerialization:PriorityComparer:10`), so CoreLib's ran after
the probe's, and its white is the colour that stayed. That the run loaded the
module is inferred, not read: both mods are installed and switched on, but the
run's log was not kept.

Read from the code, vanilla on its own keeps a colour set there. The chat line's prefab
carries no per-language style (`ChatMessageText.prefab:92`), so
`UpdateStyleOverrides`, which `Render` calls before it lays out any glyph
(`Pug.Other:PugText:Render(bool, …):27`), leaves `style` as it is, and the glyphs
take their colour from it. The `AddInfoText` overload the recipe calls is no
cause either: it passes `setColorFromRarity: false`, so the rarity colour that
the long overload writes never comes into play. The way round CoreLib follows
from the code and is unmeasured: colour the line after `AddInfoText` returns, the
way that overload applies the rarity colour after the render — `style.color`,
then `SetTempColor` (`Pug.Other:ChatWindow:AddInfoText(string[], Rarity, …):10`)
— and the way CoreLib colours its own replies
(`ChatWindowPatch.cs:ChatWindowPatch:SendMessage:8`). Set a colour on every
line, white included: a line comes back from its pool with the style it last had
(`Pug.Other:ChatWindow:AllocPugText:12`), and without the command module nothing
resets it.

The inline tag `[#RRGGBBAA]text[/]` does colour its span, but only when
`style.supportColorTags` is set on the instance
(`Pug.Other:PugFont:Render:118`), which the chat prefab leaves off
(`ChatMessageText.prefab:88`). The coloured span **stayed fully visible after
the rest of the line had faded out** — observed once, in one screenshot.
The code explains the observation: the fade applies its alpha through
`SetTempColor`, which skips every glyph a tag has coloured
(`Pug.Other:PugText:SetTempColor:18`), so a tagged glyph carries its own colour
and alpha and never fades. Treat that as read, not as seen: only the persisting
span was observed. The same skip applies to any `PugText` with
`supportColorTags`, so a tag can also defeat a tint or dimming applied through
`SetTempColor` on a menu row. Core Keeper has no yellow text or option state of
its own to reuse: `OptionActiveState` is `INACTIVE`, `ACTIVE`, `GRAYED_OUT`, and
vanilla's yellow is plain `Color.yellow` passed to `SetTempColor`.

## Rebindable keybinds

CoreLib's `ControlMappingModule` (a submodule, loaded in `EarlyInit`) puts a
real, rebindable action into **Options → Controls → Mods**.

### Always create your own category

```csharp
int catId = ControlMappingModule.AddNewCategory("MyMod");   // != "Mods"
ControlMappingModule.AddKeyboardBind(
    keyBindName:     "MyMod-ToggleThing",
    defaultKeyCode:  KeyboardKeyCode.F1,
    /* modifiers … */
    categoryId:      catId);
```

**Trap: `categoryId: -1` gives you a header-less row.** `-1` is CoreLib's
default "Mods" bucket, and CoreLib *deliberately* suppresses that bucket's
sub-header: `AddNewCategory_Internal` sets `_showActionCategoryName =
(categoryName != "Mods")`, on the reasoning that the Controls tab is already
called "Mods" and a redundant sub-header would be noise. The consequence for you
is a loose row at the top of the tab with no mod name and no description. Any
named category other than `"Mods"` gets the header. CoreLib migrates an
already-persisted action into the new category on load via
`ChangeActionCategory`, so switching later is safe.

Actions created this way get an id `>= 1000` and live in a mod-owned `player`
category. Poll them by name:

```csharp
ReInput.players.GetPlayer(0).GetButtonDown("MyMod-ToggleThing");
```

`AddControllerBind` and `AddMouseBind` with the **same name** extend that one
action onto other devices.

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
| `ControlMapper/MyMod-ToggleThingPC` | the action's row label |

The `PC` suffix is the keyboard/mouse variant of the action name. Note that the
description is a **category-level** label (CoreLib's own reads "Core Library
Commands"), not per-action — it stays correct as you add more binds.

### An unbound default renders the literal "None"

`AddKeyboardBind` always calls `keyboardMap.AddNewActionElementMap(..., keyCode:
defaultKeyCode)`; there is no branch that skips it for `KeyboardKeyCode.None`.
So a bind you registered as "unbound" still owns an `ActionElementMap`, and CK
renders that map's `elementIdentifierName` — the string `"None"`. A genuinely
unbound CK action has **no map at all**, and `ControlMappingMenu`'s setup loop
simply renders nothing for it.

The fix is to delete the forced None-map from the player's live maps on each
`rewiredStart` — idempotent, because CoreLib re-seeds it every `EarlyInit`:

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

All three still work in game 1.2.1.5, so a "my row is missing" symptom is almost
never a broken patch — check the header-suppression rule first.

CoreLib persists its own registries as JSON in the game config filesystem under
`mods/CoreLib/`:

| File | Contents |
|---|---|
| `KeyBindsCategories.json` | `{"Mods":[100,100],"CoreLib":[101,101],…}` |
| `KeyBindsActions.json` | `{"MyMod-ToggleThing":[actionId, categoryId], …}` |

Renaming an action leaves an orphan entry under the old name; it is harmless as
long as it has no element map, since nothing renders it. Both categories and
actions are re-logged each launch (`[Core Library - Control Mapping]: Added New
Category/Action: …`); a category logged without a `(Disabled)` suffix was
created user-assignable.

## The menu hint bar

The footer strip that reads "Navigate / Select / Back" is `MenuHelperButtons`, a
singleton on the menu manager. It is **not** the gameplay `InGameButtonHintsUI`.
It is refreshed **every frame** from `RadicalMenu.GetHelpButtonsToShow()`,
evaluated against whichever option currently has focus — so it genuinely is
per-selection contextual, and CK's own `RadicalPopUpMenu` and
`ControlMappingMenu` drive it that way. The hooks are:

- `RadicalMenu.UseCustomHelpButtons` — override to `true`
- `RadicalMenu.GetHelpButtonsToShow()` — return the set to display
- `RadicalMenu.OnSelectedOptionChanged()` — an empty `virtual`, yours to use

**Trap: the vocabulary is a closed enum and you cannot extend it.**

```csharp
enum HelpButtonTypes { NAVIGATE, SELECT, BACK, REFRESH, OPENPROFILE, RESET_DEFAULTS, CALIBRATE }
```

Each of the seven maps to a serialized GameObject slot carrying a **baked
per-platform glyph**. There is no clean way to add an eighth.

**One of the seven is all but unclaimed.** `RESET_DEFAULTS` is fully wired:
`MenuHelperButtons.Awake` registers it in `helpButtonToGameObject`
(`Pug.Other:MenuHelperButtons:Awake:8`) with a complete `HelpButton` — a `root`
GameObject, an `InputDependentSprite` and a `description` `PugText` carrying
`textString: Menu/Reset` with `localize: 1`, a term that exists in
`I2Languages.asset`. So if your prompt *means* what the slot is named, request
it and take the per-platform glyphs and the translation for free.

**Exactly one vanilla menu requests it, and no C# file says so.** The only two
mentions of `RESET_DEFAULTS` in any assembly are the enum member and that
registration — which is why this passage used to call the slot unused. It is
not: `ControlMappingMenu` returns it from `GetHelpButtonsToShow()`
(`Pug.ControlMapping:ControlMappingMenu:GetHelpButtonsToShow:1-9`), which hands
back two `[SerializeField]` lists verbatim, and the values live in the prefab
(`ControlMappingMenu.prefab:2459-2460`):

```
_helpButtonList:           0600000005000000000000000100000002000000
_helpButtonListNoJoystick: 05000000000000000100000002000000
```

As little-endian int32 that is `[6,5,0,1,2]` and `[5,0,1,2]` — CALIBRATE,
**RESET_DEFAULTS**, NAVIGATE, SELECT, BACK. The Controls screen really does show
a reset prompt, and it acts on it
(`Pug.ControlMapping:ControlMappingMenu:ResetDefaults:1-4`).

**The general lesson is worth more than the correction.** A grep across every
decompiled assembly is the right test for "is there a code path?" and still does
not answer "is this used?" — anything reaching the engine through
`[SerializeField]` is invisible in a decompile and lives only in prefab YAML.
The same shape appears elsewhere in this chapter: `DropdownUIElement`'s
`ToggleDropdownList()` has no C# caller either and is reached solely through a
prefab `onLeftClick` UnityEvent. When a decompile says "nobody calls this",
check the prefabs before believing it.

Using the slot in your own menu remains fine — the two screens are separate, and
`GetHelpButtonsToShow()` is per-menu. What the correction removes is only the
idea that the slot is free real estate.

When no slot fits your prompt — "[Y] Toggle view" and the like — **roll your
own hint object**: a `PugText` plus a sprite, parented under your own menu,
toggled with `SetActive` from `OnSelectedOptionChanged`. What you must not do is
repurpose a slot whose label means something else: the text is vanilla's, and
your prompt breaks the moment CK decides to request that slot itself.

**Trap: never call `base.GetHelpButtonsToShow().Add(...)`.** The base
implementation returns `Manager.menu.defaultHelpButtons` only when
`CanActivateCurrentOption()` is true — a **public field on the menu-manager
singleton**, and the very list instance the default path hands to every other
menu — and the menu's own private `helpButtonsNoSelect` otherwise. A single
`Add` on the shared list therefore mutates global state permanently: from the
first time your UI opens, the pause menu, the options menu and the main menu
all show your extra prompt, and the damage outlives your menu. Copy whichever
list you get before you touch it. `MenuHelperButtons.UpdateShowingButtons` stores the
reference it is handed and compares the next frame's list against it with
`SequenceEqual`, so an in-place edit is invisible to that check and the bar
stops refreshing as well.

### Never hand `GetHelpButtonsToShow()` a list you keep

The bar is refreshed every frame, so returning a freshly allocated `List` from
that override looks wasteful and the obvious fix is a reused field. **That fix
silently disables the bar.**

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
then keeps whatever it drew the first time, for the life of the screen. Two
buffers used alternately fail the same way for a subtler reason: CK stores only
the list it actually *redraws* from, so after a skipped frame it is still
holding the buffer the next call is about to overwrite.

So allocate. It is a handful of enum values, and `UpdateShowingButtons` builds
its own `List<HelpButton>` on every real update anyway
(`Pug.Other:MenuHelperButtons:UpdateShowingButtons:20`).

**Why this hides so well:** the same early-out also compares
`systemPrefersKeyboard`. Switching between keyboard and mouse changes it, forces
a redraw, and makes the bar briefly correct itself — so a frozen bar looks like
it is tracking the mouse rather than being stuck. It was diagnosed twice wrongly
on that basis (2026-08-30) before the buffering was ruled out, and it only
becomes visible at all once two rows of one menu produce *different* prompts;
while every row asks for the same set, a frozen bar is indistinguishable from a
working one.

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
(`Pug.Other:MenuHelperButtons:AlignActiveButtons:16-33`). A menu opening, a
selection moving onto a row that asks for other buttons, a switch between
keyboard and controller, a language change — each costs one frame without a
bar, and a measurement of the *active* renderers gives the previous state before
that `LateUpdate` and none after it.

Measuring all seven glyphs, shown or not, gets past the empty frame, but a
hidden glyph is not kept current. Its sprite and size are refreshed by
`InputDependentSprite.Update` (`Pug.Other:InputDependentSprite:Update:3`), which
an inactive root does not get, and by `UpdateShowingButtons` for the listed
buttons only (`Pug.Other:MenuHelperButtons:UpdateShowingButtons:31-32`), so a
hidden glyph keeps the device it was last shown under — or, never shown, the
prefab's state. The edge still comes out at `y = −6.28125` in the camera's frame
on either device, because Navigate's glyph is a 23-px sprite in every setting,
the prefab's default included, and no glyph is taller. The blink is read from
the source. The edge was checked in game only coarsely: on 1.3.0.6-6e73 under
CrossOver, a box whose lower edge sat 0.25 above the edge measured this way
cleared the bar on two different menus, in one mod. That shows the bar's top
lies below the box and no more — 0.25 is wider than the 0.21875 between
`−6.28125` and `−6.0625`, so it does not tell the two apart.

## Which input actions you can use inside a menu

**Take `OpenProfile`, Rewired action id `223`.** Of the menu face-button actions
it is the only one vanilla never evaluates anywhere. The id appears twice: its
`RewiredConsts` definition (`Pug.Other:Action:OpenProfile:2`), which is how you
reach it, and a single evaluation inside
`InputManager.IsOpenProfileButtonDown()`
(`Pug.Other:InputManager:IsOpenProfileButtonDown:5`) — and *that* method has
zero callers in the whole decompile. Nothing collides with you.

**`MenuSecondaryActivate`, action id `221`, is the fallback.** It is free inside
a normal settings menu, but not unpolled: `ModIOBrowserInputCapture` reads it
(`Pug.Other:ModIOBrowserInputCapture:HandleInputReceiver:10`) to fire
`InputReceiver.OnAlternate()` while the mod.io browser has focus. Use it when
223 is taken.

Both are category `"Menu"` and both are `RewiredConsts.Action` constants in
`Pug.Other`; `221` is additionally mirrored as
`CoreKeeperInput.Action.MenuSecondaryActivate` in `PugMod.SDK.Runtime`. Both
are bound by default to a controller face button, and polled the same way:

```csharp
Manager.input.GetButtonDown(223);
```

**Which physical button that is depends on the controller map — measure, don't
assume.** The binding is per controller template, not one global mapping: in the
shipped Rewired Input Manager asset, action `221` binds to
`_elementIdentifierId: 7` in two maps and to `5` in a third. So a hint that
names a face button ("[Y] Toggle view") is only right for the template you read
it off; if the label matters, read the element back at runtime rather than
hardcoding it.

**Controller only.** Neither action has a keyboard default, and you cannot give
one through the Controls screen: their category `"Menu"` is tagged `_tag: system`
with `_userAssignable: 0` in the Rewired Input Manager asset, and category
gating wins even though the action itself is marked `_userAssignable: 1`.

**The general rule: only `player`-tagged Rewired categories are rebindable.**
Every `system` category — `Menu`, `Debug`, `ControlMapperUI` — is effectively
read-only for mods and hidden from the Controls screen. You *can* write a
keyboard default onto 221 directly through Rewired's `UserData`, but the result
is invisible, non-rebindable, global and of uncertain persistence.

**Do not pick an action id because its name fits — pick it by category.**
`RewiredConsts.Action` carries a `categoryName` on every constant
(`Pug.Other:Action:UIInteract:1` ff.), and the category, not the name, decides
whether your poll ever sees anything: each one has its own controller maps,
enabled and disabled as a set. The trap has a concrete shape. A settings screen
wanting a "reset to defaults" prompt will find `ResetDefaults = 300` and read it
as the obvious answer, but 300 sits in `ControlMapperUI` ("UI for control
mapper", `_id: 4`) together with `Calibrate = 301` and `SelectNextCategory` /
`SelectPreviousCategory` = 298/299 — a closed set belonging to the Controls
screen, which is the only place that polls them
(`Pug.ControlMapping:ControlMappingMenu:PollForInput:1-19`). The `Menu` category
(`_id: 1`) is the one that applies while any menu is open, and 221/223 above are
its members. Both categories are `_tag: system` and `_userAssignable: 0`, so
accessibility does not tell them apart — only membership does.

**The clean keyboard path is therefore a CoreLib action** (see above): a new
action in a mod-owned `player` category, visible and rebindable in Controls.

## Redirecting menu input — how a "mode" is possible

A mod screen sometimes needs directional input to mean something other than
"move the selection" for a while: grab a row and move it, nudge a value, aim
something. That is a **mode**, and it is reachable without a Harmony patch —
but only on the keyboard/controller path, and only because of how CK routes
input.

**`MenuManager.UpdateInputAndApplyToCurrentMenu`
(`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:1`) decides nothing
itself.** It reads the input, then hands every case to a method on the top menu
— `SelectNextIndex()`, `SelectPrevIndex()`, `SkimLeft()`, `SkimRight()`,
`OnCloseMenuRequest()`, `CanActivateCurrentOption()`. Whoever owns the menu
therefore owns the input, and a `RadicalMenu` subclass can reinterpret it by
overriding what the dispatcher calls. What is reachable:

| Lever | Where | Reachable from a mod |
|---|---|---|
| `RadicalMenu.SelectNextIndex` / `SelectPrevIndex` | `Pug.Other:RadicalMenu:SelectNextIndex:1` / `Pug.Other:RadicalMenu:SelectPrevIndex:1` | **`public virtual`** — override to reinterpret ↑/↓ |
| `RadicalMenu.OnCloseMenuRequest` | `Pug.Other:RadicalMenu:OnCloseMenuRequest:1` | **`public virtual`** — return `false` to swallow Escape/B without popping |
| `RadicalMenuOption.CanBeDeselected` | `Pug.Other:RadicalMenuOption:CanBeDeselected:1` | **`public virtual`**, default `true`, **no override anywhere in Pug.Other** |
| `RadicalMenu.SkimLeft` / `SkimRight` | `Pug.Other:RadicalMenu:SkimLeft:1` / `Pug.Other:RadicalMenu:SkimRight:1` | `internal`, not virtual — **unreachable**; they forward to the *option*'s `OnSkimLeft/Right`, which is the way in |
| `RadicalMenu.CanChangeIndex` | `Pug.Other:RadicalMenu:CanChangeIndex:1` | `protected`, not virtual — callable, not overridable |

**Returning `false` from `OnCloseMenuRequest` skips the sound and the activation
cooldown along with the pop**
(`Pug.Other:MenuManager:UpdateInputAndApplyToCurrentMenu:31-35`). An override
that handles Back itself, say from a page to a list in the same screen, has to
add them (used on 1.3.1.3 on 2026-12-20; Esc was seen to lead back, the sound
was not noted):

```csharp
AudioManager.SfxUI(SfxID.FIXME_menu_select, 0.4f, reuse: false, 1f, 0f, playOnGamepad: true);
Manager.input.StartMenuActivationInputCooldown();
```

**Vanilla does this itself.** `RadicalCreditsMenu` overrides
`SelectNextIndex`/`SelectPrevIndex`
(`Pug.Other:RadicalCreditsMenu:SelectNextIndex:1`,
`Pug.Other:RadicalCreditsMenu:SelectPrevIndex:1`) and returns `false` from both,
so the credits scroll on their own and directional input does nothing. The
pattern is CK's, not an exploit of it.

**CK's own two modes are built differently, and you cannot join them.**
`InputManager.activeInputField` (`Pug.Other:InputManager:activeInputField:1`)
and `activeDropdown` (`Pug.Other:InputManager:activeDropdown:1`) are `{ get;
private set; }` fields that `UpdateInputAndApplyToCurrentMenu` consults *before*
the menu — which is why an open dropdown eats the back button and a focused text
field eats everything. A mod cannot add a third such channel; the override route
above is its replacement, and it lands one step later in the same dispatcher.

**`CanBeDeselected` is the one lever nothing in the game uses.** It gates
`CanChangeIndex()`, which all four navigation methods call first, so a row
returning `false` freezes the selection on itself. Note what that does *not*
do: it makes `SelectNextIndex` return early, so the mode gets no input from it
either — useful as a second lock, not as the mechanism.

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
`handleNavigationInternally = true` (saving the previous value in
`_originalInternalNavigation` and restoring it on the way out), plus a colour
change for feedback. Activate to enter, activate again to leave; ←/→ keeps
working because `SkimLeft/Right` fall through to the option after
`NavigateInternally` declines.

To move a *sub-element* rather than swallow input, copy the player list
(`Pug.Other:ListConnectedPlayers:NavigateInternally:1`): ask
`GetAdjacentUIElement` on the currently selected child and call `Select()` on
the result.

**Redirecting focus onto a remembered child is something you do yourself, in
`OnSelected()`.** The player list keeps a `lastSelectedPlayerButton` and calls
`Select()` on it from its own `OnSelected()` override. There is no framework
hook that asks an option "who should get focus now?" on the way in.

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
screen that tears its rows down and rebuilds them (see § "Long lists: CK ships
no recycler") has to keep the value one level up, on the screen, and write it
onto the fresh option **before** selecting it — the row is gone by the time it
could remember anything.

### A sub-element must not be a `RadicalMenuOption`

The vanilla sub-elements this pattern comes from are `ButtonUIElement`s
(`Pug.Other:ButtonUIElement:1`) — plain `UIelement`s. That is load-bearing, because
`UIelement.Select()` routes on one property:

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

So a `RadicalMenuOption` used as a child of a row, never registered in
`menuOptions`, can be `Select()`ed all day: `currentSelectedUIElement` moves to
it, and **`OnSelected()` never fires**. Selection markers stay hidden and any
state that override was meant to record is never written, while navigation looks
like it is working. Either derive such a child from `UIelement`, or override
`isMenuOption => false` on it and say in a comment why.

> ⚠️ **This path is only reachable when the menu has
> `useUIElementsForNavigation: 1`.** `SelectNextIndex`/`SelectPrevIndex` consult
> `SelectIndexInDirection` only then; on the index-based path the flag is never
> read. Ten shipped menus set it — `Pause Menu`, `Join Game Menu`,
> `CreateWorldMenu`, `WorldSettingsMenu`, `ControlMappingMenu`,
> `ManagePlayersMenu`, `SelectSessionMenu`, `InvitePlayersMenu`,
> `CharacterMagicMirrorUI`, `BiliBili Connect Menu` — and **`UISettings.prefab`
> is not one of them**, nor does any of its options set
> `handleNavigationInternally`. A screen cloned from the options menu therefore
> starts on the index path and has to be switched over deliberately, which also
> changes how every existing row is reached (see § "Options that exist but cannot
> be changed right now" for the skip that stops working there).
>
> The slider's activation flag is likewise switched on in exactly one shipped
> prefab, `ControlMappingMenu.prefab` — so the mode exists in the game, but not
> in the options menu whose rows the class is named after.

**The hint bar follows a mode for free.** `MenuManager.UpdateHelperButtons`
(`Pug.Other:MenuManager:UpdateHelperButtons:1`) runs from `LateUpdate` **every
frame** and calls `topMenu.GetHelpButtonsToShow()` unconditionally, so a screen
that reports different hints while a mode is active sees them appear
immediately, with nothing to notify. (The `SELECT` hint's own caption is not
free: its `SelectButtonVariation` is derived from
`selectedMenuOption.isOnOffToggle` and `IsOn()`, not settable by the menu.)

**Hold-to-act is an established menu gesture — for both input kinds.**
`PopUpOption` (`Pug.Other:PopUpOption:1`) keeps a `_isHoldingToConfirm` flag,
shows an `_exitContainer` while it is set, and polls
`IsMenuInteractButtonPressed() || IsMenuMouseInteractButtonPressed()`
(`Pug.Other:PopUpOption:Update:3`) — controller and mouse in the same branch.
`IsMenuMouseInteractButtonPressed`
(`Pug.Other:InputManager:IsMenuMouseInteractButtonPressed:1`) is the held state,
`…ButtonDown` (`Pug.Other:InputManager:IsMenuMouseInteractButtonDown:1`) the
edge.

**The mouse does not travel this path at all.** It runs through `UIMouse`
(`Pug.Other:UIMouse:1`), which drives `Manager.ui.currentSelectedUIElement` from hover (§
"How `UIMouse` picks and selects an element") and re-derives that selection
whenever its gate opens — pointer movement is the usual trigger, but an interact
press, a selection that has gone or stopped being visible, and a ray that hits
nothing each open it with the pointer standing still. So a mode built out of the
levers above is controller/keyboard only; giving it a mouse equivalent means a
**second, separate path** — read the held state, read CK's hover selection as
the target, act on release — that meets the first one at the operation, not at
the input. Budget for two paths, not one.

**Count the whole bill before choosing this shape.** Opting a control out of
CK's routing is one decision with a long tail, and the items arrive one at a
time — each looking like an isolated bug rather than the next instalment.
Measured on one drill-in screen with three icon buttons per row, in the order
they surfaced: `OnSelected` never fires (the `isMenuOption` override itself);
the click collider must be built by hand (no text to derive one from); keyboard
activation must be forwarded from the row; directional input must be
intercepted (`handleNavigationInternally`); which control has focus becomes
state you own and must not let leak; the hover clears `selectedIndex`, which
silently disables CK's activation sound *and* makes the next arrow press start
from the first or last option; and finally that state needs a "did this come
from the pointer or the keyboard?" test, for which no reliable flag exists (see
`SystemIsUsingMouse` below).

The trap inside the trap: restoring the focused control from your own state
inside `OnSelected` looks like the obvious fix and is **unstable**: the row is
selected (sound), your code redirects to the button while the ray still points
at the row, so the next time the gate opens the row is no longer the current
selection and is selected again (sound) — and the redirect fires again.
`Select()`'s guard does not stop it — the redirect is what makes
the row differ from the current selection each time. A literally motionless pointer
settles after one round *if* the redirect target stays visible — hide or disable
it, as a row rebuild does, and the fifth disjunct keeps the fight going with the
mouse standing still. And while the last device used is a controller, the
first disjunct holds the gate open regardless of the pointer — unless `flag2`
was set that frame.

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
the other way: from a plain button *to* a real option. Worth knowing as the
shape of a redirect that does not fight, not as a drop-in for this one.

None of these is unsolvable, and together they are a re-implementation of
CK's selection model. **When a control needs to be navigable in its own right,
`useUIElementsForNavigation` is the cheaper answer** — neighbour wiring instead
of remembered state, with hover, sound and activation coming from CK. Reserve
the non-`menuOption` shape for elements that are genuinely *not* navigation
targets, which is what CK uses it for.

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
    if (flag || Manager.input.IsMenuMouseInteractButtonDown())
        AttemptToPlayMenuSfx(SfxID.FIXME_menu_select, 0.6f, 0f, reuse: false);
    if (flag) { ActivateSelectedOption(); return true; }
}
```

**The mouse activates nothing here** — that runs through `UIMouse` and the
element's own `OnLeftClicked`. It appears in this block solely in the sound
branch. The sound is therefore a receipt for the *button press*, and its one
condition is `CanActivateCurrentOption()`
(`Pug.Other:RadicalMenu:CanActivateCurrentOption:1`): whether
`menuOptions[selectedIndex]` is activatable
(`Pug.Other:RadicalMenu:GetSelectedMenuOption:1`). It says nothing about what
the pointer was over, and nothing about whether the click reached anything.

Two consequences when building controls of your own:

- **Hovering a sub-element that is not a `menuOption` disarms the activation
  sound for the click that follows.** `UIMouse.TrySelectNewElement` calls
  `DeselectAnySelectedUIElement`
  (`Pug.Other:UIManager:DeselectAnySelectedUIElement:1`) before every hover
  change, and that unconditionally runs `MenuManager.DeselectAnyCurrentOption` →
  `selectedIndex = -1` (`Pug.Other:RadicalMenu:DeselectAnyCurrentOption:9`). The
  `Select()` that follows only restores the index for a real menu option,
  through `SelectOption`; for anything else it merely calls `OnSelected()`. So
  the pointer leaves the menu with **no selected option**,
  `CanActivateCurrentOption()` is false, and neither the selection sound nor the
  activation receipt can fire. A keyboard activation of the same control still
  sounds, because no hover change happened and the index still names whatever
  was selected — which is how a control ends up audible on Enter and silent on
  click. CK's own dropdown open button behaves exactly this way.

  `ActivateSelectedOption` has nothing to act on either, which is why such an
  element needs its own click path (`OnLeftClicked`) rather than CK's
  activation.

  **The hint bar does not report this state, and cannot be used to diagnose
  it.** `RadicalMenu.GetHelpButtonsToShow` does consult
  `CanActivateCurrentOption()` (`Pug.Other:RadicalMenu:GetHelpButtonsToShow:3`), but `MenuManager.UpdateHelperButtons`
  (`Pug.Other:MenuManager:UpdateHelperButtons:14`) only calls that method when an option is actually selected — or
  when the menu sets `UseCustomHelpButtons`. With no selection and without that
  flag, the footer falls back to `defaultHelpButtons`, which carry SELECT. So a
  menu whose selection the pointer just cleared shows an unchanged footer,
  hint included. Tested in game after predicting the opposite.
- **`AttemptToPlayMenuSfx` (`Pug.Other:MenuManager:AttemptToPlayMenuSfx:1`)
  discards calls inside a 50 ms unscaled cooldown**
  (`Pug.Other:MenuManager:sfxCooldownTimer:1`) and reports nothing. Two sounds
  triggered by one gesture collapse into one, so the same control can sound one
  time and not the next without anything about it having changed — which makes
  "it made no sound" a weak single observation.

## A `RadicalMenu` positions its own options — switch that off

`RadicalMenu.Activate()` ends with:

```csharp
if (autoPositioning)
    UpdatePosition();
RenderUIComponent();
```

`UpdatePosition()` walks `GetAllCurrentlyActiveMenuOptions()` and **writes
`transform.localPosition` on every one of them**, stacking them at
`menuEntryVirtualHeight` per entry from `menuEntryStartPositionY`. It is CK's
layout for a plain vertical list of menu entries, and `autoPositioning`
defaults to **`1`** on the component.

**A screen that lays itself out — a `LinearLayoutUIComponent`, a hand-written
`RenderContent` — must set `autoPositioning: 0` in its prefab.** Otherwise two
layouts write the same transforms in the same frame, CK's first and yours
second.

**Why that stays invisible for a long time.** While every option is a top-level
row, both layouts order the same set in the same sequence, and yours simply
overwrites CK's — the bug is present and has no symptom. It surfaces the moment
a row contains options **of its own**, because CK's stack treats those as
further entries of the same list while your layout only knows about rows. The
tell is a fixed offset per option: the children of row *n* sit at a multiple of
`menuEntryVirtualHeight`, and the step between rows is that value times the
number of options each row contains.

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
`scrollable` directly, copies it into `_scrollable` itself and, if it is null,
sets `base.enabled = false` permanently — the window is dead for the rest of its
life. A `LogError` names the cause — the test is whether the object implements
`IScrollable`, not whether it is null. Wire your `IScrollable` implementor into
that slot in the Editor, or in the prefab YAML as `scrollable: {fileID: <your
MonoBehaviour id>}`. Setting the private field later via reflection does not
help; `Awake` has already disabled the component. And because `Awake` does that
copy, a mod never needs to write `_scrollable` at all: the older three-call
pattern (reflect `_scrollable` into place, `UpdateScrollHeight`,
`SetScrollValue`) collapses to two calls.

**`UpdateScrollHeight` is private, and must run before you reposition.** It computes
`scrollHeight = <full content height> − scrollWindow.windowHeight`, and it is
private, so a mod invokes it via `API.Reflection.Invoke` over a member resolved
through `GetMembersChecked()`/`GetNameChecked()` — the sandbox-legal reflection
surface, detailed in [the load-time sandbox](sandbox.md). After **any** change to what your
`IScrollable` reports — row count, row height — the sequence is
`UpdateScrollHeight` **first**, then the reposition. The staleness is not
lasting: `UIScrollWindow.LateUpdate` calls `UpdateScrollHeight()` itself every
frame, immediately before `UpdateScroll()`. But it lasts for the frame your own
call runs in, and everything that reads `ScrollHeight` in that frame works off
the old content height — `SetScrollValue(t)` for any `t` between the ends,
`MoveScroll`'s clamp to `[minScrollPos, ScrollHeight]`, and the scrollbar's
`VisibleRatio`. `ResetScroll()` is the one call that does not care: it is
`SetScrollValue(1f)`, and the lerp lands on `minScrollPos` whatever the height
says. A virtualising list changes its reported height on every open, so this
sits on the hot path.

**Trap: `SetScrollValue(t)` runs backwards from expectation.** It is a lerp
anchor where `t = 0f` is scroll-**bottom** (`ScrollHeight`) and `t = 1f` is
scroll-**top** (`minScrollPos = 0`). `ResetScroll()` is the explicit reset API
and calls `SetScrollValue(1f)`.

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
| `ScrollBarHandle : ButtonUIElement` | `handleSpriteRenderer`, `handleCollider` (a `BoxCollider` for the click), `handleSpritesToResize` |

`ScrollBar.Update()` does the rest itself: shows `root` while `ScrollHeight >
0`, converts a drag to `scrollWindow.SetScrollValue`, and sizes the handle to
`max(VisibleRatio * background.size.y, MIN_HANDLE_SIZE)` with `MIN_HANDLE_SIZE =
0.625`. **`UIScrollWindow.scrollBar` must point back at the component** or the
whole thing is a no-op; `autoHideScrollbar` hides it at `VisibleRatio >= 1`. The
optional arrow slots (`arrowUp`, `arrowUpInactive`, `arrowDown`,
`arrowDownInactive`) may stay at `fileID: 0`. Mouse-wheel scrolling works
without any scrollbar at all — the bar is purely the visible affordance.

**Trap: `ButtonUIElement.LateUpdate` toggles GameObject *activity* every
frame**, and the wrong list makes your button vanish. Everything in
`spritesShownUnpressed` is set active while `!leftClickIsHeldDown`, everything in
`spritesShownPressed` while it is held — and the pressed loop runs **last and
wins**. A GameObject listed in *both* is therefore visible only while the button
is held down; at rest the button appears to have no sprite, with no diagnostic
signal whatsoever. For a single always-visible sprite leave **both lists empty**
and let the owning component render it, and put a hover/selection border in
`optionalSelectedMarker` instead, toggled by `OnSelected` / `OnDeselected`. This
holds for `ScrollBarHandle` and for every other `ButtonUIElement` subclass.

### Clipping with a `SpriteMask`

Clipping in CK's sprite UI is a `SpriteMask` with a **Custom Sorting-Layer
Range** on the `"GUI"` layer. Five preconditions, each of which silently breaks
the clip when violated — the first four by clipping nothing, the last by
clipping almost everything:

| Precondition | What goes wrong |
|---|---|
| every renderer has `maskInteraction = VisibleInsideMask` | the default `None` ignores every mask there is — see [when a renderer is clipped](prefabs-and-rendering.md#a-renderer-is-clipped-only-when-three-conditions-hold) |
| every renderer in the region is already on `"GUI"` | one left on `"Default"` is not clipped at all |
| every renderer's `sortingOrder` falls inside the band | outside the band it is not clipped |
| `PugText` needs `style.orderInLayer` set; `sortingLayer` defaults to a sentinel that already resolves to `"GUI"` | the prefab keys are `sortingLayer:` / `orderInLayer:` — **not** `m_SortingLayer` / `m_SortingOrder`, which are `SpriteRenderer` keys and are silently ignored on a `PugText` |
| the mask sprite's `.meta` needs `spritePixelsToUnits: 1` | at CK's default of 16 a 1×1 white PNG is 0.0625 units, so a Transform scale of (11, 6) yields a 0.69 × 0.375 mask, which clips almost everything |

`PugText` has a `SetOrderInLayer` method but **no** sorting-layer setter — assign
`style.sortingLayer` directly, it is a public field.

Building the mask sprite at runtime with `Texture2D` + `Sprite.Create` does not
get you out of the layer requirement: the sprite is not the problem, the render
domain is.

**A mask clips sprites, never colliders.** A row scrolled out of the viewport
still hover-selects from the surrounding chrome if its collider reaches past the
visible area, so a viewport bounds check has to be explicit.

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
  `sortingOrder` excludes it. Leave headroom below.
- **A custom range is an interval over (SortingLayer, Order) pairs**, so three
  fields matter, not one: `frontSortingLayerID`, `backSortingLayerID`, and the
  mask's own `sortingLayerID`. Set only the orders and the range addresses layer
  0 while the UI sits on `"GUI"`, excluding everything.
- **Read the target's layer and order off a live glyph, not the prefab.**
  `PugText.Render` copies `style.orderInLayer` onto every glyph renderer at
  render time (`Pug.Other:PugFont:Render:180`, with `maskInteraction` on the next line), and
  a style asset shared between prefabs makes the serialized value a poor witness.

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

**And whatever moves the text must stay off the texel grid.** A scroll offset
that lands on `k/16` fragments every glyph at once; quantising it to whole
pixels makes that permanent rather than fixing it. See [on-grid distortion](prefabs-and-rendering.md#it-also-hits-text-and-a-computed-position-can-land-there-by-construction).

### Mouse-wheel ownership

`UIScrollWindow.UpdateScroll` — called from its own `LateUpdate` — reads the
wheel **independently**, via `Manager.input.GetScrollValue()`. Whether the
cursor's position matters at all is gated by a serialized
`cursorMustBeInsideWindowToScroll` field that **defaults to false**, and every
prefab in this family ships it off — so by default the window consumes the
wheel no matter where the cursor is, which makes the prefix below *more*
necessary, not less. When the flag is on, the position check is
`IsMouseWithinScrollArea()`, a `Rect.Contains` test, not `Bounds.Contains`. An
overlay your mod draws on top of a scroll window therefore scrolls the list
underneath as well.

Take the wheel with a Harmony **prefix on `UIScrollWindow.UpdateScroll`**
returning `false` for the frames your overlay owns it, and compute that
condition fresh inside the prefix so no `LateUpdate` ordering can make it stale.
Harmony lives in trusted `0Harmony.dll`, so the patch is sandbox-clean. A
collider-free way to decide whether the cursor is over your overlay is in [hit-testing without a collider](#hit-testing-without-a-collider).

### Following the selection

`RadicalMenu` moves `selectedIndex` through `menuOptions` on navigation but does
**not** scroll. Every vanilla scrollable menu wires that itself, and so must
yours. Two idiomatic hooks:

- **Central**: override `protected virtual RadicalMenu.OnSelectedOptionChanged()`,
  which is called from `SelectOptionIndex` immediately after
  `menuOptions[i].OnSelected()`. One override covers every option type — prefer
  this.
- **Per-option**: override `UIelement.OnSelected()` and call
  `scrollWindow.MoveScrollToIncludePosition(pos, padding)`. This is what
  vanilla's character select, world select, cookbook, dropdowns and stats
  screens do.

**The position is the row's position in `contentRoot` (scrollingContent) local
space, pivot-corrected.** CK's canonical
`UIComponentMonoBehaviour.ScrollIntoView` computes `transform.position.y -
scrollingContent.position.y` — a world delta, valid because UI scale is 1 — and
then, if `GetUIComponentPivotPosition() == PivotPosition.TopLeft`, subtracts
`height / 2` to arrive at the **centre**. `PivotPosition` is nested in
`UIComponentMonoBehaviour`. Each component type answers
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
`ScrollableUIComponent` path applies no pivot correction at all and takes the
row's position as its top edge.

For **nested** rows — row inside box inside section inside `contentRoot`, deeper
than vanilla's one-level menus — sum `localPosition.y` up the parent chain
instead of using the world delta.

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
explicitly.

**Read that self-gate before relying on it, because it is narrower than its
name.** The full condition (`Pug.Other:UIScrollWindow:MoveScrollToIncludePosition:3`) is

```csharp
if (!SystemPrefersKeyboardAndMouse() || (SystemIsUsingKeyboard() && (IsMenuDownButtonPressed() || IsMenuUpButtonPressed())))
```

so on a keyboard-and-mouse system it acts only while the input mode is keyboard
**and** an up/down button is **held** — `IsMenuDownButtonPressed` is
`GetButton`, the held state, not the edge. Every CK caller runs from directional
navigation, where all of that is true by construction. Call it from anywhere
else — a selection restored after a rebuild, a jump to a search hit, anything a
frame after a confirmation — and it returns having done nothing, with no error.
Outside that one context, do the arithmetic and call `MoveScroll` yourself.

**But know what that flag actually answers.** It reports the input *mode* the
system is currently in — a sticky state that changes on device events — not
whether the thing happening right now came from the pointer. Moving the mouse
after a key press does not necessarily flip it, so a hover can arrive while the
flag still says keyboard. For scroll-follow that is harmless and even correct:
the question there really is "which mode is the player in". It is the wrong
instrument for "was this particular `OnSelected` caused by a hover?", and using
it that way produces a bug that only appears *after* the player has touched the
keyboard — the worst kind to reproduce, because the obvious test (move the
mouse, watch what happens) passes from a cold start. When you need that
distinction, carry it yourself: set a flag around your own
`SelectNextIndex`/`SelectPrevIndex`/`Skim*` overrides, where the calling path is
known for certain, instead of asking the input system to guess.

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
navigation works per option, not per pixel — it brings the row's *top edge* into
view and then jumps to the next *setting*, so the middle and bottom of an
over-tall row are unreachable by D-pad. That is a controller dead zone, and its
cause is architectural: a collection value pressed into CK's two-column,
single-value row model. CK's own idiom for a collection is a **pushed,
scrollable sub-menu** — the controls/keybinding screen is exactly that — with
its own `MenuType` id, resolved in the same `RadicalMenu.TypeToMenu` prefix you
already have. The price is that every additional screen brings its own [first-enable cascade](#the-first-setactivetrue-can-cost-a-second).

**Red herring: `IScrollable.IsTopElementSelected` / `IsBottomElementSelected`
have nothing to do with selection-follow.** Both are used only in
`UpdateScroll`'s controller analog-stick free-scroll path, guarded by
`flag = !SystemPrefersKeyboardAndMouse()`, and stubbing them is fine.

**`UpdateContainingElements` is not in that group.** `SetScrollablePosition`
calls it unconditionally, and every scroll write reaches it — from
`UpdateScroll`, `SetScrollValue` and `MoveScroll` alike. CK's own
`ControlMapper` leaves it empty because its list is fully built; a list that
virtualises its viewport has to do its work here, and stubbing it means nothing
ever updates as the user scrolls.

### Long lists: CK ships no recycler

`UIScrollWindow.SetScrollablePosition(S)` sets
`scrollingContent.localPosition.y = S` and then calls
`_scrollable.UpdateContainingElements(S)` **every frame**. That callback is the
official docking point for viewport virtualisation, even though vanilla leaves
it empty: compute `firstIndex = floor(S / RowHeight)`, reposition your pooled
rows to `localPos.y = -(idx * RowHeight)` (they are children of
`scrollingContent`) and rebind them. Guard the per-frame cost with
`if (firstIndex == _lastFirstIndex) return`, and force a rebind by setting
`_lastFirstIndex = -1` on non-scroll triggers (opening the window, data change)
— otherwise reopening at the same index keeps stale bindings.

A virtualising list must report the **full** list height from
`GetCurrentWindowHeight()` (`count * RowHeight`, not the pool size) so the
scrollbar and scroll range reflect the whole data set.

**Trap: `CookBookUI` is not a recycler**, despite looking like the obvious
template. `ItemSlotsUIContainer.InstantiateItemSlots` builds a *fixed* pool of
`MAX_ROWS × MAX_COLUMNS` (the cookbook's is 50 × 5 = 250) once, `UpdateFilter`
bails out at `num >= itemSlots.Count`, and scrolling just slides the entire pool
under the clip mask. Nothing is ever recycled. That is fine up to a few hundred
entries and useless for tens of thousands. Virtualisation is yours to build.

## A menu with no options is a crash, not an empty screen

A `RadicalMenu` whose `menuOptions` is empty is not a degenerate-but-safe state.
CK indexes that list unguarded in three separate places, and only one of them
can be intercepted from a subclass. This matters for any menu built from data —
a list that filters to nothing, a screen whose rows all failed to wire.

**1. `Activate()` itself, before any input.** With `rememberSelectedIndex` set
on the prefab (`Pug.Other:RadicalMenu:Activate:29-42`):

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

**2. Left/right, through `SkimLeft`/`SkimRight`**
(`Pug.Other:RadicalMenu:SkimRight:1`, `Pug.Other:RadicalMenu:SkimLeft:1`) when
the menu has `placeOptionsHorizontally: 0`. Both are `internal` **and
non-virtual**, so no override reaches them; both route into
`SelectIndexInDirection` (`Pug.Other:RadicalMenu:SelectIndexInDirection:1`),
which on a non-keyboard-first system calls `SelectOptionIndex(DefaultOptionIndex
= 0)` with no count check.

**3. Up/down, through `SelectNextIndex`/`SelectPrevIndex`** — the only two that
*are* virtual, and the only ones a subclass can guard.

**So guard the entry, not the symptoms.** Refuse to push the menu when it would
have nothing to show, rather than defending each path: two of the three cannot
be defended from your own class at all. `RadicalMenu.SelectNextIndex` does carry
its own `menuOptions.Count <= 0` check
(`Pug.Other:RadicalMenu:SelectNextIndex:11`), which is why up/down alone can
look safe while the screen still dies on open.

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
`DeselectAnyCurrentOption` while the old rows are still listed. Read from the
source.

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
| The mouse cannot click it | `UpdateClickCollider` enables the collider only for `ACTIVE` |
| It keeps its place in the layout | `GetAllCurrentlyActiveMenuOptions` and `Activate` accept `ACTIVE \|\| GRAYED_OUT`; only `INACTIVE` gets `SetActive(false)` |
| The row turns red | `PugTextEffectMenuOption.UNSELECTABLE_TEXT_COLOR` (`#6C2C2F`), chosen via `IsSelectionEnabled(visualOnly: true)`, applied to the text *and* the effect's `spriteRenderers` |

Two routes in:

- **Imperative** — override the method and consult live state. Vanilla's
  `RadicalOptionsMenuOption_TargetFrameRate` does exactly this against
  `Manager.prefs.vsync`.
- **Declarative** — the prefab flag `visibleButNotSelectableWhenInactive`, which
  makes a scene-mismatched row grey out instead of vanishing.

**Make the red land immediately.** State that changes on a *neighbouring* row
does not repaint the locked row until the next selection change. Vanilla's
V-Sync row calls `ResetEffects()` by hand on its neighbour's label *and* value.

**The convention includes the reason.** `SettingsNotAvailableNote` is a
`PugText` that switches itself on exactly while a named option is `GRAYED_OUT` —
the player gets told *why*, not just that they are locked out. Ship the note
with the lock.

### `INACTIVE` and the phantom row

**Trap: a deactivated GameObject is still a menu row.** `RadicalMenu.Awake`
collects its options with `GetComponentsInChildren(includeInactive: true,
menuOptions)`, so a disabled prefab **template** row is registered like any
other and is reachable by D-pad — an invisible entry the player can navigate
onto. The remedy is to override `GetActiveStateInCurrentScene()` and report the
row's real visibility.

**Which test you use decides whether the remedy works.** `activeSelf` is right
only when the option *is* the object being switched off — a template row that
disables itself. It is wrong for any option that sits **inside** something else
that gets switched off: a child keeps its own `activeSelf == true` while its
parent is disabled, so it reports `ACTIVE` while being nowhere on screen.
`activeInHierarchy` is the test that holds in both cases:

```csharp
public override OptionActiveState GetActiveStateInCurrentScene() =>
    gameObject.activeInHierarchy ? OptionActiveState.ACTIVE : OptionActiveState.INACTIVE;
```

The difference only surfaces once a row contains options of its own — per-row
buttons beside a field, say. Until then both tests agree, which is exactly why
the weaker one gets copied into the case where it breaks. What it costs there is
not a stray navigation target but a **moved** one: `Activate()` hands every
option it considers active to the auto-positioner (below), so a phantom option
is repositioned along with the real rows.

One caveat when switching a whole screen over: `activeInHierarchy` is false
while the screen itself is inactive. Anything that queries the state *before*
`Activate()` has run `SetActive(true)` — a `Populate()`-style build step, for
instance — then sees every row as `INACTIVE`. Query it after activation, or keep
that path from asking.

The mirror case: an option cloned from an **in-game-only** entry reports
`INACTIVE` on the title screen. A mod widget that should work there has to return
`ACTIVE` explicitly — but gated on the row actually being bound to something,
otherwise the phantom row is straight back.

### Three traps

**`visualOnly` splits optics from control.** `IsSelectionEnabled(visualOnly:
true)` answers "which colour?"; `IsSelectionEnabled()` answers "may navigation
land here?". Vanilla's popup buttons exploit the gap deliberately — input-dead
during the anti-misclick timer, visually normal.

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
deliberately signals something withheld. A row that is permanently
non-editable — an informational value, a separator, a list entry that only
exists to be read — is a different question, and greying it out both lies to the
player and makes it unreachable by navigation. Keep permanently read-only rows
`ACTIVE` so they stay navigable.
