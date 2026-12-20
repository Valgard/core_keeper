# Save file formats

A Core Keeper client writes worlds, characters and explored maps to disk in three
different formats, and they are not equally approachable. This chapter covers
what each file actually is, what you can realistically read out of it, and the
traps that make a naive reading wrong. You need it whenever a question is about
*world state* — where objects stand, what a world contains, whether a given save
copy is still the one that matters — because that question is answered by
data, not by reasoning about the code: the save, or for a world your own game
process hosts, the running game.

"The twelve files" below are world files of this machine, read on 2026-12-20: the
three current ones, last saved by 1.3.1.3, and the nine in its October 2026 backup.

## Where the saves live

On the client, everything sits under one save root:

```text
…/LocalLow/Pugstorm/Core Keeper/<platform>/<user-id>/
```

`<platform>/<user-id>` is e.g. `Steam/<numeric id>`; the Steam beta branch named
`experimental` inserts an `experimental/` segment before it. The dedicated server has no
`<platform>/<user-id>` part: its root is the `-datapath` argument, or
`persistentDataPath/DedicatedServer` without one
(`DedicatedServer/Pug.Other:StandaloneFilesystem:StandaloneFilesystem(string, PlatformInterface):3-11`).
This is the same root under which the loader hands every mod one shared `mods/`
directory; a subdirectory per mod inside it is convention, not something the
loader creates or confines a mod to — see [the sandbox](sandbox.md) for the API that reads and
writes there.

| Path below the save root | Holds | Written by |
|---|---|---|
| `worlds/<n>.world.gzip` | one world — Brotli-compressed DOTS entity dump | whoever hosts it, client or dedicated server |
| `worldinfos/<slot>.worldinfo` | plain JSON metadata for that world slot (as current builds write it — see below) | client |
| `saves/<slot>.json` | one **character** | client |
| `maps/<character-slot>/<server-index>.mapparts.gzip` | that character's explored map of one server they visited | client |
| `servermaps/<n>.mapparts.gzip` | the world's shared map, which map sharing goes through — same format as `maps/` | whoever hosts |
| `worldgenparams/<n>.json` | the world-generation parameters, only for worlds of type `FullRelease` | client |
| `mods/` | every mod's persisted files, by convention one `<ModName>/` each | both |

The files beside these (`prefs.json`, `Admins.json`, `PlayerBans.json`) are settings.
`ServerConfig.json` is too, but for a dedicated server it also holds the world's name,
seed, mode and slot, which on a client are in `worldinfo`.

**A dedicated server writes neither characters nor `worldinfo`**: its versions of
both methods only log an error
(`DedicatedServer/Pug.Other:SaveManager:WriteCharacter(int):3`,
`DedicatedServer/Pug.Other:SaveManager:WriteWorldInfo(int):3`). Whatever this
chapter says about those two files applies to a client's save root.

**Characters are in `saves/`, worlds are in `worlds/`.** The directory names
invite exactly the wrong guess, and the two use independent slot numbering.

## The world file

### It is Brotli, despite the `.gzip` extension

`WorldDeserializer.DecompressSerializedWorld` sniffs both containers —
`TryGetGzipCompressedSize` first, then `TryGetBrotliCompressedSize`. Saving a
world writes Brotli (`Pug.Other:SerializeJob:Execute:14`), and all twelve files
measured are Brotli. What still needs the gzip branch is **unverified**: nothing
in 1.3.1.3 was found that leaves a gzip world behind. In Python, one call over
the whole file works:

```python
import brotli

raw = brotli.decompress(open(path, "rb").read())  # e.g. 1.5 MB → 23 MB
```

Feeding it to `gzip` fails, which reads as a corrupt save and is not.

### Decompressed, it is a DOTS `EntityBinaryFile`

| Offset | Content |
|---|---|
| 0 | magic `DOTSBIN!` |
| 8 | `int version` |

| Version at offset 8 | Meaning |
|---|---|
| 77 | current |
| 76 | older post-DOTS-1.1 layout |
| below 76 | gets patched on load |
| above 77 | not readable — ends as `SaveFileCorrupt` |

One older format predates that header: a file whose first `int`, at offset 0,
is 57 is recognised before any magic check and patched too
(`Pug.ECS.Serialization:WorldDeserializer:ShouldPatch:9-12`).

Patching is done by a separate Windows program in the game's `StreamingAssets/Patcher`
folder, not by the game itself
(`WorldPatcher:PatchWorldWithPatchApplicationSystem:StartPatchingProcess:6`). If it does
not start or fails, the world does not load.

From there it is a full ECS world dump: archetype tables, 16 KB chunks, entity
remapping — and a table of the 64-bit `StableTypeHash` of every component type
the archetypes use, which the next section turns on.

### The file carries type hashes, not type names

This is the fact that decides how a given question can be answered from the
world file, so it is worth stating before you start.

**Component types appear as 64-bit stable type hashes, never by name.**
`WriteArchetypesNode` writes the `StableTypeHash` of every component type into a
table of the file's own, and each archetype refers to its types by position in
that table (`Unity.Entities:SerializeUtility:WriteArchetypesNode`). So which type
an archetype holds is recorded in the file itself; what the file does not tell
you is which type a hash *is*.

**The decompile does tell you, in two ways:**

- **Most are pinned**, nearly all by Pugstorm, with
  `[TypeManager.OverrideTypeHash(…)]`, so the number stands in the source —
  `NameSerializedCD` carries one (`Pug.ECS.Components:NameSerializedCD:4`). In
  the largest world measured, 46 of 60 types are pinned.
- **An unpinned type's hash follows from its definition.** It is an FNV-1a hash
  over namespace, name, assembly and, recursively, the fields
  (`Unity.Entities:TypeHash:HashType:7`), so it can be recomputed from the decompile
  and changes only when the type does. Doing that identified all of the remaining 14.

**The file also has a section meant for names, and it says `null` for every type.**
The game serialises with Unity's default settings, which write a debug section
pairing each hash with its type name
(`Unity.Entities:SerializeUtility:WriteTypeNames`). In the shipped build
`GetTypeName` ignores the type it is asked about and returns the first entry of
the name table (`Unity.Entities:TypeManager:GetTypeName:3`), which belongs to the
placeholder registered before every real type under the name `null`
(`Unity.Entities:TypeManager:RegisterSpecialComponents:4`). In all twelve files every
hash is paired with exactly that string. So a search for a type name finds nothing
whatever the world holds, and its zero hits prove nothing about the content. (Until
2026-12-20 this section said the names came out empty and left the reason open.)

### Walking the chunks: what a parser needs

Everything below is read from the 1.3.1.3 code and was run against the twelve files.
This repository's `utils/world_file.py` does it for objects and their positions; it does
not read long buffers.

| Step | Where |
|---|---|
| Find the nodes | the header holds the node section's offset (`int64` at 104) and size (`int32` at 112); each node starts with a 72-byte `NodeHeader` carrying its id, its child count and the absolute offset and size of its data (`Unity.Entities:DotsSerialization`). The ids are the constants in `SerializeUtility`, stored with the two hex digits of every byte swapped |
| Read the archetypes | the archetypes node: the type-hash table, then per archetype an entity count and its type indices (`Unity.Entities:SerializeUtility:WriteArchetypes:8`) |
| Walk the chunks | 16,384 bytes each, archetype index at 0, entity count at 16, component data from 64 |
| Read long buffers | a dynamic buffer longer than its inline capacity lives in the buffer-data node, per chunk as (offset of its header, counted from byte 64 of the chunk; allocated size in bytes; data). The size is the capacity — the number of elements in use is in the header |

**The offsets inside a chunk are not in the file.** The archetype table gives
types and counts only; the layout is computed at load
(`Unity.Entities:EntityComponentStore:CreateArchetype:196`) and has to be
recomputed the same way: the entity array first, then one array per component,
sorted by the type's flags and within equal flags by ascending memory order
(`Unity.Entities:EntityComponentStore:CreateArchetype:174`). For the saved types
the flags put plain components before buffers; a type with an entity reference
would come before both. The memory order is the
`[TypeManager.ForcedMemoryOrdering(…)]` value or, without one, the type hash. A
buffer counts with its 16-byte header and its inline capacity, by default 128
bytes divided by the element size. Every array is padded to 64 bytes. The
capacity is the largest entity count whose arrays fit in 16,320 bytes, and never
more than 128 (`Unity.Entities:EntityComponentStore:CreateArchetype:158`).

**The component sizes come from the decompile, alignment included.**
`MapMarkerCustomDataSerializedCD` is a 16-byte address and an `int`, and takes
24 bytes rather than 20, because the address is built on two `long`s. A wrong
size usually shows: the arrays behind it decode to nonsense, and where it
changes the capacity, the ones before it do too. The file holds a check of its
own: on save the game zeroes everything behind the last entity of every array
(`Unity.Entities:SerializeUtility:WriteChunks:34`), so anything else found there
means that an array does not lie where you computed it. In the twelve files that
space is empty in every chunk that holds objects. The object id is a second
check — with the right layout not one of the 162,674 object records in the
largest world had an `ObjectID` outside the game's enum, and in the older copies
the only ones outside it were in the range of modded items.

### What a string pass finds

**Plain strings need none of that, and a `strings` pass is worth one minute before
anything else.** A 36 MB world here yields 259 readable runs of eight characters or
more, in three groups:

| Group | Source | Examples |
|---|---|---|
| ~210 scene and dungeon names | `CustomSceneSerializedCD`, and `DungeonNameSerializedCD`, which carries its position beside it | `AbandonedCampScene`, `CavelingCampfire`, `SeedVault1`, `AmberBoulderScene` |
| the player's own labels | `NameSerializedCD` for animals and 1.3 map markers, `DescriptionSerializedBuffer` for chests and text signs; a mod can give it to other objects | whatever they wrote |
| the world-generation parameters | plain JSON, ~6 KB, only in a world of type `FullRelease` | `{"globalSeed":…,"worldScale":…,"biomeChaos":…}` — identical to `worldgenparams/<n>.json` |

So "which named structures does this world contain?" and "what did the player
label things?" are `grep` questions, answerable in seconds without any registry —
as long as you lower the length limit for the second one, since a label like
"Iron" falls below eight characters, and a non-ASCII letter splits a run in two.

What a string pass cannot give you is the **pairing** — which label belongs to
which entity, at which position, carrying which components. For that you need the
chunk walker above, or, for one record type you already know, the shortcut of the
marker walk below: a fixed distance from the record to its position.

**Trap: a byte-pattern search will produce convincing false positives.** Looking
for a plausible struct layout — say three little-endian `int32`s whose values
fall inside two enums — finds matches, and they even cluster the way real chunk
arrays would. Dumping the surrounding bytes is what settles it: a run of small
integers with no consistent stride is an index or tile array, not a component
array. Test any such hit by its context before believing it. That does not make the
approach useless — the marker walk below is exactly such a scan — but it does
mean a match is a hypothesis until something outside the file confirms it.

**One false positive is guaranteed.** Saving renumbers every entity from 0
upwards and gives each the version 1
(`Unity.Entities:SerializeUtility:GenerateRemapInfo:17`), and every chunk starts
with its entities. So every number *N* below the world's entity count stands in
the file once as an entity, followed by 1 and, as a rule, by *N* + 1 — which a
scan takes for an object with `ObjectID` *N* and amount 1. If that entity is the
last one in its chunk, something else follows — in a chunk that is not full,
zeros — and then the twelve bytes are indistinguishable from a real record with
variation 0.

### Worked example: reading map markers out of the file

Of everything in a world file, markers are among the easiest things for a
byte-level scan to reach: a marker is not a separate save format, it is an
ordinary world entity, there are few of them, and the record is small enough to
find without a chunk walker. That earns the marker walk below its place as a
worked example; it is not a claim that the file is the route to take — this
section closes by naming the running game instead.

**There is no marker file.** No `.mapmarkers`, and markers are *not* in
`mapparts` — those are fog-of-war pixels.

**Most marker kinds are in no file at all.** Whether a marker is saved is decided on
its prefab: 28 of the 38 marker prefabs in the 1.3.1.3 extraction carry
`DontSerializeAuthoring`, which bakes `DontSerializeCD`
(`Pug.ECS.Conversion:DontSerializeConverter:Convert:3`), and the query that collects
the entities for a save leaves out everything with that component
(`Pug.Other:SerializeWorldRunSystem:__AssignQueries:9`). Those 28 are all
the boss, portal, waypoint, titan-shrine and core-attention markers. What remains is
the player's own marker and the nine echo-map markers, and the twelve files hold no
other kind. (Until 2026-12-20 this paragraph argued from the code that creates a
marker alone. That holds for the player's markers — neither creation path named
below attaches `DontSerializeCD` — and says nothing about the rest.)

**What survives the trip is less than the component you know.** On save,
`ObjectDataCD` is repacked into `ObjectDataSerializedCD` — three `int`s, **12
bytes**: `ObjectID`, `Amount`, `Variation`. The fourth runtime field is dropped,
which is why these records sit at a stride of 12 and not 16, the likelier guess.
`MapMarkerCD` itself is never written; it comes back from the prefab at load,
when `DeserializeComponentsSystem` recreates each object through
`EntityUtility.CreateEntity` — which instantiates the prefab and passes the
stored `Amount` through unchanged. When this section was first written, against
1.2, markers carried **no text** — the type enums were the entire vocabulary.
The 1.2.1.5 decompile agrees: the server's `CreateMapUI` handler creates the
marker from a position and a variation, with amount 1, and sets no name
(1.2.1.5: the `case Command.CreateMapUI` branch of
`PlayerCommand.ServerSystem.OnUpdate` in `Pug.Other`). The 1.3 migration adds an
empty name only where none exists
(`Pug.Other:ConvertOldMapMarkersSystem:OnUpdate:27-30`), which leaves room for
markers that already had one.

**Since 1.3 a player's marker carries two more serialized components**, because
its icon is no longer a slot but a data block ([world and mechanics](world-and-mechanics.md#since-13-a-user-markers-icon-is-a-data-block)):
`MapMarkerCustomDataSerializedCD` — the icon's `DataBlockAddress`, a 16-byte
GUID, and a variant index
(`Pug.ECS.Components:MapMarkerCustomDataSerializedCD:iconAddress:1`,
`Pug.ECS.Components:MapMarkerCustomDataSerializedCD:variantIndex:1`), written from the
runtime `MapMarkerCustomDataCD` (`Pug.Other:SerializeObjectJob:Execute:564`) —
and `NameSerializedCD`, the marker's name as a `FixedString64Bytes`
(`Pug.ECS.Components:NameSerializedCD:Value:1`). So a 1.3 save does hold marker text.
Echo-map markers saved since then carry the name component as well, empty, but not the
icon.

Every marker record has the `ObjectID` `MapMarker = 2402`. The enum also has
`MapMarkerCoreAttention = 2403`, but no marker prefab uses it as its own id: the
core-attention marker is a 2402 at variation 28, and one of the 28 that are never
saved.

**Classify the player's and a mod's markers on the pair `(Amount, Variation)`,
never on `Variation` alone:**

| Amount | Variation | Meaning |
|---|---|---|
| 1 | 0–3 | placed by the player through the vanilla UI, up to 1.2 |
| 1 | 0 | placed by the player through the vanilla UI since 1.3 — the icon is in `MapMarkerCustomDataSerializedCD` |
| 1, or 0 from the migration | 30–37, 44 | automatic, echo-map markers |
| ≥ 6000 | 1 up to 1.2, 0 once migrated | written by a mod, see below |

**Match the automatic ones on `Variation`** and treat `Amount` as confirmation
rather than as the key, because they reach the file in two ways. The scene
spawner places them as part of their dungeon, with the amount the scene data
took from the prefab (`Pug.Other:CustomScenePostConverter:PostConvert:71`,
`PugWorldGen.Dungeons:SpawnObjectsJob:Execute(DungeonAreaCD, …):14`), and all
nine echo-map prefabs have an initial amount of 1. The migration that adds them
to a world below version 10 sets only the object id and the variation
(`Pug.Other:AddEchoMapMarkersToSpawnedDungeons:OnUpdate`), so it leaves amount
0, and it knows 30–37 only. The position can tell that a marker did not come
from the migration, which puts it on the dungeon's own rounded position
(`Pug.Other:AddEchoMapMarkersToSpawnedDungeons:OnUpdate:68`): in the largest
world here three of the markers stand five or six tiles from it. The reverse
does not hold, since the spawner puts others exactly there. Every echo-map
marker in the twelve files carries 1. Variation 44 is the Legendary Scepter's
(`EchoMapLegendaryScepterMarker` in the extraction), which this section listed
as "source not traced" until 2026-12-20.

The snake boss's marker, variation 14, stood in that table too and does not belong
there. It is created while the boss's lowest segment exists and destroyed three
seconds after that is gone (`Pug.Other:UpdateMapMarkerJob:Execute`, nested in
`SnakeBossSystem`), but that is not why no save holds one: its prefab is one of the
28 that are never written.

A marker the 1.3 client places is prespawned with variation 0
(`Pug.Other:MapUI:PlaceMarker:7`) and created by the server with amount 1
(`Pug.Other:ServerSystem_4A171A05_LambdaJob_1_Job:OriginalLambdaBody:11`). That
covers markers the vanilla client creates, not every 1.3 marker: the pre-1.3
path is still in the game, a `CreateMapUI` command
(`Pug.Other:ClientSystem:CreateMapUI:1`) whose server handler asks for a marker
at the variation the caller names, minus 2, and always at amount 1
(`Pug.Other:ServerSystem:OnUpdate:100-107`). Vanilla no longer calls it, but a
mod can — except in a guest-mode world, where the server drops the command from
a player who is not an admin (`Pug.Other:ServerSystem:OnUpdate:41-47`). **It no
longer brings back the old icon slots.** A marker comes into being only where a
prefab has exactly that variation
(`Pug.Other:PugDatabase:GetPrimaryPrefabEntity:10`); otherwise an error is
logged and nothing is created. The player's marker is variation 0 and no prefab
has 1 to 4, so the old slots `Marker2` to `Marker4` yield nothing — read from
the code, not run. Every other variation that does exist is one of the automatic
kinds above. The command cannot set an amount of the mod's choosing either;
changing it afterwards is possible, as shown below.

**World version 13 converts the old slots once.** `ConvertOldMapMarkersSystem`
runs while a world is below version 13, or carries no version record at all
(`Pug.Other:ConvertOldMapMarkersSystem:OnUpdate:4`), and touches only
`MapMarker` records — never `MapMarkerCoreAttention` — with variation 0–3
(`Pug.Other:ConvertOldMapMarkersSystem:OnUpdate:18`): each gets a
`MapMarkerCustomDataSerializedCD` holding the vanilla icon its slot used to show
(`GetDefaultIconForVariation`,
`Pug.Other:ConvertOldMapMarkersSystem:GetDefaultIconForVariation:1`; variation 1
becomes the yellow question mark, icon `7e09f30c-8838-5604-2b46-8c13b0ef771e`
with variant 9), its variation is set to 0
(`Pug.Other:ConvertOldMapMarkersSystem:OnUpdate:26`), and an empty
`NameSerializedCD` is added where none exists
(`Pug.Other:ConvertOldMapMarkersSystem:OnUpdate:29`). **`Amount` is not
touched** — which is what the next paragraph turns on.

An earlier version of the table above also listed an `Amount` of 0 alongside a
fixed variation as a mod's. The value exists in the source of the mod meant,
MapMarkers+, for five of its types — the four placeable markers it backs with
vanilla art, and Ping — but it does not reach the world: the mod hands those
markers to the game's own creation path. In the world measured below, the
recorded scan counts nine player markers at `Amount` 1 besides the mod's 62
(map-markers-enhanced, `docs/manual-tests.md`, "Legacy restoration") — "at
`Amount` 1" is the scan's counting criterion, not a finding, so a marker at any
other amount would not appear in it. That no marker there carries 0 was observed
without a recorded count.

**Third-party mods can repurpose `Amount`.** A marker has no use for an amount,
so the field is free — and at least one marker mod, MapMarkers+, stores its icon
type there as `6000` plus the type's index, keeping `Variation` fixed. Three
consequences follow, and each bites whether or not you care about that mod:

- **A filter like `Amount == 1` as "noise reduction" silently discards every
  marker that carries its type there.** In one real world, scanned before 1.3
  and without a recorded count, 64 of 76 markers were the mod's; read with the
  vanilla rule alone they all decode as one wrong icon type. This was written
  after doing exactly that — the out-of-range values looked like garbage and
  were the payload.
- **A modded marker outlives the mod.** It rides on vanilla's entity, so
  uninstalling leaves it in the world. Up to 1.2 it then renders as whatever
  plain icon its `Variation` names; since 1.3 a marker's icon is its
  `MapMarkerCustomDataSerializedCD`, which the next point supplies.
- **And the 1.3 migration reads that `Variation` too.** MapMarkers+ stored all
  of its own markers in slot `Marker2`, variation 1, so version 13 turned every
  one of them into the same question mark. Measured on one real world (1.3.0.2):
  62 markers, all question marks, all still carrying their original `6016` to
  `6028`. Because `Amount` survives, the original type is still recoverable
  from the save — until something rewrites it.

A mod's own icon table is in its installed sources, and nothing keeps it fixed
between releases — read it rather than hardcoding it.

**A changed `Amount` on an existing marker is saved**, as long as the change is made
in the server world, which is the one a save is written from. `SerializeObjectJob`
rewrites `ObjectDataSerializedCD` from the live `ObjectDataCD` in every chunk
whose `ObjectDataCD` changed since the last save
(`Pug.Other:SerializeObjectJob:Execute:243`, the `Amount` copy at
`Pug.Other:SerializeObjectJob:Execute:253`). Measured on 1.3.0.2: a mod set
`Amount` from `6016`–`6028` to 1 on those 62 markers on a copy of the world, and
a scan of the next save found none left at or above 6000.

**Position comes from a fixed distance, not from a parser** — and the position is
stored under a different type than the one the running entity carries. A live
entity has `LocalTransform` (position, rotation, scale); serialisation reduces it
to **`Translation`, a bare `float3`**, exactly as `ObjectDataCD` is reduced to
`ObjectDataSerializedCD`. The name simply lacks the `Serialized` suffix, which
makes it easy to reach for the runtime type and compute a stride that finds
nothing.

That reduction is also where the arithmetic comes from. A chunk stores one array
per component, slot-parallel, so the distance from a record to its own position is
the capacity times the element sizes of every array from the object array up to
`Translation`, each array padded to 64 bytes. All marker archetypes measured have
the full capacity of 128:

| Archetype | Arrays before `Translation`, in bytes per entity | Distance |
|---|---|---|
| player and echo-map markers of 1.2, and echo-map markers in the two files at world version 12 | object 12 | +1536 |
| player markers since 1.3 | object 12, name 64, icon 24 | **+12800** |
| echo-map markers in the files at world version 14 and 16 | object 12, name 64 | +9728 |

`CustomSceneObjectSerializedCD`, which the echo-map markers also carry, is an empty
tag and adds no array. At +12800 every one of the 551 player-marker records in the
seven files that have any decodes to `y` = 0 and a position inside the world.
**Derive the distance for any other archetype rather than reusing one of these.**
(Until 2026-12-20 the 1.3 value was given here as unknown.)

**Do not expect a player's marker on a whole tile.** The client sends the map
position as it is, and nothing on the way to the file rounds it; in the largest
world 80 of 81 have a fractional x or z, mostly halves and quarters. An older
scan of 1.2 worlds found integers only, which is an observation of those markers
and not a rule.

That makes the whole scan: decompress, walk 4-byte-aligned for the little-endian
ObjectID, read the next two `int`s as amount and variation, take the position at
the distance for that kind of marker.

**Trap: a count can include a marker that is not there.** It is the guaranteed
false positive from above: as soon as a world has more than 2,402 entities,
entity 2402 is in the file too, and when it happens to be the last in a chunk
that is not full it reads as `(2402, 1, 0)`, a 1.3 player marker. One of the
twelve files shows exactly that: the scan reports one player marker, and the
world has none. The position does not give it away: at +12800 it has zeros as
well, which is the world's origin. What stands before it does — `2401, 1`, the
entity before. The next save numbers anew and so usually drops it, but not
always: two saves of one world can share such a false record.

An older observation fits this. Counting player markers in one 1.3.0.2 world
gave 72 after the save in which a mod had restored 62 legacy markers, and 71 — the 9
other player markers plus the 62 — after the save of the next launch. Whether the extra
one was such an entity is **unverified**: that save no longer exists.

**How to know the scan is right, which is the harder half.** A byte pattern that
matches is not a finding — see the false-positive trap above. What settles it is
a *second, independent* source for the same world: look up the map pixel under
each candidate in the `mapparts` PNGs and require that different marker types
land on **different** colours. The first version of that test asked only whether
all markers of one type hit the same colour, which the background rock satisfies
trivially because it is everywhere. A consistency check that the trivial case
also passes measures nothing.

**The practical route is the running game, not the file.** Inside the process
the type registry exists and the entity-to-component mapping is free, so a query
like `WithAll<MapMarkerCD>()` over the server world hands you the component and
its transform together — for a world your own process hosts (singleplayer, a
hosted game, a dedicated server), that beats the scan above. A client joined to
someone else's server has no server world, only the ghosts it was sent. See [reading the live ECS world](harmony-and-ecs.md)
— for anything entity-shaped and loaded, that is the cheaper answer by a wide
margin. Markers are always loaded: `DontUnloadConverter` gives every
`MapMarkerAuthoring` a `DontUnloadCD` (`Pug.Other:DontUnloadConverter:Convert`).
So is anything else with that component. Every other object is an entity there only
while its area is loaded, and even then the game disables most of them away from the players, so the query needs [`IncludeDisabledEntities`](world-and-mechanics.md#includedisabledentities-is-mandatory-for-a-world-scan).
The file is worth parsing for what a running game cannot show you, such as a
world you are not in, an area that is not loaded, or an older copy.

### Unloaded objects look like loaded ones in the file

Every saved object, loaded or not, is one ordinary entity in the file with its
own `ObjectDataSerializedCD` and `Translation`. The game keeps a second world
next to the running one that holds the saved form of every object that is saved
at all, and a save brings it up to date and serialises it. Unloading an area
destroys the live entities and leaves their saved form alone
(`Pug.Other:UnloadChunksTooFarAway:Execute:36`). A component a mod declares as
`IModSerializable` is saved with its object, in `ModRecordSerializedBuffer` and
`ModDataSerializedBuffer` (`Pug.Other:SerializeObjectJob:Execute:217`). None of
the twelve files has either, which does not mean no mod left anything: one that
reuses a vanilla field, as MapMarkers+ does, shows up nowhere but in that field.

The bookkeeping for that — `SerializeWorldDataCD { serializedEntities,
freeRangeList, chunks, freeChunks }` — is a component of the running server
world and is not written. On load it is rebuilt: the entities are grouped by
archetype and by 128-tile segment, which is their position shifted right by 7
(`Pug.Other:SerializeWorldSystem:InitializeSerializeWorld:222`). Objects that
never unload — in vanilla players, bosses, map markers and a list more, see
`DontUnloadConverter` — are put straight into the running world instead. What
the loader looks at for that is the property `dontUnload`, which the converter
sets beside `DontUnloadCD`; a mod that adds only the component keeps its object
from unloading, but not from being sorted into a segment on load. (Until
2026-12-20 this section said that unloaded objects sit in the file as a recycled
entity pool rather than as entities of their own. That pool exists in memory
only.)

**Merging two save files at the binary level is practically ruled out.** You
would have to keep archetype layouts, chunk occupancy, buffer data *and* entity
IDs mutually consistent. A mistake that makes the reader throw yields
`DeserializationStates.SaveFileCorrupt` — every exception during deserialisation
ends there
(`Pug.ECS.Serialization:WorldDeserializer:DeserializeWorld(World, …):31`). One
that stays structurally valid loads as finished. What still runs after that
looks at versions and mods: a world version above the game's own refuses the
load (`Pug.Other:SerializeWorldSystem:FinalizeSerializeWorld:14`), as does newer
data of an installed mod, and modded objects that no longer exist are removed
with a warning. Nothing there notices a wrong or missing vanilla object. A
**read-only** parser is a different matter, and [a manageable one](#walking-the-chunks-what-a-parser-needs).

### Cheap measurement, without a parser

When you only need a signal — "did this world lose ore boulders between these
two copies?" — you can count 4-byte-aligned `<i` packed ObjectIDs in the
decompressed blob.

**For object types that only ever stand in the world, that count errs upwards, by about
one per type.** That is little for a common type and a lot for a rare one: 1 against 2
for `AmberBoulder`. Checked against the parser on the twelve files, for all twelve
boulder types together:

| File | Boulders in the file | Found by the scan |
|---|---|---|
| largest world, 162,674 objects | 215 | 229 |
| a smaller one, 43,674 objects | 98 | 110 |
| a new world, 3 objects | 0 | 0 |

The surplus is the guaranteed entity hit plus now and then an unrelated integer
of the same value. (Until 2026-12-20 this section called the count an undercount
that finds about 150 of a world's "thousands" of boulders, and left open where
the rest was. The thousands had never been counted: none of the twelve files
holds more than 215.)

An item is a different case: its id also appears in every inventory, loot list and
kill record that holds it, so a bare count says how often the number occurs, not how
many objects stand in the world.

For a comparison between copies, **selectivity is still the better argument than the
number**: include control object types that the suspected mechanism cannot touch. If
the counts move only downward and only for the types under suspicion, while controls
such as `AmberBoulder` (ObjectID 5606) and `CrystalMeteorBoulder` (5879) stay flat
across the same copies, the signal is real.

### Worked example: reading a player's inventory out of the file

A player's inventory sits in the world file as a run of the same 12-byte
records, one per slot in the order of the character file, empty slots included as
`ObjectID` 0. It is the `ContainedObjectsSerializedBuffer` of the player's entity, and
at 350 slots it lies in the buffer-data node rather than in the chunk.

With the chunk walker you go there directly: the player is the entity whose
`PlayerSerializedCD` holds the `characterGuid` of `saves/<slot>.json`, as the same 16
bytes in the same order. Without it, a byte scan has nothing to recognise the start
of the run by, so anchor it on a pair you already know: read `inventory` and
`inventoryObjectNames` out of that character's `saves/<slot>.json`, pack one
distinctive `(ObjectID, Amount)` as two little-endian `int`s, and search the
decompressed blob for it. Take a slot with a large, odd amount: of 23 slots with an
amount above 1 in one inventory, 17 pairs occurred exactly once in the 36 MB file and
6 twice. For a tool the amount is its durability, so it changes with use.

**Then verify the anchor before reading anything off it**, by stepping forward
in strides of 12 and comparing slot by slot against the character file. **Count
only slots that are not empty.** Most of an inventory is empty, and empty equals
empty: two *different* characters agreed on 304 of 350 slots here, none of them
holding anything. The right one agreed on all 350, 46 of them filled. Dozens of
matching filled slots in a row rule out the false positive the section above
warns about; a single match does not. A known pair makes the search
self-checking, which is what makes this approach sound without a parser. The
stride is the trap: 16 is the likelier guess and produces data that looks almost
right, with every fourth field sliding into the next record.

**The offset is a property of one file, not of the format.** Anything saved before it
can move it, so re-derive it per file and never carry a number over.

**Compare holdings, never positions.** Slot *k* in the world and slot *k* in
the character file need not hold the same thing: a player rearranges items, and
a row of equipment pouches shifted down by one slot reads as eight
simultaneous losses in a slot-by-slot diff while nothing is missing at all.
Reduce both sides to a `name → total` tally and diff that instead. The slot
view answers "what changed where", which is a different question and rarely the
one being asked — measured here on a real pair of saves, where a slot diff
reported sixteen changes and the tally eight, and the eight turned out to be a
player tidying up rather than any defect at all.

**A difference between the two is not by itself a loss.** The world file holds
what that world knows about the character, and a player whose last session was
this same world loads the inventory from there rather than from the character
file ([the skip](database-and-baking.md#where-a-modded-items-objectid-comes-from)).
Which of the two counts can be read off the files: the world's copy does when
`lastActiveSession` in the character file equals the `PlayerLastSessionSerializedCD`
of that player in the world. The two drift apart whenever the character has been
anywhere else since, which makes a plain diff between them a statement about two
points in time, not about anything going missing.

## The map file

`maps/<character-slot>/<server-index>.mapparts.gzip` is the friendly one, and it is
object-aware.

### gzip → JSON → PNG tiles

It is **real gzip** (`1f8b` magic). Inside is JSON:

```json
{"mapParts": {"keys":   [{"x": 0, "y": 0}],
              "values": [{"png": [ … ], "timestampPng": [ … ]}]}}
```

`keys`/`values` are a serialized `SerializableDictionary<Vector2Int,
MapPartSerialized>`. `png` is a byte array of a **256×256 RGBA PNG**, one per
map tile, written with `Texture2D.EncodeToPNG` and read back with `LoadImage`.
`timestampPng` is a second PNG of the same size holding, per pixel, when that
pixel last **changed its colour**: a pixel redrawn in the colour it already has
keeps its old stamp (`Pug.Other:UpdateMapPartJob:SetColorAtPosInternal:6`). Map
sharing compares it to decide which copy of a pixel is newer
(`MapUI.TimestampIsNewer`). What it tells you differs by what the pixel shows:

- **Ground** keeps the stamp of its first drawing however often you walk over it, so it
  does not say when the place was last seen.
- **An object** is stamped anew each time it is drawn in the light, because the ground
  is painted over its pixels first and the object after it
  (`Pug.Other:UpdateMapPartJob:Execute`). Its stamp says roughly when it was last seen.
  On one character's map 73 of 75 ore boulders carry a later stamp than all the ground
  around them, by 13 days in the median, and the other 2 the same.

The value is Unix time in seconds divided by four, with the highest byte in red
and the lowest in alpha (`Pug.Other:MapUI:CurrentMapTimestampColor:5`).

Its elements come back plain 0–255 — every array starts `137, 80, 78, 71`, the
PNG magic, with 137 stored positive — so `bytes(arr)` works directly. Masking
each element with `& 0xFF` costs nothing and guards against a JSON reader that
hands you signed values, but a decode failure here is not caused by sign: the
field is a plain `byte[]` on `MapPartSerialized`.

### Objects are pixels in their own map colour

Every object whose data has `appearInMapUI: 1` and is not currently hidden is
drawn into the tile in its own `mapColor` from the prefab, as far as it lies
within the reveal distance, by default 7 tiles, of the player whose map it is.
That makes objects findable **pixel-exact by colour** — and note the map is the
*only* place that colour appears: the world save does not store it.

**A colour is not always one object.** In the 1.3.1.3 extraction the 72
`ObjectID`s that appear on the map share 39 colours, and 19 of those belong to
more than one. The ore boulders differ from each other, but six of them —
Copper, Tin, Iron, Gold, Scarlet and Octarine — have the colour of the same
metal's ore in a wall, and Galaxite shares its own with two destructibles of the
Passage. `AmberBoulder` and `CrystalMeteorBoulder` do not appear on the map at
all.

An object is drawn over the tiles it occupies, so an ore boulder — 2×2 and square —
comes out as a clean 2×2 cluster, and connected-component clustering per colour
recovers individual boulders as long as they do not touch: two adjacent
boulders of one colour merge into one component, and a later-drawn object
overwrites the pixels it shares with an earlier one.

**Do not turn the cluster shape into a decode check.** The drawing loop
(`UpdateAppearanceInMapUI`) uses the *direction-adjusted* size — the corner
offset is passed through unchanged, not the raw ones:
`EntityUtility.GetPrefabSize` returns `prefabTileSize` verbatim only for an
object without a `DirectionCD`, and otherwise routes it through
`DirectionCD.GetPrefabTileSize`, which **transposes** it when `abs(direction.x)
> 0.5`. A square prefab is unaffected — which is why the boulder example holds —
but a 3×1 prefab is drawn 3×1 or 1×3 depending on how it was placed, so an
unexpected cluster shape says nothing about your decode.

### Tile index and in-tile position

Both formulas come from `MapUI`, componentwise:

| Function | Formula |
|---|---|
| `WorldPositionToMapPartIndex(worldPos)` | `floor((worldPos + 0.5) / 256)` |
| `WorldPositionToMapPartPosition(worldPos)` | `((worldPos % 256) + 256) % 256` |

`worldPos.y` in those functions is the world **z**, not height — CK's ground
plane is XZ. The index formula is the practical form: the code truncates after
shifting negative values by −256 (`Pug.Other:MapUI:WorldPositionToMapPartIndex`),
which equals the `floor` above for every whole-tile position and differs only
where `worldPos + 0.5` is an exact negative multiple of 256.

### Trap: PNG rows are mirrored against the Unity texture

`WorldPositionToMapPartPosition` returns a *texture* coordinate, with y = 0 at
the bottom. `EncodeToPNG` writes rows so the image displays upright, and an
image library reads row 0 as the top. So going from a pixel back to a world
coordinate:

```python
z = key["y"] * 256 + (255 - png_row)
x = key["x"] * 256 + png_col
```

Measured 2026-12-20 by laying one character's map over the world file of the same
world: with the flip, the pixel under every one of the 75 ore boulders on explored
ground has that boulder's `mapColor`, and the three pixels right of and above it as
well — a boulder's position is its lower left tile. Without the flip the colours under
one boulder type are a mixture of ground colours. The same overlay is the quickest
check for any other conversion you write.

### Trap: the map is a fog-of-war snapshot, not live state

A map tile is drawn from live objects only near the player whose map it is, by
default within 7 tiles, and the ground only where it is lit; another player
standing somewhere does not update yours in vanilla. The game's own command
`ui.toggleLargerMapReveal` raises the distance to 12 and drops the light
condition, and a mod can change both. The other way it changes is map sharing,
which goes through the world's own map in `servermaps/`: pixels with a newer
timestamp are merged into that one (`ShareMapServerSystem`) and from there into
a character's map (`ShareMapClientSystem`). Without either, an object destroyed
far away leaves its pixel behind indefinitely.

So a map pixel records **where something once was, not where it is** — and for
an object the `timestampPng` entry records roughly when it was last seen there.
Which cuts both ways:

- For recovery work this staleness is the feature — the map still shows where
  objects stood before they were removed.
- For counting losses it is disastrous. A diff of two maps undercounts badly:
  in one case it surfaced 2 losses where roughly 19 had occurred.

If you need current state rather than remembered state, read the live ECS world
instead, for whatever is loaded there — see [Harmony and ECS](harmony-and-ecs.md) —
or the world file.

## Telling save copies apart — GUID, never slot number

`worldinfos/<slot>.worldinfo` is plain JSON, 1.6 to 3.3 KB in the twelve measured, no
compression, as current builds write it. Old builds encrypted it, and the character
files too; such a copy carries an extra `.enc` suffix, and the game decrypts it at
startup (`usedToHaveEncryption`). Among its fields:

| Field | Meaning |
|---|---|
| `name` | display name of the world |
| `guid` | the world's identity |
| `seed` | generation seed |
| `bossesKilled` | progression |
| `activatedCrystals` | progression |
| `creationDate` | when it was created |

**Before you discard any save copy, compare `guid`.** The slot number is only a
filename: the same slot holds different worlds over time, and a backup labelled
"Slot 1" may be a *different* world than today's Slot 1 rather than an older
version of it. `guid` settles which world a copy descends from — `seed` does
not, since any number of worlds can be created from one: the three worlds saved
here now share a seed and have three GUIDs. `bossesKilled` and
`activatedCrystals` then tell you how far behind a same-GUID copy is. That last
step assumes one copy is an ancestor of the other: a copied world keeps its
`guid`, so two copies played on independently share it while their contents
diverge.

**The world file has its own copy, and that one is the original.** `worldinfo` takes
`guid` and `seed` from the world each time it is saved
(`Pug.Other:SaveManager:UpdateWorldInfo:3`), so a `worldinfo` lying beside the wrong
world file misnames it. And a world that only a dedicated server ever saved has no
`worldinfo` at all. In the file it is the 16 bytes of `ServerGuidCD`, **with the two
hex digits of every byte swapped**: `c9ade5c5…` in the JSON is `9c da 5e 5c …` on
disk. Searched for in that form, the GUID occurred exactly once in each of the twelve
files, and never in the plain form. (A `characterGuid` is not swapped.)

Getting this wrong loses worlds. Two backups that looked like one
undifferentiated pile of debug leftovers turned out to be a *different* world
(other GUID and seed — i.e. the last copy of it in existence) and a same-GUID
snapshot two bosses behind the live world.

### Which character played which world

`saves/<slot>.json` carries a `servers` list of `serverGuid`s plus a
`serverConnectCount`. Match a `serverGuid` against a `worldinfo` `guid` to see
which of the worlds on this machine a character has been in. A world on another
machine matches none. Of dedicated servers the client keeps the last ones with
their names in `prefs.json`, ten joined by IP and ten joined otherwise; a world
another player hosted is not remembered there.

**Trap:** a purely local, never-hosted world also appears in that list.
The entry proves the character played that world — it does **not** prove that
anybody else could connect. A local game runs its own server world in the same
process (`ECSManager.StartEcs` creates a `ServerWorld` beside the client world
whenever a world is loaded and the play type is not client-only), and the
character's entry is made from that server world's connect answer, the same way
as for a remote server (`Manager.networking.serverGuid = answer.serverGuid`).

## Validate against the save, don't infer

Standing rule for anything about world state: **check a real savegame before
asserting it or building a fix on it.** Inference about world layout is
unreliable and the data is usually reachable in minutes.

The failure mode is confident geometry. Asserting that a set of objects "lies
within the base's anchor radius" felt safe and was wrong twice; parsing the
mod's own ledger (see below) put them 337–693 tiles out, anchored by remote
world structures (abandoned-camp campfires, a mechanical vault's seed extractor)
rather than by the base at all.

Practical order of attack:

1. **Read whatever is already plain text** — `worldinfo`, `saves/<slot>.json`,
   any mod ledger. No decompression needed.
2. **Read the map file** for positions and clusters, remembering it is a
   snapshot.
3. **Then the world file** — a scan for a count or for the few records it can reach,
   such as the markers above, and the chunk walker for anything that needs an object
   and its position together.
4. Cross-check a structural hypothesis *before* coding it. "A base is anchored
   by a workbench" was only adopted after confirming in the save that every
   workbench sat at the base and none in any remote cluster.

Decode ObjectIDs you do not recognise from the game's `ObjectID` enum in the
decompile — a single-file bounded grep, see [Reverse engineering](reverse-engineering.md).
An id of 32768 or more belongs to a mod and is not in the enum. Unless the mod fixes
its ids, the number was handed out by a counter and means a different item in another
process ([where the ID comes from](database-and-baking.md#where-a-modded-items-objectid-comes-from)).

### Reading a mod's own ledger

When a mod persists its own scan results, that file is often the fastest ground
truth available — it already holds the mod's *interpretation* of the world, so
it answers "what does the mod actually count, and where?" directly.

The one the examples in this chapter come from — Item Checklist's possession
ledger, `mods/ItemChecklist/possession-<character guid>.txt` — is plain ASCII. Two
header lines, then one line per tile that holds something:

```text
#icl-ledger-v4
#n=<number of tiles>
x,z|id:count,id:count,…|key:count,…|id:count,…
```

The three lists are what is stored there, counts per variant under a packed key
(skins of stored pets, paint colours of placed objects, colours of living
cattle), and what stands there as a placed object; any of them can be empty.
(The third list came with version 4 of the format; a tile the mod has not seen since
then is still written with two. The line shown here until 2026-12-20 was older still.)

Parsing one gives you positions, cluster membership and which IDs cluster
together — enough to check distance to the Core, spot that a "base" scan is
really picking up a remote structure, or confirm which objects a rule fires on.
The file belongs to a character, not to a world: one who plays two worlds has both in
the same ledger, with nothing in a line saying which.
How a mod writes such a file in the first place belongs to [Storing configuration and state](persistence.md).
