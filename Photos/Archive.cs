using System.Diagnostics;
using System.Text.Json;
using System.Text.RegularExpressions;
using static IO;

record ArchiveConfig(string destination, string pilot, int items, int batchItems, int workers, int driveTransfers, int timeoutSeconds, int retries);
record Part(Dictionary<string, Entry> files, JsonElement[] assets);
class Archive
{
    public static void PhotosFirst(string home,int after)
    {
        string state=Path.Combine(home,"state/photos");
        using var queue=File.Open(Path.Combine(state,"queue.lock"),FileMode.OpenOrCreate,FileAccess.Write,FileShare.None);
        var shared=new PrimaryPace(Read<PrimaryRates>(Path.Combine(home,"primary-rate.settings.json")));
        for(int i=1;i<=999;i++)
        {
            if(File.Exists(Path.Combine(state,"pause.txt"))) { Console.WriteLine("Queue paused between volumes."); return; }
            Environment.SetEnvironmentVariable("FILEKIT_VOLUME",i.ToString());
            var volume=new Archive(home,shared);
            string marker=Path.Combine(volume.root,"published.json");
            if(i==after && !File.Exists(marker))
            {
                Console.WriteLine($"Waiting for verified publication of {volume.cfg.destination}");
                var wait=Stopwatch.StartNew();
                while(!File.Exists(marker))
                {
                    if(File.Exists(Path.Combine(state,"pause.txt"))) return;
                    Require(wait.Elapsed.TotalHours<2,"Publication still pending. Check the active transfer.");
                    Thread.Sleep(10000);
                }
            }
            Require(i>after || File.Exists(marker),"Prior volume missing");
            if(File.Exists(marker)) continue;
            Console.WriteLine($"Starting {volume.cfg.destination}");
            if(!Directory.EnumerateFiles(volume.root,"complete-*.json").Any())
            {
                try { volume.Execute("run"); }
                catch (InvalidDataException ex) when (File.Exists(Path.Combine(volume.root,"staged.json")) &&
                    (ex.Message==Mismatch || ex.Message.StartsWith("Changed local package ",StringComparison.Ordinal)))
                {
                    using (File.Open(Path.Combine(volume.root,"drive.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None))
                        Run(volume.python, ["-I","-u",Path.Combine(home,"Photos/recover_part.py")],volume.root);
                    volume.Execute("run");
                }
            }
            volume.Execute("publish");
            Require(File.Exists(marker),"Missing manifest receipt");
            var plan=Read<JsonElement>(Path.Combine(volume.root,"selection.json"));
            if(plan.GetProperty("assets").GetArrayLength()<volume.cfg.items)
            {
                Console.WriteLine("Partial final volume. Reconcile exceptions and deferred videos.");
                return;
            }
        }
    }
    readonly string home, root, python;
    readonly ArchiveConfig cfg;
    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly PrimaryPace pace;
    int transfers => pace.Transfers;
    public Archive(string home,PrimaryPace? shared=null)
    {
        this.home = home;
        string? volume = Environment.GetEnvironmentVariable("FILEKIT_VOLUME");
        cfg = Read<ArchiveConfig>(Path.Combine(home, volume==null ? "archive.settings.json":"progressive.settings.json"));
        if(volume!=null)
            cfg=cfg with {destination=cfg.destination[..cfg.destination.LastIndexOf('/')] + $"/Photos-{int.Parse(volume):D3}"};
        Require(Regex.IsMatch(cfg.destination, @"^[\w-]+:FileKit-Photos/[\w-]+$") &&
            Regex.IsMatch(cfg.pilot, @"^[\w-]+:FileKit-Photos/[\w-]+$") && cfg.pilot != cfg.destination, "Use separate archive and pilot folders");
        Require(cfg.items == 1000 && cfg.driveTransfers is >= 1 and <= 6 && cfg.retries is >= 1 and <= 8 && cfg.timeoutSeconds is >= 30 and <= 600 && cfg.workers is >= 1 and <= 8, "Invalid archive settings");
        root = Path.Combine(home, "state", "photos", Key(cfg.destination)[..16]);
        Directory.CreateDirectory(root);
        python = Path.Combine(home, ".tools/session/Scripts/python.exe");
        pace=shared ?? new PrimaryPace(volume==null
            ? new PrimaryRates(cfg.driveTransfers,6,cfg.driveTransfers,8,2)
            : Read<PrimaryRates>(Path.Combine(home,"primary-rate.settings.json")));
    }
    void Log(string phase, int batch, double seconds, long bytes, string status, double delay = 0)
    {
        Run(python, ["-I", Path.Combine(home, "Photos/events.py"), root, phase, batch.ToString(), seconds.ToString("F3", System.Globalization.CultureInfo.InvariantCulture), bytes.ToString(), status, transfers.ToString(), delay.ToString(System.Globalization.CultureInfo.InvariantCulture), pace.Tps.ToString()], root);
    }
    string Cloud(string phase, int batch, long bytes, params string[] args)
    {
        for (int i = 0; ; i++)
        {
            var psi = new ProcessStartInfo("rclone") { RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, WorkingDirectory = root };
            foreach (var a in args.Concat(new[] { "--timeout", cfg.timeoutSeconds + "s", "--contimeout", "20s", "--retries", "1", "--low-level-retries", "2", "--stats", "15s", "--stats-one-line", "--stats-log-level", "NOTICE", "--transfers", transfers.ToString(), "--checkers", transfers.ToString(), "--tpslimit", pace.Tps.ToString(), "--tpslimit-burst", "1", "--log-level", "DEBUG" }))
                psi.ArgumentList.Add(a);
            if (phase is "copy" or "readback") Log(phase=="copy"?"sending":"checking",batch,0,0,"ok");
            var timer = Stopwatch.StartNew();
            using var proc = Process.Start(psi)!;
            var stdout = proc.StandardOutput.ReadToEndAsync();
            var signals=new DriveSignals();
            while (proc.StandardError.ReadLine() is string line)
            {
                signals.Observe(line);
                if (line.Contains("NOTICE:") && (line.Contains("ETA ") || line.Contains("differences found"))) Console.WriteLine(line);
            }
            proc.WaitForExit();
            var result = stdout.GetAwaiter().GetResult();
            var ok = proc.ExitCode == 0;
            if(signals.Limit!=null)
            {
                Console.WriteLine($"Drive limit | {phase} | {signals.Limit}");
                Log("limit",batch,0,0,signals.Limit);
            }
            string status=ok ? "ok" : !signals.Congested ? "exit-"+proc.ExitCode :
                          signals.Throttle ? "throttle" : signals.Timeout ? "timeout" : "transient";
            Log(phase,batch,timer.Elapsed.TotalSeconds,ok ? bytes : 0,status);
            if(signals.Congested)
            {
                int delay=pace.Backoff(signals.Throttle,signals.Hint);
                Console.WriteLine($"Primary backoff {delay}s | {transfers} transfers | {pace.Tps} HTTP/s");
                Log("backoff",batch,0,0,signals.Throttle ? "throttle" : "retry",delay);
                Thread.Sleep(TimeSpan.FromSeconds(delay));
                if(!ok && phase=="copy") throw new IOException("Transient upload error");
                if(!ok && i<cfg.retries) continue;
            }
            if(ok) return result;
            throw new InvalidDataException($"rclone {phase} exit {proc.ExitCode}. No overwrite. Check telemetry and resume.");
        }
    }
    Dictionary<string, Entry> List(string dest, int batch = 0)
    {
        var rows = JsonSerializer.Deserialize<Row[]>(Cloud("listing", batch, 0, "lsjson", dest, "-R", "--fast-list", "--files-only", "--hash", "--hash-type", "sha256"))!;
        return rows.ToDictionary(r => r.Path, r => new Entry(r.Size, r.Hashes?.GetValueOrDefault("sha256") ?? ""), StringComparer.OrdinalIgnoreCase);
    }
    const string Mismatch="Unexpected, missing, unhashed or conflicting Drive file";
    static void Match(Dictionary<string, Entry> expected, Dictionary<string, Entry> actual, bool partial = false)
    {
        Require(actual.All(kv => expected.GetValueOrDefault(kv.Key) == kv.Value) && (partial || actual.Count == expected.Count), Mismatch);
    }
    Dictionary<string, Part> Inventory()
    {
        return Directory.GetFiles(root, "part-???.json").Order().ToDictionary(f => Path.GetFileNameWithoutExtension(f), Read<Part>);
    }
    static Dictionary<string, Entry> Flatten(Dictionary<string, Part> parts) =>
        parts.SelectMany(p => p.Value.files.Select(f => (name: p.Key + "/" + f.Key, entry: f.Value))).ToDictionary(x => x.name, x => x.entry);
    void InspectPilot()
    {
        var dir = Path.Combine(home, "state/photos", Key(cfg.pilot)[..16]);
        var receipt = Read<Receipt>(Directory.GetFiles(dir, "complete-*.json").First());
        Match(receipt.Files, List(cfg.pilot));
        Console.WriteLine($"Pilot reference check | {receipt.Files.Count} remote files matched");
    }
    public void Execute(string command)
    {
        if (command is "run" or "send" or "next" or "verify" or "publish")
        {
            var state = Path.Combine(home, "state/photos");
            if (File.Exists(Path.Combine(state, "drive-profile.local.json")))
            {
                Run(python, ["-I", Path.Combine(home, "Photos/check_drive_profile.py"), "--local"], root);
                Environment.SetEnvironmentVariable("RCLONE_CONFIG", Path.Combine(state, "oauth-filekit/rclone.conf"));
                Console.WriteLine("Drive profile | dedicated FileKit client");
                Log("profile", 0, 0, 0, "dedicated");
            }
            else Log("profile", 0, 0, 0, "default");
        }
        if (command is "manifest" or "publish")
        {
            List<string> args = ["-I", Path.Combine(home, "Photos/manifest.py")];
            if (command == "publish") args.Add("--publish");
            Run(python, args, root);
            return;
        }
        if (command is "timeline" or "map") { Coverage.Write(home, root); return; }
        if (File.Exists(Path.Combine(root, "release-started.json")) && command is "verify" or "audit" or "run" or "send" or "next")
        {
            Require(command == "verify", "Local buffer released. Use verify for Drive readback or extract for recovery.");
            Run(python, ["-I", Path.Combine(home, "Photos/buffer.py"), "--readback", cfg.destination.Split('/').Last()], root);
            return;
        }
        if (command == "audit") { Run(python, ["-I", Path.Combine(home, "Photos/audit.py")], root); return; }
        if (command == "status") { Run(python, ["-I", Path.Combine(home, "Photos/events.py"), root], root); return; }
        bool verify = command == "verify";
        Require(verify || command is "run" or "send" or "next", "Use archive run, send, next, verify or status");
        using var guard = File.Open(Path.Combine(root, "drive.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        new Drive(root, transfers).Ready(cfg.destination);
        InspectPilot();
        if (!verify) Cloud("mkdir", 0, 0, "mkdir", cfg.destination);
        var remote = List(cfg.destination);
        Match(Flatten(Inventory()), remote, true);
        using var producer = command == "run" && !File.Exists(Path.Combine(root, "staged.json")) ?
            Process.Start(new ProcessStartInfo(python) { UseShellExecute = false, WorkingDirectory = home, ArgumentList = { "-I", "-u", Path.Combine(home, "Photos/stage.py") } }) : null;
        int prior = 0, done = 0;
        long total = 0;
        var all = new Dictionary<string, Entry>();
        var estimateFile = Path.Combine(root, "estimates.jsonl");
        long priorBytes = 0;
        long estimateSize = 0;
        int expectedCount=cfg.items;
        while (true)
        {
            var inventory = Inventory();
            var remaining = inventory.Keys.Skip(all.Keys.Select(k => k.Split('/')[0]).Distinct().Count()).ToArray();
            var tags = remaining.Take(command == "next" ? 1 : Math.Max(4,transfers)).ToArray();
            if (tags.Length == 0)
            {
                if (File.Exists(Path.Combine(root, "staged.json"))) break;
                Require(!verify && (producer == null || !producer.HasExited), "Incomplete source staging");
                if (OperatingSystem.IsWindows() && producer == null && (command == "next" || command == "send"))
                {
                    try
                    {
                        using var check = File.Open(Path.Combine(root, "stage.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.ReadWrite);
                        check.Lock(0, 1);
                        check.Unlock(0, 1);
                    }
                    catch (IOException) { Thread.Sleep(3000); continue; }
                    if (File.Exists(Path.Combine(root, "staged.json"))) break;
                    throw new InvalidDataException("Staging stopped before completion. Use archive run to resume.");
                }
                if (clock.Elapsed.TotalHours > 12) throw new TimeoutException("Stage wait exceeded 12h");
                Thread.Sleep(3000); continue;
            }
            var current = Flatten(tags.ToDictionary(t => t, t => inventory[t]));
            int batch = int.Parse(tags[0].Split('-')[1]);
            var watch = Stopwatch.StartNew();
            bool previous = true;
            foreach (var tag in tags)
            {
                var stamp = Path.Combine(root, tag + ".checked.json");
                if (File.Exists(stamp)) Match(inventory[tag].files, Read<Receipt>(stamp).Files);
                else previous = false;
            }
            foreach (var (path, expected) in current)
            {
                Require(Hash(Path.Combine(root, path)) == expected, "Changed local package " + path);
                all.Add(path, expected);
            }
            var missing = current.Keys.Where(k => !remote.ContainsKey(k)).ToArray();
            int count = tags.Sum(t => inventory[t].assets.Length);
            long bytes = current.Values.Sum(e => e.Size);
            Console.WriteLine($"{tags.First()}..{tags.Last()} | {count} items | {missing.Length} new objects | {transfers} streams | {pace.Tps} HTTP/s");
            string Paths(IEnumerable<string> names)
            {
                var path = Path.Combine(root, Guid.NewGuid() + ".files");
                File.WriteAllLines(path, names);
                return path;
            }
            var newlyMissing = missing.Length > 0;
            if (newlyMissing)
            {
                if(verify) foreach(var path in missing)
                    Log("missing",int.Parse(path.Split('/')[0].Split('-')[1]),0,0,"missing");
                Require(!verify, "Incomplete archive");
                for (int retry = 0; missing.Length > 0; retry++)
                {
                    try
                    {
                        Cloud("copy", batch, missing.Sum(k => current[k].Size), "copy", root, cfg.destination, "--files-from-raw", Paths(missing), "--immutable", "--ignore-existing", "--drive-chunk-size", "32M");
                    }
                    catch (IOException) when (retry < cfg.retries)
                    {
                        remote = List(cfg.destination, batch);
                        Match(Flatten(Inventory()), remote, true);
                        missing = missing.Where(k => !remote.ContainsKey(k)).ToArray();
                        continue;
                    }
                    break;
                }
                remote = List(cfg.destination, batch);
                Match(Flatten(Inventory()), remote, true);
            }
            Require(current.All(p => remote.GetValueOrDefault(p.Key) == p.Value), "Drive digest mismatch");
            if (verify || !previous || newlyMissing)
            {
                Cloud("readback", batch, bytes, "check", root, cfg.destination, "--files-from-raw", Paths(current.Keys), "--download");
                foreach (var (name, entry) in current) Require(Hash(Path.Combine(root, name)) == entry, "Package changed during readback");
                foreach (var tag in tags)
                {
                    var receipt = Path.Combine(root, tag + ".checked.json");
                    if (!File.Exists(receipt)) Save(receipt, new Receipt(DateTimeOffset.UtcNow, inventory[tag].files));
                }
                pace.Verified();
            }
            else { prior += count; priorBytes += bytes; }
            done += count;
            total += bytes;
            Run(python, ["-I", Path.Combine(home, "Photos/manifest.py")], root);
            try { Coverage.Write(home, root); }
            catch (IOException) { Console.WriteLine("Timeline update deferred. Run archive timeline when ready."); }
            var timing = DateTimeOffset.UtcNow;
            if (estimateSize == 0)
            {
                using var plan = JsonDocument.Parse(File.ReadAllText(Path.Combine(root, "selection.json")));
                if(Environment.GetEnvironmentVariable("FILEKIT_VOLUME")!=null)
                    expectedCount=plan.RootElement.GetProperty("assets").GetArrayLength();
                estimateSize = plan.RootElement.GetProperty("assets").EnumerateArray().Sum(a => a.GetProperty("parts").EnumerateObject().Sum(p => p.Value.GetProperty("size").GetInt64()));
            }
            var effective = (total - priorBytes) / clock.Elapsed.TotalSeconds;
            double? eta = done == expectedCount ? 0 : effective > 0 ? Math.Max(0, estimateSize - total) / effective : null;
            Log("verified", batch, watch.Elapsed.TotalSeconds, bytes, "ok");
            if (!verify && done > prior)
                File.AppendAllText(estimateFile, JsonSerializer.Serialize(new { timing, done, total, effective, eta }) + Environment.NewLine);
            Console.WriteLine($"Verified {done}/{expectedCount} | {total / 1e9:F2} GB | {effective / 1e6:F1} MB/s | ETA {(eta.HasValue ? TimeSpan.FromSeconds(eta.Value).ToString("g") : "collecting samples")}");
            if (command == "next" && !previous) return;
        }
        Require(done == expectedCount && done>0 && done<=cfg.items, "Archive count mismatch");
        Match(all, List(cfg.destination));
        InspectPilot();
        Run(python, ["-I", Path.Combine(home, "Photos/audit.py")], root);
        Save(Path.Combine(root, $"complete-{DateTime.UtcNow.Ticks}.json"), new Receipt(DateTimeOffset.UtcNow, all));
        Console.WriteLine($"VERIFIED | {done} items | {all.Count} archive objects | {total} bytes");
    }
}
