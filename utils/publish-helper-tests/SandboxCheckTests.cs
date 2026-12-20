// What a publish does with the answer of utils/check_sandbox.py.
//
// The check itself is tested in Python, where it lives. Here it is a stand-in
// that answers with a given exit code, because what matters is the decision:
// a modfile cannot be taken back, so "refused" must stop the publish, and so
// must "could not check" unless somebody said in so many words to go ahead.

using CoreKeeperModUtils;

namespace PublishHelperTests;

public class SandboxCheckTests : IDisposable
{
    private readonly string _utils = Path.Combine(Path.GetTempPath(), "sandbox-check-" + Guid.NewGuid());

    public SandboxCheckTests()
    {
        Directory.CreateDirectory(_utils);
        Environment.SetEnvironmentVariable("CK_UTILS_DIR", _utils);
        Environment.SetEnvironmentVariable("CK_PUBLISH_UNCHECKED", null);
    }

    public void Dispose()
    {
        Environment.SetEnvironmentVariable("CK_UTILS_DIR", null);
        Environment.SetEnvironmentVariable("CK_PUBLISH_UNCHECKED", null);
        Directory.Delete(_utils, recursive: true);
    }

    private void Answer(int code) =>
        File.WriteAllText(
            Path.Combine(_utils, "check_sandbox.py"),
            $"import sys\nprint('checked', *sys.argv[1:])\nprint('the reason', file=sys.stderr)\nsys.exit({code})\n"
        );

    [Fact]
    public void AcceptedCodeIsPublished()
    {
        Answer(0);
        Assert.True(SandboxCheck.Run("/a b/build", "/mods", out var message, out var unchecked_));
        Assert.Contains("checked /a b/build /mods", message);
        Assert.False(unchecked_);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("1")]
    public void RefusedCodeIsNeverPublished(string unchecked_)
    {
        Answer(1);
        Environment.SetEnvironmentVariable("CK_PUBLISH_UNCHECKED", unchecked_);
        Assert.False(SandboxCheck.Run("/build", "/mods", out var message, out _));
        Assert.Contains("the reason", message);
        Assert.Contains("Nothing was uploaded", message);
        Assert.DoesNotContain("CK_PUBLISH_UNCHECKED", message);
    }

    [Fact]
    public void WithoutACheckNothingIsPublished()
    {
        Answer(3);
        Assert.False(SandboxCheck.Run("/build", "/mods", out var message, out _));
        Assert.Contains("CK_PUBLISH_UNCHECKED=1", message);
    }

    [Fact]
    public void WithoutACheckItTakesAnExplicitWord()
    {
        Answer(3);
        Environment.SetEnvironmentVariable("CK_PUBLISH_UNCHECKED", "1");
        Assert.True(SandboxCheck.Run("/build", "/mods", out var message, out var unchecked_));
        Assert.Contains("the reason", message);
        Assert.True(unchecked_);
    }

    [Fact]
    public void WithoutPythonNothingIsPublished()
    {
        Answer(0);
        var path = Environment.GetEnvironmentVariable("PATH");
        try
        {
            Environment.SetEnvironmentVariable("PATH", _utils);
            Assert.False(SandboxCheck.Run("/build", "/mods", out var message, out _));
            Assert.Contains("NOT CHECKED", message);
        }
        finally
        {
            Environment.SetEnvironmentVariable("PATH", path);
        }
    }

    [Fact]
    public void AMissingScriptIsNotAPass()
    {
        Assert.False(SandboxCheck.Run("/build", "/mods", out _, out _));
    }

    [Fact]
    public void WithoutTheUtilsFolderNothingIsPublished()
    {
        Environment.SetEnvironmentVariable("CK_UTILS_DIR", null);
        Assert.False(SandboxCheck.Run("/build", "/mods", out var message, out _));
        Assert.Contains("upload.sh", message);
    }
}
