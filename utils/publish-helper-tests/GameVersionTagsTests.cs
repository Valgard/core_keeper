// Which mod.io Game Version tag a shipped build is published under.
//
// Worth a test of its own because nothing downstream can catch a wrong answer:
// whatever Resolve returns is taken from the live taxonomy, so it is a valid
// tag by construction and passes the validation that follows. A rule that maps
// too eagerly publishes a mod under a version it was never checked against,
// without a word.
//
// The tag and build lists are excerpts of the real ones (mod.io's taxonomy and
// ck-game-versions.json as of the 1.3.1 update), because the cases that matter
// are the real neighbourhoods: 1.3.0 and 1.3.1 with no four-segment tag beside
// them, and 1.1.2 with ten. That a build 1.3.1.0 shipped and a 1.3.0.0 did not
// makes no difference.

using CoreKeeperModUtils;

namespace PublishHelperTests;

public class GameVersionTagsTests
{
    private static readonly string[] Tags = { "1.3.1", "1.3.0", "1.2.1.5", "1.2.1.0", "1.1.2.10", "1.1.2.1", "1.1.2", "0.9.9.9.9", "0.9.9.9" };

    private static readonly HashSet<string> Shipped = new()
    {
        "1.3.1.3",
        "1.3.1.0",
        "1.3.0.2",
        "1.3.0.1",
        "1.2.1.5",
        "1.2.1.2",
        "1.2.1.0",
        "1.1.2.10",
        "1.1.2.1",
        "1.1.2.0",
        "0.9.9.9",
    };

    [Fact]
    public void A_build_with_its_own_tag_keeps_it()
    {
        Assert.Equal("1.2.1.5", GameVersionTags.Resolve("1.2.1.5", Tags, Shipped));
    }

    [Fact]
    public void A_build_without_a_tag_is_published_under_the_update_tag()
    {
        Assert.Equal("1.3.0", GameVersionTags.Resolve("1.3.0.2", Tags, Shipped));
        Assert.Equal("1.3.0", GameVersionTags.Resolve("1.3.0.1", Tags, Shipped));
    }

    [Fact]
    public void An_update_tag_covers_its_hotfixes_even_when_its_zero_build_shipped()
    {
        // 1.3.1.0 is a real build, unlike 1.3.0.0. mod.io still tags the update
        // once, so 1.3.1 stands for the hotfixes as well as for the .0 itself.
        Assert.Equal("1.3.1", GameVersionTags.Resolve("1.3.1.3", Tags, Shipped));
        Assert.Equal("1.3.1", GameVersionTags.Resolve("1.3.1.0", Tags, Shipped));
    }

    [Fact]
    public void A_sibling_tag_ends_the_stand_in()
    {
        // Once mod.io tags one build of an update by itself, the short tag no
        // longer says "any of them": an untagged sibling must fail loudly.
        var tags = new List<string>(Tags) { "1.3.1.2" };

        Assert.Null(GameVersionTags.Resolve("1.3.1.3", tags, Shipped));
    }

    [Fact]
    public void A_short_tag_beside_tagged_builds_stands_in_for_nothing()
    {
        // 1.1.2 sits beside 1.1.2.1 and 1.1.2.10, so it is build 1.1.2.0. A
        // later hotfix without its own tag must fail loudly rather than be
        // listed under a build it was not tested on.
        var shipped = new HashSet<string>(Shipped) { "1.1.2.11" };

        Assert.Null(GameVersionTags.Resolve("1.1.2.11", Tags, shipped));
    }

    [Fact]
    public void A_build_that_never_shipped_gets_no_stand_in()
    {
        // The typo case: 1.3.0.20 starts with 1.3.0 and must still fail.
        Assert.Null(GameVersionTags.Resolve("1.3.0.20", Tags, Shipped));
    }

    [Fact]
    public void Without_the_shipped_list_nothing_gets_a_stand_in()
    {
        // Only a listed build may get a stand-in; guessing without the list is
        // exactly the silent mapping the rule exists to prevent.
        Assert.Null(GameVersionTags.Resolve("1.3.0.2", Tags, new HashSet<string>()));
        Assert.Null(GameVersionTags.Resolve("1.3.0.2", Tags, null));
        Assert.Equal("1.2.1.5", GameVersionTags.Resolve("1.2.1.5", Tags, null));
    }

    [Fact]
    public void A_prefix_must_end_on_a_segment_boundary()
    {
        var shipped = new HashSet<string>(Shipped) { "1.3.01.0" };

        Assert.Null(GameVersionTags.Resolve("1.3.01.0", Tags, shipped));
    }

    [Fact]
    public void A_build_with_no_tag_and_no_stand_in_resolves_to_nothing()
    {
        // 1.2.1.2 is the CK_MODIO_VERSION_UNLISTED case: there is no 1.2.1 tag.
        Assert.Null(GameVersionTags.Resolve("1.2.1.2", Tags, Shipped));
    }

    [Fact]
    public void A_tag_the_game_cannot_read_stands_in_for_nothing()
    {
        // ModVersion.IsCompatible wants three segments, so a mod tagged only
        // "1.4" would be refused by every build.
        var shipped = new HashSet<string> { "1.4.0.3" };

        Assert.Equal("1.4.0", GameVersionTags.Resolve("1.4.0.3", new[] { "1.4", "1.4.0" }, shipped));
        Assert.Null(GameVersionTags.Resolve("1.4.0.3", new[] { "1.4" }, shipped));
    }
}
