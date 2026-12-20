#!/usr/bin/env -S dotnet --
// Runs the game's own load-time verification over compiled mod assemblies.
//
// Called by utils/check_sandbox.py, whose docstring has the reasons. Nothing of the check is reimplemented: both
// passes of RoslynCSharp's ScriptDomain.RegisterAssemblyImpl are called in the installed game's own assemblies.
// A game that no longer has one of them ends this program with an exception, which the caller reports.
//
// Usage:  dotnet sandbox-verify.cs -- <Managed dir> <restrictions.json> <assembly.dll>...
// Output: one JSON object per assembly and line, {"assembly", "refused", "report"}
// Exit:   0 whatever the verdicts are; anything else means that it could not check.

using System.Linq;
using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json.Nodes;

#nullable disable

const BindingFlags Any = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;

string managed = args[0];
var settings = JsonNode.Parse(File.ReadAllText(args[1]));
AssemblyLoadContext.Default.Resolving += (context, name) =>
{
    string path = Path.Combine(managed, name.Name + ".dll");
    return File.Exists(path) ? context.LoadFromAssemblyPath(path) : null;
};

var security = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(managed, "Trivial.CodeSecurity.dll"));
var roslyn = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(managed, "RoslynCSharp.dll"));
var restrictionsType = security.GetType("Trivial.CodeSecurity.CodeSecurityRestrictions", throwOnError: true);

// check_sandbox.py reads the settings by position, and every group in them has the same shape, so a group that a
// game update adds or moves would be taken for its neighbour. The game's own classes say what the order is.
ExpectFields(
    roslyn.GetType("RoslynCSharp.RoslynCSharp", throwOnError: true),
    false,
    "securityCheckCode",
    "allowPInvoke",
    "securityRestrictions",
    "logDetail",
    "allowUnsafeCode",
    "allowOptimizeCode",
    "allowConcurrentCompile",
    "deterministic",
    "generateInMemory",
    "generateSymbols",
    "warningLevel",
    "languageVersion",
    "targetPlatform",
    "refeferences",
    "referenceAssets",
    "defineSymbols"
);
ExpectFields(restrictionsType, true, "assemblyReferences", "namespaceReferences", "typeReferences", "memberReferences", "ignoreCase", "allowPInvoke");
ExpectFields(
    security.GetType("Trivial.CodeSecurity.CodeSecurityRestrictionsEntry", throwOnError: true),
    true,
    "defaultBehaviour",
    "allowEntries",
    "denyEntries",
    "useRegexMatch"
);

// The C# version is written down in check_sandbox.py, and this is the compiler it speaks of.
var facts = AssemblyLoadContext
    .Default.LoadFromAssemblyPath(Path.Combine(managed, "Microsoft.CodeAnalysis.CSharp.dll"))
    .GetType("Microsoft.CodeAnalysis.CSharp.LanguageVersionFacts", throwOnError: true);
var effective = facts.GetMethod("MapSpecifiedToEffectiveVersion");
object language = effective.Invoke(null, [Enum.ToObject(effective.GetParameters()[0].ParameterType, 0)]);
if ((string)facts.GetMethod("ToDisplayString").Invoke(null, [language]) != (string)settings["defaultLanguage"])
    throw new InvalidDataException($"the game's compiler takes {language} by default, not C# {settings["defaultLanguage"]}");

var engineType = security.GetType("Trivial.CodeSecurity.CodeSecurityEngine", throwOnError: true);
var reportType = security.GetType("Trivial.CodeSecurity.CodeSecurityReport", throwOnError: true);
var fromImage = engineType.GetConstructors().Single(c => c.GetParameters()[0].ParameterType == typeof(byte[]));
var check = engineType.GetMethod("SecurityCheckAssembly", [restrictionsType, reportType.MakeByRefType()]);
var scriptAssembly = roslyn.GetTypes().Single(type => type.Name == "ScriptAssemblyImpl");
var memberPass =
    roslyn.GetType("RoslynCSharp.ScriptDomain", throwOnError: true).GetMethod("FindDeniedMemberReference", Any)
    ?? throw new MissingMethodException("RoslynCSharp.ScriptDomain", "FindDeniedMemberReference");

// Filled the way Unity fills it, by the names of the serialized fields.
object restrictions = Activator.CreateInstance(restrictionsType);
foreach (string group in new[] { "assemblyReferences", "namespaceReferences", "typeReferences", "memberReferences" })
{
    object entry = Field(restrictions, group).GetValue(restrictions);
    var source = settings[group];
    var behaviour = Field(entry, "defaultBehaviour");
    behaviour.SetValue(entry, Enum.ToObject(behaviour.FieldType, (int)source["defaultBehaviour"]));
    Field(entry, "allowEntries").SetValue(entry, Strings(source["allowEntries"]));
    Field(entry, "denyEntries").SetValue(entry, Strings(source["denyEntries"]));
    Field(entry, "useRegexMatch").SetValue(entry, (bool)source["useRegexMatch"]);
}
Field(restrictions, "ignoreCase").SetValue(restrictions, (bool)settings["ignoreCase"]);
Field(restrictions, "allowPInvoke").SetValue(restrictions, (bool)settings["allowPInvoke"]);

foreach (string path in args.Skip(2))
{
    byte[] image = File.ReadAllBytes(path);
    // With the symbols the report names file and line.
    string symbols = Path.ChangeExtension(path, ".pdb");
    object engine = fromImage.Invoke([image, File.Exists(symbols) ? File.ReadAllBytes(symbols) : null]);
    object[] arguments = [restrictions, null];
    bool passed = (bool)check.Invoke(engine, arguments);
    object result = arguments[1];
    string report = null;
    if (!passed)
        report = Text(result, "GetSummaryText") + "\n" + Text(result, "GetAllText", true);
    else if (DeniedMember(image) is { } member)
        report = "Illegal reference to disallowed member: " + member;
    Console.WriteLine(
        new JsonObject
        {
            ["assembly"] = path,
            ["refused"] = report != null,
            ["report"] = report,
        }.ToJsonString()
    );
}
return 0;

// The game's second pass, which is a private method over a ScriptAssembly; only the image in it is read.
string DeniedMember(byte[] image)
{
    object assembly = Activator.CreateInstance(scriptAssembly, nonPublic: true);
    Field(assembly, "assemblyImage").SetValue(assembly, image);
    return (string)memberPass.Invoke(null, [assembly, restrictions]);
}

// The serialized fields in declaration order must be these: all of them, or the first ones.
static void ExpectFields(Type type, bool all, params string[] expected)
{
    var fields = type.GetFields(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly)
        .Where(f => f.IsPublic || f.GetCustomAttributesData().Any(a => a.AttributeType.Name == "SerializeField"))
        .OrderBy(f => f.MetadataToken)
        .Select(f => f.Name)
        .ToList();
    // Unity writes the fields of a base class first.
    bool inherits = type.BaseType?.FullName is not ("System.Object" or "UnityEngine.ScriptableObject");
    if (inherits || !(all ? fields : fields.Take(expected.Length)).SequenceEqual(expected))
        throw new InvalidDataException($"{type.FullName} is laid out differently now: {string.Join(", ", fields)}");
}

static FieldInfo Field(object target, string name) => target.GetType().GetField(name, Any) ?? throw new MissingFieldException(target.GetType().FullName, name);

static List<string> Strings(JsonNode node) => node.AsArray().Select(n => (string)n).ToList();

static string Text(object target, string method, params object[] arguments) =>
    (string)target.GetType().GetMethods().Single(m => m.Name == method && m.GetParameters().Length == arguments.Length).Invoke(target, arguments);
