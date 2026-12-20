# PugDatabase and bake-time data

Core Keeper's object catalog — every item, placeable, creature and recipe — is
authored in the Unity project as `ObjectInfo` data and *baked* into immutable
ECS blobs at world-conversion time. This chapter covers how to read that catalog
at runtime (`PugDatabase`), how to change a vanilla object's baked values before
they freeze, how a new item becomes craftable at a vanilla station or drops from
a vanilla loot table, and the data conventions around it: naming objects in the
enums, variations and paint, item level and sell value, display names for
foreign-mod items, and the fileIDs that let a mod's prefab YAML reference game
components and sprites.

## Changing a vanilla object's baked data

**The authoring converters run once at boot, and again for every ECS world a
session creates.** At startup `ECSManager.Init` enqueues the server authoring
prefab (`Pug.Other:ECSManager:Init:24`) and converts it immediately; its
`PugDatabase` child enqueues the prefab of every `EntityAuthoringDataBlock`
(`Pug.Other:PugDatabaseConverter:Convert:15`). Then `StartEcs` converts again
for each world it creates — the server world, the client world, or both on a
host — and `ECSManager.ConvertAuthoringData` picks the server or the client
authoring prefab for it (`Pug.Other:ECSManager:ConvertAuthoringData:22`). The
shipped managers point both fields at the same `MainAuthoringData` prefab
(`ServerGlobalObjects.prefab` and `Global Objects (Main Manager).prefab` in the
1.3.1.3 assets), so every conversion walks the same database. Through 1.2 the
startup conversion enqueued `pugDatabase.prefabList` instead, which 1.3.1.3 no
longer has. `PugDatabasePostConverter` — the hook this chapter recommends below — is
registered into that same pipeline, and its post-converters run only after the
converters have. What is actually immutable is the *result*: once a conversion
builds it, the values you want to change (recipe ingredient amounts, craft
time, sell value) live in a `BlobArray`, and each conversion rebuilds that
blob fresh from the authoring `ObjectInfo` objects.

Two supported hooks reach converted entities: the SDK's
`API.Authoring.OnObjectTypeAdded`, which `ModPostConverter` raises for every
converted object once the conversion queue has finished, handing over the entity
and its authoring object (`Pug.Other:ModPostConverter:PostConvert:6`), and
CoreLib's `[EntityModification]` attribute, which dispatches through it. Both are
the right level for adding or replacing a component on the entity, and the wrong
one for authoring values: every converter of that conversion has already run by
the time the event fires, so an authoring value a converter reads — a station's
craftable list, for one — reaches the next conversion at the earliest.
CoreLib's `[PrefabModification]` is not a third route to the same place: it
edits graphical prefabs from a prefix on `MemoryManager.Init`, outside the
conversion, and in CoreLib 5.0.0 and 5.0.1 no such handler runs, for two
independent reasons (`EntityModule.cs`, `ApplyPrefabModifications`, read in both
modfiles): the dispatch looks for `EntityMonoBehaviourData` on the prefab, while
the attribute only accepts a type derived from `EntityMonoBehaviour`, which is
unrelated to it, so no handler can match; and it returns early exactly when one
does.

> **The example below is 1.2 code.** 1.3 removed `DatabaseConversionUtility`
> and `ObjectInfo.prefabInfos`, so it no longer compiles: the loader reports
> `CompileFailed` with `CS0103: The name 'DatabaseConversionUtility' does not
> exist`. `PostConvert` itself now reads the prefabs from
> `ScriptableData.GetDataBlocks<EntityAuthoringDataBlock>()` (`Pug.Other:PugDatabasePostConverter:PostConvert:10`),
> so that is the list a 1.3 prefix walks. Three released mods in this workspace
> carry such a prefix — `rebalance-key-crafting`, `auto-rail-bridges` and
> `complete-tools` (`VanillaTweaks`); auto-rail-bridges' edit was seen taking
> effect on 1.3.0.2 in a host session, complete-tools' on 1.3.0.6. All three edit
> vanilla prefabs, which is the case the next paragraph's scope allows. The
> runtime station lookup further down has both forms.

For those — recipe ingredient amounts, craft time, sell value — the last point
before they are copied is `PugDatabasePostConverter.PostConvert(GameObject
authoring)` — the method that walks the authoring prefab list and copies each
value into the blob. Harmony-prefix it, mutate the authoring `ObjectInfo`
objects, and let the original run: the bake then copies your values. **That
holds for a prefab on `EntityMonoBehaviourData`, which stores its `ObjectInfo`**
— every vanilla object. An `ObjectAuthoring` prefab, which is what a modded item
is, builds a new `ObjectInfo` on every read
(`Pug.ECS.Authoring:ObjectAuthoring:ObjectInfo:1`), so a prefix that mutates one
changes a copy the bake never sees, and a `HashSet<ObjectInfo>` guard never
matches it twice; edit that item's `InventoryItemAuthoring` fields instead.

```csharp
[HarmonyPatch(typeof(PugDatabasePostConverter), nameof(PugDatabasePostConverter.PostConvert))]
static class ScaleRecipeCosts
{
    // PostConvert re-fires per world conversion over PERSISTENT ObjectInfo
    // instances — without this guard the edit compounds on every world load.
    static readonly HashSet<ObjectInfo> Done = new HashSet<ObjectInfo>();

    static bool Prefix(GameObject authoring)
    {
        if (!authoring.TryGetComponent<PugDatabaseAuthoring>(out var db))
            return true;

        foreach (var prefab in DatabaseConversionUtility.GetPrefabList(db))
        {
            var info = prefab.ObjectInfo;
            if (info == null || !Done.Add(info))
                continue;

            var required = info.requiredObjectsToCraft;
            for (int i = 0; i < required.Count; i++)
            {
                var req = required[i];          // never name the element type
                int scaled = req.amount / 4;
                req.amount = scaled < 1 ? 1 : scaled;
                                                // no write-back: the element is
                                                // a class, so this mutated it
            }
        }

        return true;   // always let the original bake run
    }
}
```

Four things about this pattern are load-bearing:

- **`PostConvert` is managed, not Burst.** It manipulates `List`, `GameObject`,
  `BlobBuilder` and `EntityManager`, so the prefix binds normally — **no
  `BurstDisabler` call is needed**. See [Harmony and ECS](harmony-and-ecs.md) for how patch binding
  works and when Burst *does* get in the way.
- **The bake is a straight copy**, e.g.
  `blob.amount = objectInfo.requiredObjectsToCraft[j].amount`. Whatever you
  leave in the list is what ships into the blob — you are not fighting a
  transform.
- **Idempotency is your problem.** A `PostConvert` prefix runs for every
  converted object of every conversion
  (`PugConversion:ConversionManager:RunPostConverters:12`); the bake is the one
  call whose argument carries `PugDatabaseAuthoring`, which is why the example
  returns early on the rest. That call comes once per conversion — at startup
  and again per world — over the same stored `ObjectInfo` instances. A
  `static HashSet<ObjectInfo>` (or an equivalent one-shot guard) is mandatory;
  without it, a ×0.25 recipe scaler quarters the cost again on every world load.
- **None of these types needs a `using`.** `PugDatabaseAuthoring` and
  `ObjectInfo` are in the global namespace, and through 1.2 so was
  `DatabaseConversionUtility`, with `PrefabData` a struct nested inside it — so
  spelled out it was `DatabaseConversionUtility.PrefabData`, which is exactly
  what `var` in the loop above saves you from writing.

### Trap: `CraftingObject` is ambiguous — use `var`

The name `CraftingObject` is taken twice, by two unrelated types that identify an
item in two different ways:

| How you spell it | Where it is declared | Shape |
|---|---|---|
| `CraftingObject` | a **class**, global namespace (`Pug.Base:CraftingObject:2`) | `{ ObjectID objectID; int amount; }` |
| `InventoryItemAuthoring.CraftingObject` | a **struct** nested inside `InventoryItemAuthoring` (`Pug.ECS.Authoring:CraftingObject:2`) | `{ string objectName; int amount; }` |

Only the first is global, so a bare `CraftingObject` resolves to it and the
compiler never has to choose between the two — there is no `CS0104` to trip over
here. The ambiguity is the reader's: the bare name does not say which of the two
you are holding, and they disagree about the one thing that matters, how the
item is named.

Iterate with `var` and never write the type name. Where you must name the nested
one — in a method signature, say, where `var` is not available — qualify it in
full; that is what CK's own bake code does (`foreach
(InventoryItemAuthoring.CraftingObject item in …)`,
`Pug.ECS.Authoring:ObjectAuthoring:ObjectAuthoringToObjectInfo:45`), and CoreLib
too. Reading the element into a `var` local, mutating it, and assigning it back
through the list indexer is the shape that works for both. The example above
can skip the write-back only because `ObjectInfo.requiredObjectsToCraft` holds
the class; for the nested struct the local is a copy, and the write-back is not
optional.

### Trap: a config value the bake reads must be bound in `EarlyInit`

There are two kinds of conversion, and `Init` falls between them. Measured on
1.3.0.6 in a client log and a dedicated-server log of the same mod set, the order
is identical on both sides, and on 1.3.1.3 the code forces the first three steps
(below):

1. `EarlyInit`, every mod.
2. **The startup conversion**, in `ECSManager.Init`: it registers the
   post-converters (`Pug.Other:ECSManager:Init:21`), `PugDatabasePostConverter`
   among them (`Pug.Other:ECSManager:ConfigurePostConverters:6`), snapshots the
   managed catalogue (`Pug.Other:ECSManager:Init:22`, [below](#seeding-an-item-hides-its-recipe-from-the-managed-catalogue)), raises the public
   static event `ECSManager.BeforeInitialEntityConversion`
   (`Pug.Other:ECSManager:Init:23`) — the last point a mod can act before the
   startup bake — and converts the server authoring prefab once
   (`Pug.Other:ECSManager:Init:24`, `Pug.Other:ECSManager:Init:25`). A
   `PostConvert` prefix fires here — its log lines come before `PugDatabase
   initialized` and before any mod's `Init`.
3. `Init`, every mod, then `Update` — in the same loader call (below).
4. **The per-world conversions**, from `ECSManager.StartEcs`: on a client when a
   world is entered, on a dedicated server when it starts its world. The server's
   `StartEcs` runs the loader's update before it converts
   (`DedicatedServer/Pug.Other:ECSManager:StartEcs:38`), so a mod not yet initialised is
   initialised there first. Through 1.2 a dedicated server ran `Init` *after*
   `StartEcs`; [Harmony and ECS](harmony-and-ecs.md#the-dedicated-server-trap) has that measurement.

**Steps 1 to 3 are ordered by code, on both sides.** The mods are loaded and
their `EarlyInit` called inside `Manager.EarlyInit`, an `AfterAssembliesLoaded`
callback (`Pug.Other:Manager:EarlyInit:92`); the managers are set up later, from
`Manager.PreLaunch` at `BeforeSceneLoad`, a later Unity load phase. A mod's
`Init` is called only from the loader's update, whose per-frame caller is
`ModManager.Update` (`Pug.Other:ModManager:Update:8`), and `ModManager` sits on
the global objects, which are instantiated inactive
(`Pug.Other:Manager:InitializeGlobalManager:81`) and activated only after every
manager's `Init` has returned (`Pug.Other:Manager:InitializeManagers:107`,
`Pug.Other:Manager:InitializeGlobalManager:108`) — `ECSManager.Init`, and with
it the startup conversion, included. The dedicated server's `Manager` runs the
same sequence (`DedicatedServer/Pug.Other:Manager:InitializeGlobalManager:104`),
and its `StartEcs` adds the one link the client lacks: `Init` before its world
conversion. On the client, step 3 before step 4 is the player's pace, not code:
nothing but entering a world later puts the first `Update` ahead of it. (Until
2026-12-18 this section named the server's `Init` before its world conversion as
the only link the code enforces and called steps 2 and 3 observed only; the
activation gate on the global objects had been missed.) So a value
your prefix consumes *during* the conversion must be read and bound in
`EarlyInit` — or, from the code, in a handler for
`BeforeInitialEntityConversion`, which runs later and still in time.

Bound in `Init`, the startup bake has already run and copied the **hard-coded
default** instead — and the idempotency guard that `PostConvert` needs anyway
then freezes that default in place, so the world conversions copy it too.
Restarting does not repair it: the code fixes this order for every session, so a
one-line timing mistake becomes a permanent one.

**At startup, the loader calls every mod's `Init` before any mod's `Update`.**
Its update is `_modHandlers.Call.Init()` followed by
`_modHandlers.Call.Update()` (`PugMod.Loader:Loader:Update:3`,
`PugMod.Loader:Loader:Update:4`), and the first loops over every handler not yet
initialised (`PugMod.Loader:ModContainer:Init:3`). The order of `Init` between
two mods that do not depend on each other is not yours to choose, but the first
`Update` comes after all of them. So an edit to a list that other mods also edit
from `Init` — a station's `canCraftObjects`, for one — belongs in the first
`Update` if it has to see their entries: that is still before the world
conversion that bakes the list. Measured in Complete Tools on 1.3.0.6, whose
first `Update` found Caveling Divining Rod's Iron Workbench entry, written in
that mod's `Init`, on client and dedicated server alike. A mod reloaded
later would be the exception — its `Init` would come from a later loader update,
after the others have long been updating — but nothing in 1.3.1.3 triggers a
reload after startup ([mod anatomy](mod-anatomy.md#the-imod-lifecycle)).

`API.ConfigFilesystem` is initialised before any mod's `EarlyInit`, so reading
configuration that early does work — see [storing configuration and state](persistence.md).
The lifecycle itself is in [Mod anatomy](mod-anatomy.md).

| A value that is… | Read it in | Tell the player |
|---|---|---|
| read live at runtime | `Init` | takes effect immediately |
| consumed by the bake | `EarlyInit` | requires a restart |

### Why bake time and not the craft path

The obvious alternative — patching the runtime craft — is closed to a plain
Harmony patch. The path is `InventoryUpdateSystem` → `ProcessCraftingJob` →
`InventoryUtility.Craft`, and it is **Burst-compiled twice over**:
`InventoryUpdateSystem` is a `[BurstCompile] ISystem`
(`Pug.Other:InventoryUpdateSystem:1`), and the work sits in the separately
`[BurstCompile]`d `IJob` it schedules (`ProcessCraftingJob`,
`Pug.Other:ProcessCraftingJob:2`; scheduled at
`Pug.Other:InventoryUpdateSystem:OnUpdate:34`, calling `InventoryUtility.Craft`
at `Pug.Other:ProcessCraftingJob:Execute:32`).

**The distinction that matters is which `BurstDisabler` call.** Only the
`AndJobs` one reaches the craft path, measured with a probe mod on a 1.3.1.3
dedicated server (2026-12-20) over 200 updates of the system in each state. With
Burst on, neither a prefix on the system's `OnUpdate` nor one on
`ProcessCraftingJob.Execute` fired. After
`DisableBurstForSystem<InventoryUpdateSystem>()` the first fired on every update
and the second never: that call takes the *system's* `OnUpdate` off Burst and
does not complete the job it schedules. After
`DisableBurstForSystemAndJobs<T>()`
(`PugMod.SDK.Runtime:BurstDisabler:DisableBurstForSystemAndJobs(bool):1`), which
additionally completes the system's job dependency inside the un-Bursted window,
both fired on every update, and a craft queued by the probe reached a prefix on
`InventoryUtility.Craft`. The probe drove those updates itself, with no player
connected, and armed the running world with `BurstDisabler.AddWorld` after each
call: a registration alone changes nothing in a world that already exists.
`EquipmentUpdateSystem`, whose work sits in a nested job the same way, behaves
alike ([Harmony and ECS](harmony-and-ecs.md#nested-jobs-need-the-andjobs-variant), which also has how it works).

Bake time remains the seam this chapter recommends: one edit at conversion time,
against a per-craft patch on a hot simulation path that has to be taken off Burst
to exist at all.

## Adding an item and making it craftable

**A new item needs no CoreLib.** It is a prefab authored in the Editor carrying
`ObjectAuthoring` + `InventoryItemAuthoring`. Its own craft materials sit on
`InventoryItemAuthoring.requiredObjectsToCraft`, a `List<CraftingObject>` whose
elements are `{ objectName: string, amount: int }`.

**Since 1.3 the prefab also needs an `EntityAuthoringDataBlock`, or the item is
missing from the database bank** — the ECS-side catalogue that crafting and the
recipe slots read. It is missing from the managed `objectsByType` as well, which
skips an object whose ID is `None` ([below](#seeding-an-item-hides-its-recipe-from-the-managed-catalogue)), unless it got an ID some other way:
its name was seeded, or a converted prefab references it.
`PugDatabasePostConverter` builds the database bank from
`ScriptableData.GetDataBlocks<EntityAuthoringDataBlock>()` and nothing else
(`Pug.Other:PugDatabasePostConverter:PostConvert:10`); through 1.2 the prefab
list also took in the loader's `Manager.mod.ExtraAuthoring`, which is why a 1.2
mod needed no block.

What a missing block looks like was seen in `caveling-divining-rod` on 1.3.0.2,
with CoreLib's `EntityModule` and the spare windows of Simple Crafting Pool
Extender loaded: an extra crafting window opened at the Iron Workbench, the slot
inside it stayed empty, and nothing could be crafted. No error was logged;
without a spare window the same list logs `Not enough SimpleCraftingUIs` and
opens nothing. **The likeliest explanation is that the rod had no `ObjectID`**,
though no log of that session records one or its absence. A prefab that no block
and no converted prefab refers to is never converted, so nothing writes its name
into the lookup ([below](#where-a-modded-items-objectid-comes-from)). A probe mod on a 1.3.1.3 dedicated server (2026-12-20)
passed such a prefab to `RegisterAuthoringGameObject`, which is what the loader
does with every bundle prefab that has entity data: after the startup conversion
`API.Authoring.GetObjectID` still returned `None` for it, while the same item
with a block had an ID. The rod's recipe entry, which names it through
`moddedObjectID`, would then have baked as `None`
(`Pug.ECS.Conversion:InventoryConverter:AddRecipe:5`), and the window opened all
the same because the check for it reads into the next category's entries
([below](#how-a-station-window-lays-out-the-list-six-slots-three-windows)). (Until 2026-12-20 this section took the open window as proof that the
rod had resolved to an `ObjectID`, and left open which path had assigned it.)

A *seeded* item without a block looks the same there for a different reason, and
opens the window at any station. It has an ID, so its entry passes the window's
test, which only asks for a non-`None` one
(`Pug.Other:SimpleCraftingUIContainer:ShowCraftingUI:18`, the check at
`Pug.Other:SimpleCraftingUIContainer:AnyAvailableRecipeInRange:6`), but drawing
the slot asks the bank (`PugDatabase.HasObject`,
`Pug.Other:InventoryUtility:GetRecipeInfo(PugDatabase.DatabaseBankCD, ObjectID, …):3`).
That half is read from the code.

**The third-party item mods examined here ship the block as an asset.**
StoragePlus, ChestsGalore, DoubleChest, Extra Pouches and MoreScenes all carry
`EntityAuthoringDataBlock` assets in their 1.3 bundles; ChestsGalore's pre-1.3
build carried none. The alternative, which `caveling-divining-rod` and
`complete-tools` use, is to create the block at runtime, at a fixed address —
the three-argument form, public since 1.3.1 ([why that form](#scriptabledata-blocks-addresses-and-order)):

```csharp
public void EarlyInit()
{
    var mod = API.ModLoader.LoadedMods.FirstOrDefault(m => m.Handlers.Contains(this));
    var authoring = mod.Assets.OfType<GameObject>()
        .Select(go => go.GetComponent<ObjectAuthoring>())
        .First(a => a != null && a.objectName == "MyItem");

    // AddressFor: a DataBlockAddress derived from the mod's and the item's name.
    var block = API.DataBlocks.CreateRuntimeInstance<EntityAuthoringDataBlock>(
        mod.ModId, AddressFor("MyItem"), overloadExisting: false);
    block.prefab = authoring.gameObject;
    block.name = "MyItem";
    authoring.authoringRef = block;
}
```

The one-argument form, `CreateRuntimeInstance<T>(modId)`, gives the block a new
address on every launch, which costs a modded item a stable `ObjectID` ([below](#where-a-modded-items-objectid-comes-from));
CoreLib 5.0.1 creates its workbench blocks with the two-argument form, which
1.3.1 leaves out of the runtime lists.

- **It has to be `EarlyInit`.** Runtime blocks are refused once ScriptableData
  has started loading — the loader throws and says so
  (`PugMod.Loader:RuntimeDataBlocks:EnsureRegistrationOpen:9`).
- **Take the prefab from `LoadedMod.Assets`, or load it by its full path.**
  `AssetBundle.LoadAsset<GameObject>("<prefab name>")` returns null, as
  `caveling-divining-rod` found in game. The SDK builds its bundles with Unity's
  Scriptable Build Pipeline, whose bundles answer only to the exact path an
  asset was built from, case included, unless the build assigns other names,
  which `ModBuilder` does not; the pipeline's upgrade guide lists loading by
  file name, with or without the extension, as switched off. Measured in the
  Editor with the SDK's versions (6000.0.59f2, pipeline 2.4.2): a bundle holding
  a single prefab returned it for `Assets/…/Thing.prefab` and null for `Thing`
  and `Thing.prefab`, and the rod's published bundle did the same.
- `First` throws when the prefab is missing, with a message that names no
  prefab, so a real mod should test and log instead — as `caveling-divining-rod`
  does. From `EarlyInit` the loader logs every exception
  (`PugMod.Loader:Loader:Reload:114`); from `Init` and `Update` it prints only
  the first exception any mod throws.
- The authored asset is untried in this repository.

**The two ways of naming an item in recipe data are asymmetric** — this is the
part that catches people:

| Data | Keyed by |
|---|---|
| an item's own ingredient list (`InventoryItemAuthoring.requiredObjectsToCraft`) | **string** — `objectName` |
| a station's craftable list (`CraftingAuthoring.canCraftObjects`) | **`ObjectID`**, with a string fallback |

The element type of `requiredObjectsToCraft` is the ambiguous `CraftingObject`
from the trap above — write `var`, never the type name. It resolves to the
declaration nested inside `InventoryItemAuthoring`: the string-keyed
`{ objectName, amount }` **struct**, not the `objectID`-keyed `Pug.Base` class
that `ObjectInfo.requiredObjectsToCraft` uses. Because it is a struct, mutating
the `var` copy and assigning it back through the list indexer is not optional
here.

### Where a modded item's `ObjectID` comes from

**During play, a modded item built on `ObjectAuthoring` gets as its `ObjectID` a
counter value handed out by the first entity conversion of the process, in the
order the conversion queue reaches the prefab** — unless it has a preferred
index: a modded prefab on `EntityMonoBehaviourData` with an `objectID` set uses
that value, and a pre-seeded name uses its seed ([below](#pinning-a-modded-items-objectid-seed-the-lookup-first)). Nothing derives
the counter value from the name, and no ID table is exchanged between processes
— the IDs themselves cross the network all the time, in ghost snapshots and in
the craft request below. The one reconciliation is at join time, and it covers
a character's inventory only (see the saves paragraph below). Traced
on build `1.3.0.5-cb48` and re-checked on `1.3.0.6-6e73` and `1.3.1.3-35bc`,
client and dedicated server alike:

1. `API.Authoring.GetObjectID(name)` is a dictionary lookup and nothing else
   (`Pug.Other:ModAPIAuthoring:GetObjectID:7`); a name that is not in it returns
   `ObjectID.None`.
2. The lookup is written during conversion, first value wins: by
   `ObjectConverter` for every converted `ObjectAuthoring` prefab
   (`Pug.ECS.Conversion:ObjectConverter:Convert:5`), and by
   `EntityMonoBehaviourDataConverter` with the vanilla prefab's own enum value
   (`Pug.ECS.Conversion:EntityMonoBehaviourDataConverter:Convert:6`).
3. The index a prefab converts under is its *preferred* index if it has one,
   otherwise the next value of a counter
   (`PugConversion:ConversionManager:FinishConversionQueue:14`,
   `PugConversion:ConversionManager:FinishConversionQueue:16`). Every converted
   object without a preferred index takes a value, item or not. An
   `ObjectAuthoring` prefers the ID its `objectName` already resolves to
   (`Pug.ECS.Authoring:ObjectAuthoring:ObjectAuthoringToObjectInfo:6`,
   `Pug.ECS.Authoring:ObjectAuthoring:TryGetPreferredObjectIndex:9`) — so on the
   first conversion a modded item has none and takes the counter, and every
   later conversion reuses that value. The counter starts above the highest
   vanilla `ObjectID`, at no less than 32768
   (`PugConversion:ConversionManager:ConversionManager:14`,
   `Pug.Other:ECSManager:CalculateReservedObjectIndices:3`).
4. The first conversion is `ECSManager.Init`, which converts the server
   authoring prefab once at startup (`Pug.Other:ECSManager:Init:24`). Its
   `PugDatabaseConverter` enqueues the prefab of every
   `EntityAuthoringDataBlock`, **sorted by the block's address**
   (`Pug.Other:PugDatabaseConverter:Convert:15`,
   `Pug.Other:PugDatabaseConverter:Convert:18`; the comparison is the address
   GUID, `ScriptableData:ScriptableDataBlock:CompareTo:11`). A prefab can also
   enter the queue because a converted prefab references it — a
   `PugPrefabBufferAuthoring` list does that
   (`Pug.ECS.Conversion:PugPrefabBufferConverter:Convert:8`) — and then it gets
   an ID with no block of its own. The loader's `RegisterAuthoringGameObject`
   (`Pug.Other:ModManager:EarlyInit:7`) only lists a prefab in `ExtraAuthoring`.
   Startup enqueues only the server authoring prefab
   (`Pug.Other:ECSManager:Init:24`) and hands `ExtraAuthoring`, after the
   conversion, to `PugDatabase.UpdateEntityMonos`
   (`Pug.Other:ECSManager:Init:26`), which reads the prefabs' `ObjectInfo`
   rather than converting them; no other use of the list in the decompile
   enqueues it. So an unseeded prefab that no block and no converted prefab
   refers to gets no `ObjectID` — measured [above](#adding-an-item-and-making-it-craftable) with a prefab passed to that
   same call. A seeded one still resolves to its seed, with no converted object
   behind it.
5. `API.DataBlocks.CreateRuntimeInstance<T>(modId)` — the one-argument form,
   which CoreLib 5.0.0 used for its generated workbenches — gives
   the block a fresh `Guid.NewGuid()`
   (`PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long):3`,
   `ScriptableData:DataBlockAddress:NewAddress:3`), on every launch, the same
   machine included.

So a runtime block created that way lands at a random place in the sort, in each
process separately, and the counter values it and every other modded prefab
receive follow from that place. A host's client and server worlds share one
process and one lookup, so a host always agrees with itself. **A second process
— a dedicated server, or a player joining someone else's game — may give the
same item a different `ObjectID`**, and several items registered this way may
come out in a different order on each side. The dedicated-server decompile runs
the identical path (`DedicatedServer/Pug.Other:ECSManager:Init:24`,
`DedicatedServer/Pug.Other:PugDatabaseConverter:Convert:15`,
`DedicatedServer/PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long):3`).
Nothing at connect time would notice: the connect request carries a hash over
the ghost collection
(`Pug.Other:ECSManager:TryCalculateGhostCollectionHash:20`), not the ID table.

**Measured on 1.3.0.5, 2026-10-08.** Complete Tools registered its item on a
block with a *fixed* address, in a mod set with nine random-address blocks:
CoreLib's root workbench plus seven workbenches it generated for ChestsGalore,
and Caveling Divining Rod's rod. The same item, the Relucite Pickaxe, came out
as 32870 on the client and 32874 on a local dedicated server, and two client
launches with nothing changed gave 32870 and 32873 — the value moves from launch
to launch, as the random sort predicts. A craft on the server failed: the client
showed the materials vanish and come back, which is its predicted craft being
rolled back, because to the server 32870 named another object. The workbench
CoreLib itself creates showed it too — placed on the dedicated server, it became
a different object, and the copy in the player's inventory showed as a different
item after every server restart. The CoreLib side is reported upstream as [CoreLib issue #53](https://github.com/CoreKeeperMods/CoreLib/issues/53);
CoreLib's generated workbenches used the no-address overload then
(`EntityModule.cs`, line 280 in mod.io modfile 8237090). CoreLib 5.0.1 gives
them a fixed address through the two-argument form, and 1.3.1 leaves a block
made that way out of every runtime list when nothing sits at the address: its
generated workbenches are missing there (reported for the root workbench in [CoreLib issue #57](https://github.com/CoreKeeperMods/CoreLib/issues/57)).
Caveling Divining Rod has since moved to a fixed address and a pre-seeded ID
(60001).

**Saves are the exception, and the strongest sign that the game treats these IDs
as unstable.** Both save paths translate modded IDs back by name on load. A
world save keeps the name of every ID, and `DefaultConvertSystem` renumbers
every ID from 32767 up through that name
(`Pug.Other:DefaultConvertSystem:GetNewObjectID:7`,
`Pug.Other:DefaultConvertSystem:GetNewObjectID:13`,
`Pug.Other:DefaultConvertSystem:GetNewObjectID:23`). A character save stores
`inventoryObjectNames` beside the IDs (`Pug.Other:SaveManager:SetInventory:12`).
When a player joins, the client sends that character data to the server, and the
server-side `StartGameRPCSystem` re-resolves every inventory slot of 32767 and
up by its name against the *server's* lookup
(`Pug.Other:StartGameRPCSystem:OnUpdate:46`,
`Pug.Other:StartGameRPCSystem:OnUpdate:48`) — the only place modded IDs are
reconciled between two processes. It is skipped for a player last connected to
this same world (`Pug.Other:StartGameRPCSystem:OnUpdate:36`,
`DedicatedServer/Pug.Other:StartGameRPCSystem:OnUpdate:41`), whose inventory
comes from the world save instead, renumbered by name like the rest of it. The
character file's inventory is then dropped as a whole, so an item edited into it
does not arrive; visit another world first, or use another character (observed
in singleplayer on 1.3.1.3, log line `Skipping load inventory by
PlayerWasLastConnectedToThisServer`). What is compared is the character's last
session ID, so a restored older copy of the world does not match and loads the
file after all. Nothing else reconciles: crafting requests, ghosts and the UI
all carry the raw ID. That is the likeliest reading of the inventory item above
that changed after every server restart: the server's number moved and the
client looked it up in its own table.

**A stable address is not a stable `ObjectID` — measured, not only argued.** Two
ways to the first: ship the block as an asset, whose address is serialised with
it, or call an overload of `CreateRuntimeInstance` that takes one. **Since 1.3.1
that has to be the three-argument form, `CreateRuntimeInstance<T>(modId,
address, overloadExisting: false)`**, which gives the block exactly that address
(`PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long, DataBlockAddress, …):24`).
The two-argument form used for the measurement above still compiles, but on
1.3.1 the game leaves a new block created with it out of every runtime list
([why](#scriptabledata-blocks-addresses-and-order)). **Derive the address from the mod's and the item's name; never copy
one.** Unlike the two-argument form, the three-argument one does not hash it
with the mod's GUID, so two blocks with the same address silently cost one of
them. The IDs are only as stable as everything else that consumes the counter:
another mod's random-address block still sorts among yours, and a mod installed
on only one side shifts every value after its own. Choosing an address that
sorts first only narrows the same dependency — the number is still a function of
every other installed mod, and a second mod doing the same thing breaks it.

### Pinning a modded item's `ObjectID`: seed the lookup first

**What does work is to give the item a preferred index before the first
conversion, by writing its ID into the lookup that `GetObjectID` reads.** The
chain is the one in step 3 above: an `ObjectAuthoring` prefers whatever
`API.Authoring.GetObjectID(objectName)` returns
(`Pug.ECS.Authoring:ObjectAuthoring:ObjectAuthoringToObjectInfo:6`,
`Pug.ECS.Authoring:ObjectAuthoring:TryGetPreferredObjectIndex:9`), and that is
`ModAPIAuthoring.ObjectIDLookup`, a public `readonly Dictionary<string,
ObjectID>` (`Pug.Other:ModAPIAuthoring:ObjectIDLookup:1`, read at
`Pug.Other:ModAPIAuthoring:GetObjectID:7`). An ID found there is used as the
object's index and the counter is not consulted
(`PugConversion:ConversionManager:FinishConversionQueue:14`); the converter's
own write is a `TryAdd`, so the seeded value stays
(`Pug.ECS.Conversion:ObjectConverter:Convert:5`); and every later conversion
reuses it. The lookup exists from the moment the loader's API is created
(`Pug.Other:Manager:EarlyInit:63`), before `EarlyInit`, so `EarlyInit` is where
to seed it:

```csharp
var lookup = (API.Authoring as ModAPIAuthoring)?.ObjectIDLookup;
if (lookup == null) { /* log loudly: the game changed */ return; }
if (!lookup.TryGetValue("MyItem", out _))
    lookup["MyItem"] = (ObjectID)FixedIdFor("MyItem");
```

The cast passes the sandbox — `ModAPIAuthoring` is a public type in namespace
`PugMod`, and CoreLib, a source mod a mod.io client compiles inside the sandbox
([persistence](persistence.md#1-apiconfigfilesystem--the-default-answer)), does the same cast
(`LoadItemDictSystem.cs:LoadItemDictSystem:AddItemFriendlyNames:4`).
**Measured:** Complete Tools seeds twelve items this way, each with an FNV-1a
hash of its object name mapped into 50000–59999 and probed upward on a collision
— so an ID also depends on the order of the mod's own catalogue. On 1.3.0.5 the
Relucite Pickaxe resolved to the same seeded ID on the client and on the
dedicated server, verified as below, and was crafted on the server and kept. On
1.3.0.6 the twelve IDs were identical on both sides; the mod logs an ID only
after reading the object's name back at it through `ObjectProperties` and
finding no other object there, so those lines are not an echo of the seed.

Three things the seed makes your problem:

- **Pick a range the counter does not reach.** The counter does not skip values
  a preferred index already took
  (`PugConversion:ConversionManager:FinishConversionQueue:16`), so a seed inside
  its range collides with whatever the counter hands out there. Nothing fails:
  `PugDatabasePostConverter` groups blocks by `(objectID, variation)` without
  complaint (`Pug.Other:PugDatabasePostConverter:PostConvert:39`,
  `Pug.Other:PugDatabasePostConverter:PostConvert:41`), and the only trace is an
  info-level `replacing name at index N` when the second object writes its name
  property there (`PugProperties:PropertyLookupBuilder:AddProperty:12`).
  Complete Tools and Caveling Divining Rod both refuse to seed an ID another
  seeded name already holds, which covers seeds but not counter values. Do not
  go to the other extreme either — the property lookup is allocated as one array
  up to the highest index in use
  (`PugProperties:PropertyLookupBuilder:CreateLookup:11`), so an ID in the
  millions costs memory for every index below it.
- **The object name is now the identity, permanently.** Saves already resolve
  modded items by name; with a seed derived from the name, so does multiplayer.
  A renamed object, or a changed derivation, is a different item to every
  player who runs another version.
- **Another mod may seed the same name.** Seeding only when the name is absent,
  as above, keeps the first writer's value.

**Verify against `API.Authoring.ObjectProperties`, never against the lookup.**
`GetObjectID` reads the dictionary you just wrote, so it returns your seed
whatever the conversion did. `PugDatabase.GetObjectInfo` echoes it too: the
managed catalogue is filled before the conversion runs (next section), keyed on
the `objectID` the lookup supplied
(`Pug.Other:PugDatabase:UpdateEntityMonos:24`, read back at
`Pug.Other:PugDatabase:GetObjectInfo:1`). `ObjectProperties` is assigned once,
after the startup conversion (`Pug.Other:ECSManager:Init:31`; dedicated server
`DedicatedServer/Pug.Other:ECSManager:Init:31`), from the property lookup in
which the converter wrote the `"name"` of each object at the index it actually
used (`Pug.ECS.Conversion:ObjectConverter:Convert:9`) — for an object authored at
variation 0 and without `CustomScenePrefabAuthoring` only
(`Pug.ECS.Conversion:ObjectConverter:Convert:7`), so a seeded item authored at
another variation has no name to read back. Reading the name back at your
ID through `ObjectProperties.TryGetPropertyString` is evidence; reading the ID
back through `GetObjectID` is an echo.

### Seeding an item hides its recipe from the managed catalogue

`PugDatabase`'s managed catalogue — `objectsByType`, what `GetObjectInfo` and
mods such as Item Browser read — is a snapshot taken *before* the startup
conversion:
`PugDatabase.UpdateEntityMonos(BuildAuthoringListFromEntityDataBlocks())`
(`Pug.Other:ECSManager:Init:22`) reads each block's `ObjectInfo`, skips any
whose `objectID` is still `None` (`Pug.Other:PugDatabase:UpdateEntityMonos:13`)
and `TryAdd`s the rest (`Pug.Other:PugDatabase:UpdateEntityMonos:24`). Nothing
refreshes it during play; its only other caller there adds the `ExtraAuthoring`
list after the conversion (`Pug.Other:ECSManager:Init:26`). A third caller, in
`Pug.Dev`, is an Editor dungeon tool.

Building that `ObjectInfo` resolves each ingredient of the item's recipe by name
through the same lookup
(`Pug.ECS.Authoring:ObjectAuthoring:ObjectAuthoringToObjectInfo:47`). At that
moment the lookup holds only pre-seeded names: vanilla names arrive during the
conversion (`Pug.ECS.Conversion:EntityMonoBehaviourDataConverter:Convert:6`). An
unseeded modded item with a block is still `None` there and skipped; it enters
the catalogue at the `ExtraAuthoring` pass instead — every bundle prefab with
entity data is in that list (`Pug.Other:ModManager:EarlyInit:7`) — when all
names resolve, so its recipe is complete. A seeded one is taken at the first
pass, with **`ObjectID.None` for every vanilla ingredient**, and because both
passes `TryAdd`, the complete entry from the second pass is dropped. Crafting is
unaffected, because the ECS side resolves the recipe during conversion. The
managed recipe is not only a mods' concern: vanilla's own
`CraftingHandler.RecipeInfo` exposes it
(`Pug.Other:RecipeInfo:requiredObjectsToCraft:1`), and the client checks
materials against it before it sends a craft, at a processing station
(`Pug.Other:ProcessResourcesCraftingUI:ActivateRecipeSlot:8`) as at a crafting
station (`Pug.Other:CraftingUIBase:ActivateRecipeSlot:10`). **That check skips
an ingredient that is `None`**
(`Pug.Other:InventoryUtility:HasMaterialsInCraftingInventoryToCraftRecipe(BufferLookup<ContainedObjectsBuffer>, …):7`).
So of a seeded item's recipe the client checks only the ingredients that did
resolve. If none did, the item always looks affordable: its slot is drawn as
craftable (`Pug.Other:RecipeSlotUI:UpdateSlot:30`), and a click is sent without
the materials. From the code, nothing is made for free: the server takes the
recipe from the bank, where the ingredients are resolved, and drops a request
without the materials (`Pug.Other:InventoryUtility:ActivateRecipeSlot:18` for a
processing station). A single craft the player can afford still goes through.
The modifier click that crafts up to ten at a crafting station may not: the
client steps down from ten to the largest amount the same check accepts
(`Pug.Other:CraftingUIBase:ActivateRecipeSlot:33`), which for a stackable item
with no resolved ingredient is always ten, and the server refuses all ten when
the materials cover fewer. Measured in Complete Tools on 1.3.0.6: Item Browser
threw a `NullReferenceException` in `ObjectUtility.GetValue` on opening its
Items tab, and switching Complete Tools off made it go away.

**Seed the ingredient names as well.** A vanilla object's lookup name is its
enum constant's name (`Pug.ECS.Conversion:EntityMonoBehaviourDataConverter:Convert:3`), so
`Enum.TryParse<ObjectID>(name, out var id)` gives the value the conversion would
write anyway; seeding those names in `EarlyInit`, before the conversion, gave
Item Browser complete recipes again, with no exception, on the next launch. That
covers vanilla ingredients only: an ingredient that is another mod's item is not
in the enum and stays `None` unless that mod seeds it.

**A later seeding point avoids the problem for any prefab the loader has
registered**, which every bundle prefab with entity data is.
`ECSManager.BeforeInitialEntityConversion` fires after the snapshot and before
the startup conversion (`Pug.Other:ECSManager:Init:22`,
`Pug.Other:ECSManager:Init:23`, the same in the dedicated-server tree; the event
is in the 1.3.0.4 decompile and not in the 1.3.0.2 one). An item seeded from a
handler for it still converts under its seed, since the preferred index is read
when the queue reaches the prefab; the snapshot skips it as `None`, and it
enters the catalogue at the `ExtraAuthoring` pass, with every ingredient
resolved. Measured with a probe mod on a 1.3.1.3 dedicated server (2026-12-20),
two items with the same recipe, one ingredient of which (`Torch`) nobody had
seeded: both converted under their seeds, the one seeded in `EarlyInit` had
`None` for that ingredient in the managed catalogue, and the one seeded from the
handler had the complete recipe. In the server world's bank both recipes were
complete. The client's startup runs the same code; it was not measured there.

### The recipe entry: `CraftingAuthoring.CraftableObject`

A station's craftable list is `CraftingAuthoring.canCraftObjects`, declared
`public List<CraftableObject>`. `CraftableObject` is a struct **nested inside
`CraftingAuthoring`**, not a top-level type — reference it accordingly.

Beside `objectID`, `moddedObjectID`, `amount`, `entityAmountToConsume` and
`craftingConsumesEntityAmount` — the `[ShowIf]` gate for `entityAmountToConsume`
— the struct carries `allowCraftingNone`, `craftingTime`, `hasPrerequisites`
and a `prerequisites` field, shown only when `hasPrerequisites` is set, of type
`CraftingAuthoring.Prerequisites` — a struct nested beside `CraftableObject`,
not inside it.

**`Prerequisites` gates a recipe on game progress.** It keys off the presence or
absence of content bundles and off individual boss kills — fields such as
`birdBossKilled`, `octopusBossKilled`, `scarabBossKilled` and
`hydraBossNatureKilled`.

**Trap: `moddedObjectID` is only read while `objectID` is `ObjectID.None`.** The
string field carries `[ShowIf("objectID", ObjectID.None)]`, so a modded recipe
entry must leave `objectID` unset. A `[ShowIf]`-gated field looks optional; for
a modded item it *is* the mechanism.

**A `None` slot is a layout gap, not a free slot.** Vanilla `canCraftObjects`
lists carry `ObjectID.None` placeholders, and the idiom other mods follow
overwrites the first of them instead of appending. What a placeholder actually
does follows from how the station window is drawn, below: it pads a group out to
the six-slot boundary, so the next group begins in a window of its own. An item
written into one appears in the group that gap pads.

**Trap: `CraftingAuthoring.OnValidate` silently discards `moddedObjectID`.** Any
entry with `amount <= 0` is rewritten to a fresh `CraftableObject` that keeps
only `objectID`, forces `amount = 1`, and re-derives
`craftingConsumesEntityAmount` from the station's `craftingType` (true for
`CraftingType.Cattle`) — the string id is gone, with no error and nothing in the
console. This is Editor-only and does not affect the runtime injection
below, but it destroys a hand-written modded entry in a prefab. Give every
modded entry an `amount` of at least 1.

### Injecting a craftable into a vanilla station at runtime

There is a runtime path that needs no Harmony patch, and **CoreLib is not
involved in it**: find the station's authoring prefab, and mutate its authoring
list before the conversion that bakes it. 1.3 removed
`DatabaseConversionUtility` and `ObjectInfo.prefabInfos`, so the way to the
prefab depends on the game version. (Extra Pouches reaches the same list through
`API.Authoring.OnObjectTypeAdded` instead, which is the same on 1.2 and 1.3; an
edit made there is baked by the next conversion, not by the one that raised the
event — [above](#changing-a-vanilla-objects-baked-data).)

| Step | Since 1.3 | Through 1.2 |
|---|---|---|
| 1 | `ScriptableData.GetDataBlocks<EntityAuthoringDataBlock>()` | `DatabaseConversionUtility.GetPrefabList(Manager.ecs.pugDatabase)` |
| 2 | the block whose `prefab`'s `IEntityMonoBehaviourData.ObjectInfo.objectID` is the station | the `DatabaseConversionUtility.PrefabData` whose `ObjectInfo.objectID` is the station |
| 3 | `block.prefab` | `ObjectInfo.prefabInfos[0].ecsPrefab` |
| 4 | its `CraftingAuthoring.canCraftObjects` | its `CraftingAuthoring.canCraftObjects` |

`ScriptableData.GetDataBlocks` lives in `ScriptableData.dll`, which an asmdef
created before 1.3 may not reference — `ScriptableData.Addressables.dll` is a
different assembly and does not resolve the type. Both columns are verified in
game in single-player, the first by `caveling-divining-rod` on 1.3.0.2. On a
dedicated server the first column is measured up to the baked list: Complete
Tools edits nine stations' lists from its first `Update`, on 1.3.0.6 its server
log shows each edit made before the server world converted, and the conversion
bakes whatever the list holds when it runs
(`Pug.ECS.Conversion:InventoryConverter:SetupCanCraftBuffer:6`). On 1.3.1.3
(2026-12-20) a probe read the `CanCraftObjectsBuffer` of those nine stations'
prefab entities in the server world. Complete Tools had written items to five of
them in that session (Copper, Octarine, Galaxite, Solarite and the Relucite
Smithing Table), and all five held them; the Iron Workbench held the rod that
Caveling Divining Rod adds from its `Init`. A craft would not have shown that,
because a craft does not consult the station's list ([below](#a-craft-carries-the-objectid-the-server-checks-materials)).

**From the conversion pipeline above:** every conversion reads the authoring data
afresh, rebuilding the blob on each pass — so a `canCraftObjects` list mutated
from `Init` is read by the next per-world conversion, not lost to it. It needs no
re-entrancy guard: the loader calls each mod's `Init` once
(`PugMod.Loader:ModContainer:Init:3`). A guard is needed by an edit made from a
hook that runs per conversion — a `PostConvert` prefix, an `OnObjectTypeAdded`
handler.

### A craft carries the `ObjectID`; the server checks materials

At a crafting station, clicking a recipe sends the item's `ObjectID`, not a slot
or a name. Processing stations differ: their window sends a slot index
(`ActivateRecipeSlot`,
`Pug.Other:ProcessResourcesCraftingUI:ActivateRecipeSlot:13`). At a crafting
station the window calls `CraftItem(player, objectID, …)`
(`Pug.Other:CraftingUIBase:ActivateRecipeSlot:123`), which queues a craft action
built from that ID (`Pug.Other:InventoryHandler:CraftItem:12`). The crafting job
runs on the server, and on the client as predicted crafting
(`Pug.Other:ProcessCraftingJob:Execute:64`). It drops a craft from a non-admin
on a read-only (guest-mode) world (`Pug.Other:ProcessCraftingJob:Execute:7`),
then hands the ID to `InventoryUtility.Craft`
(`Pug.Other:ProcessCraftingJob:Execute:32`; dedicated server
`DedicatedServer/Pug.Other:ProcessCraftingJob:Execute:32`), whose gate is
`InventoryUtility.CanCraft`
(`Pug.Other:InventoryUtility:CanCraft(CraftingCD, …):2`): for a cooking pot its
two ingredients, for a station that consumes its own stack
(`craftingConsumesEntityAmount`) only that stack's amount, and otherwise the
output slot, the material tag and the materials the requested ID's recipe lists.
**None of these asks whether the station offers the item.** Read from the code,
not tried in game: a recipe the station's list does not carry would still be
crafted when the ID arrives, and an ID that means a different item on the server
would craft that item, at that item's cost. Which is why [where the ID comes from](#where-a-modded-items-objectid-comes-from)
matters in multiplayer.

### How a station window lays out the list: six slots, three windows

A station drawn by `SimpleCraftingUIContainer`
(`Pug.Other:SimpleCraftingUIContainer:1`) cuts its recipes into windows of six
slots — `MAX_RECIPES_PER_UI = 6`
(`Pug.Other:SimpleCraftingUIContainer:MAX_RECIPES_PER_UI:1`). `ShowCraftingUI`
walks the list in six-slot ranges and opens a window only for a range holding at
least one non-`None` entry
(`Pug.Other:SimpleCraftingUIContainer:ShowCraftingUI:18`); an empty range is
skipped and the windows after it close up. So the list index decides which range
an entry falls into, not which on-screen position it ends up in.

**The metal workbenches show their own list as one category among several.**
From Copper to Solarite, each workbench names every lower-tier workbench in
`CraftingAuthoring.includeCraftedObjectsFromBuildings` — Copper names Wood,
Solarite names Wood through Galaxite. The conversion appends those lists to the
station's own (`Pug.ECS.Conversion:InventoryConverter:SetupCanCraftBuffer:21`)
and records one `IncludedCraftingBuildingsBuffer` entry per list, the station's
own first (`Pug.ECS.Conversion:InventoryConverter:SetupCanCraftBuffer:27`).
`CraftingBuilding.OnSpawn` turns those into category ranges
(`Pug.Other:CraftingBuilding:OnSpawn:25-26`), and `ShowCraftingUI` then walks
only the active category, counting its six-slot ranges from the category's own
start. `OnSpawn` looks each included building up in the managed catalogue and
skips one it does not find without advancing the slot offset
(`Pug.Other:CraftingBuilding:OnSpawn:19-20`), so every later category's range
would shift by the skipped list's length — irrelevant for vanilla, relevant for a
modded workbench that names a building `objectsByType` lacks. The Wood workbench
and the Relucite Smithing Table (`VoidAltarWorkbench`) include nothing and show
one list. Two consequences:

- An entry added to a lower workbench's list also appears in that workbench's
  category on every higher one — the authoring list is shared, and each
  category's length is read from it at conversion.
- The six-slot arithmetic below applies per category, so for a metal workbench
  "slot 18" means the 19th entry of its *own* list, not of the merged buffer.

**Vanilla has three windows per view.** The container's window list is
serialized with three entries (`simpleCraftingUIs` in `Global Objects (Main
Manager).prefab`). A fourth range with at least one recipe in it logs `Not
enough SimpleCraftingUIs in SimpleCraftingUIContainer to show all recipes`
(`Pug.Other:SimpleCraftingUIContainer:ShowCraftingUI:22`) and its entries never
render — the recipe exists, it just has nowhere to appear. On 1.3.0.5 and in the
1.3.1.3 assets the own list of every metal workbench from Copper to Solarite
already holds 18 entries, so on those an appended recipe needs a fourth window.

**The vanilla lists use the windows as groups.** On those workbenches the first
window holds tools and gear and the second further stations, up to Galaxite
including the next tier's workbench; the third is mostly walls, floors and other
building pieces, though Copper's and Tin's also hold decoration and stations.
The Galaxite and Solarite benches leave the unused tail of their first and
second windows as `None`. So an appended entry lands in whatever range its
index falls into, and overwriting a gap moves an item into the group the gap
belongs to.

**Window titles are a separate per-station list, and a missing one warns every
frame.** `CraftingBuilding.buildingSpecificUISettings` names each window per
station (`CraftingUISettings.titles`), falling back to `defaultUISettings` for a
station it does not list. The window index is the range's position in the
category, empty ranges included — not the window's position on screen
(`Pug.Other:SimpleCraftingUIContainer:ShowCraftingUI:26`), so titles have to be
sized by range count. For a window index past the end of the titles, the
window shows the default title and logs `Missing title for crafting UI window
index …` (`Pug.Other:SmallTitleUIBackground:UpdateTextAndBackground:22`) — from
`SmallTitleUIBackground.Update` (`Pug.Other:SmallTitleUIBackground:Update:1`),
so once per frame while the station is open: one Complete Tools session logged
10733 of them before its windows had titles. A mod that adds a window should add
its title too.

**The titles live on the graphical prefab, out of reach of the authoring edits
above — so patch the getter, on a copy.** Both lists are serialized fields of
`CraftingBuilding` (`Pug.Other:CraftingBuilding:defaultUISettings:1`,
`Pug.Other:CraftingBuilding:buildingSpecificUISettings:2`), the station's
graphical `EntityMonoBehaviour`, not its authoring prefab, so the runtime edits
this chapter describes do not reach them. The title code asks
`CraftingBuilding.GetCraftingUISettings()`
(`Pug.Other:SmallTitleUIBackground:UpdateTextAndBackground:15`), which returns
the stored `CraftingUISettings` instance itself
(`Pug.Other:CraftingBuilding:GetCraftingUISettings:1`,
`Pug.Other:CraftingBuilding:GetCraftingUISettings:5`), a class instance rather
than a copy, so a write into it changes what every later caller gets. Whether it
is also shared between buildings is Unity's instantiation business and not shown
here; return a copy and the question does not arise. A Harmony postfix on
`GetCraftingUISettings` that returns a cached copy with the extra titles
appended works: measured in Complete Tools on 1.3.0.6, the warning count went
from 10733 to zero, and the added windows showed vanilla's `tools` title. Size
the copy from the live recipe list rather than from your own count, since
another mod may have appended entries too.

**Trap: `None` entries at the end of a category open an empty window when they
stop short of a six-slot boundary and another category follows.** The check
clamps a range to the buffer's length, not to the active category's end
(`Pug.Other:SimpleCraftingUIContainer:AnyAvailableRecipeInRange:3`, against
`Pug.Other:SimpleCraftingUIContainer:ShowCraftingUI:11`). On a workbench with
categories, an own list of 19 entries whose last one is `None` therefore has a
fourth range made of that entry and the first five of the next category, and
those are not `None`: the window opens. Its slots do stop at the category's end
(`Pug.Other:RecipesUI:GetRecipesLength:7`), and one is drawn only if the
window's `showEmptySlots` is set or `CraftingHandler.GetRecipeInfo` resolves it
to a valid object (`Pug.Other:RecipesUI:ShowContainerUI:23`,
`Pug.Other:CraftingHandler:GetRecipeInfo(int):1`), so the window stays empty. A
range filled up to its six-slot boundary with `None` does not reach the next
category and is skipped, and the last category in the buffer has no next one to
reach into.

Two mods here ran into it. The rod without a data block was most likely that
19th entry at the Iron Workbench on 1.3.0.2 ([above](#adding-an-item-and-making-it-craftable)). Complete Tools, on 1.3.0.6,
kept places for optional tools and left them as `None` while its option for them
was off, which ended the own lists of the Tin, Iron and Scarlet workbenches in
`None` entries (Iron's because the rod was switched off for that test); not
writing placeholders past the last real item removed the empty window. The
window itself was one of those Simple Crafting Pool Extender adds, but the check
is vanilla's: without spare windows the same range logs `Not enough
SimpleCraftingUIs` instead. (Until 2026-12-20 this paragraph listed the cause as
open.) The Wood workbench, which has no categories, opens none in that state:
measured on a 1.3.1.3 client (2026-12-20) with two `None` entries appended to
its list and five windows available, the range they formed was skipped and three
windows showed. From the code, its list does open one where it is shown as a
category of a higher workbench, because Copper's follows it there.

A fourth window needs more `SimpleCraftingUI` instances in the container. This
workspace's `simple-crafting-pool-extender` adds them: a postfix on
`SimpleCraftingUIContainer.Awake` clones the last entry up to a fixed ceiling of
five windows, and a second postfix on `CraftingCategoryNavigationUI.LateUpdate`
positions the navigation widget, whose offset vanilla hardcodes for one to three
windows only. DoubleChest carries a window patch of its own. A mod whose recipe
needs a fourth window depends on one of them.

The idiom of overwriting the first `None` — Extra Pouches and DoubleChest both
use it — falls back to appending once no `None` is left, and both test only
`objectID == ObjectID.None`, so either would also overwrite another mod's entry
that names its item through `moddedObjectID`.

## Adding an item to a vanilla loot table

Loot tables are baked like recipes. `LootTableConverter.Convert` builds the loot
blob from `Manager.mod.LootTable` in play mode
(`Pug.ECS.Conversion:LootTableConverter:Convert:5`), so a mod edits that list
before the conversion runs. CoreLib's `LootDropModule` does exactly this,
applied once per process by a prefix on `LootTableConverter.Convert`.
`AddNewDrop(LootTableID, DropTableInfo)` and `EditDrop` take the item by name
and resolve it through `API.Authoring.GetObjectID` inside that prefix;
`RemoveDrop` takes an `ObjectID`.

**That prefix runs too early for any name nobody has seeded, vanilla names
included.** Its first call — the only one that edits, since CoreLib then clears
its flag — comes in the startup conversion, and the loot table sits on
`MainAuthoringData`'s first child, `LootTable`, which the queue reaches before
the fifth, `PugDatabase`, enqueues the item prefabs. An unseeded modded name
enters the lookup only when its own prefab converts
(`Pug.ECS.Conversion:ObjectConverter:Convert:5`), so at that point `GetObjectID`
returns `ObjectID.None` and the drop goes in as `None`, never to be resolved
again; a drop registered after the startup conversion — from `Init`, say — is
never applied at all. A vanilla name fares no better, since vanilla names arrive
during the conversion too
(`Pug.ECS.Conversion:EntityMonoBehaviourDataConverter:Convert:6`), and a name
pre-seeded before the conversion ([below](#pinning-a-modded-items-objectid-seed-the-lookup-first)) resolves. Measured with Complete Tools,
which seeds its items for this reason, in a 1.3.1.3 client log of 2026-12-18:
CoreLib's `Adding new loot!` comes in the first conversion, before `PugDatabase
initialized`, and each seeded name resolves to its seed (`WoodSledge is 57218`).
The lookup itself was measured with a probe on 1.3.1.3 (client, 2026-12-20, full
mod set): at the first `LootTableConverter.Convert` it held 26 names, all of
them seeded by Complete Tools or Caveling Divining Rod, and no `Torch`; by the
first `Update` it held 2434, `Torch` among them, with `Convert` called only that
once. CoreLib 5.0.1 resolves a drop's name through that lookup alone, so a drop
that names a vanilla item, or a modded one nobody seeded, goes in as `None`.
Passing an `ObjectID` to `DropTableInfo` does not help: the constructor stores
its name and looks that up again. Seed the name first, as Complete Tools does for
its own. Through 1.2 the order was the other way round: the startup conversion
enqueued every item prefab ahead of the authoring prefab that carries the loot
table (read in 1.2.1.5), so the lookup was full by then; from 1.3.0.2 on it
enqueues the authoring prefab alone.

**The two lists in a table are rolled differently, and only one of them
tolerates an appended entry.**

| List | Rolled by | An appended entry |
|---|---|---|
| `lootInfos` (random drops) | `weight`, summed over the list at roll time (`Pug.Other:PugDatabase:GetRandomLoot(LootTableID, int, …):68`) | is weighed in correctly |
| `guaranteedLootInfos` | `accumulatedDropChance`, precomputed (`Pug.Other:PugDatabase:GetRandomLoot(LootTableID, int, …):18`) | is not reached |

`accumulatedDropChance` is computed by `LootTableBank.InitLoot`
(`Pug.Base:LootTableBank:InitLoot:1`) from `OnAfterDeserialize`
(`Pug.Base:LootTableBank:OnAfterDeserialize:1`), which the game calls when it
loads the table (`Pug.Mods:LootTable:Init:37`, from
`Pug.Other:ModManager:Init:114`) — before CoreLib's edit, which runs at
conversion. So a `LootInfo` appended afterwards keeps its default of 0, while
the existing entries' accumulated values already run up to 1 over a roll drawn
from `[0, 1)`: the appended entry is never reached, whatever value it is given.
CoreLib's `AddDrops` appends every added drop to both lists, skipping one
already present, and computes no `accumulatedDropChance`. For an ordinary random
drop the guaranteed copy is therefore inert and the random copy works; a drop
meant to be guaranteed is never guaranteed — it arrives only through its random
copy, at its weight's odds. Measured with a probe mod on a 1.3.1.3 dedicated
server (2026-12-20), 100,000 rolls per table, the drop added through CoreLib
5.0.1 with `isGuaranteed` set: with weight 0, so that only the guaranteed copy
could produce it, it never came up, neither in a table that has guaranteed
entries (`SlimeBoss`) nor in one that has none (`LargeWoodenDestructible`); with
the table's average weight it came up in 20.7 % of the rolls of `Bosslarva`,
which is what the random copy alone predicts. A control entry with an
`accumulatedDropChance` of 1, inserted at the *front* of the guaranteed list,
came up every time; behind entries that already reach 1 it would not be reached.

**A weight is not a percentage.** The `editorVisualDropChance` shown beside
each entry in the asset is derived from the weight, the list's total weight
and the table's average unique-drop count, so the weight that yields a target
chance depends on the table it is added to.

## ScriptableData blocks: addresses and order

`EntityAuthoringDataBlock` above is one of many `ScriptableDataBlock` types;
map-marker icons, text and skins are others. What follows holds for all of
them, and matters as soon as anything stores a reference to a block.

**A block's identity is its address.** `DataBlockAddress` is a `Guid` overlaid
on two `long`s, `m_low` at offset 0 and `m_high` at offset 8
(`ScriptableData:DataBlockAddress:5-16`). A block asset stores those two fields, so writing
one by hand means taking the GUID's .NET byte layout — the byte order Python's
`uuid.UUID(...).bytes_le` produces — and reading bytes 0–7 and 8–15 each as a
signed little-endian 64-bit integer. Verified on 1.3.0.2: five assets written
that way registered under exactly the intended addresses. A saved reference —
a map marker's icon, for one ([world and mechanics](world-and-mechanics.md#since-13-a-user-markers-icon-is-a-data-block)) — holds this
address and nothing else.

**A runtime block created without an address gets a new one on every launch.**
`CreateRuntimeInstance<T>(modId)` passes `DataBlockAddress.NewAddress()`
(`PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long):3`), which
is `Guid.NewGuid()` (`ScriptableData:DataBlockAddress:NewAddress:3`). So no
saved reference can name such a block by its address: in a probe mod on 1.3.0.2,
markers placed with a runtime icon lost it at the next restart — observed,
without a recorded test. That concerns references by address only. An item built
on a runtime block survives a restart in a save because the save does not trust
its `ObjectID`: world and character saves carry each modded item's name and are
renumbered by name on load ([how a modded item gets its ID](#where-a-modded-items-objectid-comes-from)), which is how
caveling-divining-rod's random-address block persisted before the rod moved to a
fixed address and a seeded ID.

**The two-argument form is there to replace a block, not to create one.**
`CreateRuntimeInstance<T>(modId, address)` passes `overloadExisting: true`
(`PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long, DataBlockAddress):3`).
The new block's own address is then a SHA-256 over the mod's GUID and the given
address (`PugMod.Loader:RuntimeDataBlocks:GetInstanceAddress:4`), and the given
address is recorded as its `m_overload`
(`PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long, DataBlockAddress, …):20`),
declaring it an overload of the block at that address. What that does depends on
whether such a block exists:

- **One does.** `ScriptableData.Initialize` resolves the given address to the
  runtime block (`ScriptableData:ScriptableData:Initialize:67-79`) and leaves
  the original out of every runtime list
  (`ScriptableData:ScriptableData:Initialize:23-29`): the call replaces it. Seen
  on 1.3.1.3 with a shipped asset (the mod Beating Dummy, log line `data block
  TrainingDummy resolved to Dummy`), and measured with runtime blocks by a probe
  mod on a dedicated server (2026-12-20), one replacing another runtime block
  and one the game's own map-marker icon `UserMarker1_Cross`: each address
  resolved to the replacement, and the typed list held the replacement and not
  the original. The icon replacement stood first in its list, with its own mod's
  loader, not where `UserMarker1_Cross` had been.
- **None does.** Up to 1.3.0 the block registered under its hashed address and
  worked like any other. **Since 1.3.1 it is left out of every runtime list,
  without a warning.** Only what a block without an overload resolves to goes
  into the runtime lists (`ScriptableData:ScriptableData:Initialize:24-29`), so
  nothing that walks a list finds it, the item conversion included; a lookup by
  its hashed address still does. The only trace is the gap between
  the two numbers in `Initialized <n> (active: <m>) data blocks`, and each
  replaced block adds one to it. Observed on 1.3.1.3: caveling-divining-rod
  loaded without an error and its rod was not in the game.

**The three-argument form creates a new block at a fixed address.** With
`overloadExisting: false` it stores the given address unhashed and declares no
overload
(`PugMod.Loader:RuntimeDataBlocks:CreateRuntimeInstance(Type, long, DataBlockAddress, …):24`).
It is public only since 1.3.1, so a build that calls it does not compile on
1.3.0. Verified on 1.3.1.3 with two mods and thirteen items. A shipped asset
avoids the question and works on both: it registers under the `m_address` it
carries.

**Within one loader, blocks are sorted by address.** Every loader's set is
sorted as it loads (`ScriptableData:ScriptableData:LoadAsync:21` async,
`ScriptableData:ScriptableData:Load:19` sync), and
`ScriptableDataBlock.CompareTo` compares addresses
(`ScriptableData:ScriptableDataBlock:CompareTo:11`). `Initialize` then walks the
loaders in registration order (`ScriptableData:ScriptableData:Initialize:8`) and
appends each set to the typed lists (`AddDataBlocksToRuntimeLists`,
`ScriptableData:ScriptableData:AddDataBlocksToRuntimeLists:1`). So a mod that
wants the blocks it ships as assets in a particular order gives them ascending
addresses. Each mod's runtime blocks sit in a loader of that mod's own
(`PugMod.Loader:RuntimeDataBlocks:AddMod:5`) and are sorted there in the same
way: one created with the three-argument form follows the address it was given,
one created with the two-argument form follows the hash above. The comparison is
unsigned, so a block whose address starts with `a` sorts after one that starts
with `7`: `Guid.CompareTo` casts the first 32-bit field to `uint` in the
`mscorlib.dll` that the 1.3.1.3 client and dedicated server both ship (decompiled
for this question, it is not part of the checkout), and the game's own eight icon
blocks, whose addresses start with `0e` to `f9`, stood in that order in the typed
list on a dedicated server (2026-12-20).

**Across loaders, the order is not fixed by the code.** The addressables
loader, which holds the game's own blocks, registers from an
`AfterAssembliesLoaded` callback
(`ScriptableData.Addressables:ScriptableDataAddressables:Init:6`), and so does
every installed mod: `Manager.EarlyInit`, another `AfterAssembliesLoaded`
callback, loads the mods and registers their loaders
(`Pug.Other:Manager:EarlyInit:92`). Unity guarantees no order between
`[RuntimeInitializeOnLoadMethod]` callbacks of one load type. That fits one run
on 1.3.0.2 whose log listed every mod loader before the game's, with the
map-marker dialog showing a mod's icons in front of the game's — observed
without a dedicated test, and recorded in map-markers-enhanced's ADR 001; its
`docs/manual-tests.md` ("Icon order and scrolling") logged `moved 13` of 13
icons, so none was in its final place before that mod moved them. Do not build
on either order.

**`TryGetDataBlocks<T>` and `GetDataBlocks<T>` hand out the live typed list.**
`GetDataBlocks<T>` returns what `TryGetDataBlocks<T>` does
(`ScriptableData:ScriptableData:GetDataBlocks:4`). The `IReadOnlyList<T>` it
returns is the `List<T>` the registry itself keeps
(`ScriptableData:ScriptableData:TryGetDataBlocks(IReadOnlyList<T>):6`, created
at `ScriptableData:ScriptableData:AddDataBlocksToRuntimeLists:26`), so a caller
that casts it back to `List<T>` can reorder it in place — and every later reader
sees the new order until the next ScriptableData load. That load's `Reset`
empties the registry's dictionaries (`ScriptableData:ScriptableData:Reset:1-7`),
not the lists they held, and the rebuild creates a new list per type
(`ScriptableData:ScriptableData:AddDataBlocksToRuntimeLists:26`) in load order —
each loader's blocks sorted, the loaders in registration order; the reordered
list is left behind rather than emptied, so a caller still holding it keeps
seeing the old order, while one that asks again gets the new list. Reordering
this generic typed list leaves runtime IDs alone: they come from a separate
untyped list and lookup
(`ScriptableData:ScriptableData:AddDataBlocksToRuntimeLists:34-35`, read at
`ScriptableData:ScriptableData:TryGetRuntimeID(ScriptableDataBlock, Type, …):5`
and `ScriptableData:ScriptableData:TryGetDataBlock(int, Type, …):5`), and lookup
by address uses a dictionary of its own
(`ScriptableData:ScriptableData:TryGetDataBlock(DataBlockAddress, …):5`). The
non-generic `TryGetDataBlocks(Type, …)` is a different matter: it hands out that
untyped list itself, just as live
(`ScriptableData:ScriptableData:TryGetDataBlocks(Type, …):2-6`), so reordering
it would change which block a runtime ID resolves to
(`ScriptableData:ScriptableData:TryGetDataBlock(int, Type, …):10`) while the
lookup keeps the old indices. Verified on 1.3.0.2: a Harmony prefix that moved a
mod's map-marker icons to the end of the generic list, before the dialog read
it, put them behind the game's icons (map-markers-enhanced,
`docs/manual-tests.md`, "Icon order and scrolling"). This is an implementation
detail; a later version could hand out a copy.

## Naming objects: `ObjectID`, `ObjectType` and class names

**Constant names are not derivable.** `ObjectID.IronWorkBench` capitalises the
B. Neither the in-game name nor the spelling of a sibling constant tells you how
a given constant is written — read it out of the enum instead of reconstructing
it. A wrong constant is at least a compile error, so this one fails loudly.

**Trap: the same identifier exists in unrelated enums.** `ObjectID.Slime` is
`1630`; `AreaLevel.Slime` is `0`. A grep hit proves the name exists, not that
you found the enum you meant — and picking the wrong enum fails *silently*,
which makes it the more expensive of the two mistakes.

**Trap: one identifier, three different things.** `DiggingSpot` resolves to a
`LootTableID` enum value (`50`), an `ObjectID` enum value (`5530`) **and** an
`EntityMonoBehaviour` class, with numerically unrelated values. (`ObjectType`
has no `DiggingSpot` member at all — which is its own reminder that "the enum I
expected" is a guess until read.) Confirm which of the three a search hit
belongs to before using its number.

**Biome variants split one logical object over several ObjectIDs.** Digging
spots occupy `5532`–`5536` for five biome variants beside the generic `5530`,
while CK's own checks (`objectID == ObjectID.DiggingSpot`, all three of them:
`Pug.Other:PlacementHandlerDigging:CanPlaceObjectAtPosition:131`,
`Pug.Other:PlacementHandlerSeeder:CanPlaceObjectAtPosition:116` and
`Pug.Other:HoeSlot:Dig:82`, and in the server build
`DedicatedServer/Pug.Other:PlacementHandlerDigging:CanPlaceObjectAtPosition:131`,
`DedicatedServer/Pug.Other:PlacementHandlerSeeder:CanPlaceObjectAtPosition:116`
and `DedicatedServer/Pug.Other:HoeSlot:Dig:82`) test only the generic one.
Filtering on a single `ObjectID` then produces a mod that works in one biome and
not in another — which reads like a bug everywhere except at the filter. Biome
variants are common but not universal, so the rule is: **check the enum
neighbourhood before filtering on one ObjectID.**

## `PugDatabase.objectsByType` and the `(objectID, variation)` key

At runtime the catalog is `PugDatabase.objectsByType`, a
`Dictionary<ObjectDataCD, ObjectInfo>`. The key is **not** just the objectID:
`ObjectDataCD.Equals`/`GetHashCode` (in `Pug.ECS.Components`) include the
`variation` field, so the dictionary is keyed on the pair `(objectID,
variation)`.

That makes dictionary membership a genuine discriminator:

| Key state | Meaning |
|---|---|
| `(id, v)` present in `objectsByType` | **DB-authored** variation — it exists in the baked catalog |
| `(id, v)` absent | **Runtime-assigned** variation — created during play (cattle colours and similar), never authored |

**Trap: you cannot probe for a variation's existence via the getters.**
`PugDatabase.GetObjectInfo(id, v)` and `TryGetObjectInfo` **fall back to
variation 0** for an unauthored variation. They never return null for a valid
objectID, so "call it until it fails" does not enumerate a colour set — the only
"does this variation exist" signal is a direct lookup in `objectsByType`.

**Non-zero variations are common, and mixed.** An in-game sweep on 1.2.1.4
found roughly 600 DB-authored non-zero keys spread over 204 objectIDs (about
395 of the entries being `PlaceablePrefab`). They are not all cosmetic: the set
mixes paintable decor with pure state-junk — chest open/closed states (driven
by `variationToToggleTo` / `variationIsDynamic`) and seed growth stages. Any
catalog that enumerates variations needs a filter, not an assumption.

**Two fields look like a variation count and are not.**
`RandomObjectEnabler.variations` and `Pug.Sprite.SpriteAsset.staticVariantCount`
are appearance-randomisation mechanisms for sprites and GameObjects; neither
ever sets `ObjectDataCD.variation`, so both are irrelevant to discovering which
variations an object has. Do not re-chase them as a variant-count source — the
real palette source for cattle is the `PossibleChildVariation[]` property below.

### Trap: `ObjectDataCD.amount` is not a stack size everywhere

The struct's `amount` field is double-purposed. For **equipment**,
`amount` carries **durability**, not a stack count — a break check reads
`objectData.amount <= 0` immediately after a durability reduction, and
`DurabilityCD` keeps only the maximum. Counting a full-durability piece of
equipment as a stack of 50 is a real bug class: item-checklist hit it during
development, for a hat, before its first release.

The equipment/durability case is read from the code; establish which meaning
applies to the objects you enumerate before reading the field.

**On an object that shows a world label, `amount` is the label's visibility
state** — and still the drop count, which is where the two meanings collide.
`WorldLabel` hides the label at `0`, shows it at `1` only while the object is
the player's current interactable, and always otherwise
(`Pug.Other:WorldLabel:UpdateWorldText:5`,
`Pug.Other:WorldLabel:UpdateWorldText:9`); the Hover check compares against the
object's first `InteractableObject` found with `GetComponentInChildren`, so one
on a child counts. The sign window's toggle writes it through the
`SetWorldLabelVisibility` RPC, whose server handler sets `amount` on whatever
entity it is handed, with no type check (`Pug.Other:ServerSystem:OnUpdate:318`)
— and drops it, like the text RPC, from a player without admin rights on a
guest-mode world (`Pug.Other:ServerSystem:OnUpdate:44`; see [multiplayer and server](multiplayer-and-server.md#who-is-allowed-to-change-things-admin-level-and-guest-mode)).
A freshly placed sign starts at `1` — the sign prefabs' `initialAmount`, which
the conversion writes into `amount`
(`Pug.ECS.Conversion:ObjectConverter:Convert:15`) — which is why Hover is what a
new sign shows.

An object that drops itself when mined drops `max(1, amount)` unless the entity
has `AlwaysDropOneCD` (`Pug.Other:DropSelfJob:Execute(Entity, …):15`, in
`DropLootSystem.DropSelfJob`). A label set to "always" sits at `2`, so without
that component it would drop two. Vanilla pairs the two: in the 1.3.0.4 assets
the entity prefabs carrying `DescriptionAuthoring` (the label text) and those
carrying `AlwaysDropOneAuthoring` are the same 80 — 77 chest entities and the
three text signs. The locked chests are the exception on both counts: the ten
`Locked*ChestEntity` prefabs and three `…_TitanTempleScene_*` variants of them
carry neither component. A mod that gives a label to an object that had none has
to add `AlwaysDropOneCD` as well, and first, so that no partial failure of the
rest leaves the label without it. How such an object is made labelled at all is
in [prefabs and rendering](prefabs-and-rendering.md#editing-a-vanilla-graphical-prefab-at-bake-time).

### Trap: `ObjectType.NonUsable` is where the raw materials live

Excluding `NonUsable` as engine junk silently drops every ore, bar, raw wood,
scrap and plain Wood from a catalogue. Measured on 1.2.1.4 the type held **126**
entries: **117** real materials, all of which carry an icon, and **9** internal
engine entities with neither an icon nor a localised name (four territory
spawners, `TheCore`, the `DroppedItem` entity, and three boss-statue prefab
stubs).

Filter on icon presence, not on the type:

```csharp
if (objectType == ObjectType.NonUsable && smallIcon == null && icon == null)
    continue;   // internal engine entity, not an item
```

The 117/9 split is pinned to 1.2.1.4; the predicate is not. Note that
ItemBrowser's `ObjectUtility.IsNonObtainable` does not exclude `NonUsable` at
all, so it is no substitute for this filter.

## Variations and paint

Player-applied paint colours are DB-authored variations. Fourteen paintbrushes
apply them, occupying a contiguous `ObjectID` block **70–83** in `Pug.Base`,
and the enum constant name *is* the English colour:

| ObjectID | Name | | ObjectID | Name |
|---|---|---|---|---|
| 70 | `PaintBrushRed` | | 77 | `PaintBrushBlack` |
| 71 | `PaintBrushYellow` | | 78 | `PaintBrushOrange` |
| 72 | `PaintBrushGreen` | | 79 | `PaintBrushCyan` |
| 73 | `PaintBrushPurple` | | 80 | `PaintBrushPink` |
| 74 | `PaintBrushBlue` | | 81 | `PaintBrushGrey` |
| 75 | `PaintBrushBrown` | | 82 | `PaintBrushPeach` |
| 76 | `PaintBrushWhite` | | 83 | `PaintBrushTeal` |

The brush side is `struct PaintToolCD { int paintIndex; }`
(`Pug.ECS.Components`): painting writes `(PaintableColor)paintIndex` into the
painted entity's `PaintableObjectCD.color`
(`Pug.Other:PaintToolSlot:PlaceItem:28`). So `paintIndex` runs in
`PaintableColor` order, not in the `ObjectID` order of the table above —
`PaintBrushRed` carries 3, `PaintBrushYellow` 1 (the brush prefabs in the
1.3.1.3 assets). That it **is** the `variation` the painted item takes is
measured, not read from the code: in game `paintIndex` ran **1–14** and matched
the item variations 1:1 — no off-by-one. Read it with
`PugDatabase.TryGetComponent<PaintToolCD>(brushOd, out var pt)`.

**`PaintableObjectCD` is the clean cosmetic filter, and it carries the colour.**
Its presence marks objects the player can paint, which is exactly what separates
real colour variants from the chest/seed state-junk above. It is not an empty
marker: it holds one field, `[GhostField] public PaintableColor color`. Note the
namespace — and note that `Pug.ECS.Components` is not one: `PaintableObjectCD`,
`PaintToolCD` and `PaintableObjectSerializedCD` all sit in the **global**
namespace, `Pug.ECS.Components` being the assembly they ship in. No `using`
reaches them and none is needed. The genuinely namespaced type in this section
is `ObjectPropertiesCD` — `Pug.Properties`, in `PugProperties.dll`.

To display a real colour name instead of "variation 7", read that field and name
its enum value — `paintable.color.ToString()`. `PaintableColor` (`Pug.Base`)
spells the colours out: `Unpainted`, then `Yellow`, `Green`, `Red`, `Purple`,
`Blue`, `Brown`, `White`, `Black`, `Orange`, `Cyan`, `Pink`, `Gray`, `Peach`,
`Teal`, closed by a `__max__` sentinel you should filter out. The result is an
English colour word, which you then run through your own localisation terms —
see [Localisation](localisation.md).

There is no need to go via the brushes for this. Enumerating `ObjectID` 70-83,
reading each brush's `PaintToolCD.paintIndex` and matching it back is a longer
route to the same word, and it breaks if the brush block ever moves.

**Reading a list-valued property** goes through
`Pug.Properties.ObjectPropertiesCD.TryGetList<T>`. The cattle breeding palette
is one of these:

```csharp
properties.TryGetList(239678920, out NativeArray<BreedStateCD.PossibleChildVariation> value,
    (AllocatorManager.AllocatorHandle)Allocator.Temp);
```

The element type is nested in `BreedStateCD`, which is itself in the global
namespace — `ObjectPropertiesCD` is the component you call `TryGetList` on, not
the declaring type. The id is the constant
`Pug.Properties.PropertyID.Breed.PossibleChildVariations` (plural), `239678920`.
`ObjectPropertiesCD` needs `PugProperties.dll` in your runtime asmdef's
`precompiledReferences`, and the element type needs the assembly `BreedStateCD`
ships in — `Pug.ECS.States.Components.dll` on 1.3.1.3, `Pug.ECS.Components.dll`
on 1.3.0.6 — so an asmdef whose reference list predates the move lacks it. Check
for both before assuming the types are reachable.

**Floors and walls are tilemap, not entities**, so per-colour tracking of a
painted floor is not an entity query — only placeable *entities* (rugs and
similar furniture) can be counted that way. See [World and mechanics](world-and-mechanics.md)
for the tile side.

## Item level and sell value

Both of these are easy to get wrong straight from `ObjectInfo` field names.

### Level: `ObjectInfo.level` is dead

`ObjectInfo.level` is a legacy field — **read nowhere** in the game, and broadly
0. The live value is the ECS component `LevelCD`:

```csharp
int level = PugDatabase.TryGetComponent<LevelCD>(od, out var cd) ? cd.level : 0;
```

Not every object carries `LevelCD`: the conversion adds it for every prefab
with `AreaLevelAuthoring` (`Pug.ECS.Conversion:AreaLevelConverter:Convert:3`),
which levelled gear and creatures both have — so "has `LevelCD`" does not mean
"is gear". For an item without it, 0 is the correct answer, not a lookup failure.

`LevelCD` is the prefab's base level. An upgraded item's current level is its
`variation`, and that is what the tooltip's item-level line shows: `LevelCD`,
replaced by the variation when it is above 0, plus one in the upgrade preview
(`Pug.Other:StatsRenderingUtility:RenderItemTitle:5-6`).

**The pet "level" in the tooltip is a different number entirely.** It is
pets-only, computed per instance from XP (`SlotUIBase.GetLevel` →
`PetExtensions.GetLevelFromXP(amount)`), and unrelated to the catalog level.

### `sellValue == -1` means "auto-compute", not "unsellable"

A negative `sellValue` is a signal to derive the value, not a flag for an item
that cannot be sold. `GetCoinValue` returns 0 outright when
(`Pug.Other:InventoryUtility:GetCoinValue(PugDatabase.DatabaseBankCD, …):10`):

- `PugDatabase.HasComponent<CantBeSoldCD>(od)`, **or**
- `rarity == Legendary` — legendaries return value 0, **or**
- the item is missing from the database bank — a 1.3 modded item without its
  data block ([above](#adding-an-item-and-making-it-craftable)).

An authored `sellValue` of exactly 0 also sells for nothing, through the steps
below. For everything else the value is derived:

1. `GetRaritySellValue(rarity) = 1 + max(0, (int)rarity) * 5` is the base.
2. If `info.sellValue >= 0`, that value is used directly and steps 3–6 are
   skipped; step 7 still applies.
3. If `info.sellValue < 0`, the two cases diverge — and they are exclusive,
   not additive:
   - **cooked food** (`CookedFoodCD`): the value **is** the sum of the
     two ingredients' own values, resolved recursively via
     `CookedFoodCD.GetPrimaryIngredientFromVariation` /
     `GetSecondaryIngredientFromVariation`. The base plays no part and the fold
     in step 4 never runs.
   - **everything else**: `GetRaritySellValue(ingredientRarity) * amount`
     summed over `requiredObjectsToCraft`, **skipping any ingredient whose own
     `sellValue` is 0**.
4. For the craft case, when that sum is greater than zero, it is folded with the
   base as `round(max(1, base * 0.3) + extra)`.
5. **Levelled items add their upgrade cost** — in the craft case only, the
   cooked-food branch never reaches it. When `variation > 0` and the item
   carries the upgrade tag, every step from its base level + 1 — the prefab's
   `LevelCD`
   (`Pug.Other:InventoryUtility:GetCoinValue(PugDatabase.DatabaseBankCD, …):50`)
   — up to its `variation`, its current level, contributes — not the whole
   upgrade table:
   `AncientCoin` entries by their amount directly, everything else by
   `GetRaritySellValue(rarity) * amount`, **skipping any entry whose own
   `sellValue` is 0** just like the craft-ingredient case above — and a
   quarter of that total is added, `round(upgradeTotal * 0.25)`. Omit this and
   every upgradeable item comes out short.
6. Finally an objectID-seeded jitter,
   `Random.CreateFromIndex((uint)objectID).NextFloat(-0.1, 0.1)`, and a
   `max(1, …)` floor. The seed is the objectID, so the jitter is deterministic
   for a given ID — the same in every session for a vanilla item or a seeded
   modded one, while a counter-assigned modded item's value moves whenever its
   ID does ([where the ID comes from](#where-a-modded-items-objectid-comes-from)).
7. **This is the sell path (`buy == false`); the floored value is then
   multiplied by the stack's `amount`** when the item `isStackable`, or by 1
   otherwise: `num * (isStackable ? objectData.amount : 1)`. `GetCoinValue`
   returns the value of the whole stack, not of a single unit, on this path —
   a reader stopping at step 6 comes out low by that factor. With `buy ==
   true`, step 7 never runs: `GetCoinValue` returns earlier via
   `round(max(1, num) * 5 * buyValueMultiplier)` instead. For cooked food the
   ingredient values of step 3 are computed with the same `buy` flag
   (`Pug.Other:InventoryUtility:GetCoinValue(PugDatabase.DatabaseBankCD, …):22`),
   so on the buy path they are already buy prices when the ×5 applies again.

The authority is the game's own `InventoryUtility.GetCoinValue`. moorowl's
ItemBrowser carries a readable port of it, `GetValue`
(`ItemBrowserPackage/Scripts/Utilities/ObjectUtility.cs`, alongside
`GetBaseLevel` and `GetRaritySellValue`) — useful to read, but it lacks the
upgrade-cost term of step 5 and the stack factor of step 7, and its check for
unsellable items never fires, for the reason below.

**Trap: `PugDatabase.HasComponent<T>` is always false for an authoring type.**
It takes any `T` and asks the converted prefab entity
(`Pug.Other:PugDatabase:HasComponent(ObjectDataCD):5`), where a converter has
put the `*CD` component and not the authoring one. So
`HasComponent<CantBeSoldAuthoring>(od)` compiles, throws nothing and returns
false; ask for `CantBeSoldCD`. Measured in item-checklist on 1.3.1.3, whose copy
of that port asked for `CantBeSoldAuthoring` and `CookedFoodAuthoring`: 6020 of
its 8456 compared rows (all but pet skins and cattle) differed from
`GetCoinValue`, 6017 of them dishes and three of them coins; with the two `CD`
types none did. The missing upgrade term cost nothing there, because a catalogue
lists upgradeable gear at variation 0.

All the types involved — `LevelCD`, `CantBeSoldCD`, `CookedFoodCD`, and
`Unity.Mathematics`' `math` and `Random` — compile inside the RoslynCSharp
sandbox; `Unity.Mathematics` needs to be referenced by your runtime asmdef. See [the load-time sandbox](sandbox.md).

## Display names for foreign-mod items

Any mod that enumerates `objectsByType` will hit items from *other* mods, and a
foreign mod that ships no I2 display term produces a null name — the same null
CK itself renders as `missing: Items/Mod:Name` in its tooltip.

| Call | Result for a term-less foreign item |
|---|---|
| `PlayerController.GetObjectName(buf, localize: true).text` | **`null`** — I2 `LocalizationManager.GetTranslation` returns null for a missing term |
| `PlayerController.GetObjectName(buf, localize: false).text` | the raw term path, e.g. `Items/Mod:Name` — never null |
| `API.Authoring.ObjectProperties.TryGetPropertyString(objectID, "name", out var n)` | `"Mod:InternalName"` — available regardless of localisation |

(I2 internally does `Term.Replace(':', '_')` on lookup, and `PugText.ProcessText`
turns the resulting null into `"missing: " + term`.)

**The fallback that produces something readable** is the third row: take the
`ObjectProperties` `"name"` string, strip the mod prefix up to the first `:`,
strip any CoreLib `$$N` suffix, then split the remaining PascalCase into words —
`Mod:WorkbenchChestExtra` becomes `Workbench Chest Extra`. That is strictly
better than falling back to the objectID: a **modded** `ObjectID.ToString()`
yields only the number, because there is no enum constant for it.

That last point is also a useful test in the other direction: an objectID whose
`ToString()` is **all digits** is modded. Every vanilla ID is a named enum
constant.

### CoreLib workbench chains are a mesh, not a tree

Mods that add crafting stations via CoreLib use
`CoreLib.Submodule.Entity.WorkbenchDefinition` (in the `CoreLib` assembly — one
asmdef, so referencing `CoreLib` is enough). Enumerating them is sandbox-safe:

```csharp
foreach (var mod in API.ModLoader.LoadedMods)
    foreach (var def in mod.Assets.OfType<CoreLib.Submodule.Entity.WorkbenchDefinition>())
        …
```

`WorkbenchDefinition.relatedWorkbenches` (runtime:
`ModCraftingAuthoring.includeCraftedObjectsFromBuildings`) is what makes opening
any one station show a single unified crafting UI with the I/II/III tabs.

**Trap: it is a mesh, not a chain.** Sibling workbenches reference the *named
base* workbenches as well, so the naive filter "this objectID is referenced by
another workbench ⇒ it is an internal continuation page" wrongly swallows the
real, user-facing base stations. Internal page objects (a mod's
`Workbench…Extra` / `Workbench…Next` entries) ship no display term and are
**leaves** — their own `relatedWorkbenches` is empty. The precise test for an
internal page is therefore: a *referenced* chain member that is a **leaf or
term-less**.

The CoreLib root workbench (`CoreLib:RootModWorkbench$$N`, "contains all modded
items") is a special case: it aggregates every mod workbench through each
entity's **`bindToRootWorkbench` flag**, not through `relatedWorkbenches`. Skip
it when walking the mesh.

## Script fileIDs in prefab YAML

When a mod prefab references a MonoBehaviour, the YAML line is
`m_Script: {fileID: …, guid: …}` — and the two halves have completely different
portability.

| Field | Scope | Rule |
|---|---|---|
| `fileID` | portable | Derived from the namespace and the class name. Identical on every install and every SDK clone. |
| `guid` | depends on the clone's import | The `.meta` GUID of the DLL (e.g. `Pug.Other.dll.meta`), which the SDK does not track for game DLLs: Update Game Files seeds it from `MetaFiles.zip`, with an outdated GUID, only when no `.meta` exists, and the asset import replaces it with the export's. Two clones agree once both have run the import — [mod anatomy](mod-anatomy.md#the-two-guids-and-the-rules-for-hand-created-files). |

For a **game-DLL component**, Unity computes the fileID as the first 4 bytes,
little-endian signed int32, of `MD4("s\x00\x00\x00" + namespace + className)`
— empty namespace for global types.

**`namespace + className` is a plain concatenation, with no dot between them.**
`Affixes.Authoring` + `AffixAuthoring` is hashed as
`Affixes.AuthoringAffixAuthoring`, not as the dotted full name. Reading it the
other way is correct for every type that has no namespace and wrong for every
type that does — which is the worst available failure shape, because the table
keeps working most of the time and quietly resolves the wrong class the rest of
it. Measured against 1,647 known-good rows: 90.41 % correct with the dot,
100.00 % without. Where those rows came from, and on which build, was not
recorded; the anchors below are what can be re-checked.

Verified anchors — note that the first three are all **global** types, so they
pass either way and cannot catch the mistake. Calibrate against the last two:

| Type | fileID |
|---|---|
| `UIScrollWindow` | `197547074` |
| `ScrollBar` | `-277093456` |
| `ScrollBarHandle` | `-1490357010` |
| `Affixes.Authoring.AffixAuthoring` | `-1102179062` |
| `LootingProgress.Authoring.LootProgressAuthoring` | `-2121339178` |

The general lesson outlives this particular hash: **an anchor set that only
contains the easy case validates nothing.** Pick anchors that would come out
differently under the mistake you are trying to rule out.

For **a mod's own MonoBehaviours** there is usually no hash: they use
`fileID: 11500000`.

**Trap: that only holds for the class whose name matches the filename.** Unity
gives `11500000` to the one type it considers the file's script. A *second*
`MonoBehaviour` declared in the same `.cs` gets an MD4-hash fileID like a game
type — and prefab wiring against it then fails **silently**, with the component
simply never bound. Nothing in the Editor or the build complains.

The rule that avoids the whole class of problem: **one `MonoBehaviour` per
file, named after the file.**

One named exception is safe: an **abstract** `MonoBehaviour` base is
prefab-neutral. Unity serialises inherited public fields by name and never
instantiates the base, so hoisting shared serialized fields into an abstract
base needs no prefab change at all.

**Never copy a `guid` out of another repo's prefab.** The fileID transplants
cleanly; the GUID does not — read yours from any existing game-component
reference in your own prefab.

**Do not hand-hash.** A generated `{fileID: className}` map of this shape covers
every MonoBehaviour/ScriptableObject-derived game type, produced from the
decompile and aborting on any hash collision rather than guessing — an earlier
hand-maintained table had eyeballed-and-wrong entries, which is exactly the
failure mode the generated map removes. Generating one is a scripting job of its
own; see [Reverse engineering](reverse-engineering.md) for producing the decompile it reads.

If you ever do need the hash by hand (no decompile available): **MD4 is often
disabled** in OpenSSL 3 and on macOS, so `hashlib.new('md4')` may simply fail
— use a pure-Python MD4 implementation, and always validate a new computation
against a known anchor from your own prefab before trusting derived values.

### Sprite references: the fileID is the sprite's `internalID`

A prefab references a sub-sprite of a sheet the same way, with a third kind of
fileID:

```yaml
m_Sprite: {fileID: <internalID>, guid: <sheet guid>, type: 3}
```

The `guid` is the sheet's; the `fileID` is that sub-sprite's `internalID` from
the sheet `.meta`. How Unity itself assigns an `internalID` when a sheet is
sliced in the Editor is not a documented algorithm. A sprite-sheet generator can
author each `.png.meta`'s `internalID` deterministically instead — this
repository's derives it **from the sprite's name**, as a signed int32 taken from
the first 4 bytes, little-endian, of `SHA1(final sprite name)`, with a pin table
to override the hash where one is needed — so that a regenerated sheet keeps
every reference resolvable.

Two consequences follow for a sheet built that way:

- **Regenerating a sheet is safe** as long as the names do not change. Every
  sprite keeps its ID, and every prefab reference keeps resolving.
- **Trap: renaming an unpinned sub-sprite breaks every prefab reference to it,
  silently.** The new name yields a new `internalID`; the prefab still carries the
  old one, and the result is a missing or wrong sprite with no error anywhere. A
  rename is therefore never a one-step operation — pin the old ID, or update
  every `m_Sprite` fileID that referenced the sprite with it.

The practice of editing prefab YAML itself — nesting, variants, what the Editor
will and will not preserve — belongs to [Prefabs and rendering](prefabs-and-rendering.md).
