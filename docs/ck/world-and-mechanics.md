# World, tiles and game mechanics

This chapter is about the game itself: how the world is laid out in space, what
the rules are for putting a tile or an object somewhere, how far the world
around a player actually exists, and how a handful of frequently-modded systems
(ore boulders, livestock, pets, cooked food) really behave. You need it when
your mod computes positions, places or removes things, scans the world for
entities, or reasons about creature and item identity. How to *hook* any of it
is [Harmony and ECS](harmony-and-ecs.md); how to change baked prefab data is [database and baking](database-and-baking.md).

## World geometry: the plane is XZ, not XY

Core Keeper looks top-down but is a 3D scene with a fixed overhead camera. The
axes are the usual Unity ones, which means the map plane is **XZ**:

| Axis | Meaning |
|---|---|
| `x` | left/right on screen |
| `y` | **height** (3D up). An entity standing on the ground — a player, an enemy, a dropped item, a digging spot — is normally at `0`; the code paths read for this chapter write it that way, but nothing enforces it |
| `z` | up/down on screen, i.e. what a map would call its Y axis |

So a top-down distance and bearing from `LocalTransform.Position` (`float3`)
use `x` and `z`:

```csharp
float3 delta   = targetWorldPos - playerWorldPos;
float distance = math.sqrt(delta.x * delta.x + delta.z * delta.z);
float bearing  = math.atan2(delta.z, delta.x);   // radians, top-down
```

**Trap: `delta.y` is not the map's Y.** It is the height axis and is ~0 for
everything on the ground, so `math.atan2(delta.y, delta.x)` returns 0 or π for
every target depending only on the sign of `delta.x`. The symptom is unmistakable
once you know it: direction indicators that all point horizontally and never
rotate as you move. Measured example — target at `(111.00, 0.00, -114.00)`,
player at `(91.49, 0.00, -49.78)`, so `delta = (+19.51, 0, -64.22)`: the correct
bearing is ~−73°, the `delta.y` version gives 0°.

`math.length(delta)` for *distance* is safe as long as `y` is 0, since
`sqrt(dx² + 0 + dz²) == sqrt(dx² + dz²)`. Only the bearing is fragile.

Once you have the bearing scalar, screen-space work needs nothing else from the
world — a HUD arrow on a ring is `cos(bearing)` for its screen X and
`sin(bearing)` for its screen Y. Screen versus world coordinate handling is
covered in [prefabs and rendering](prefabs-and-rendering.md).

### The origin is not the Core

Every world is generated around `(0, 0)`, and the Core sits close to it — which
makes it natural to treat "the origin" and "the Core" as the same point. They are
not, and a mod that measures distance or draws a direction to the Core will be
consistently wrong if it uses `(0, 0)`.

**The game puts the Core at `(0, 4)`, four tiles north of the origin**, in three
places:

- The start scene's Core prefab (`TheCoreEntity_StartScene_29.prefab`) has the
  local position `(0, 0, 4)`.
- The map draws its Core icon at a constant, `_coreMarkerPosition = new int2(0,
  4)` (`Pug.Other:MapUI:_coreMarkerPosition:1`), without looking at the entity. In
  a creative world it hides the icon.
- When `SetServerDefaultsSystem` finds more than one entity carrying `TheCoreCD`,
  it deletes the extras and moves the survivor to `float3(0f, 0f, 4f)`
  (`Pug.Other:SetServerDefaultsSystem:OnStartRunning:215`).

Measured on 2026-12-29: a 1.3.1.3 dedicated server that loaded a saved world had
its Core entity at `(0, 0, 4)`. (Until that day this section knew only the third
place and called it a repair value that says nothing about an ordinary world.)

The map agrees. Across the map data of eight separate worlds, the built-up
**Core base** — the whole region around the Core, not the 5×5 `TheCore` object
itself (`ObjectID.TheCore = 4002`) — was centred on `x = 0`, its west and east
edges equidistant in every one of them. In `z` its southern edge came out at
`z = -1` in all eight, and it reached `z = 10` or `z = 11`. Those are
tile-quantised edges read off a fog-of-war raster, so treat them as ±1 tile. The
origin lies near the southern edge of the base, at the waypoint below the Core.

**Trap: do not derive the offset from the region's midpoint.** Only the southern
edge was stable across all eight worlds; the northern one came out at `10` or
`11`, and what makes the difference is **unverified**. A midpoint computed from
the two is therefore not reproducible across saves — and it would in any case
describe the base, not the Core object.

Practical consequences:

- The parenthesised distance in vanilla's coordinate readout is a distance to
  the **origin**, not to the Core.
- A "distance to Core" or "arrow pointing home" feature needs the Core's
  position, not `float3.zero`.
- Conversely, if you want the *spawn point*, the origin is right: a player
  spawns at `(0, 0, -0.138)`
  (`Pug.Other:PlayerControllerBurstableStatics:PLAYER_SPAWN_POSITION:1`), unless
  a claimed bed overrides it on respawn.

**Getting the Core's position at runtime.** The Core carries a dedicated tag
component, `TheCoreCD` (`Pug.ECS.Components:TheCoreCD:3`) — zero bytes, and
`[GhostComponent(PrefabType = GhostPrefabType.All)]`, so it exists on the client
ghost as well as on the server. Query it, take the single entity, read its
`LocalTransform.Position`. The game builds the same query to count the cores
(`Pug.Other:SetServerDefaultsSystem:OnStartRunning:208`). Two conditions apply:

- **In the server world the query needs `IncludeDisabledEntities`.** The Core never
  unloads (`Pug.Other:DontUnloadConverter:Convert:97-99`), but like other entities
  it is disabled while no player is near; in the measurement above, with no player
  connected, it was. A client has the Core's ghost only while its player is near it.
  See [entity radii](#entity-radii-loaded-is-not-observed).
- The sandbox's verdict on ECS reads is per component type, so verify the load
  as described in [reading the live ECS world](harmony-and-ecs.md#reading-the-live-ecs-world-from-a-mod).

On a client far from the Core the constant `(0, 4)` is therefore the practical
choice, and it is what vanilla's own map uses. Prefer the query where the entity
is available: a mod can move the entity, and the constant does not follow.

### Round to find a tile, floor to match the readout, never cast

**CK's tiles are centred on integer coordinates, so the tile a position belongs to
is found by rounding.** Vanilla does it with `RoundToInt2()`
(`Pug.UnityExtensions:ExtensionMethods:RoundToInt2(float3):4`), which `Pug.Other`
calls on 207 lines of 1.3.1.3; `FloorToInt2()` exists beside it and is called on none. A mod
that floors a position to look up its tile is off by one on each axis for half of
the tile's width, so it gets a neighbour for three quarters of every tile's area,
in every quadrant of the world. (Until 2026-12-29 this section said that
the game's own code floors, and recommended it in general.)

`math.floor` is right for one thing: reproducing vanilla's coordinate readout
(below), which floors.

**An `(int)` cast is right for neither.** It truncates towards zero: `-14.3`
becomes `-14`, where flooring gives `-15`, and `-14.7` becomes `-14`, where
rounding gives `-15`. Core Keeper worlds sit around the origin, so negative
coordinates are the ordinary case rather than an edge case. A cast in place of a
floor is off by one only where a coordinate is negative, so it is invisible in
any test run north and east of the origin.

### What the map's coordinate readout actually shows

Vanilla's coordinate display is not a player readout. `CoordinatesUI.LateUpdate`
computes

```csharp
int2 x = (int2)math.floor(mapUI.GetCursorWorldPosition());
```

— the map **cursor**, not the player — and renders each coordinate through
`ToString("F0")` (`Pug.Other:CoordinatesUI:LateUpdate:1-9`), not a printf-style `"%d, %d"`
template. That parenthesised number is the straight-line distance to the world
origin, computed **from the already-floored ints** rather than from the float
position, formatted the same way. Measured: at `63, -14` the readout shows
`(65)`, matching `sqrt(63² + 14²) = 64.5 → 65`.

**Which cursor depends on the input device.** `MapUI.GetCursorScreenPosition`
(`Pug.Other:MapUI:GetCursorScreenPosition:1`) branches on
`inputModule.PrefersKeyboardAndMouse()`: with keyboard and mouse it returns the
mouse pointer, and otherwise the map's own centre transform. So on a gamepad the
readout follows where the map is centred, not a pointer — and reproducing
vanilla's number means reading the same source it does, rather than assuming a
mouse exists.

Markers are placed on the map independently of that readout, the player's
included. `ApplyMarkerPositions` puts each through `MakePixelPerfectMapPosition`
(`Pug.Other:MapUI:MakePixelPerfectMapPosition:1`, called from
`Pug.Other:MapUI:ApplyMarkerPositions(IEnumerable<MapMarker>, …):5`), which
quantises with `GetPixelPerfectQuantization()` — `0.0625f / GetCurrentZoom()`
(`Pug.Other:MapUI:GetPixelPerfectQuantization:3`) — so the step shrinks as you
zoom in rather than staying fixed at `0.0625f`. A player's position has been
rounded once before that, with a fixed `RoundToMultiple(0.0625f)`
(`Pug.Other:MapUI:GetPlayerWorldPosition:3`).

**Trap: the readout and the marker may disagree**, by a tile at a tile boundary
and by more when the map is zoomed far out, where the marker's step is larger
than a tile. They are two separate quantities, so reproducing vanilla's numbers
exactly means copying its floor-then-measure order, not reading its marker
position.

### Map markers are entities, and the waypoint is its own kind

Most marker icons vanilla draws on the map come from an entity carrying
`MapMarkerCD`. The exceptions are the Core, pings and the players themselves:
`MapUI` draws those without a marker entity behind them and keeps them in a list
of their own, `_allNonEntityMarkers` (`Pug.Other:MapUI:_allNonEntityMarkers:1`). On 1.3 the
component's two fields are `mapMarkerType` and `uniqueMarkerId`
(`Pug.ECS.Components:MapMarkerCD:1`). That covers the icons, not the map as a whole: the
explored terrain itself is map data rather than entities (see [savegame formats](savegame-formats.md)),
and another mod may draw client-side markers of its own that no entity backs.
`MapMarkerType` divides the vanilla space:

| `MapMarkerType` | |
|---|---|
| `None`, `Player`, `PlayerGrave`, `Ping` | transient or per-player |
| `Portal` | the portals players build; like `Waypoint`, it has an activation state |
| `UniqueBoss`, `TitanShrine`, `UniqueScene`, `CoreAttention` | world content |
| **`Waypoint`** | the waypoints you teleport between |
| **`UserPlacedMarker`** | what the player pins by hand |

Up to 1.2 a third field, `userMapMarkerType`, picked a hand-placed pin's icon
from a second enum: `None`, `Ping`, `Marker1` … `Marker4` — four icons, not an
open set. 1.3 removed both the field and the enum and made the icon a data
block; see [below](#since-13-a-user-markers-icon-is-a-data-block).

Note that `Waypoint` is a **separate marker type from the Core**, which is the
data-side counterpart of the origin offset above: the waypoint surrounds the
origin, and the Core is a different object north of it. The waypoint is a 3×3
object whose entity position is its corner, so its `LocalTransform` is at
`(-1, 0, -1)` (`WayPointEntity (Core).prefab`, and measured in the same world as
the Core) and not at `(0, 0)`.

`MapMarkerActivatedCD`, which portal and waypoint markers carry, has a generated
ghost serializer, so activation state is replicated rather than recomputed per
client.

What of this survives into a save is less than it looks — `MapMarkerCD` is not
written at all, and up to 1.2 a marker on disk is three integers and a position;
1.3 adds the icon and the name. Reading markers out of a world file is covered in [savegame formats](savegame-formats.md).

**Reading the markers of a world means reading them at runtime.** They are
ordinary entities, so a query over the server world returns each marker with its
transform in one pass. A save file yields them too, but only the kinds that are
saved at all and with a byte scan to get right ([savegame formats](savegame-formats.md#worked-example-reading-map-markers-out-of-the-file)).

### Since 1.3 a user marker's icon is a data block

A hand-placed marker stores its icon as `MapMarkerCustomDataCD` — an
`iconAddress` and a `variantIndex`, both ghost fields
(`Pug.ECS.Components:MapMarkerCustomDataCD:3`) — and its name in `NameCD`. The
address names a `MapMarkerIconDataBlock` (`Pug.Base:MapMarkerIconDataBlock:1`),
whose `variants` list holds one entry per colour or form: `largeMapSprite`,
`miniMapSprite` and `colorIcon`. An index out of range is clamped to the first
or last variant rather than failing
(`Pug.Base:MapMarkerIconDataBlock:GetVariant:7`), but an empty or null
`variants` list returns a default `Variant`
(`Pug.Base:MapMarkerIconDataBlock:GetVariant:3-5`) whose sprites are all null,
so a marker using such a block is drawn with no sprite at all.

**A mod adds icons by shipping such blocks.** The marker dialog,
`MapMarkerCustomizationPanel`, builds its icon row from
`ScriptableData.TryGetDataBlocks<MapMarkerIconDataBlock>`
(`Pug.Other:MapMarkerCustomizationPanel:PopulateIconRow:3`), once per panel
instance (`Pug.Other:MapMarkerCustomizationPanel:Open(MapMarkerPreset, …):7`),
in the order of that list — which is not the order you might expect: see [database and baking](database-and-baking.md#scriptabledata-blocks-addresses-and-order).
Verified on 1.3.0.2 with five mod-shipped icon assets: they appear in the
dialog, place, save and survive a restart like vanilla's. A saved marker refers
to its block only by address, so the block needs one that never changes, and to
the variant only by its index, so the order of `variants` has to stay stable
too: new variants go at the end. Reordering or removing one changes what the
markers whose stored index it shifts show, not every marker: those below the
change keep their variant, and an index past the shortened end is clamped to the
last variant (`Pug.Base:MapMarkerIconDataBlock:GetVariant:7`).

**The server stores an icon address without resolving it.** Placing a marker
prespawns it on the client and calls `CreateCustomMapMarker`, which sends a
request; the server's `MapMarkerRpc` handler
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:1`) copies
the address and variant into the new entity, created with amount 1
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:11`), and
never looks the block up. So a dedicated server does not need the mod whose
icons its players use. A hosting player is a different case: that process is
also a client that draws the markers, so the host needs the mod to see the icons
like any other player. Measured on 1.3.0.2: a client with an icon mod placed a
marker on a dedicated server without it, the server restarted, and the marker
still showed its icon.

**A marker whose block is missing keeps whatever sprite its display element last
had, and logs an error every frame it is drawn.**
`MapMarkerUIElement.LateUpdate` calls `TryApplyCustomMarkerSprite` for every
user marker (`Pug.Other:MapMarkerUIElement:LateUpdate:6`), which logs `Failed to
resolve MapMarkerIconDataBlock at address …` and returns
(`Pug.Other:MapMarkerUIElement:TryApplyCustomMarkerSprite:14`) without assigning
a sprite. The map draws markers through pooled elements: `MarkerPool.GetMarker`
reuses a returned element before it instantiates a new one
(`Pug.Other:MarkerPool:GetMarker:3-5`), and `ReturnToPool` clears the element's
entity and player but not its sprite (`Pug.Other:MapUI:ReturnToPool:1-4`). So a
freshly instantiated element shows the prefab's default sprite —
`userPlacedMapMarker.prefab` references `map_markers_1`, the second tile of the
marker sheet `map_markers.png` that 1.2 drew user markers from — 1.2's first
user marker, a blue diamond on a dark framed square; observed on 1.3.0.2 right
after launch (map-markers-enhanced, `docs/manual-tests.md`, "Without the mod on
the client") and on 1.3.0.4 for a mod icon whose mod was uninstalled — while a
reused one can go on showing the icon of another user marker it displayed
before. `UpdateColor()` still runs first and tints the element's colour renderer
in the local player's colour (`Pug.Other:MapMarkerUIElement:LateUpdate:3`),
which only the resolved path resets to white
(`Pug.Other:MapMarkerUIElement:TryApplyCustomMarkerSprite:22-26`) — but in
`userPlacedMapMarker.prefab`, read from the extracted resources of 1.3.0.2 and
1.3.1.3, both colour renderers carry no sprite and no code assigns them one, so
the tint has nothing visible to colour. That is what players without an icon mod see for
markers placed with it, and what everyone sees after uninstalling it — so do not
expect it to look like any one particular icon.

**The error repeats for every visible unresolved marker, and it is costly.** The
log line carries a full native stack trace, and from the code it comes once per
drawn marker per frame. Measured on 1.3.0.4 under CrossOver, with about 70 old
mod markers in the world unresolved because the dedicated server ran without the
mod that migrates them: about 12 errors per second with the big map open, 6 per
second with it closed, and the big map's framerate collapsed; the same world on a
server with the mod had none of it, and vanilla markers were unaffected. Those
rates are far below one per frame for each of the 70, and how many were drawn, at
what framerate, was not recorded. So a mod that retires or renames icon addresses
leaves players a stuttering map, not only a wrong icon, until the markers are
rewritten or the blocks come back. The stack-trace cost is inferred from the
logging per frame; its share of the stutter was not isolated.

**Vanilla cannot edit a placed marker** (1.3.0.2 to 1.3.1.3). The pieces exist:
`MapUI.ApplyEditToExistingMarker`
(`Pug.Other:MapUI:ApplyEditToExistingMarker:1`) sends `EditCustomMapMarker`, and
the server handler's `targetEntity` branch
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:21`)
updates icon, variant and name of an existing marker. That branch checks only
that the target carries `MapMarkerCustomDataCD`: it never looks at who sent the
request, and unlike the command path it has no guest-mode check either
(`Pug.Other:ServerSystem:OnUpdate:430` runs it unconditionally), so any client
could edit any player's marker it has as a ghost. The target travels as a ghost
id; one the server cannot map arrives as `Entity.Null`
(`Pug.Other:MapMarkerRpcSerializer:Deserialize:8-15`), and the handler then
takes its create branch
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:8`) and
places a new marker at the request's position, which `EditCustomMapMarker` never
sets (`Pug.Other:ClientSystem:EditCustomMapMarker:1-10`), so at the origin. The
edit branch also writes the request's name unconditionally
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:24-27`), so
an edit with an empty name clears the marker's name, where creation sets a name
only when one is given
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:13`). But
nothing calls `ApplyEditToExistingMarker`, in the client or the dedicated-server
build, and the game offers no way to reach it — changing a marker means deleting
it and placing a new one. A mod that wants editing has to open the dialog on an
existing marker itself; whether the dead path works as it stands is **unverified**.

**The 1.3 world migration turned old markers into these** — by their old slot
alone, which cost one widely used marker mod every marker it had drawn with its
own art. What it did and what survived it is in [savegame formats](savegame-formats.md#worked-example-reading-map-markers-out-of-the-file).

### Vanilla marker icons

As of 1.3.0.4 vanilla ships eight icon blocks with ten variants each. Variant
*v* of the block in row *r* uses `map_marker_large_<10·r + v>`,
`map_marker_small_<10·r + v>` and `map_marker_color_<v>`, so *v* is a colour
column of `map_marker_large.png` (variant 1 sits at x=10, variant 9 at x=90) and
means the same colour in every block, roughly: pale grey-white, red, blue,
green, light cyan, teal, brown, pink, slate blue, yellow.

| Row | Block asset | Address | Large sprites |
|---|---|---|---|
| 0 | `UserMarker1_Cross` | `adbecb0c-1236-bf84-d9ea-0516e188e2d0` | `map_marker_large_0`–`9` |
| 1 | `UserMarker2_Dot` | `f9203606-618b-6384-7a99-a790e5c6de35` | `_10`–`19` |
| 2 | `UserMarker3_Flag` | `3005a608-1b77-8604-8abe-d189ae05a0d8` | `_20`–`29` |
| 3 | `UserMarker4_Home` | `64007694-5b2f-5474-b8ad-9f972e822421` | `_30`–`39` |
| 4 | `UserMarker5_Pickaxe` | `a707985f-1e22-c2f4-e837-0cc32288f9c5` | `_40`–`49` |
| 5 | `UserMarker6_Question` | `7e09f30c-8838-5604-2b46-8c13b0ef771e` | `_50`–`59` |
| 6 | `UserMarker7_Skuill` (sic, the asset's own spelling) | `169f71d7-f86d-7234-abf0-0120b015262b` | `_60`–`69` |
| 7 | `UserMarker8_Star` | `0eafefb1-8776-40d4-3af9-98637e55183e` | `_70`–`79` |

Measured on 1.3.0.4 by logging every block that
`ScriptableData.TryGetDataBlocks<MapMarkerIconDataBlock>` returns, with its
name, address and each variant's sprite names. The address and the variants are
serialized fields (`m_address`,
`ScriptableData:ScriptableDataBlock:m_address:1-4`; `variants`,
`Pug.Base:MapMarkerIconDataBlock:variants:1`), but the extracted block assets
carry only the header, because the extraction drops the data-block fields — so
they cannot supply this. Two other sources record addresses, one serialized and
one in code. `MapUI.defaultPresets`, in `Global Objects (Main
Manager).prefab`, stores five icon/variant pairs as `m_low`/`m_high` halves: Dot
2, Question 9, Skull 0, Flag 3 and Pickaxe 1. And the game's code hard-codes
four of them for the markers of 1.2: in `ConvertOldMapMarkersSystem`
`Pug.Other:ConvertOldMapMarkersSystem:OnUpdate:22` assigns,
`Pug.Other:ConvertOldMapMarkersSystem:GetDefaultIconForVariation:1` picks the
block and
`Pug.Other:ConvertOldMapMarkersSystem:GetDefaultVariantForOldVariation:1` the
variant — Dot variant 2, Question 9 (yellow question mark), Skull 0 (white
skull) and Flag 3 (green flag). Cross, Home and Star rest on the probe alone.
The Dot-2 pair is 1.3's redraw of the first user marker of 1.2, a blue diamond;
it is not the fallback sprite described above, which is the 1.2 original of the
same motif.

### Marker sprites are fixed even boxes, and an odd size jitters

Vanilla's user-marker sprites come in one fixed size per sheet: the 80 sprites
cut from `map_marker_large.png` (100×90) are all 10×10, the 80 from
`map_marker_small.png` (60×54) all 6×6, at 16 pixels per unit with the pivot at
the centre. Measured on 1.3.0.4 on every sprite asset, and the same on 1.3.1.3.
The game hands a variant's `miniMapSprite` and `largeMapSprite` to a
`SpriteRenderer` without scaling (`MapMarkerUIElement.TryApplyCustomMarkerSprite`,
`Pug.Other:MapMarkerUIElement:TryApplyCustomMarkerSprite:1`), and the map scales
the markers by the inverse of its zoom (`Pug.Other:MapUI:GetMarkerScale:3`), so
the sprite's own size and pivot are what is drawn at every zoom level.

A mod's sprite should therefore be an even box too. One cut to its drawn pixels
has odd sizes such as 5×5 or 5×7, which puts the centre pivot on half a pixel:
measured on 1.3.0.4 under CrossOver, the small icons jittered against the map
while the player moved, and the larger even ones (8×8) were stable. Cutting
every sprite as a 10×10 cell, or for the small sheet a 6×6 box (8×8 for a
drawing that does not fit 6×6, such as the 7×5 arrows), removed it. The cause is
read from the sprite sizes and the unscaled assignment; the half-pixel pivot was
not isolated from the rest.

## Tile layers: what may sit on what

`TileType.GetNeededTile` (`Pug.Base:TileTypeUtility:GetNeededTile:1`) and
`GetInvalidTile` (`Pug.Base:TileTypeUtility:GetInvalidTile:1`) are the
authority. A tile is applied only if none of its invalid tiles is present at that
position and, where it needs any, at least one of the needed ones is. A type
missing from this table — `ground`, `pit`, `water`, `roofHole` and others — needs
nothing.

| Tile | Requires (ANY of) |
|---|---|
| `rail`, `wall`, `thinWall`, `floor`, `fence`, `rug`, `litFloor`, `looseFlooring`, `circuitPlate`, `ancientCircuitPlate`, `smallStones`, `debris`, `debris2`, `bigRoot`, `groundSlime`, `chrysalis` | `ground`, `bridge` |
| `bridge` | `pit`, `water` |
| `dugUpGround`, `smallGrass`, `floorCrack` | `ground` |
| `wateredGround` | `ground`, `dugUpGround` |
| `wallGrass`, `wallCrack`, `ore`, `ancientCrystal` | `wall` |

`GetInvalidTile` contains exactly one mirror pair: **`bridge` is invalid where
`ground` is present, and `ground` is invalid where `bridge` is.** A bridge can
therefore never be laid over normal ground.

### The bridge family

Nine `ObjectID`s produce the `bridge` tile (`Pug.Base:ObjectID:690-734`),
`GlassBridge` in 15 colour variations:

| `ObjectID` | Object |
|---|---|
| 4703 | `WoodBridge` |
| 4707 | `StoneBridge` |
| 4712 | `ScarletBridge` |
| 4717 | `CoralBridge` |
| 4721 | `GalaxiteBridge` |
| 4724 | `GlassBridge` |
| 4729 | `GleamWoodBridge` |
| 4773 | `MetalGrateBridge` |
| 4802 | `ExcavationBridge` |

`ObjectID.Rail` is `6550` (`Pug.Base:ObjectID:Rail:1`).

Do not order a fallback list by these numbers. IDs are handed out as content
ships, which suggests that a higher one means a later biome and a scarcer
material; that is an impression, nothing in the data ties an ID to either, and
`GlassBridge` and `MetalGrateBridge` already break it.

**Do not substitute `TileType.IsWalkableTile()` for this check.**
`IsWalkableTile` (`Pug.Base:TileTypeUtility:IsWalkableTile:1`) also accepts
`floor`, `rug`, `litFloor`, `looseFlooring`, `rail`, `circuitPlate` and more — a
strictly wider set than the apply-time rule uses. The correct predicate for "can
a rail/floor/wall go here" is `ground || bridge`.

Vanilla itself substitutes a tile the player never asked for:
`PlaceObjectSlot.GetTileTypeToPlace`
(`Pug.Other:PlaceObjectSlot:GetTileTypeToPlace:1-8`) returns `TileType.ground`
**instead of** `wall` when a wall is placed on a position with neither `ground`
nor `bridge` — gated on a third condition alongside the missing-substrate check:
a ground item must exist for that tileset. The wall is a second placement, with
an item of its own: from the code it follows on a second click, or after 0.65
seconds while the button stays held (`Pug.Other:PlaceObjectSlot:CanPlaceItem:11`,
`Pug.Other:PlaceObjectSlot:CanPlaceItem:23`).
`IsPlacingWallAfterPreviouslyPlacedGround`
(`Pug.Other:PlaceObjectSlot:IsPlacingWallAfterPreviouslyPlacedGround:1-8`)
handles no click; it exempts that second placement from the one-second lock on
placing in the same spot. Inserting a missing substrate is an established
pattern, not a hack.

## `AddTile` is a queue append, not a commit

```csharp
EntityUtility.AddTile(int tileSet, TileType tileType, int2 position,
                      bool isWorldModeCreative,
                      DynamicBuffer<TileUpdateBuffer> tileUpdateBuffer)
```

`Pug.Other:EntityUtility:AddTile:1`. Its core is `tileUpdateBuffer.Add(new
TileUpdateBuffer { command = Add, … })`. **The layer rules above are judged
later**, when the buffer is applied.

**Outside creative mode `AddTile` drops some calls without a word**: every tile
of tileset 2 (`Obsidian`), and anything but a `roofHole` on the four spawn tiles
`(0, 0)`, `(0, 1)`, `(-1, 1)` and `(1, 1)` (`Pug.Other:EntityUtility:AddTile:8`).
It does not check the tileset's range: the `< 0 || >= 75` guard of 1.2 is gone
since 1.3.0.2, so an invalid tileset is queued.

**Two tile types queue extra removals of their own.** A `wall` pairs its `Add`
with a `Remove` of `roofHole`; a `ground` pairs it with a `Remove` of both
`pit` and `water`. The second matters if you follow this chapter's advice to
lay `ground` as a substrate — doing so destroys any pit or water already at
that position, silently and without a placement check. Removals are applied before
additions, so the pit or water goes even if the `ground` is then rejected.

### Ordering: the buffer is reversed twice, so insertion order survives

- `UpdateSubMapCommon.FilterUpdates`
  (`Pug.Other:UpdateSubMapCommon:FilterUpdates:2`) walks the buffer backwards
  while building `addList`, de-duplicating per `(position, tileType)`: the entry
  queued last wins, whether it is an `Add` or a `Remove`.
- `ApplyAdd` (`Pug.Other:UpdateSubMapSystemServerEditor:ApplyAdd:2`) walks
  `addList` backwards again.

Two reversals cancel. Net effect: **write the substrate tile first and it is
applied first.** A bridge under a rail means queueing `bridge`, then `rail`. A
single additional reversal introduced anywhere in that chain by a game update
would silently invert this, so re-verify after updates.

### A rejected tile drops the item, it does not destroy it

In the server's `ApplyAdd`, when the needed tile is missing or an invalid one is
present, the tile is simply not set — instead `EntityUtility.DropNewEntity` puts
the corresponding item into the world as a pickup
(`Pug.Other:UpdateSubMapSystemServerEditor:ApplyAdd:65`), unless its `objectType`
is `NonObtainable` (`Pug.Other:UpdateSubMapSystemServerEditor:ApplyAdd:63`). So a
queued tile that then fails validation usually costs the player a walk to pick it
back up. Two limits:

- The drop is built from the `objectID` alone, so the variation is lost: a
  coloured glass bridge comes back as the plain one.
- A tile `AddTile` itself refuses (above) is never queued, and nothing drops.

### Never suppress an `AddTile` call to veto a placement

`AddTile` is where **equipment** writes its tiles: placing, emptying a bucket,
hoeing, watering, painting and roofing all route through it. A shovel does not;
it removes tiles, and the `pit` that dug-up ground leaves is queued by
`EntityUtility.RemoveTile`. Vanilla's placement calls `AddTile` at
`Pug.Other:PlaceObjectSlot:PlaceItem:61`, and third-party placement mods call it
too. That makes it the right place to *change* a placement — but the wrong place
to *cancel* one:

**The item is debited from the inventory *after* the `AddTile` call.** Vanilla
does it in the same method, one statement later: `EntityUtility.AddTile(...)`
followed immediately by `Create.ConsumeEntityAt(..., destroy: true, ...)` pushed
onto the inventory update buffer (`Pug.Other:PlaceObjectSlot:PlaceItem:61`, then
`Pug.Other:PlaceObjectSlot:PlaceItem:64`). The one foreign placement mod
measured here, PlacementPlus, behaves the same way. Blocking the call therefore
consumes the item and produces nothing: a straight item loss. Letting the call
through and having it fail validation only drops a pickup (see above). If you
need to veto, veto earlier, at the placement decision, not at the tile write.

Another placement mod probably orders it the same way — it is the natural shape,
since the debit belongs to a placement that succeeded — but that is an
expectation, not a measurement. If your veto matters, check the mod you are
actually running against.

**Trap: `AddTile` is not the only writer of the buffer.** Nine call sites reach
it: eight in the equipment slots, and the `FillTile` debug command. Besides them
`Pug.Other` writes a `TileUpdateBuffer` entry with `command = Add` directly at
23 further places on 1.3.1.3 — the `SpawnTileOnDeathCD` handler, plant growth
(`RootPlantCD`), caveling territory, `RemoveTile` putting back a `pit`, and a
private `AddTile(ref EntityCommandBuffer, …)` helper with a different signature,
among others. Other assemblies write it too: world spawning
(`SpawnObjectAtPosition`, in `WorldGen.EnvironmentalObjects`) and melee-attack
state code (`Pug.ECS.States.Systems`). Patching `EntityUtility.AddTile`
therefore sees the equipment slots named above and that debug command, and none
of the others. A mod that means to observe every tile added during play has to
work at the buffer or at `ApplyAdd`, not here. Even that misses world
generation: terrain, dungeons and custom scenes write their tiles straight into
the sub-map with `TileAccessor.Set`
(`PugWorldGen.CustomScenes:ApplySpawnedCustomSceneSystem:ApplyCustomScene:32`).

`AddTile`'s parameters carry no player or inventory reference, so a mod that
needs that context has to capture it upstream. The patch mechanics — priority,
prefix/postfix interplay, and coexisting with mods that replace the placement
path wholesale — are in [Harmony and ECS](harmony-and-ecs.md).

## The placement permission model

Whether the **tile** at a position permits an item is decided by
`PlacementHandler.ShouldCheckPlaceObjectOnTile`
(`Pug.Other:PlacementHandler:ShouldCheckPlaceObjectOnTile:1`), mainly through
**two independent, OR-ed routes**:

1. **`PlacementCD` bool flags** — `canPlaceOnWalkableTiles`, `canPlaceOnWater`,
   `canBePlacedOnLava` (which is `water` with `tileset == 3`), `canPlaceOnPit`,
   … They are set in `PlacementHandler.Activate`
   (`Pug.Other:PlacementHandler:Activate:1`) from `ObjectPropertiesCD` hashes:

   | Hash | Flag |
   |---|---|
   | `1497889171` | `canPlaceOnWalkableTiles` (`Pug.Other:PlacementHandler:Activate:13`) |
   | `-1324171664` | `canPlaceOnWater` |
   | `-1535225238` | `canBePlacedOnLava` |
   | `-1827158511` | `canPlaceOnPit` |

2. **An object list** — `ObjectCanBePlacedOnObject(<the ObjectID the target TILE
   maps to>, …, canBePlacedOnObjects)` at
   `Pug.Other:PlacementHandler:ShouldCheckPlaceObjectOnTile:56`, which sets
   `foundValidTileToPlaceOn = true` **regardless of every flag**. A tile at that
   position on the item's veto list still takes the permission back
   (`Pug.Other:PlacementHandler:ShouldCheckPlaceObjectOnTile:71-78`).

**That is not yet the whole decision.** `CanPlaceObjectAtPosition` also runs
`CheckEntityIsBlockingPlacement` over the entities standing there, against the
same two lists: a listed entity normally permits the placement (a waypoint, an
indestructible object or an ore boulder blocks it all the same), an unlisted one
can block it. The position is accepted if a tile *or* an entity permits it and
nothing blocks it (`Pug.Other:PlacementHandler:CanPlaceObjectAtPosition:149`).
Further checks can still refuse it, an `immune` tile and a missing line of sight
among them.

**Trap: bridges use route 2, not route 1.** Measured live on `WoodBridge`, the
`PlaceableObject` master gate (hash `-975748197`) is `True`, but
`canPlaceOnPit`, `canPlaceOnWater` and `canBePlacedOnLava` are all **`False`** —
both on the database prefab and in `PlacementCD` while the bridge is equipped.
A design built on "read the bridge's pit/water flags and copy them onto another
item" has nothing to copy. What actually makes a bridge reach an abyss is its
membership list.

### The two list properties are passed crossed

`CanPlaceObjectAtPosition`
(`Pug.Other:PlacementHandler:CanPlaceObjectAtPosition:42-49`) reads both list
properties into locals and then calls `ShouldCheckPlaceObjectOnTile(…,
tilesChecked, value2, value, …)` at
`Pug.Other:PlacementHandler:CanPlaceObjectAtPosition:94` against a signature of
`(…, canBePlacedOnObjects, canNotBePlaceOnObjects, …)`. Reading the hashes in
declaration order gets the meaning exactly backwards:

| Property hash | Meaning |
|---|---|
| `-789473209` | `canBePlacedOnObjects` — the **allow** list |
| `1757427560` | `canNotBePlaceOnObjects` — the **veto** list |

Measured contents under `-789473209`:

| Object | `canBePlacedOnObjects` |
|---|---|
| `WoodBridge` | `Water`, `Pit`, `Lava` |
| `Rail` | `ConveyorBelt`, `ElectricalDoor` |

The rail entry is independently observable in game: rails can be placed on
conveyor belts. Both of its entries are objects rather than tiles, so they take
effect in the entity check, not in route 2.

`ObjectCanBePlacedOnObject` is a plain membership scan — veto list first as a
hard block, then the allow list, where a hit returns `true` with no further
condition. A third, reciprocal step follows if neither list resolves it:
`Pug.Other:PlacementHandler:ObjectCanBePlacedOnObject:1-33` resolves the
**target**'s own primary prefab and tests whether *its* `-789473209`
(`canBePlacedOnObjects`) list contains the object being placed — so either
object naming the other is enough.

Note that permission and layer rules are separate gates. Being allowed to place
a rail on a pit does not conjure a substrate: the rail still needs `ground` or
`bridge` underneath once permission is granted.

### Changing the list means editing the prefab before a world is converted

`PlaceableObjectConverter.Convert(PlaceableObjectAuthoring)`
(`Pug.ECS.Conversion:PlaceableObjectConverter:1`) **does run in the shipped
game.** Zero *static* call sites is expected, not a sign the converter never
fires: converters are found by reflection and invoked virtually.
`ConversionManager.FindAllConvertersInCurrentAssembly()`
(`PugConversion:ConversionManager:FindAllConvertersInCurrentAssembly:1-19`)
scans the executing assembly and every loaded assembly referencing it;
`RunConverters` (`PugConversion:ConversionManager:RunConverters:1-12`) calls
`converter.Convert(gameObject)`, which `SingleAuthoringComponentConverter<T>`
(`PugConversion:SingleAuthoringComponentConverter:1-11`) forwards to the
abstract `Convert(T authoring)` — the same conversion pipeline that [database and baking](database-and-baking.md#changing-a-vanilla-objects-baked-data)
describes for `PugDatabasePostConverter`.

**A `PostConvert` patch works, and its edit lands one conversion late.**
`Convert` snapshots the list
(`SetPropertyList("PlaceableObject/canBePlacedOnObjects", …)`,
`Pug.ECS.Conversion:PlaceableObjectConverter:Convert:67`) and all converters run
before any post-converter
(`PugConversion:ConversionManager:ConvertEnqueuedObjects:1-40`), so a
`PostConvert` mutation lands in the *next* conversion pass. It is not the only
seam. Any edit of the authoring list that comes before the played world is
converted is read by that conversion, so from the code one made in `IMod.Init` is
in time as well: Caveling Divining Rod and Complete Tools edit a station's
`canCraftObjects` that way ([database and baking](database-and-baking.md#injecting-a-craftable-into-a-vanilla-station-at-runtime)). For this list only
the `PostConvert` seam has been tried on a vanilla prefab, in `auto-rail-bridges`.

The next pass comes within the same session, because each world is converted
separately and the mutation stays on the in-memory prefab: `ECSManager.Init`
converts the Default World first (`Pug.Other:ECSManager:Init:13-25`), and every
world load or join later runs `ConvertAuthoringDataRoutine`, which converts the
ServerWorld and the ClientWorld, whichever of the two the process has
(`Pug.Other:ECSManager:ConvertAuthoringDataRoutine:8`,
`Pug.Other:ECSManager:ConvertAuthoringDataRoutine:30`). An edit made during the
Default World's `PostConvert` therefore reaches the worlds that are actually
played in, while the Default World keeps the unpatched list — and so does
`Manager.mod.Authoring.ObjectProperties`, which is read from it
(`Pug.Other:ECSManager:Init:31`). A dedicated server orders these the same way:
its `ECSManager.Init` converts the Default World too
(`DedicatedServer/Pug.Other:ECSManager:Init:13` in the server build), and its
log shows that conversion before the ServerWorld's. Observed working in
`auto-rail-bridges` on 1.3.0.2 in a host session. On a dedicated server the
edited list itself has not been read back, but another authoring list edited
before the server world's conversion was, and held the edit
([database and baking](database-and-baking.md#injecting-a-craftable-into-a-vanilla-station-at-runtime)).

Two consequences. `PostConvert` runs again on every one of those conversions, so
the edit has to be idempotent — add an entry only if it is missing. And the
mutation outlives a settings change: a later world load picks up an added entry
without a restart, but taking it back needs code that removes it, or a restart.

The list is reachable from `PugDatabasePostConverter.PostConvert(GameObject)`
(`Pug.Other:PugDatabasePostConverter:1`/`Pug.Other:PugDatabasePostConverter:PostConvert:1`),
which does run per world/database conversion. Since 1.3, walk the prefabs the
way vanilla `PostConvert` itself does:
`ScriptableData.GetDataBlocks<EntityAuthoringDataBlock>()`
(`Pug.Other:PugDatabasePostConverter:PostConvert:10`) → every block whose
`prefab`'s `IEntityMonoBehaviourData.ObjectInfo.objectID` matches
(`Pug.Other:PugDatabasePostConverter:PostConvert:26`,
`Pug.Other:PugDatabasePostConverter:PostConvert:32`; vanilla keys on objectID
*and* variation, `Pug.Other:PugDatabasePostConverter:PostConvert:39`, so one
object can have several blocks) →
`block.prefab.TryGetComponent<PlaceableObjectAuthoring>()` → mutate
`canBePlacedOnObjects`, a `List<ObjectID>`
(`Pug.ECS.Authoring:PlaceableObjectAuthoring:canBePlacedOnObjects:1`). The 1.2
route through `DatabaseConversionUtility.GetPrefabList(...)` and
`ObjectInfo.prefabInfos[].ecsPrefab` no longer compiles on 1.3; [database and baking](database-and-baking.md#injecting-a-craftable-into-a-vanilla-station-at-runtime)
has the two versions side by side. Filter on `PugDatabaseAuthoring` first, since
a prefix on `PostConvert` fires for every converted GameObject, children included.
Identify the game's own prefabs by their `objectID` enum, not by `objectName`
string — objects a mod adds are a different case and are commonly looked up by
name. Useful constants: `ObjectID.Pit = 233`, `ObjectID.Water = 232`. The Default
World's bake runs after `EarlyInit` and before `Init`. A `[HarmonyPatch]` class
catches it without further help, because the loader applies it while it loads the
mod, before `EarlyInit`; what has to happen in `IMod.EarlyInit` is binding any
setting the patch reads. The full `PostConvert` pattern is in [database and baking](database-and-baking.md).

**Permission has to exist before placement runs.** `canPlaceObject` is computed
in `UpdatePlaceablePosition`, and `PlaceItem` returns early at
`Pug.Other:PlaceObjectSlot:PlaceItem:4` when it is false. You cannot "place
first and justify it afterwards" — a hook that would insert the supporting tile
is never reached. `PlaceItem` has further early returns after that one: the wait
between ground and wall, the one-second lock on the same spot, and the check that
the item can be consumed (`Pug.Other:PlaceObjectSlot:PlaceItem:14-34`).

### Placement flags are re-initialised every tick while a placing tool is held

`PlacementHandler.Activate` — the call that populates `PlacementCD` from the
object's properties — is invoked from
`SelectedEquipmentChangeSystem.EquippedSlotChangeJob`
(`Pug.Other:EquippedSlotChangeJob:4`, call at
`Pug.Other:EquippedSlotChangeJob:Execute(EquippedObjectCD, …):60`). A hook on it
also fires for `InventoryUtility.CanPlaceSeed`
(`Pug.Other:InventoryUtility:CanPlaceSeed:7`), which runs it on a `PlacementCD` of
its own when automation plants a seed, with no player involved.

**Trap: do not read that system's name as its cadence.** Its `OnUpdate`
schedules the job **unconditionally every tick**
(`Pug.Other:SelectedEquipmentChangeSystem:OnUpdate:2-5`; that job's query carries
no `SetChangedVersionFilter`), and the `Activate` call sits *outside* the
equip-change branch above it. So the flags are refreshed per tick, not only when
the equipped item changes — while one of seven slot types is equipped: place
object, bucket, watering can, paint tool, hoe, roofing tool and shovel
(`Pug.Other:EquippedSlotChangeJob:Execute(EquippedObjectCD, …):58`). With anything
else in hand they keep their last values.

A mod that mutates those flags should nevertheless clear its own mutation on
every invocation — not because vanilla forgets to, but because a hook cannot
know what state it is entered in, nor the relative ordering of the two systems.
Idempotence that depends on another system's cadence is not idempotence.

### Reaching the player's inventory from a placement hook

The two placement entry points are not interchangeable: only one of them carries
the player at all.

| Method | What it receives | Inventory reachable |
|---|---|---|
| `PlacementHandler.UpdatePlaceablePosition` (`Pug.Other:PlacementHandler:UpdatePlaceablePosition:1`) | the full `EquipmentUpdateAspect`, and through `LookupEquipmentUpdateData` the `BufferLookup<ContainedObjectsBuffer> containedObjectsBufferLookup` (`Pug.Other:LookupEquipmentUpdateData:containedObjectsBufferLookup:2`) | yes |
| `PlacementHandler.Activate` | `(ref PlacementCD, Entity placementPrefab, ComponentLookup<ObjectPropertiesCD>, ComponentLookup<TileCD>, ComponentLookup<PseudoTileCD>)` | no — there is no player entity in the signature |

Vanilla reads that buffer lookup exactly this way in `UpdateJob.Execute`
(`Pug.Other:EquipmentUpdateSystem.UpdateJob:Execute(EquipmentUpdateAspect, …):20`),
so it is a supported route rather than a trick. If your hook sits on `Activate`,
no amount of lookup juggling will get you an inventory; move the work to
`UpdatePlaceablePosition` instead.

## Consuming an item from an inventory slot

`InventoryUtility.ConsumeEntityAt`
(`Pug.Other:InventoryUtility:ConsumeEntityAt:2`, class at
`Pug.Other:InventoryUtility:2`) takes an `optionalTargetObjectID`.

**Trap: despite the name, it is not optional.** The slot's ObjectID is compared
**only** when that argument is set. Left at `ObjectID.None`, the call consumes
whatever happens to lie in the slot at that instant — so an inventory operation
that gets queued in between makes your mod eat the wrong item. That is silent
data loss for the player, and because it needs a race to happen it will not show
up in an unhurried manual test. With the argument set, a wrong item makes the
consume fail instead, which is the direction you want this failure to go. The
return value says less than it seems to: too small a stack is consumed first and
reported as `false` afterwards
(`Pug.Other:InventoryUtility:ConsumeEntityAt:8-11`).

`Create.ConsumeEntityAt(Entity inventory, int index, …)`
(`Pug.Other:Create:ConsumeEntityAt:1`, class `Create` at `Pug.Other:Create:1`)
looks like an overload of the same method but is not — it is a different class,
and it consumes nothing. It only builds and returns an `InventoryChangeData`
command; the caller has to add it to the `InventoryChangeBuffer`, as vanilla's
placement does (`Pug.Other:PlaceObjectSlot:PlaceItem:62-66`), and a mod that calls
it and stops there has done nothing at all, without an error.

**From a placement hook it is still the one to use.** The direct method needs an
`InventoryHandlerShared`, which such a hook does not have. The queued command
takes `optionalTargetObjectID` too, and since it runs later than you issue it, it
needs the argument more.

## Entity radii: loaded is not observed

Core Keeper keeps chunks loaded in a bubble around the **player**, driven by
`KeepAreaLoadedCD` on the player entity (set at conversion to
`KeepLoadedRadius = 300`, `StartLoadRadius = 250`, `ImmediateLoadRadius = 200`).
The component is not tied to the player: world generation puts one on an area
while it is being generated, and a mod can put one on an entity of its own.
The named constants:

| Constant | Value |
|---|---|
| `PLAYER_DISTANCE_TO_UNLOAD_ENTITIES` | 300 |
| `PLAYER_DISTANCE_TO_START_LOAD_ENTITIES` | 250 |
| `PLAYER_DISTANCE_TO_LOAD_ENTITIES` | 200 |
| `DISTANCE_TO_RESPAWN_ENVIRONMENT` | 200 |
| `UNLOADED_WORLD_SEGMENT_SIZE_LOG2` | 7 (serialized world segment = 128 tiles) |

`UnloadToSerializeWorldSystem` / `FindUnloadedChunksToLoad`
(`Pug.Other:UnloadToSerializeWorldSystem:7-1043`) build the keep-loaded, load
and load-immediately circles from those radii. The unit is a DOTS entity chunk,
not a world segment: its entities are destroyed when the box around their
positions overlaps no 300-circle
(`Pug.Other:UnloadChunksTooFarAway:Execute:13-23`), and re-created when it
overlaps a 250-circle — or, once ten chunks have been loaded in the same tick,
only a 200-circle (`Pug.Other:FindUnloadedChunksToLoad:Execute(Entity, …):3-7`).

**No in-game setting shrinks the player load bubble.** The three radii are
constants. `SessionConfiguration.SimulationDistance = 50` looks like such a
setting and has no reader.

Client ghost relevancy is a much smaller and entirely separate thing. The server
starts sending an entity to a client when it is within **21 tiles horizontally and
14 vertically** of that client's camera, and stops beyond 23 or 16. That is half
a screen of 15 × 8 plus a margin of 6, and 2 more before the ghost is dropped
(`Pug.Other:SetGhostRelevancySetSystem:UpdateRelevancyForConnection:11-24`,
constants at `Pug.Other:SetGhostRelevancySetSystem:PlayerToScreenEdgeDistance:1`,
`Pug.Other:SetGhostRelevancySetSystem:DefaultScreenDistanceToSpawn:1` and
`Pug.Other:SetGhostRelevancySetSystem:DespawnDistance:1`). Some entities carry a
distance of their own in `OverrideClientSyncDistanceCD` — those larger than one
tile, and light sources, among others — and active players are sent to every
client at any distance. (Up to 1.2 the same system used `SpawnRect (22,14)` and
`DespawnRect (24,16)`.)

A scan that resolves the ServerWorld therefore sees entities out to 200-300 tiles
rather than that ghost set — provided its query includes disabled entities, which
is the next section. Multiplayer world separation is covered in [multiplayer and server](multiplayer-and-server.md).

### `IncludeDisabledEntities` is mandatory for a world scan

Well inside the load bubble, Core Keeper **disables** entities while keeping them
loaded out to the 200-300 radii above. Disabled is not unloaded — but a DOTS
query skips disabled entities by default.

**A query built without `EntityQueryOptions.IncludeDisabledEntities` therefore
sees only what lies within about 100 tiles of a player's camera**, no matter how
large the load bubble is. The limit comes from `DisableEntitiesSystem`, which
runs in the server world only:

- The radius is `_distToEnable = math.max(50, 100)`
  (`Pug.Other:DisableEntitiesSystem:OnCreate:6`), so 100 tiles, around each
  player's camera position rather than the player entity
  (`Pug.Other:AddEnablePositionsNearPlayersJob:Execute(PlayerGhost):3-4`).
- An entity without a `PhysicsVelocity` — a placed object, scenery — gets 9 tiles
  of padding and is disabled beyond **109**; one with it, such as a creature,
  beyond 100.
- It is re-evaluated every half to one second and spread over ticks, so the edge
  is not sharp while a player moves.

It has been the same from 1.2.1.5 to 1.3.1.3. An entity with `DontDisableCD` is
exempt, and `EnableEntitiesInCircleCD` or `EnableEntitiesInBoxCD` keeps a further
area enabled; StoragePlus does both for its own blocks.

This is the first thing to check when a world scan "only finds the ones near me":
it is a query option, not a radius problem, and no amount of walking around fixes
it.

**`DISTANCE_FROM_PLAYER_TO_UPDATE_ENTITY = 40` in `Pug.Base` is not that
distance**, tempting as the name is. No code was found that disables entities at
40 tiles. That the name occurs only at its declaration proves nothing by itself:
it is a `const`, and the compiler replaces a `const` by its value wherever it is
used. (Until 2026-12-29 this section gave 40 tiles as a measured reach. No such
measurement exists; the figure was that constant.)

### Correction: there is no second cut-off at about 91 tiles

This chapter used to describe a separate effect here: placed objects leaving a
mod's per-scan query set at **~91-115 tiles** from the player, far inside the
200-tile load floor, explained by the granularity in which DOTS chunks are
unloaded. The observation, made in game by item-checklist, stands. The
explanation does not:

- That scan's query lacked `IncludeDisabledEntities`, and 91-115 lies around the
  109 tiles at which a placed object is disabled. That is most likely what it saw.
  The lower end is not fully explained; the scan measured from the player, the game
  measures from the camera.
- Chunk unloading cannot do it. A chunk's box contains the position of every
  entity in it, so a chunk holding one 91 tiles away always overlaps the 300-circle
  and stays loaded.

That the option alone removes the dropout follows from the code; it has not been
re-run in game.

**Consequence for any spatial-scan mod** that self-heals, prunes, or asks "is
this thing still there?": you may only infer "not observed ⇒ destroyed" inside
the boundary your query observes — about 100 tiles without the option, the
200-tile load radius with it. Choosing a prune threshold just under
`ImmediateLoadRadius` — say 180, which looks conservative — with a query that
lacks the option deletes disabled entities as the player walks away and quietly
destroys your own records. A safe threshold is well below the observed boundary
(48 is comfortable), ideally combined with a "would-be-observed" gate that mirrors
whatever coverage rule your scan itself uses.

## Player-placed versus world-spawned

Core Keeper has no concept of a "base", and it marks the origin of only some
objects. Both questions that follow from that sound easy and are not.

### Only what a custom scene spawned carries a provenance mark

The game tags entities it instantiates from a custom scene with
`CustomSceneObjectCD`
(`PugWorldGen.Dungeons:CustomScenePrefabUtility:CreateWithOverrides:4`), writes
the tag into the save and restores it from there. It uses it for this very
question: the query that counts cherry blossom trees for an achievement excludes
entities that have it. So **an object with `CustomSceneObjectCD` was not placed
by a player**; no code was found that gives it to a placed object. On a 1.3.1.3
dedicated server that loaded a saved world (2026-12-29), 1,027 of 3,647 loaded
entities had it, the Core and all six waypoints among them, so it does survive a
save. Whether an object a player has just placed lacks it was read in the code and
not checked there. Two limits:

- **Its absence proves nothing.** Dungeon objects spawned by plain `ObjectID` and
  procedurally spawned environment do not get it.
- It is no ghost field, so test it in the server world.

(Until 2026-12-29 this section said that no such signal exists and told the reader
to stop looking for one.)

For everything without the tag, three rounds of in-game probing turned up no
discriminator, and the collisions are not near-misses:

| Candidate | Why it fails |
|---|---|
| `cat`, `stack`, `icon` | Uniformly true on both sides |
| `craft` (is it craftable) | Collides — a potted bush is craftable, a trophy is not, and both are furniture |
| Object tags | Collide — `Stalagmite` (5610) and `WaterLily` (5614) are tag-less, exactly like `WayPoint` (6514), which the classification has to include |
| `DontDropSelfCD` | An `IEnableableComponent` that conversion gives to everything with a drop-related component, so to practically every placeable; its enabled state was not stable from inside the sandbox |
| `DiggableCD` / `DestructibleObjectCD` | Collide — `Stalagmite` ≡ `CavelingFloorTile`, and `GraveTree` ≡ `WayPoint` ≡ the idols ≡ `RuinsPiece1`-`4` |
| `MineableCD` | Not a discriminator either |

The fallback for these is a curated tag + `ObjectID` list that the user can edit.

### The moment of placement is recorded on the player, not the object

What the stored object lacks, the placing player's entity carries until the next
placement overwrites it. `PlaceObjectSlot.PlaceItem` restarts
`PlacementCD.timeSincePlaced` (`Pug.Other:PlaceObjectSlot:PlaceItem:26`) — for
anything but a critter (`Pug.Other:PlaceObjectSlot:PlaceItem:24`) — and writes
the placed tile to `PlacementCD.positionLastPlacedAt`
(`Pug.Other:PlaceObjectSlot:PlaceItem:30`). Both are `[GhostField]`s
(`Pug.ECS.Components:PlacementCD:9-13`), so the placing client holds them
whether it predicted the placement or received it from the server. A client that
reads its local player's `PlacementCD` every frame therefore sees each of its
own placements that got past the first checks as a new
`timeSincePlaced.startTick`, together with the tile. That needs no Harmony patch
and, in particular, not the process-wide Burst change a patch on the placement
path would bring (see [Harmony and ECS](harmony-and-ecs.md)). It describes vanilla placement:
PlacementPlus places a whole brush under one `startTick` and records only its
corner tile, the one with the lowest `x` and `z`, so the watch sees at most one of
its objects.

**A new `startTick` means a placement was attempted, not that an object
spawned.** Both writes come before checks that can still abort the placement —
the consume check (`Pug.Other:PlaceObjectSlot:PlaceItem:31`), the object-type
check (`Pug.Other:PlaceObjectSlot:PlaceItem:35`) and, for an object,
the object-properties check (`Pug.Other:PlaceObjectSlot:PlaceItem:72`) — and a
tile placement (`Pug.Other:PlaceObjectSlot:PlaceItem:57`), which spawns no
object at all, writes them as well. So pair the record with the object that
spawns on that tile shortly afterwards; the record does not name the object, and
a watcher that trusts it alone reacts to placements that produced nothing. The
object spawns on the recorded tile for any footprint — the tile already has the
object's `prefabCornerOffset` subtracted, and the spawn position is taken from
it (`Pug.Other:PlaceObjectSlot:PlaceItem:71`) — except for a wall-mounted
placement, where the spawn position is shifted by `wallSideToPlaceObject`
(`Pug.Other:PlaceObjectSlot:PlaceItem:101`). `SeederSlot` writes
`positionLastPlacedAt` for a seed (`Pug.Other:SeederSlot:PlaceItem:82`) without
restarting the timer, so seeding is invisible to a watch keyed on `startTick`.

Observed working on 1.3.0.4, in singleplayer and against a local dedicated
server, for signs placed by the local player and matched against the sign's own
spawn on the same tile. From the code another player's `PlacementCD` reaches this
client as well — it is sent to all clients
(`Pug.ECS.Components:PlacementCDGhostComponentSerializer:GetState:13`), and active
players are relevant to every connection — but that has not been tried in game. It
is an event, not a property: the object it placed keeps nothing of it.

### A workbench is a strong sign of a player's base, not proof

Neither position nor cluster density separates a base from a world structure,
because CK's generated structures **pack** functional crafting stations: an
abandoned camp ships with a campfire and a cooking pot, a mechanical vault with a
seed extractor and a generator. A "two or more stations close together" filter
fires on every one of them.

What CK places in **few** world structures is a workbench. In one real save, 11
workbenches all stood at the Core base and none out in the world. But the game
does author some:

- **The `WoodRoom` dungeon room** spawns a `WoodenWorkBench` with a chance of
  20 % (`WoodRoom.asset`, 1.3.1.3).
- **At least six custom scenes** contain one: a wooden workbench in `SMClayAbandonedHut`
  and `SMHiveAbandonedHut`, a fishing, boat or livestock one in
  `FishingMerchantScene`, `FishingNetDeck`, `SeaHarborTown1` and `SMMeadowPen`.
  Read from the scene table of 1.2.1.5; the scenes still ship on 1.3.1.3, whose
  extraction does not show their contents, so scenes added since are not checked.

(Until 2026-12-29 this section said that no world structure has a workbench, on
the strength of that one save.)

So drop entities carrying `CustomSceneObjectCD` first, which removes what the
scenes placed, then anchor on the remaining workbenches and take the stations
inside a workbench's radius. A `WoodRoom` bench gets through, since a dungeon room
spawns it by `ObjectID`. Link **workbench → station only, never station →
station** — chaining station to station walks straight back into the packed world
structures.

The reusable form of this: when you need "does the player own this place?",
reach for an object players nearly always build and the world rarely has, before
any spatial or type-based heuristic.

## Ore boulders

**An ore boulder's `maxHealth` is `12,960,480`** — identical for every ore type,
read off `HealthAuthoring` on the boulder prefabs. A boulder's remaining ore
**is** its health; drilling drains the same field that damage does, so refilling
a boulder means setting `HealthCD.health` back to `maxHealth`.

**Trap: the "1800" that circulates in mod descriptions as the base-game limit is
the ore *yield*, not the health.** At `12,960,480` health for 1,800 ore that is
~7,200 health per unit of ore. Mistaking the yield for the health misestimates
the scale by a factor of thousands and makes narrow health windows look
unreachable when they are in fact enormous. A worked case: the mod.io mod
*EternalOreBoulders* (6481460) does not prevent mining but heals afterwards —
every 30 ticks it sets every entity carrying `RequiresDrillCD` and
`DontDropSelfCD` back to `maxHealth`, but only while `0 < health < maxHealth *
0.1` (a boulder already at `health <= 0` is left alone). It counts
`NetworkTime.ServerTick`, so at Core Keeper's 20 Hz simulation rate
(`defaultSimulationTickRate = 20`,
`Pug.Base:Constants:defaultSimulationTickRate:1`/`Pug.Base:SessionConfiguration:SimulationTickRate:2`)
that is every 1.5 s. The 10% window is 1.296 million health wide, and drills do
not cross it quickly, because a boulder damps heavy drilling: the damage of the
last second scales the next by `0.9^(damage × 0.0137)`
(`Pug.Automation:MiningMineablesJob:Execute(MineableCD, …):21`). Computed from that
formula, steady drilling removes at most about 255 health per second, however many
drills are attached, so the window stays open for well over an hour — thousands of
heal opportunities. (Until 2026-12-29 this passage said twelve minutes, without
the damping.) "The drill speed skips the window" is arithmetic that does not work
out; when the numbers say a window cannot be missed, look for a situation in which
the system is not running at all rather than for a collision.

### `RequiresDrillCD` selects exactly the ore boulders

Exactly one converter hands out `RequiresDrillCD`: `DestructibleObjectConverter`,
gated on `DestructibleObjectAuthoring.requiresDrill`
(`Pug.ECS.Conversion:DestructibleObjectConverter:1-11`). Of the 179 prefabs
carrying `DestructibleObjectAuthoring` on 1.3.1.3, exactly **12** set
`requiresDrill: 1` — the ten ore types plus two scene variants. Counted against
the unpacked prefabs, not assumed.

Amber Boulder and Crystal Meteor Boulder are *not* in that set. The flag separates
what needs a drill from what does not, which makes it the discriminator you want.

**Query for the component instead of hardcoding an ObjectID list.** A hardcoded
list is not just more work — it silently misses any ore tier a future game update
adds, and it fails quietly, as a mod that simply does nothing to the new boulder.

### Ore boulders are ordinary placeable prefabs

All ten ore types (`CopperOreBoulder` 2200 … `ReluciteOreBoulder` 2218) carry
`objectType: 800` = `ObjectType.PlaceablePrefab`
(`Pug.Base:ObjectType:PlaceablePrefab:1`), a real `icon` and `smallIcon`,
`isStackable: 1` and `prefabTileSize: 2×2`. Nothing in the prefab data marks
them as world-only decoration.

**What keeps them from the player is the creative catalogue, and one predicate
gates it.** Vanilla hangs the creative object browser off
`UIManager.OnPlayerInventoryOpen` → `if (_creativeModeUIShouldBeOn &&
Manager.saves.IsCreativeModeWorld() && …) creativeModeUI.ShowContainerUI()`
(`Pug.Other:UIManager:OnPlayerInventoryOpen:15`). A prefix on that predicate opens
the browser — boulders included — in a survival world:

```csharp
[HarmonyPatch(typeof(SaveManager), "IsCreativeModeWorld")]
static bool Prefix(ref bool __result) { __result = true; return false; }
```

It opens more than the browser: the same predicate hides the Core's icon and the
region title on the map, suppresses the title shown on entering a new biome, shows
the creative options panel, and makes a new character skip the intro scene. An
earlier mod.io mod called *Item Spawner* (6103095, no longer listed) consisted
essentially of this prefix. The mod of that name today (6494682) is a different
one: it has a browser of its own and spawns through the game's item command, for
admins and creative characters.

**The reusable lesson: Core Keeper separates "is this object placeable"
(prefab data, `objectInfo.objectType`) from "may the player see it in the
catalogue" (a runtime gate).** Never assume a world object is unreachable
because the game never offers it to you.

To make a genuinely non-placeable object placeable, that earlier mod's converter
patch showed the minimal pattern: prefix `ConversionManager.RunConverters` and set
`gameObject.GetComponent<EntityMonoBehaviourData>().objectInfo.objectType =
ObjectType.PlaceablePrefab`. A probe on a 1.3.1.3 dedicated server (2026-12-29)
did that to `Plank`, and the server world's database then had it as
`PlaceablePrefab`; placing one was not tried. The prefix needs a null check, since
not every converted object carries that component.

## Livestock, pets and critters

The `ObjectType` enum (`Pug.Base`) is the first thing to get right, because the
three creature families are typed differently and any bake-time filter you write
will silently include or exclude whole categories:

| `ObjectType` | Value |
|---|---|
| `PlaceablePrefab` | 800 |
| `Critter` | 801 |
| `Pet` | 802 |
| `Creature` | 900 |
| `PlayerType` | 6000 |

### Livestock (cattle)

Farm livestock are `ObjectType.Creature` (900) — confirmed in game, not
inferred. They are marked by an empty `struct CattleCD` (`Pug.ECS.Components`),
which `CattleConverter` assigns to every prefab with a `CattleAuthoring`, so
`PugDatabase.HasComponent<CattleCD>(objectData)` determines the set without
hardcoding IDs.

| Species | Adult `ObjectID` | Baby `ObjectID` |
|---|---|---|
| Cow | 1300 | 1304 |
| Goat | 1302 | 1305 |
| RolyPoly | 1303 | 1306 |
| Turtle | 1307 | 1308 |
| Dodo | 1309 | 1310 |
| Camel | 1311 | 1312 |
| Raptor (new in 1.3) | 1313 | 1314 |

`CattleFeedTray` (1301) sits inside that ID range but is a placeable object, not
cattle.

**The baby↔adult relation is structural and readable at bake time.** The adult
carries `BreedStateCD` (from `BreedStateAuthoring.babyType` via
`BreedStateConverter`) whose `ObjectID babyType` points at its baby; a baby
carries no `BreedStateCD` at all. So "is some adult's `babyType`" is the fold
criterion — no name parsing needed.

**Discovery is per `(objectID, colour variation)`.** Cattle have no
`CanBeDiscoveredCD`, so there is no proximity discovery, but the game does
discover them through its scan of the player's inventory, the pouches, the item on
the cursor and whatever chest or station is open (`DetectUndiscoveredObjectsInInventory` →
`SetObjectAsDiscovered`), keyed on the animal's **colour variant** as the
variation. The consequence is counter-intuitive: a species you have only ever
owned in a non-zero colour reads as undiscovered on its variation-0 row. A caged
animal is stored as the *animal's* `ObjectID` plus aux data in a buffer.

**Enumerating a species' colour palette.** There is no per-species colour-count
API — no `CattleInfosTable`, no `maxColors` field, and `GetObjectInfo(id, v)`
falls back to variation 0 for every `v` without a row of its own, so it gives no
"this variation exists" signal. The full set is nonetheless authored: each
adult's `Pug.Properties.ObjectPropertiesCD` carries a `PossibleChildVariation[]`
list under property id **`239678920`** (`Breed/PossibleChildVariations`) — the
breeding-outcome list that `GetChildVariation` rolls from
(`Pug.ECS.States.Systems:BreedStateJob:GetChildVariation:1`; in `Pug.Other`
through 1.3.0.6).

```csharp
PugDatabase.TryGetComponent<Pug.Properties.ObjectPropertiesCD>(objectData, out var props);
props.TryGetList(239678920, out NativeArray<BreedStateCD.PossibleChildVariation> list,
                 (AllocatorManager.AllocatorHandle)Allocator.Temp);
// distinct list[i].Variation values = the species' colours
```

Probed in game, every species then in the game yields `{0, 1, 2, 3, 4}` — five
colours — and the Raptor's prefab carries the same five. Every colour of a
*wild-caught* animal seen fell inside that set, so despite the name the list is
the species' full palette, not a breeding-only subset. The call
is sandbox-safe; it needs `PugProperties.dll` in the runtime asmdef's
`precompiledReferences` and the namespace-qualified
`Pug.Properties.ObjectPropertiesCD`, and for the element type the assembly
`BreedStateCD` ships in — `Pug.ECS.States.Components.dll` on 1.3.1.3,
`Pug.ECS.Components.dll` on 1.3.0.6. `PugProperties.dll` also names every property
id, so an unknown hash can be looked up there instead of guessed at.

### The cattle cage is consumed at two points

The vanilla Cattle Transport Box (`ObjectID.CattleCage`, crafted from 6 Plank,
2 Tin Bar and 3 Iron Bar at the Livestock Workbench) is single-use, and there are
two distinct consume sites:

| Event | Where | What happens |
|---|---|---|
| Capture | `CageCattle()` `Pug.Other:Casting:CageCattle:1` | Gated on `objectID == ObjectID.CattleCage`; on the server calls `EntityUtility.DropCattleInCage(...)` (`Pug.Other:Casting:CageCattle:46`) and `DestroyEntity(cattle)` (`Pug.Other:Casting:CageCattle:47`), then `Create.ConsumeEntityAt(.., 1, destroy: true, ..)` (`Pug.Other:Casting:CageCattle:51`) eats the empty box |
| Release | `PlaceItem()` `Pug.Other:PlaceObjectSlot:PlaceItem:145` | The carried item is placed and consumed via `Create.ConsumeEntityAt(.., 1, destroy: false, ..)`, always one since 1.3.1 (before, `objectDataCD2.amount` for a creature); for a creature the placed variation comes from the item (`Pug.Other:PlaceObjectSlot:PlaceItem:132-135`); `Pug.Other:PlaceObjectSlot:PlaceItem:69` is the `else` branch, not the consume |

**There is no "filled box" item.** This is the natural assumption and it is
wrong. `DropCattleInCage` (`Pug.Other:EntityUtility:DropCattleInCage:3-23`; named
`DropPetInCage` up to 1.2, with the same body) spawns a `DroppedItem` that carries
the animal itself as an **`ObjectType.Creature` item**, preserving its auxiliary
data — `NameCD`, `MealsEatenCD`, `BreedToggleCD` — while the cattle entity is
destroyed. The box is gone; what you hold is the animal.

That changes how you detect a release: test `objectType == Creature` **and**
`CattleCD` on the prefab. Testing for a cage object finds nothing.

The `amount < 1 && HasComponent<CattleCD>` exception in `CanConsumeEntityInSlot`
(`Pug.Other:PlayerController:CanConsumeEntityInSlot(EquipmentSlot, …):9`, static
overload `Pug.Other:PlayerController:CanConsumeEntityInSlot(Entity, …):1`)
exists precisely so the carried item can still be placed at amount 0.

Both sites live in Burst-compiled DOTS player systems (state-update and
equipment-update aspects), so intercepting them needs the Burst treatment in [Harmony and ECS](harmony-and-ecs.md).
Which call that treatment needs depends on where the patch target sits: patching
a system's own `OnUpdate` directly needs only the plain `DisableBurstForSystem`;
patching something a nested job calls — as `PlaceItem` is, from
`EquipmentUpdateSystem.UpdateJob` — needs `DisableBurstForSystemAndJobs` (see [nested jobs need the `AndJobs` variant](harmony-and-ecs.md#nested-jobs-need-the-andjobs-variant)).

**Trap: the data-only loot path does not fire on placement.** Emitting an empty
`CattleCage` through `SpawnsItemsOnUseCD` / `OpenItemAndSpawnLoot`
(`Pug.Other:Casting:OpenItemAndSpawnLoot:1`) looks like an elegant way to avoid
a Burst patch entirely — it is a dead end. That path belongs to *casting* an item:
its only caller is `Casting.FinishCastingItem`
(`Pug.Other:Casting:FinishCastingItem:43`), and no placement goes through it, so
a pure CoreLib data patch cannot dispense anything at placement time. It would
even break the cage, because casting looks for that component before it looks for
an animal to catch.

### Pets

Pets are `ObjectType.Pet` (802) — **not** `Creature`, which is a common wrong
guess when relaxing a bake filter to "include pets".

`SaveManager.SetObjectAsDiscovered`
(`Pug.Other:SaveManager:SetObjectAsDiscovered:1`) force-zeroes `variation` for
anything with a `PetCD` (and for mounts and the bucket), so `discoveredObjects2`
only ever holds a pet at `(objectID, 0)`. **The game does not track which pet
skins you have seen** — a skin collection is necessarily mod-owned state.

| Fact | Detail |
|---|---|
| Skin storage | Since 1.3.1 `PetSkinCD { DataBlockAddress currentSkin }` (`Pug.ECS.Components:PetSkinCD:currentSkin:2`), before that `{ int skinIndex }`: an `[InventoryAuxDataComponent]` in the world-global `InventoryAuxDataSystem` — not a variation, not a direct entity component |
| Assignment | Random, from the pet's `PetSkinPoolBuffer` (`Pug.Other:PetInitSystem:OnUpdate:54`), when a pet item without aux data is first initialised — on hatching, or when the pet is given some other way |
| ObjectID | All skins of a pet share one ID (`PetDog` = 1222) |
| Skins of a pet | `PugDatabase.GetBuffer<PetSkinPoolBuffer>(id)`, one address per skin, baked from the `skins` of the pet's `PetDataBlock` (`Pug.ECS.Conversion:PetConverter:Convert:28-40`); `PetCD.maxSkins` and `Manager.ui.petInfosTable` are gone, the `PetInfosTable` resource still ships, but its talent and skin lists are marked obsolete |
| Rendering | Gradient recolours of the base `ObjectInfo.icon` (`_GradientMap` from the `GradientMapDataBlock` at the skin's address, the pool's first skin when the stored one is not in the pool, `Pug.Other:UIManager:ApplyAnyIconGradientMap:5-20`, plus the `USE_GRADIENT_MAP` keyword on the `Amplify/UISpriteColorReplace` shader), not separate sprites; `GradientMapDataBlock` lives in `PugSprite.dll` (`PugSprite:GradientMapDataBlock:1`, global namespace) — only its base `ScriptableDataBlock` is in `ScriptableData.dll` (`ScriptableData:ScriptableDataBlock:1`) |
| Stacking | Pets are non-stackable, one per slot |

**A skin's address is its gradient map's address**, so for the game's own skins
it is the same for every player and does not shift when the list changes, where
an index was only a position in it. Old saves are converted on load through
`PetSkinIndexToDataBlockMapping`, a resource that lists the addresses in the old
index order and is marked as never to be changed
(`Pug.ECS.Authoring:PetSkinIndexToDataBlockMapping:pets:1`): a world below version
15 by `Pug.Other:ConvertPetSkinIndexesToAddressesSystem:OnUpdate:4-9`, a character
file by
`Pug.Other:InventoryAuxDataSystemExtensions:MigrateLegacyPetSkinToAddress:7`. A
pet or an index the list does not contain, a modded pet for one, loses its skin
there. A mod that stored indices itself can use the same resource
(item-checklist does; checked on 1.3.1.3 against two characters' collections).

**A missing skin means "not known", not "the first skin", although the game
draws the first one.** Deserialising anything unreadable leaves an empty
`currentSkin` (`Pug.ECS.Components:PetSkinSerializedCD:DeserializeFromJson:7`),
and so does hatching from an empty pool. The case item-checklist ran into is
another one: `TryGetExtraInventoryData` returns `false` on a client, because the
skin data is an entity of its own and can arrive after the item. Code that turns
either into index 0 ticks off a skin nobody owns, so wait instead of guessing.

Reading the skin is sandbox-safe:
`InventoryHandler.TryGetExtraInventoryData<PetSkinCD>(containedObject, out
data)`. It is static and works for inventory and chest alike, since the aux data
is world-global, but it reads the **client** world and so is no use on a dedicated
server. For the currently summoned pet, go `PetOwnerCD.PetEntity` →
`PetCD.inventoryAuxDataIndex` → the same lookup.

**Trap for possession counting: a summoned pet is already in the inventory.**
Its item stays in the pet slot of the player's `ContainedObjectsBuffer` while
the pet is out; the game removes a pet whose slot no longer holds it
(`Pug.Other:HandlePetSpawnAndDespawnJob:Execute(Entity, …):36`). A scan of the
whole buffer therefore finds it (the pet slot has an `InventoryHandler` of its
own, so a scan through another handler may not), and counting the entity behind
`PetOwnerCD.PetEntity` as well makes one pet two. This paragraph said the
opposite until 2026-12-17, and item-checklist had that bug.

A pet's item `Level` is the authored value of its prefab, not the level it has
earned by XP: 7 for most of the 19 pets on 1.3.1.3, 10 to 16 for the rest. Its
`Value` is computed and read 6 for every pet item-checklist probed. (This paragraph
said Level 7 for every pet until 2026-12-29.)

### Critters

Critters are `ObjectType.Critter` (801). Catchable ones become carriable items
with the **same ObjectID** when caught with the Bug Net, and
`SetObjectAsDiscovered` has no critter special case, so caught critters *are*
discovery-tracked exactly like items.

There are **25** obtainable critters:

| Group | ObjectIDs | Note |
|---|---|---|
| Net-catchable critters | 9800-9819 | 20 entries, no gaps |
| Fireflies / glowbugs | 3500-3504 | `YellowFirefly` (`Pug.Base:ObjectID:YellowFirefly:1`, lower-case `f` — vanilla is inconsistent here), `BlueFireFly`, `GreenFireFly`, `RedFireFly`, `PurpleFireFly` (`Pug.Base:ObjectID:PurpleFireFly:1`); carry `FireflyCD` **as well as** `CritterCD` |

`CritterCD` finds all 25, and it is what the bug net tests:
`TryCatchAnyCritters` catches whatever carries it, fireflies included
(`Pug.Other:PlayerDealDamageJob:TryCatchAnyCritters:15`). `FireflyCD` only sets the
fireflies apart. (Until 2026-12-29 this section said that fireflies lack
`CritterCD` and are caught through a path of their own.)
`CritterCatcherCatchableCD` is *automation* catchability: the 20 critters have it
and the fireflies do not, so it is not a predicate for "catchable with a net".

### Pet talents

Pet talents are structurally unlike player talents, which live in `SaveManager`.

- **The budget lives in managed code.** The static class `PetExtensions` (global
  namespace, `Pug.Other.dll`) owns the curve:
  `GetTotalTalentPoints(int xp) = floor(GetLevelFromXP(xp) / 2)` and
  `GetAvailableTalentPoints(xp, ContainedObjectsBuffer) = total -
  GetSpentTalentPoints(buffer)`. With `maxLevel = 10`, vanilla tops out at
  **5 points**. Every caller is managed UI (`PetTalentUIElement.CanPlacePoints`,
  the pet-info `UpdatePointsText`), so it is Harmony-patchable **with no
  BurstDisabler**.
- **Trap: patch `GetTotalTalentPoints`, not only `GetAvailableTalentPoints`, and
  do not count the bonus twice.** The two UI callers use different ones:
  `CanPlacePoints` calls `GetTotalTalentPoints` itself, while the label uses
  `GetAvailableTalentPoints`, which calls the former in turn. Patching only
  `GetAvailableTalentPoints` changes the number shown and not what can be spent.
  Patching only `GetTotalTalentPoints` should reach both, unless the JIT has
  inlined that one-line method into its caller, a known Harmony pitfall. On a
  1.3.1.3 dedicated server (2026-12-29) it had not: a patch on
  `GetTotalTalentPoints` alone changed what `GetAvailableTalentPoints` returned.
  A mod that patches both all the same must not add its bonus to `__result` in
  both: in `GetAvailableTalentPoints` it sets its own total minus
  `PetExtensions.GetSpentTalentPoints(buffer)`.
- **The server does not validate the budget.** `InventoryUtility.
  SetPetTalentPoints` writes `buffer[talentIndex].points = points` directly and
  trusts the client; the only enforcement anywhere is the client-side UI reading
  `PetExtensions`. Verified in game: a server accepted 7 spent points on a
  level-8 pet.
- **The tree is 9 talents, 3 rows of 3.** Each talent costs exactly 1 point
  (binary, `points > 0`). Row `talentIndex / 3` unlocks once `spentPoints >=
  rowIndex`. `PetTalentBuffer` has `InternalBufferCapacity(9)` and is stored in
  the pet's inventory aux data alongside `PetSkinCD`.
- **Level-up feedback is level-driven, not talent-driven.** `PetBase.UpdateLevel`
  fires the "PetLeveledUp" chat line, the `GainTalentEffect` puff and the success
  tone when the local player's active pet gains a level, independent of the
  talent-point formula. Pet damage is `GetDamage(xp, type, petDamageMult)` via
  `GetLevelFromXP` — also independent. The third parameter is new in 1.3.1, so a
  patch or call with the two-parameter signature no longer binds.

## Cooked food is combinatorial

There is no curated dish list. Cooking combines **two** ingredients; the dish
belongs to one of **15 families** — Soup, Cake, Cereal, Cheese, DipSnack,
Fillet, FishBalls, PanCurry, Pudding, Salad, Sandwich, Smoothie, Steak, Sushi,
Wrap — each with a base, a rare and an epic `ObjectID`, and the concrete identity
is packed into the `variation`:

```csharp
// the arguments are the two RAW ingredients, in either order
CookedFoodCD.GetFoodVariation(i1, i2) =
    ((int)GetPrimaryIngredient(i1, i2) << 16) | (int)GetSecondaryIngredient(i1, i2)
```

**Do not do the shift yourself.** Which ingredient becomes primary is decided
inside: golden plants and `StarlightNautilus` win by rule
(`IngredientShouldBePrimary`), everything else by a seeded tiebreak
(`FirstIngredientIsPrimary`). That normalisation is *why* the pair is symmetric
— packing your own two arguments produces the wrong variation for about half of
all pairs. It also decides the dish family and the tier the pot starts at: the
**primary** ingredient's `CookingIngredientCD.turnsIntoFood` picks both. For most
ingredients it names the family's base dish; for the golden plants and
`StarlightNautilus` it names the **rare** one.

The name is generated per pair
(`Pug.Other:PlayerController:GetObjectName:34`): `foodFormat` composes an
adjective (`FoodAdjectives/<secondary>`), a noun (`FoodNouns/<primary>`) and the
dish type (`Items/<family>`), with grammatical gender. Mushroom in both slots
makes a "Mushy Mushroom Soup". The save tracks every tier of a pair separately, as
its own `(ObjectID, variation)`; the in-game cookbook lists one row per pair, at
the tier the pot produces, via `Manager.saves.GetDiscoveredCookedFoods()`, and
shows no total — just the count discovered.

The arithmetic. The figures for 1.2.1.5 were measured in game by item-checklist;
those for 1.3.1.3 are counted from its ingredient prefabs, by a count that also
reproduces the 1.2.1.5 column:

| Quantity | 1.2.1.5 | 1.3.1.3 |
|---|---|---|
| Usable ingredients (two obsolete ones left out) | 77 | 79 |
| of which golden plants and `StarlightNautilus` | 12 | 12 |
| Distinct ingredient pairs — symmetric, `GetFoodVariation(a,b) == GetFoodVariation(b,a)` | 3,003 | 3,160 |
| Pairs without one of those twelve: reach **base and rare** | 2,145 | 2,278 |
| Pairs with one: reach **rare and epic** | 858 | 882 |
| Cooked-food `ObjectID`s (15 families × 3 tiers) | 45 | 45 |
| **Distinct dishes cooking can produce** | **6,006** | **6,320** |

**Every pair reaches exactly two of the three tiers.** A pair with a golden plant
or `StarlightNautilus` comes out of the pot rare, and its bonus roll can only give
rare or epic; its base dish is never cooked. Any other pair comes out as the base
dish, and its roll gives base or rare. (Until 2026-12-29 this section counted base
and rare for every pair, which gave 6,864 on 1.2.1.5 — the golden pairs twice.)

**The epic tier is gated.** A `flag` in
`Pug.Other:InventorySlotUI:IncreaseCookingSkillAndSpawnExtraFoodIfWeShould:32-72`
guards the epic counter (`num5++`) entirely: it requires a Rare-rarity Flower
among the ingredients or any Legendary ingredient. Without it, only base and
rare are reachable — which is why most pairs have an epic `ObjectID`/variation
baked into the database that no cooking roll can ever produce. That same roll
(`ChanceToGainExtraCookedFood` → `ChanceForExtraCookedFoodToBeRare`,
`Pug.Other:InventorySlotUI:IncreaseCookingSkillAndSpawnExtraFoodIfWeShould:28-29`)
shifts by one tier when `flag` is set: a roll that would otherwise add base
instead adds rare, and one that would otherwise add rare instead adds epic. The
gate exists twice — `InventoryUtility` has a method of the same name with the same
logic for a finished dish that a cookbook recipe replaces — so a mod that changes
the odds has to change both.

The wiki's 5,550 dishes fit the same two-tier rule for 74 ingredients (2,775
pairs × 2). This chapter called that figure self-contradicting until 2026-12-29;
it is an older count, not a wrong one.

Cooked food still dominates any exhaustive item catalogue: a bake enumerates every
baked `ObjectID`/variation row, three per pair, so the cooked block in a
catalogue is half as large again as what a player can cook. The exact ratio
against the rest of the database moves with the game version and needs its own
fresh count; what has not changed is that the block is large enough that any UI
rendering it needs viewport virtualisation, because naive per-item `GameObject`s
choke on it.
