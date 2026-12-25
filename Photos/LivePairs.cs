using System.Text;
using System.Text.RegularExpressions;

static class LivePairs
{
    // Supplemental check, not a parser for the entire Apple Photos database.
    static readonly Regex Uuid = new(@"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", RegexOptions.Compiled);
    static HashSet<string> Identifiers(string path)
    {
        var found = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        using var input = File.OpenRead(path);
        byte[] buffer = new byte[65536];
        var overlap = "";
        int length;
        while ((length = input.Read(buffer)) > 0)
        {
            var text = overlap + Encoding.Latin1.GetString(buffer, 0, length);
            foreach (Match match in Uuid.Matches(text)) found.Add(match.Value);
            overlap = text.Length > 35 ? text[^35..] : text;
        }
        return found;
    }

    public static void Check(string dir, IEnumerable<Asset> group)
    {
        var count = 0;
        foreach (var asset in group)
        {
            if (asset.Motion == null) continue;
            var ids = Identifiers(Path.Combine(dir, asset.Still));
            IO.Require(ids.Overlaps(Identifiers(Path.Combine(dir, asset.Motion))),
                "Live Photo needs review: no shared embedded UUID in " + asset.Still);
            count++;
        }
        Console.WriteLine($"  {count} Live Photo pairs matched by embedded UUID.");
    }
}
