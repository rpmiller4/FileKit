using System.Text.Json;
using System.Text.RegularExpressions;
using static IO;

class Drive(string root, int transfers, bool fixture = false)
{
    string R(params string[] args) => Run("rclone", args, root, true);
    public void Ready(string destination)
    {
        if (fixture)
        {
            Require(Path.IsPathFullyQualified(destination) && !destination.StartsWith(@"\\") && Path.GetFullPath(destination) == Path.Combine(root, "mock-drive"), "Only local fixture permitted");
            return;
        }
        Require(Regex.IsMatch(destination, @"^[a-zA-Z0-9_-]+:FileKit-Photos/[a-zA-Z0-9_-]+$"), "Use remote:FileKit-Photos/unique-name");
        var remote = destination.Split(':')[0] + ":";
        Require(R("listremotes", "--long").Split('\n').Any(line => line.Split(' ', StringSplitOptions.RemoveEmptyEntries).Take(2).SequenceEqual([remote, "drive"])), "Google Drive remote unavailable");
    }
    public void Transfer(string local, string dest, Dictionary<string, Entry> expected, bool verifyOnly)
    {
        Dictionary<string, Entry> Inspect()
        {
            var rows = JsonSerializer.Deserialize<Row[]>(R("lsjson", dest, "-R", "--files-only", "--hash", "--hash-type", "sha256"))!;
            var listing = new Dictionary<string, Entry>(StringComparer.OrdinalIgnoreCase);
            foreach (var r in rows)
            {
                var item = new Entry(r.Size, r.Hashes?.GetValueOrDefault("sha256") ?? "");
                Require(expected.TryGetValue(r.Path, out var saved) && item == saved, "Unexpected, conflicting or unhashed remote file: " + r.Path);
                listing.Add(r.Path, item);
            }
            return listing;
        }
        if (!verifyOnly) R("mkdir", dest);
        var have = Inspect();
        var missing = expected.Keys.Where(k => !have.ContainsKey(k)).ToArray();
        if (missing.Length > 0)
        {
            Require(!verifyOnly, "Drive is missing files");
            if (!fixture)
            {
                using var quota = JsonDocument.Parse(R("about", dest.Split(':')[0] + ":", "--json"));
                Require(quota.RootElement.GetProperty("free").GetInt64() >= missing.Sum(k => expected[k].Size), "Insufficient Drive storage");
            }
            Console.WriteLine($"  Uploading {missing.Length} missing files | {have.Count} already matched");
            var list = Path.Combine(root, Guid.NewGuid() + ".files");
            File.WriteAllLines(list, missing);
            Run("rclone", ["copy",local,dest,"--files-from-raw",list,"--immutable","--ignore-existing",
                "--transfers",transfers.ToString(),"--stats","5s","--stats-one-line","--stats-log-level","NOTICE"], root);
            Require(Inspect().Count == expected.Count, "Incomplete Drive listing");
        }
        Console.WriteLine("  Reading every remote file back for comparison...");
        Run("rclone", ["check", local, dest, "--download", "--checkers", transfers.ToString(), "--stats", "10s", "--stats-one-line", "--stats-log-level", "NOTICE"], root);
    }
}

class Pilot(string root, Settings cfg, string accountId, ISource? source, Drive drive)
{
    static string[] Names(IEnumerable<Asset> assets) => assets.SelectMany(a => a.Files()).Order(StringComparer.Ordinal).ToArray();
    string PlanFile => Path.Combine(root, "selection.json");
    Plan Select()
    {
        if (File.Exists(PlanFile))
        {
            var saved = Read<Plan>(PlanFile);
            Require(saved.Settings == cfg && saved.AccountId == accountId, "Settings/account changed. Restore the original settings.");
            Require(saved.Selected.Length == 100 && saved.Selected.Distinct().Count() == 100 && saved.Selected.Any(x => x.Motion != null)
                && !saved.Selected.Except(saved.Pool).Any() && saved.Recent is >= 100 and <= 500, "Invalid saved selection");
            Require(Apple.Parse(Names(saved.Pool)).Length == saved.Pool.Length, "Invalid saved names");
            return saved;
        }
        for (int n = 100; n <= 500; n += 100)
        {
            Console.WriteLine($"Previewing {n} recent iCloud items (names only)...");
            var pool = source!.Preview(n, []);
            var live = pool.FirstOrDefault(a => a.Motion != null);
            if (pool.Length < 100 || live == null) continue;
            var selected = pool.Take(100).ToArray();
            if (!selected.Contains(live)) selected[^1] = live;
            var result = new Plan(accountId, cfg, n, pool, selected);
            Save(PlanFile, result);
            return result;
        }
        throw new InvalidDataException("Need 100 photos including a Live Photo. Try a designated album.");
    }
    static Dictionary<string, Entry> Snapshot(string local, string[] names)
    {
        Require(!File.GetAttributes(local).HasFlag(FileAttributes.ReparsePoint), "Linked stage");
        var actual = Directory.GetFileSystemEntries(local);
        Require(actual.Select(x => Path.GetFileName(x)).Order(StringComparer.Ordinal).SequenceEqual(names), "Staging contents differ from the frozen preview. Retained for inspection.");
        return names.ToDictionary(k => k, k =>
        {
            var path = Path.Combine(local, k);
            Require((File.GetAttributes(path) & (FileAttributes.ReparsePoint | FileAttributes.Directory | FileAttributes.Offline)) == 0, "Unsafe stage entry");
            return Hash(path);
        });
    }
    static void Compare(Dictionary<string, Entry> saved, Dictionary<string, Entry> actual)
    {
        Require(saved.Count == actual.Count && saved.All(pair => actual.GetValueOrDefault(pair.Key) == pair.Value), "Local SHA-256 mismatch");
    }
    public void Execute(string action, int? stopAfter = null)
    {
        Require(cfg.BatchSize is >= 1 and <= 100 && cfg.Transfers is >= 1 and <= 8 && cfg.ReserveGiB >= 1, "Invalid photo settings");
        using var guard = action == "status" ? null : File.Open(Path.Combine(root, "running.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        var verify = action == "verify";
        Require(File.Exists(PlanFile) || action == "run", "No saved pilot yet. Run the pilot first.");
        if (action != "status") drive.Ready(cfg.Destination);
        var plan = Select();
        int live = plan.Selected.Count(a => a.Motion != null);
        Console.WriteLine($"FileKit Photos | 100 photos including {live} Live Photos | {cfg.Destination}");
        var clock = System.Diagnostics.Stopwatch.StartNew();
        int i = 0, done = 0;
        long bytes = 0;
        var all = new Dictionary<string, Entry>();
        foreach (var group in plan.Selected.Chunk(cfg.BatchSize))
        {
            string label = $"batch-{++i:D3}";
            string local = Path.Combine(root, label), frozen = local + ".json", receipt = local + ".verified.json";
            if (action == "status")
            {
                if (File.Exists(receipt))
                {
                    var batch = Read<Receipt>(receipt);
                    Compare(batch.Files, Read<Dictionary<string, Entry>>(frozen));
                    done += group.Length;
                    bytes += batch.Files.Values.Sum(e => e.Size);
                    Console.WriteLine($"{label} | {batch.Files.Count} files verified {batch.CheckedUtc.LocalDateTime:g}");
                }
                else if (File.Exists(frozen)) Console.WriteLine($"{label} | staged, pending Drive verification");
                else if (Directory.EnumerateDirectories(root, label + "-attempt-*").Any())
                    Console.WriteLine($"{label} | download started, no sealed inventory yet");
                continue;
            }
            var names = Names(group);
            Console.WriteLine($"{label} | {group.Length} photos + {names.Length - group.Length} clips");
            if (!File.Exists(frozen))
            {
                Require(!verify && !File.Exists(receipt), "Missing local manifest");
                Require(new DriveInfo(Path.GetPathRoot(root)!).AvailableFreeSpace > cfg.ReserveGiB * 1073741824L, "Local free space below reserve");

                var excluded = plan.Pool.Except(group).Select(a => a.Still).ToArray();
                var preview = source!.Preview(plan.Recent, excluded);
                Require(Names(preview).SequenceEqual(names), "iCloud selection changed. No substitution allowed.");
                // Never trust leftovers from an interrupted attempt. Keep them in their own folder.
                var attempt = local + "-attempt-" + Guid.NewGuid().ToString("N");
                Directory.CreateDirectory(attempt);
                Require(!File.GetAttributes(attempt).HasFlag(FileAttributes.ReparsePoint), "Linked staging folder");
                source.Get(plan.Recent, excluded, attempt);
                var incoming = Snapshot(attempt, names);
                if (Directory.Exists(local)) Compare(incoming, Snapshot(local, names));
                else Directory.Move(attempt, local);
                Save(frozen, incoming);
            }
            var expected = Read<Dictionary<string, Entry>>(frozen);
            Compare(expected, Snapshot(local, names));
            if (File.Exists(receipt)) Compare(Read<Receipt>(receipt).Files, expected);
            LivePairs.Check(local, group);
            drive.Transfer(local, cfg.Destination + "/" + label, expected, verify);
            Compare(expected, Snapshot(local, names));
            if (!File.Exists(receipt)) Save(receipt, new Receipt(DateTimeOffset.UtcNow, expected));
            foreach (var pair in expected) all.Add(label + "/" + pair.Key, pair.Value);
            done += group.Length;
            bytes += expected.Values.Sum(e => e.Size);
            Console.WriteLine($"[{new string('#', done / 5).PadRight(20)}] {done}/100 verified | {bytes / 1e6:F1} MB | ETA {clock.Elapsed * (100 - done) / done:hh\\:mm\\:ss}");
            if (stopAfter == i && done < 100) { Console.WriteLine("Paused. Run again to resume."); return; }
        }
        if (action == "status") { Console.WriteLine($"{done}/100 previously verified | {bytes / 1e6:F1} MB (local receipts only)"); return; }
        Require(done == 100 && all.Count == 100 + live, "Incomplete pilot");
        Save(Path.Combine(root, $"complete-{DateTime.UtcNow.Ticks}.json"), new Receipt(DateTimeOffset.UtcNow, all));
        Console.WriteLine($"VERIFIED | 100 photos, {live} paired videos | SHA-256 and full remote readback");
    }
}
