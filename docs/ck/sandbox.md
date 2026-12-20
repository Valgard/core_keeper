# The load-time sandbox

A Core Keeper mod ships C# sources (`Scripts/*.cs`) that the loader compiles
with RoslynCSharp at game start and then puts through a security verification;
the loader invokes nothing in an assembly that fails it. A mod can ship a
precompiled DLL beside its sources as well — the loader refuses the whole mod
with `InvalidAccess` unless the manifest sets `accessesExtraAssemblies`
(`PugMod.Loader:Loader:LoadDll:4-8`), and verifies the DLL too
(`PugMod.Loader:Loader:LoadDll:29`) — but sources are the normal case and the
one this chapter describes.

Everything here also assumes the mod runs with `skipSafetyChecks` at `false`. A
mod that runs with it set is compiled and loaded with no verification at all
(`PugMod.Loader:Loader:LoadScripts:61`), but the manifest decides that only for
a side-loaded mod: the mod.io loader (`PugMod.Platform:ModIOLoader:Init:51`) and
the Steam Workshop loader (`PugMod.Loader:SteamWorkshopLoader:InitAsync:56`)
reset the flag to `false` unless the mod's listing carries the `Script (Elevated
Access)` tag. That is not new — 1.2.1.5 has it too. **Measured** 2026-12-17 on
1.3.1.3-35bc with CoreLib 5.0.1, whose manifest sets the flag: a client that has
it from mod.io logged `Successfully compiled CoreLib safetyCheck=True` and `has
passed code security verification`, and a dedicated server that side-loads it
from `StreamingAssets/Mods` logged `safetyCheck=False`.

That verification is **default-allow with explicit deny lists**: on 1.3.1.3-35bc
ten namespaces, nineteen types, seven assemblies and eight members are listed — [more than on 1.3.0.6](#what-is-banned)
— P/Invoke declarations are refused besides, and a violation kills the mod at
load time — after the Editor build already reported success.

This chapter is what the sandbox forbids, and why that is narrower than it
looks. The commonest thing it costs you is file access — [storing configuration and state](persistence.md)
is how a mod does that anyway.

## What the verification checks

The check looks at **the mod's own compiled assembly**, not at the code that
assembly calls, and counts the references it finds to banned namespaces, types
and members — in method bodies, and also in signatures, field, property and
local types, base types and interfaces, and the type that declares a method or
field it uses. It is static: it does not care what a reference would have done
at runtime, only that it is there. What it does not read is attributes. No
checker looks at a member's custom attributes
(`Trivial.CodeSecurity:TypeChecker:SecurityCheckCode:1`), so a type named only
inside one — a `typeof` argument, or `[System.Diagnostics.Conditional("X")]` —
is never counted: **measured** 2026-10-16 on 1.3.0.6-6e73 with a probe mod whose
only `System.Diagnostics` reference was that attribute, and which the report did
not mention.

When it trips, `Player.log` shows these three lines — not adjacent: the
occurrence report described [below](#finding-the-banned-identifier) and the stack trace Unity attaches to each
error come between them, well over a hundred lines in the measured case:

```text
Assembly 'X, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null' has failed code security verification. Illegal Assembly Reference = 'N', Illegal Namespace References = 'N', Illegal Type References = 'N', Illegal Member References = 'N', Illegal PInvoke References = 'N'
failed to compile mod, got null
mod X load error: CompileFailed
```

The first is **one line**, the counts are single-quoted, and there are five of
them — assembly and PInvoke counts come before and after the three you would
expect. Grepping for `Illegal Namespace References = 1` finds nothing; the
quotes are part of the string, and so is the full assembly name, so a search for
`Assembly 'X'` with its closing quote finds nothing either. The other two are
not specific to the sandbox: an ordinary compile error ends in the same pair,
after its `error CS` lines (`PugMod.Loader:Loader:LoadScripts:62-66`).

**The current build has a second check, and it fails differently.** Once the
first one has passed, `RegisterAssemblyImpl` runs a pass over the member list of
its own ([below](#what-is-banned)), and an assembly it refuses logs the first check's `has passed
code security verification` and then one more line, with no counts and no
occurrence report (`RoslynCSharp:ScriptDomain:RegisterAssemblyImpl:18-22`):

```text
Assembly 'X, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null' has failed code security verification. Illegal reference to disallowed member: <Namespace.Type.Member>
```

It names the first listed member it finds, not every one, and it is followed by
the same `failed to compile mod, got null` and `CompileFailed`. 1.3.0.6-6e73 does
not have this pass; 1.3.1.3-35bc does, and the four builds between them were not
decompiled.

**The ban is on the reference, not on the capability.** Your code may not
mention `System.IO`, but the *ability* to touch files is not withdrawn — it is
relocated. What a method in an assembly that is already loaded and trusted (the
game DLLs, `0Harmony.dll`, CoreLib) does internally costs zero references in
your own IL. Its *signature* is another matter: the return and parameter types
of every method you call are checked as if you had written them
(`Trivial.CodeSecurity:MethodReferenceChecker:SecurityCheckCode:3-7`), so a
trusted method that hands back a type from a denied namespace costs you that
namespace and type. **Measured** 2026-10-16 on 1.3.0.6-6e73:
`typeof(string).GetMethods()` on its own reported `System.Reflection` and
`System.Reflection.MethodInfo[]` — one namespace, one type, no member, since
`System.Type` itself is allowed. The type that *declares* the method is checked
the same way
(`Trivial.CodeSecurity:MethodChecker:SecurityCheckCodeInstruction:10`), so a
clean signature does not help a method on a denied type:
`System.IO.Path.Combine(string, string)` takes and returns strings and still
costs `System.IO`. This is what makes the rest of this chapter possible: "no
`System.IO`" never implies "no runtime config", as long as the API you call
keeps `System.IO` out of both its declaring type and its signature.

## An Editor build succeeding is not evidence

The SDK's `-batchmode` build does **not** enforce the sandbox. Nothing in it runs
the verifier, and the denied types are ordinary BCL types every compile can
see, so banned code compiles perfectly and fails only when the game loads it —
the in-game Roslyn compile succeeds too, and the verification after it is what
rejects the assembly. The probe behind this chapter's measurements, full of
denied references, built cleanly.

**The game's verifier can be asked without starting the game.** Both passes are
ordinary managed code in the game's `Managed` folder and run under a current
.NET. The first is `Trivial.CodeSecurity.dll`: construct a `CodeSecurityEngine`
over the mod's DLL and hand its `SecurityCheckAssembly` a
`CodeSecurityRestrictions` filled with the deny lists. 1.3.1.3's member pass is a
private method in `RoslynCSharp.dll`, which reflection reaches; of the
`ScriptAssembly` it takes it reads only the image, where there is one
(`RoslynCSharp:ScriptDomain:FindDeniedMemberReference:8`). The lists need no
extracted project: they lie in `resources.assets` as a plain serialized object,
found by its name `RoslynCSharpSettings` and read in field order.

**Which DLL it judges matters.** The one the Editor build leaves in
`Library/ScriptAssemblies/` is optimised, and the game compiles without
optimisation (`allowOptimizeCode: 0` in the same settings). An optimised compile
drops a variable that nobody reads, and its type with it, so `catch
(System.IO.IOException e)` with an unread `e` is accepted in the first and
refused in the second. The Editor also defines `UNITY_EDITOR` and `DEBUG`, the
game nothing. So compile the sources the mod ships yourself: no optimisation, no
symbols, C# 11 — the default of the Roslyn 4.6 the game ships, where a newer
compiler's default finds calls ambiguous that the game does not — against the
game's `Managed` folder and the mods it depends on.

**Measured** 2026-12-20 on 1.3.1.3-35bc, both passes called this way on code
compiled this way: `typeof(T).Name` is refused and `typeof(T).FullName`
accepted, `Application.Quit()` is refused by the member pass alone, the unread
`e` above is refused, and every mod of this workspace, each of which the game
loads, is accepted. `utils/build.sh` and a publish do it here
(`utils/check_sandbox.py`). The game also rewrites some sources first, putting
the bodies from the shipped `*.g.cs` in place of the originals; this leaves that
out and judges both. For this one gate a pass is strong evidence, and the log of
a real start is proof.

**Smoke-test the mod by launching the game to the main menu** and grepping
`Player.log` for `Successfully compiled <name>` versus `failed code security
verification`. Not for `passed code security verification`: on 1.3.1.3 an
assembly the member pass refuses logs that line too, one line before its
failure (above). `Successfully compiled` is logged only for an assembly that
both compiled and passed (`PugMod.Loader:Loader:LoadScripts:77`). No world
load is needed — the loader runs the check at startup. On a dedicated server,
which has no menu, the same check runs at server start.

There are four gates in a row, and passing the earlier ones says nothing about
the next. Grep for all of them:

| Gate | What it is | Log needle |
|---|---|---|
| Editor compile | The SDK build | `error CS` in the build log |
| In-game compile | Roslyn at load, against the game's own references — so a game update can break a mod the Editor still builds | `error CS` in `Player.log`, then `failed to compile mod, got null` |
| Sandbox verification | RoslynCSharp security check at load | `failed code security verification`, then the same `failed to compile mod, got null` and `CompileFailed` |
| Harmony bind | The loader's auto-`PatchAll` | `mod <name>: patching failed` (the loader's own annotation check — the bare `patching failed` also matches `mod <name>: jobs patching failed`, which is not Harmony) or `failed to patch mod <name>, got exception` (anything thrown while patching, e.g. `ArgumentException: Undefined target method`) |

A mod can clear the first three and silently fail the fourth, and how much of it
is left depends on which needle the log shows. On the automatic route, `mod
<name>: patching failed` means the loader's annotation check refused before
Harmony ran, so none of the hooks `PatchAll` would have bound exist; the same
line also reports one class refused on the route a mod takes itself
(`API.ModLoader.ApplyHarmonyPatch`, below), and then only that class is missing.
`failed to patch mod <name>, got exception` usually means Harmony threw partway
through `PatchAll`, which works class by class — the patch classes it reached
before the throw stay bound, as recorded in `caveling-divining-rod`, whose
`Undefined target method` "aborted PatchAll for every patch class after it". The
annotation check runs inside the same `try`, though, and a throw from there
leaves nothing bound. Either way, what does not depend on Harmony — the `IMod`
lifecycle, the mod's ECS systems — still runs. The binding rules for that last
gate live in [Harmony and ECS](harmony-and-ecs.md); what a failed load does to *other* mods is in [troubleshooting](troubleshooting.md).

**One change shape is nearly exempt: a fix that only deletes call sites.** The
verification fires on *references* present in the assembly, and removing a call
removes the references it carried — so as long as the code around it binds as
it did before, the change still clears the sandbox gate, and that is the case
where skipping the launch-and-grep cycle is justified rather than optimistic.
Deleting a *declaration* is not the same shape: removing your own `Path` helper
while a `using System.IO;` stands in the file rebinds every `Path.Combine` to
`System.IO.Path`, a banned reference created by a deletion.

## What is banned

**The list is data, not folklore.** The verifier reads
`Resources/Assets/Resources/RoslynCSharpSettings.asset` from the game's own
resources, and every group in it carries `defaultBehaviour: 0` — `Allow`. What
follows is that file's four deny lists, complete as of 1.3.1.3-35bc; the
dedicated server's `resources.assets` carries the same deny strings. **They are
not stable across builds.** Every decompiled build from 1.2.1.5 to 1.3.0.6
carries an identical file, and 1.3.1.3 carries fourteen entries more — marked in
the table — so a mod that passed on 1.3.0.6 can fail on 1.3.1.3 without a line
of its own changing. Three more settings in the file decide what a mod may do:
`securityCheckCode: 1`, which is what switches the check on for sources at all
(`RoslynCSharp:ScriptDomain:RegisterAssemblyImpl:4-6`); `allowPInvoke: 0`, which
the verifier enforces by reporting any method declared with `[DllImport]`
(`Trivial.CodeSecurity:MethodChecker:SecurityCheckCode:15`); and
`allowUnsafeCode: 0`, which reaches the compiler.

**The lists are not a lookup table, though.** A symbol that is listed nowhere
fails when its namespace is denied (the next paragraph). A listed *member* is
the subtler case, and the answer depends on the build. The verifier's own member
check computes the deny-list answer and then, whenever the member list's default
is `Allow`, replaces it with the verdict on the member's declaring type
(`Trivial.CodeSecurity:CodeSecurityRestrictions:IsMemberReferenceAllowed:14-17`),
so on its own it denies no member whose type is allowed: **measured** 2026-10-16
on 1.3.0.6-6e73, a probe referencing `Application.Quit()` was not reported.
1.3.1.3 adds the second pass described [above](#what-the-verification-checks): it reads the compiled module's
member references and refuses the assembly at the first whose
`Namespace.Type.Member` — an accessor counted under its property's name,
compared without regard to case — is on the list
(`RoslynCSharp:ScriptDomain:FindDeniedMemberReference:12-16`).
`Application.Quit()` therefore fails on 1.3.1.3: **measured** 2026-12-20 by
calling the game's own member pass outside the game ([above](#an-editor-build-succeeding-is-not-evidence)), not in a real
start. The match is on the declaring type's name, so `ex.GetType()`, which is
`System.Object.GetType`, is untouched by the `System.Type.GetType` entry. An
attribute's constructor is among the module's member references as well, but no
entry on the list is a constructor. `Type.InvokeMember` fails on either build —
on 1.3.0.6 by the code rather than by measurement, through the `BindingFlags`
and `Binder` in its own signature.

So when something fails that is listed nowhere, read the namespace rule first;
when something fails that passed on an older build, compare the lists before
suspecting your own change.

| Group | Denied (*new since 1.3.0.6*) |
|---|---|
| Namespaces (10) | `System.IO.*`, `System.Diagnostics.*`, `System.Net.*`, `System.Runtime.InteropServices.*`, `System.Reflection.*`, `RoslynCSharp.*`, `Pug.Platform.*`; *`UnityEngine.Networking.*`, `System.Runtime.Remoting.*`, `Microsoft.CSharp.*`* |
| Types (19) | `System.AppDomain`, and fifteen `HarmonyLib.*` types: `AccessTools`, `Code`, `FastAccess`, `FastInvokeHandler`, `Harmony`, `MethodInvoker`, `Patch`, `PatchClassProcessor`, `Patches`, `PatchInfo`, `PatchProcessor`, `ReversePatcher`, `SetterHandler`, `Transpilers`, `Traverse`; *`UnityEngine.WWW`, and the loader's classes `PugMod.Loader` and `PugMod.Integration`* |
| Assemblies (7) | `UnityEditor.dll`, `Mono.Cecil.dll`, and the five `MonoMod.*` assemblies |
| Members (8) | `UnityEngine.Application.Quit`, `System.Type.InvokeMember`; *`UnityEngine.Application.OpenURL`, `System.Type.GetType`, `System.Type.GetTypeFromProgID`, `System.Type.GetTypeFromCLSID`, `System.Type.ReflectionOnlyGetType`, `System.Delegate.CreateDelegate`* — enforced on their own only by 1.3.1.3's second pass (above) |

Two consequences the list makes obvious and a bisection would not:

- **Whole namespaces, not selected types.** `System.Diagnostics.*` takes
  `Stopwatch`, `StackTrace` and `Debug` with it, not just `Process` — which
  matters to anyone trying to time their own scan. `System.Reflection.*` is why
  an innocent `ex.GetType().Name` fails: `Type.Name` *is* `MemberInfo.Name`.
- **Harmony's attribute surface is untouched.** Fifteen `HarmonyLib` types are
  denied, and `[HarmonyPatch]`, `[HarmonyPrefix]` and friends are not among them
  — nor would it matter, since the verifier reads no attributes at all. What the
  list closes is the programmatic entry points it names: `Harmony`,
  `PatchProcessor`, `PatchClassProcessor` and the rest. The loader has an open
  one of its own, `API.ModLoader.ApplyHarmonyPatch(modId, type)`, which patches
  a single patch class chosen at runtime
  (`Pug.Other:ModAPIModLoader:ApplyHarmonyPatch:1`) through the loader's
  per-class patcher (`PugMod.Loader:Loader:HarmonyPatchType:1`); CoreLib and
  StoragePlus both use it and pass verification on a 1.3.1.3 client.

**Read the count as one finding, not three — where a namespace is what trips.**
A member access whose declaring type falls under one of the denied
*namespaces* produces `1 namespace + 1 type + 1 member`: the namespace, the
declaring type it falls through to, and the member itself, all of one symbol —
as long as the member's own signature names no further denied type
(`FileInfo.Directory` adds `DirectoryInfo` to the type count). `Type.Name` does
this on its own, verified. A denied *type* counts differently —
`HarmonyLib` and `System` are allowed namespaces, so the namespace counter stays
at 0 — which is worth knowing before reading a triplet as a rule. A call to an
allowed member whose *signature* names a type in a denied namespace counts a
third way, `1/1/0`: that is the `GetMethods()` measurement above; a signature
type that is on the type list itself counts `0/1/0`. These are the first
check's counters; 1.3.1.3's member pass counts nothing and names one member.

**The counters count distinct symbols, not occurrences** — the type and member
counters per distinct reference, the namespace counter per distinct namespace,
so `File.ReadAllText` plus `MemoryStream` report one namespace against two
types. The numbers therefore bound how many distinct denied symbols there are
and say nothing about how many places to edit: twenty `Type.Name` calls still
report `1/1/1`. The occurrence block below the summary is what lists them, and
it is where to start rather than the deny lists. It names the method and the IL
instruction, and for a reference inside a method body it appends the source
file, line and column — which is usually enough to go straight to the
expression. Two caveats on that location. The file is the loader's copy under
`ModLoader/` (on a dedicated server a fresh `ModLoader/DedicatedServer/<guid>/`
for every mod it loads), not your repository, and the loader rewrites it in
places before compiling, so a line can differ from your own file too. And a
reference that carries no instruction — a denied type in a field or property
declaration — reports the file alone.

The following were observed to fail and are *not* on the list. In neither case
has the named expression been shown to be what tripped the count — the first was
never isolated, the second was isolated and passed — so what tripped either
assembly is **unverified**. There is a lead for both, in the commits that
recorded them: each edit that cleared the failure also deleted an
`ex.GetType().Name` from the same code — a reference that does fail, with the
`1/1/1` the second record names — so that is the likelier culprit, though no
measurement isolated it in either assembly. Bisect the rest of the failing
assembly, not the deny list:

| Observed failure | What it resolves to |
|---|---|
| `Manager.saves.X()` on `SaveManager` | `SaveManager` is on no deny list, and by the code the call cannot be what fails: `GetWorldId()` returns an `int` (`Pug.Other:SaveManager:GetWorldId:1`), so neither its declaring type nor its signature names anything denied. One mod's load record shows `Manager.saves.GetWorldId()` failing verification, yet `faster-talents` calls `Manager.saves.GetSkillValue(skillId)` and `Manager.saves.GetSkillTalentTreesPoints(skillTreeID)` — instance methods reached through the same static property, inside Harmony prefixes — and passes on 1.3.0.6-6e73 and 1.3.1.3-35bc, and the published ConveyorTunnelMod calls `Manager.saves.GetWorldId()` itself (its one load on this machine left no recorded outcome, so not measured). |
| Some game-side ECS component reads | A mod's assembly reported 1 namespace + 1 type + 1 member illegal ref alongside an `em.HasComponent<CharacterGuidCD>(entity)` + `GetComponentData<CharacterGuidCD>(entity)` + `Hash128` expression — but that exact expression, isolated in an assembly of its own, **measured** 2026-09-03 (1.2.1.5-8be0) to pass verification, so the count belonged to something else the assembly referenced, not to this expression. |

`System.IO.*` deserves its own note because the namespace ban reaches further
than the name suggests: purely in-memory types go with it — `MemoryStream`,
`BinaryWriter`, `BinaryReader`, `EndOfStreamException`. `BinaryWriter`-style
framing has to be hand-rolled; string-to-`byte[]` does not, since
`System.Text.Encoding` is legal.

**`AccessTools` is denied outright** — it sits on the type list beside
`Traverse`, so the reflection-wrapper route into private fields is closed by
both of its entrances. The SDK's reflection route below reaches private members
with neither — but not in every assembly, as `AccessTools` would: it refuses any
type outside five assembly-name prefixes, which leaves out CoreLib, the BCL and
some of the game's own assemblies ([below](#reaching-a-private-member-resolving-it-is-only-half-the-job)).
Inside a Harmony patch there is a second one: a patch method can take the
patched instance's non-public fields as `___name` parameters, and Harmony fills
them from its own trusted assembly — `complete-tools`' `WindowTitlePatch` reads
`CraftingBuilding`'s protected `craftingHandler` that way and passes on a
1.3.1.3 client.

**Not banned, contrary to expectation: `System.Security.Cryptography`.** It
looks like exactly the BCL surface the sandbox rejects, and it is not: CoreLib
uses `MD5.Create()` and `ComputeHash` in its own source and passes verification
on a 1.3.1.3 client — under the check, although CoreLib 5.0.1's manifest sets
`skipSafetyChecks`, because the mod.io loader resets the flag ([top](#the-load-time-sandbox)). That does
not make it the right tool for the job that tempts you into it — hashing to skip
a redundant write — but the reason is cost and allocation rather than legality;
see [writing in lockstep with the game's save](persistence.md#writing-in-lockstep-with-the-games-save).

**Trap: `Type.Name` is not a string operation.** A diagnostic log line is an
easy way to trip the sandbox by accident. Ways around it:

- `ex.GetType().GetNameChecked()` — the SDK's extension returns `type.Name`
  from inside its own trusted assembly
  (`PugMod.SDK.Runtime:ModAPIExtensions:GetNameChecked(Type):1-3`), so it is a
  drop-in replacement for the expression that trips.
- `ex.GetType().FullName` — unlike `Name`, `FullName` is declared on
  `System.Type` itself, an allowed type, so it costs nothing; CoreLib uses it and
  passes on a 1.3.1.3 client. It carries the namespace as well.
- Catch the typed exception and write the type name as a string literal: `catch
  (NullReferenceException ex) { Debug.Log("NullReferenceException: " +
  ex.Message); }`
- Log only `ex.Message` and drop the type entirely.
- For a member rather than a type, use `GetMembersChecked()` and the
  `MemberInfo` overload of `GetNameChecked()` (`PugMod.SDK.Runtime`) — the
  reflection happens inside that trusted assembly, so it costs no reference of
  your own. A reflective lookup written as
  `typeof(UIScrollWindow).GetMembersChecked().FirstOrDefault(x =>
  x.GetNameChecked() == "UpdateScrollHeight")` passes cleanly.

### Reaching a private member: resolving it is only half the job

The lookup above finds a private member. It does not let you *use* it — and
that gap is worth stating plainly, because stopping there makes the sandbox look
far more restrictive than it is, and sends people to `skipSafetyChecks: true`
for something that is perfectly legal.

The other half is the SDK's own reflection surface:

| Call | Extension form | Purpose |
|---|---|---|
| `API.Reflection.Invoke(member, target, params…)` | `member.InvokeChecked(target, …)` | call a private method |
| `API.Reflection.GetValue(member, target)` | `member.GetValueChecked(target)` | read a private field or property |
| `API.Reflection.SetValue(member, target, value)` | `member.SetValueChecked(target, value)` | write a private field or writable property |

Note the type: these take a **`PugMod.MemberInfo`**, not a
`System.Reflection.MemberInfo` — which is exactly what `GetMembersChecked()`
hands you, so the two halves fit together directly.

```csharp
// resolve once, cache in a static — the lookup is not free
static readonly MemberInfo UpdateScrollHeight = typeof(UIScrollWindow)
    .GetMembersChecked()
    .FirstOrDefault(m => m.GetNameChecked() == "UpdateScrollHeight");

// call it
API.Reflection.Invoke(UpdateScrollHeight, scrollWindow);
```

**Both halves are SDK surface, so the whole recipe costs no dependency at all.**
`GetNameChecked` and `GetMembersChecked` are extension methods in
`PugMod.SDK.Runtime`
(`PugMod.SDK.Runtime:ModAPIExtensions:GetNameChecked(Type):1`,
`PugMod.SDK.Runtime:ModAPIExtensions:GetMembersChecked:1`) alongside
`API.Reflection` itself — CoreLib is not involved anywhere in this.

**A PRIVATE member is reported only by the type that declares it, so aim the
lookup there and not at a subclass you happen to hold.** `GetMembersChecked`
calls `type.GetMembers(Instance | Static | Public | NonPublic)`
(`PugMod.SDK.Runtime:ModAPIExtensions:GetMembersChecked:3`) with no
`DeclaredOnly` — inherited *public* and *protected* instance members come back
from a subclass just fine, which is what makes the private case easy to miss.
Inherited *static* members share the private case's fate, public ones included,
because the flags carry no `FlattenHierarchy`. Reading
`RadicalMenuOptionTextInput.currentCharIndex` from a row class deriving from it
means `typeof(RadicalMenuOptionTextInput)`, not `typeof(YourRow)`. Get it wrong
and `FirstOrDefault` hands back `null`, indistinguishable from a game update
having renamed the member — so null-check a cached lookup and say in the message
which member of which type was not found, because the null itself cannot tell
you why.

**The permission gate is the same one that decides Harmony patch targets** —
`InvokeChecker.CheckType`, described under [Harmony attributes are exempt](#harmony-attributes-are-exempt--hook-bodies-are-not):
the five assembly-name prefixes, `[DisallowPatching]`, and `PugMod.Loader`
itself. Three things differ on this route, and a fourth about its log is worth
knowing before relying on it:

- **It applies to every mod.** The patch-time check runs only for a mod with
  `skipSafetyChecks: false`; `ModAPIReflection` calls `CheckType` with no such
  condition (`Pug.Other:ModAPIReflection:Invoke:4`), so even a mod that disabled
  the sandbox is held to the five prefixes on this route.
- **It fires per call, not once before `PatchAll`.** `ModAPIReflection` holds
  its own `InvokeChecker` (`Pug.Other:ModAPIReflection:_checker:1`), separate
  from the loader's, and `Invoke` / `GetValue` / `SetValue` each run `CheckType`
  on entry (`Pug.Other:ModAPIReflection:Invoke:4`,
  `Pug.Other:ModAPIReflection:GetValue:4`,
  `Pug.Other:ModAPIReflection:SetValue:4`). So the patch path's all-or-nothing
  rejection has no counterpart here: one refused type costs you that one call.
- **A refusal throws rather than returning `false`** —
  `InvalidOperationException` at your call site
  (`Pug.Other:ModAPIReflection:GetValue:6` for `GetValue`). A `catch` cannot
  tell a refusal from a shape mistake by its type, because those three methods
  throw the same type for shape mistakes too: `Invoke` on a non-method,
  `GetValue`/`SetValue` on a member that is neither field nor property,
  `SetValue` on a read-only one — only the message differs, and a refusal's
  begins `Not allowed to access`. Catching for a *different* reason is
  legitimate — a member that kept its name and became neither field nor
  property, a method say, resolves non-null and throws this same exception at
  read time (a field that became a property, or back, reads on without one), and
  a caller that must not lose the user's input has no narrower channel to listen
  on. A member that changed its *type* does not throw here at all: `GetValue`
  hands back the new value boxed, and the failure surfaces at your own cast as
  `InvalidCastException`, or from `SetValue` as an `ArgumentException` — neither
  of which that `catch` sees.
- **A refusal is `Debug.Log`, not a warning, in one of three strings.** `Trying
  to patch disallowed type {type}` (`PugMod.Loader:InvokeChecker:CheckType:10`),
  `Patching mod loading not allowed`
  (`PugMod.Loader:InvokeChecker:CheckType:16`), `Trying to patch type {type}
  from unknown assembly` (`PugMod.Loader:InvokeChecker:CheckType:39`). Each
  finds only the refusals of its own cause — for a CoreLib or BCL target that is
  the last one. The needle that covers every refusal on this route is the
  exception's own message, `Not allowed to access <member>`
  (`Pug.Other:ModAPIReflection:Invoke:6`), wherever the exception reaches the log.

**The prefix test does not separate the game from mods, and reading it that way
is the trap.** Classifying the 131 assemblies of the 1.3.1.3-35bc decompile
against the five prefixes gives 48 admitted and 83 refused (on 1.3.0.6-6e73:
132, 42 and 90; `PugMod.Loader` matches `Pug` and is refused on its own rule),
and the refused side is shipped game code: `WorldGen`, `Interaction`,
`ObjectLookup`, `ScriptableData`, `Affixes`, `Assembly-CSharp` — and `0Harmony`.
What it admits among the shipped assemblies is the `Pug*` and `Unity*` ones,
`I2` and the `Rewired` ones; no `SpriteInstancing` assembly ships in the
client's `Managed/` folder. That mods fall outside is a consequence of naming:
the check has no concept of a mod, a mod's compiled assembly takes
`metadata.name` verbatim as its name — the loader names the output
`metadata.name + ".dll"` (`PugMod.Loader:Loader:LoadScripts:48`, the Roslyn
path) and the compiler drops the extension
(`RoslynCSharp.Compiler:RoslynCSharpCompiler:CompileFromSyntaxTree:9`) — and
CoreLib is refused because its manifest name is `CoreLib`. Nothing would stop a
mod that named itself `Pug…`, short of `PugMod.Loader…`.

**The CoreLib case is measured, not only computed, and what it shows is that the
two gates fail at different moments.** A probe read
`AcceptableValueList<T>.AcceptableValues` — a *public* property, so nothing about
it is private-member territory — through `API.Reflection` in a loaded mod. The
mod compiled and loaded (`Successfully compiled … safetyCheck=True`): the
sandbox permits the source, because `PugMod.MemberInfo` and `API.Reflection` are
on none of its deny lists. The refusal came at the call, as
`InvalidOperationException: Not allowed to access AcceptableValues`, with
`InvokeChecker`'s own line beside it in the log — ``Trying to patch type
CoreLib.Data.Configuration.AcceptableValueList`1[System.Int32] from unknown
assembly``. So a build that loads cleanly proves nothing about whether a
reflection call in it will work.

The same run also settles what the obstacle is *not*. A non-generic control on a
CoreLib type (`AcceptableValueBase.ValueType`) was refused identically, while
`UnityEngine.Vector3.x` read fine — so the type parameter is irrelevant and the
declaring type's assembly is what decides here, exactly as `CheckType` reads. The
consequence for a mod that consumes CoreLib: its config API is reachable by
ordinary calls and closed to `API.Reflection`'s three access calls (the lookup
half works on CoreLib types), and a value only a generic property exposes is
reached by naming the type argument in a pattern-match — or, where
the text is enough, from the non-generic `ToDescriptionString()` every
acceptable-value class implements. `ModSettingsMenu`'s
`ForeignConfigDiscovery.ReadExactValues`, on its unreleased v2 branch, does the
first over most of the types `TomlTypeConverter` can convert — `bool` and enums
excepted — and keeps the second for whatever that cascade does not name.

**Cost, with the caveat that matters more than the numbers.** **Measured** in
one process, on one Wine host with one mod set, on 1.2.1.5: **3.57 µs** for a
cached-`MemberInfo` read, and **0.404 ms** for the first such call in that
session. What the 0.404 ms contains is **unverified** — the candidates are the
`GetMembersChecked` scan behind a `beforefieldinit` static, and
`InvokeChecker.LazyInit`'s one-off walk over every type of every loaded assembly
(`PugMod.Loader:InvokeChecker:LazyInit:1-8`) — and on this machine CoreLib
already reaches `API.Reflection` during mod load for keybind registration, so a
later caller likely finds that walk already paid. Treat the figures as an order
of magnitude: a read per keystroke or per click needs no budgeting, and the
published MapMarkersPlus does one per frame in a `LateUpdate`
(`API.Reflection.Invoke` on a scroll window) without a reported problem. The
uncached *lookup* is the half to keep out of a hot path regardless —
`GetMembersChecked` allocates two arrays plus one wrapper object per member on
every call (`PugMod.SDK.Runtime:ModAPIExtensions:GetMembersChecked:3-9`,
`PugMod.SDK.Runtime:MemberInfo:operator MemberInfo:1`), which is why the recipe
above caches it in a `static readonly`.

## What is not banned

Each of these passes verification — by a live load where one is named, and
otherwise by the deny lists and the namespace rule above:

- **`PugMod.API.ConfigFilesystem`** — the mod API's own file access. See [storing configuration and state](persistence.md).
- **Attributes that name banned types, Harmony's included** — the verifier reads
  no attributes, which the `System.Diagnostics` probe [above](#what-the-verification-checks) measured. See the
  next section.
- **`Newtonsoft.Json.*`** — a trusted precompiled library whose string-based
  entry points (`JsonConvert.SerializeObject` / `DeserializeObject`) are legal
  to call even though it uses `System.IO` internally; an overload that takes a
  `TextReader` or `TextWriter` costs `System.IO` by the signature rule above. It
  is only reachable when the manifest sets `accessesExtraAssemblies`. It is not
  among the references the in-game compile gets by default; that flag is what
  adds every assembly the game had loaded at start
  (`PugMod.Loader:Loader:LoadScripts:10-25`).
- **`System.Text` — `Encoding`, `UTF8Encoding` and `StringBuilder`.** CoreLib
  compiles all three under the sandbox: `Encoding.UTF8.GetBytes` / `GetString`
  wrapping its `API.ConfigFilesystem` calls, and `new UTF8Encoding(false)` plus
  `StringBuilder` in its TOML writer. On a client that has it from mod.io it goes
  through exactly the check your mod does — its 5.0.1 manifest sets
  `skipSafetyChecks`, which the mod.io loader resets ([top](#the-load-time-sandbox)) — and
  its assembly logs `has passed code security verification` on 1.3.1.3.
- **`Convert.ToBase64String` / `Convert.FromBase64String`** — these live in
  `System`, not `System.IO`.
- **`UnityEngine.PlayerPrefs`** — Unity-native persistence, sandbox-safe.
- **Pug's ECS surface and most of `Unity.Entities` / `Unity.Collections`** —
  `Entity.Null`, `World.All`, `World.DefaultGameObjectInjectionWorld`,
  `EntityManager.CreateEntityQuery`, `ToEntityArray`, `ToComponentDataArray`,
  `HasBuffer<T>` / `GetBuffer<T>`. **ECS writes are sandbox-legal too**, not
  just reads. The query patterns and the performance rules that govern them are
  in [Harmony and ECS](harmony-and-ecs.md).
- **`UnityEngine.JsonUtility`** — no deny list names `JsonUtility`, its
  namespace or one of its members. The loader itself serialises with it:
  `JsonUtility.ToJson` in `ModAPIConfig.Set` (`Pug.Other:ModAPIConfig:Set:20`).
- **`Object.FindFirstObjectByType<T>()`** and the `GetComponentsInChildren`
  overloads — plain `UnityEngine.CoreModule` API, on none of the four lists.
  Worth stating because the name suggests otherwise: the method resolves types
  at runtime, but **the verification inspects the references your assembly
  declares**, not what a trusted assembly does internally. That is the same
  reason `Newtonsoft.Json` and `API.ConfigFilesystem` are fine despite using
  `System.IO`.
- **`System.Enum.GetValues` / `GetNames`** — same reasoning, and confirmed by
  live loads with `skipSafetyChecks: 0`: the published Player Coordinates HUD
  calls `System.Enum.GetValues`, and a dev build of Mod Settings Menu's
  unreleased v2 calls `System.Enum.GetNames(t)` in its foreign-config
  discovery; both pass on 1.3.0.6-6e73. Useful for deriving a settings
  dropdown's options from the enum instead of a hand-maintained array.
- **A sprite built at runtime** — `Sprite.Create` over `Texture2D.whiteTexture`,
  which gives a solid fill without shipping an image for it. Both are plain
  `UnityEngine.CoreModule` API. A dev build of Mod Settings Menu that calls them
  with `skipSafetyChecks: 0` logged `has passed code security verification` on
  a client and on a dedicated server, on 1.3.0.6-6e73.

## Harmony attributes are exempt — hook bodies are not

`[HarmonyPatch(typeof(SaveManager), nameof(SaveManager.SetObjectAsDiscovered))]`
loads cleanly, but proves nothing on its own — `SaveManager` is on no deny
list to begin with. The exemption is a property of the verifier, not of Harmony
or of this example: no checker reads custom attributes, so a type named only in
an attribute argument is never counted, whoever's attribute it is — measured
with a `System.Diagnostics` attribute [above](#what-the-verification-checks).
No live example with a Harmony attribute naming a type that IS on the type deny
list exists in this workspace's corpus, though.

The verifier is not the only gate a patch attribute meets. For a mod running
with `skipSafetyChecks: false`, the loader also checks patch attributes before
it runs `PatchAll`
(`PugMod.Loader:HarmonyBootstrap:Patch(string, Assembly, …):3`), with
`InvokeChecker.CheckType`: it refuses a target whose assembly name starts with
none of `Pug`, `Unity`, `SpriteInstancing`, `I2` or `Rewired`, a type marked
`[DisallowPatching]`, and anything in `PugMod.Loader` itself. BCL types,
`modio.*`, `Newtonsoft.Json` and CoreLib are all outside those prefixes. A
refusal there is **all-or-nothing**: one disallowed target the check finds makes
it return false for the whole assembly, `PatchAll` never runs, and none of the
patches it would have bound exist — a class the mod applies itself through
`API.ModLoader.ApplyHarmonyPatch` is checked and bound on its own. For a target
outside the prefixes the log says `Trying to patch type X from unknown
assembly`; the other two causes have strings of their own, listed [above](#reaching-a-private-member-resolving-it-is-only-half-the-job).

**Hooking a method is not a way around `Manager.saves`.** Until 2026-10-16 this
section recommended hooking the method instead of calling `Manager.saves.X()`,
and warned that calling it from inside a postfix failed "just the same". Both
rested on the observation in [what is banned](#what-is-banned) that such a call fails verification,
and that observation does not survive the code or the corpus: `Manager.saves`
passes, inside a Harmony prefix too, in `faster-talents` on 1.3.0.6-6e73 and
1.3.1.3-35bc. Hook bodies are verified exactly like any other method, so a call
is as legal in one as anywhere else.

Two patterns for reading game state through a hook remain useful on their own
merits — when the data you need passes through a method you can patch:

**Direct-args.** If the hooked method's parameters already carry what you need,
hook it and read them — you only touch `int`/`string`/value types, so nothing
banned appears in your assembly.
`SaveManager.SetObjectAsDiscovered(ObjectDataCD, bool __result)` gives you the
object ID and the new-or-not flag this way.

**State machine.** When the data lives in another method's scope, hook both and
correlate them with a static flag. To capture the active character GUID, for
example: a postfix on `SaveManager.SetCharacterId(int id)` sets a static
"awaiting" flag, and a postfix on `CharacterData.OnAfterDeserialize` reads the
public `__instance.characterGuid` field and clears it. No banned API is
touched; you read a public field and a value-type argument.

**"Strictly sequential" is the caller's doing, not `SetCharacterId`'s.**
`SetCharacterId` itself triggers no deserialize — `OnAfterDeserialize` only
follows when the specific caller that invoked it goes on to start the game,
which not every one of its call sites does, and — on 1.3.0.6-6e73 and
1.3.1.3-35bc, the builds checked — only in a process that also hosts the world.
Arming the "awaiting" flag on every call, as above, leaks it across a call with
no such decode and pollutes whichever deserialize comes next. The callback also
fires once for every saved character while `SaveManager.Init` loads them at
startup, in every process (`Pug.Other:SaveManager:Init:13`) — harmless while the flag is
unarmed, but a postfix sees those decodes too. See [correlating private state across two methods](harmony-and-ecs.md#correlating-private-state-across-two-methods)
for which call sites load and which don't, and for gating the flag on the right
one instead of on `SetCharacterId` alone.

## Finding the banned identifier

**The log names the offending member. Grep for it and skip the detective work.**

A verification that fails in the first check writes **two** separate error
entries (1.3.1.3's member pass writes one line instead, naming one member, with
no report — [above](#what-the-verification-checks)):

1. the counts summary — the single-quoted, five-counter line shown [above](#what-the-verification-checks)
2. a full occurrence report: for each denied symbol, a header line naming it —
   `Illegal reference to disallowed namespace: System.Reflection`, `Illegal
   reference to disallowed type: …`, and for a member always `Indirect illegal
   reference via type exclusion to disallowed member: …`, because a member is
   counted only through its denied type ([what is banned](#what-is-banned)); an assembly reference
   and a P/Invoke have headers of their own — followed by one tab-indented line
   per usage site. A usage in a method body reads `Referenced in method body:
   '<ReturnType> <Namespace.Type>::<Method>(<Parameters>)' at instruction:
   '<IL_…: …>'` — Cecil's full names, not C# syntax, so grep for the method
   name alone; other usages name a field, property, event or method signature,
   a type definition, or the module's assembly references instead. A known usage
   carries a tail this template used to stop short of: ` in source file: '<path>'
   at line: 'N', column: 'M'`. One site that trips several counters appears once
   under each header — the measured `GetMethods()` call is listed under the
   namespace and again under the type.

The second is not conditional on any setting: `RegisterAssemblyImpl` calls
`GetAllText(reportAllOccurences: true)` with the flag as a hardcoded literal
(`RoslynCSharp:ScriptDomain:RegisterAssemblyImpl:15`), through the same log gate
as the summary. If the counts line reached your `Player.log`, the naming lines
did too.

**Trap: a grep tuned to the summary misses the detail.** The two entries are
separate `Debug.LogError` calls, so Unity puts a stack trace between them — some
forty lines in the measured log — and the detail block scrolls out of a narrow
grep window. Search case-insensitively for **`illegal reference`** instead
(`grep -i`): it lands on every namespace, type, member and assembly header — the
member header spells it with a lower-case `i` — and on the member pass's line;
the line after a header names the site. A P/Invoke header reads `Illegal usage
of disallowed convention PInvoke …` and needs a search of its own.

Fall back on these only when the log was truncated or the detail entry is
genuinely absent:

1. **Bisect — and confirm.** Comment out the most recently added external API
   call, rebuild, reload. If verification passes, the edit removed the reference
   — which is not the same as the call having been it, since an edit can take
   more with it than the one expression. This is how
   `Manager.saves.GetWorldId()` came to be blamed for a failure the code says it
   cannot cause ([what is banned](#what-is-banned)). Confirm a suspect by putting it alone in an
   assembly of its own.
2. **Read the compiled references yourself.** The in-game compile happens in
   memory
   (`RoslynCSharp.Compiler:RoslynCSharpCompiler:CompileFromSyntaxTree:27`):
   `ModLoader/<Mod>/` (on a dedicated server
   `ModLoader/DedicatedServer/<guid>/`) holds the loader's copies of the sources
   and of any DLL the mod ships, but no compiled output. The Editor build's DLL
   is the nearest substitute — a separate compile of the same sources, which the
   loader partly rewrites before its own, so a match there is a lead rather than
   proof. See [reverse engineering](reverse-engineering.md).
