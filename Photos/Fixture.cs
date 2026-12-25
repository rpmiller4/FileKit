using static IO;

// Simulated Apple source. The actual rclone binary is exercised against a local backend.
class Fixture : ISource
{
    public int Downloads;
    public bool Drift;
    public bool Interrupt = true;
    public Asset[] Preview(int n, string[] excluded)
    {
        var names = new List<string>();
        for (int i = 1; i <= Math.Min(n - 4, 120); i++)
        {
            var stem = $"IMG_{i:D4}_ABCD123";
            string still = stem + (i % 2 == 0 ? ".HEIC" : ".JPG");
            if (excluded.Contains(still)) continue;
            names.Add(still);
            if (i % 11 == 0) names.Add(stem + (i % 2 == 0 ? "_HEVC.MOV" : ".MOV"));
        }
        if (Drift) names.Add("changed.jpg");
        return Apple.Parse(names);
    }
    public void Get(int n, string[] excluded, string dir)
    {
        Downloads++;
        foreach (var k in Preview(n, excluded).SelectMany(x => x.Files()))
        {
            var path = Path.Combine(dir, k);
            if (!File.Exists(path)) File.WriteAllText(path, Content(k));
            if (Interrupt) { Interrupt = false; throw new IOException("simulated interruption"); }
        }
    }
    static string Content(string name) => "fixture " + name + " 00000000-aaaa-bbbb-cccc-00000000" + name.Substring(4, 4);
    static void Reject(Action action, string msg)
    {
        try { action(); }
        catch (Exception ex) when (ex.Message.Contains(msg)) { Console.WriteLine("PASS: blocked " + msg); return; }
        throw new Exception("Did not reject " + msg);
    }
    public static void Test()
    {
        var pace=new PrimaryPace(new PrimaryRates(4,6,6,8,2));
        var signals=new DriveSignals();
        signals.Observe("DEBUG: rclone --timeout 90s --contimeout 20s");
        Require(!signals.Congested,"False timeout");
        signals.Observe("HTTP/2 429 Too Many Requests Retry-After: 45");
        Require(signals.Congested && signals.Throttle && pace.Backoff(true,signals.Hint)==45,"Throttle hint");
        Require(pace.Transfers==2 && pace.Tps==3 && pace.Backoff(true,0)==30,"Rate reduction");
        Require(pace.Transfers==1 && pace.Tps==1,"Minimum rates");
        pace.Verified(); pace.Verified();
        Require(pace.Transfers==1,"Premature recovery");
        pace.Verified();
        Require(pace.Transfers==2 && pace.Tps==2,"Recovery");
        for(int i=0;i<30;i++) pace.Verified();
        Require(pace.Transfers==6 && pace.Tps==8,"Rate ceiling");
        signals.Observe("storageQuotaExceeded");
        Require(!signals.Congested,"Permanent failure");

        var root = Path.Combine(Path.GetTempPath(), "FileKit-" + Guid.NewGuid());
        Directory.CreateDirectory(root);
        var dest = Path.Combine(root, "mock-drive");
        var cfg = new Settings(dest, 25, 4, 1, null);
        var f = new Fixture();
        Pilot App() => new(root, cfg, "test", f, new Drive(root, 4, true));
        Reject(() => Apple.Parse(["a_HEVC.MOV"]), "Orphaned");
        Reject(() => Apple.Parse(["a.JPG", "A.jpg"]), "Duplicate");
        Reject(() => App().Execute("run"), "simulated interruption");
        f.Drift = true;
        Reject(() => App().Execute("run"), "selection changed");
        f.Drift = false;
        App().Execute("run", 1);
        Reject(() => LivePairs.Check(Path.Combine(root, "batch-001"), [new Asset("IMG_0011_ABCD123.JPG", "IMG_0022_ABCD123_HEVC.MOV")]), "no shared embedded UUID");
        Require(!File.Exists(Path.Combine(root, "batch-002.json")), "Pause failed");
        // Prepopulate a single matching remote file for the next batch.
        var partial = Directory.CreateDirectory(Path.Combine(dest, "batch-002"));
        File.WriteAllText(Path.Combine(partial.FullName, "IMG_0026_ABCD123.HEIC"), Content("IMG_0026_ABCD123.HEIC"));
        App().Execute("run");
        Require(f.Downloads == 5, "Redownloaded completed batch");
        App().Execute("verify");
        Require(Directory.GetFiles(dest, "*", SearchOption.AllDirectories).Length == 109, "Wrong file count");
        var first = Directory.GetFiles(Path.Combine(dest, "batch-001")).First();
        File.WriteAllText(first, "corrupt");
        Reject(() => App().Execute("run"), "conflicting");
        Require(File.ReadAllText(first) == "corrupt", "Overwrote conflict");
        File.WriteAllText(Path.Combine(root, "batch-001", Path.GetFileName(first)), "changed");
        Reject(() => App().Execute("verify"), "Local SHA-256 mismatch");
        Console.WriteLine("PASS | simulated 100 photos + 9 Live clips, interrupted acquisition, resume, partial transfer, readback and corruption");
    }
}
