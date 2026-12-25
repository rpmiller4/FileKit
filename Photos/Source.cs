using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

record Settings(string Destination, int BatchSize, int Transfers, int ReserveGiB, string? Album);
record Account(string email, bool adp, string cookies);
record Asset(string Still, string? Motion)
{
    public IEnumerable<string> Files() => Motion == null ? [Still] : [Still, Motion];
}
record Plan(string AccountId, Settings Settings, int Recent, Asset[] Pool, Asset[] Selected);
record Entry(long Size, string Sha256);
record Row(string Path, long Size, Dictionary<string, string>? Hashes);
record Receipt(DateTimeOffset CheckedUtc, Dictionary<string, Entry> Files);

static class IO
{
    public static readonly JsonSerializerOptions Json = new() { WriteIndented = true };
    public static void Require(bool ok, string msg) { if (!ok) throw new InvalidDataException(msg); }
    public static T Read<T>(string path) => JsonSerializer.Deserialize<T>(File.ReadAllText(path)) ?? throw new InvalidDataException(path);
    public static void Save<T>(string path, T obj)
    {
        var temp = path + "." + Guid.NewGuid() + ".tmp";
        File.WriteAllText(temp, JsonSerializer.Serialize(obj, Json));
        File.Move(temp, path, false);
    }
    public static Entry Hash(string file)
    {
        using var stream = File.OpenRead(file);
        Require(stream.Length > 0, "Empty media file: " + file);
        return new(stream.Length, Convert.ToHexStringLower(SHA256.HashData(stream)));
    }
    public static string Key(string s) => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(s)));
    public static string Run(string exe, IEnumerable<string> args, string cwd, bool capture = false)
    {
        var info = new ProcessStartInfo(exe)
        {
            WorkingDirectory = cwd,
            UseShellExecute = false,
            RedirectStandardOutput = capture,
            RedirectStandardInput = true
        };
        if (capture) info.StandardOutputEncoding = Encoding.UTF8;
        info.Environment["PYTHONUTF8"] = "1";
        foreach (var a in args) info.ArgumentList.Add(a);
        using var p = Process.Start(info) ?? throw new Exception("Could not start " + exe);
        p.StandardInput.Close();
        string result = capture ? p.StandardOutput.ReadToEnd() : "";
        p.WaitForExit();
        Require(p.ExitCode == 0, $"{Path.GetFileName(exe)} exited {p.ExitCode}. Retain state and resume. Review the preceding error before retrying.");
        return result;
    }
}

interface ISource
{
    Asset[] Preview(int recent, string[] excluded);
    void Get(int recent, string[] excluded, string dir);
}
class Apple(string home, string state, Account account, Settings settings) : ISource
{
    readonly string exe = Path.Combine(home, ".tools", "icloudpd-1.36.2-windows-amd64.exe");
    bool checkedSession;
    string Invoke(int recent, string[] excluded, string dir, bool preview)
    {
        IO.Require(IO.Hash(exe).Sha256 == "41a3767accdb72d336faa0ef61c1739fd309c6cd1b0ea0f44ba598df3398349f", "Downloader checksum failed");
        IO.Require(Regex.IsMatch(account.cookies, "^cookies-[0-9a-f]{32}$"), "Invalid Apple session path");
        var helper = Path.Combine(home, ".tools", "session", "Scripts", "python.exe");
        if (!checkedSession && !account.adp && File.Exists(helper))
        {
            IO.Run(helper, ["-I", Path.Combine(home, "Renew-Photos.py")], state);
            checkedSession = true;
        }
        List<string> args = ["--mfa-no-auto-push", "--password-provider", "parameter", "--no-progress-bar", "--log-level", "error"];
        if (preview) args.Add("--only-print-filenames");
        args.AddRange(["--username",account.email,"--cookie-directory",Path.Combine(state,account.cookies),
            "--directory",dir,"--recent",recent.ToString(),"--skip-videos","--size","original",
            "--force-size","--live-photo-size","original","--live-photo-mov-filename-policy","suffix",
            "--folder-structure","none","--file-match-policy","name-id7"]);
        if (account.adp) args.Add("--adp-web-access");
        if (!string.IsNullOrEmpty(settings.Album)) args.AddRange(["--album", settings.Album]);
        foreach (var item in excluded) args.AddRange(["--exclude-filename", item.Replace("[", "[[]")]);
        IO.Require(args.Sum(s => s.Length + 3) < 30000, "Selection too large. Use a smaller album.");
        if (File.Exists(helper))
        {
            // Only a bounded, frozen sample may proceed during library indexing.
            return IO.Run(helper, ["-I", Path.Combine(home, "Pilot-Download.py"), .. args], state, preview);
        }
        return IO.Run(exe, args, state, preview);
    }
    public Asset[] Preview(int recent, string[] excluded)
    {
        var dir = Path.Combine(state, "preview-" + Guid.NewGuid().ToString("N"));
        var output = Invoke(recent, excluded, dir, true);
        var names = output.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries)
            .Where(line => !Regex.IsMatch(line, @"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d WARNING\s+Library .*indexing"))
            .Select(line =>
        {
            IO.Require(Path.GetDirectoryName(line) == dir, "Unexpected preview output. Stopped before accepting an unrecognized path.");
            return Path.GetFileName(line);
        });
        return Parse(names);
    }
    public static Asset[] Parse(IEnumerable<string> names)
    {
        var all = names.ToArray();
        var cmp = StringComparer.OrdinalIgnoreCase;
        IO.Require(all.Distinct(cmp).Count() == all.Length, "Duplicate filename in iCloud preview");
        var stills = new Dictionary<string, string>(cmp);
        var clips = new Dictionary<string, string>(cmp);
        foreach (string name in all)
        {
            IO.Require(name == Path.GetFileName(name) && name.IndexOfAny(Path.GetInvalidFileNameChars()) < 0 &&
                !name.StartsWith('-') && !name.Contains('\uFFFD'), "Unsafe or undecodable filename");
            var stem = Path.GetFileNameWithoutExtension(name);
            var ext = Path.GetExtension(name).ToLowerInvariant();
            if (ext == ".mov")
                clips.Add(stem.EndsWith("_HEVC", StringComparison.OrdinalIgnoreCase) ? stem[..^5] : stem, name);
            else
            {
                IO.Require(ext is ".heic" or ".heif" or ".jpg" or ".jpeg" or ".png" or ".dng" or ".tiff" or ".tif" or ".webp" or ".gif" or ".avif", "Unexpected photo format: " + ext);
                stills.Add(stem, name);
            }
        }
        IO.Require(clips.Keys.All(stills.ContainsKey), "Orphaned Live Photo video");
        return stills.Select(x => new Asset(x.Value, clips.GetValueOrDefault(x.Key))).ToArray();
    }
    public void Get(int recent, string[] excluded, string dir) => Invoke(recent, excluded, dir, false);
}
