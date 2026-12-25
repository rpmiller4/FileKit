using System.Text.Json;
using System.Text.RegularExpressions;
using static IO;

record ReplicaConfig(string target, string snapshot);

static class Replica
{
    public static void Execute(string home, string action)
    {
        var state = Path.Combine(home, "state/photos");
        var cfg = Read<ArchiveConfig>(Path.Combine(home,"archive.settings.json"));
        var options = Read<ReplicaConfig>(Path.Combine(home,"replica.settings.json"));
        Require(Regex.IsMatch(options.target, @"^[\w-]+:FileKit-Photos$"), "Use a dedicated Dropbox target");
        string source = cfg.destination[..cfg.destination.LastIndexOf('/')];
        Require(Regex.IsMatch(source, @"^[\w-]+:FileKit-Photos$") && source != options.target, "Invalid source");
        var plan = new Dictionary<string,Entry>(StringComparer.OrdinalIgnoreCase);
        foreach (var folder in new[]{cfg.destination,cfg.pilot})
        {
            Require(folder.StartsWith(source+"/",StringComparison.Ordinal), "Different source remotes");
            var dir = Path.Combine(state,Key(folder)[..16]);
            var receipt = Read<Receipt>(Directory.GetFiles(dir,"complete-*.json").Order().Last());
            foreach (var (path,entry) in receipt.Files)
                plan.Add(folder[(source.Length+1)..]+"/"+path,entry);
        }
        Require(options.snapshot=="only" || Regex.IsMatch(options.snapshot,"^[a-f0-9]{64}$"),"Set snapshot to only or a SHA-256");
        var proof=Path.Combine(state,Key(cfg.destination)[..16],"published.json");
        var snapshot = options.snapshot == "only" ? (File.Exists(proof)
            ? Path.Combine(state,"FileKit-"+Read<JsonElement>(proof).GetProperty("sha256").GetString()+".sqlite")
            : Directory.GetFiles(state,"FileKit-*.sqlite").Single())
            : Path.Combine(state,"FileKit-"+options.snapshot+".sqlite");
        var manifest = Hash(snapshot);
        Require(Path.GetFileName(snapshot)=="FileKit-"+manifest.Sha256+".sqlite","Snapshot hash mismatch");
        plan.Add("Manifests/"+cfg.destination[(source.Length+1)..]+"/"+Path.GetFileName(snapshot),manifest);
        foreach (var path in plan.Keys)
            Require(!path.Contains('\\') && !path.Any(char.IsControl) && !path.Split('/').Any(s=>s is "" or "." or ".."),"Unsafe path");
        Console.WriteLine($"{source} -> {options.target} | {plan.Count} objects | {plan.Values.Sum(x=>x.Size):N0} bytes");
        if (action=="replica-plan") return;
        Require(action=="replica-copy","Unknown replica action");
        using var guard = File.Open(Path.Combine(state,"replica.lock"),FileMode.OpenOrCreate,FileAccess.Write,FileShare.None);
        var remotes=Run("rclone",["listremotes","--long"],state,true).Split('\n');
        foreach(var (root,type) in new[]{(source,"drive"),(options.target,"dropbox")})
            Require(remotes.Any(s=>Regex.IsMatch(s,"^"+Regex.Escape(root.Split(':')[0]+":")+@"\s+"+type+@"\s*$")),"Check remote type: "+type);
        Copy(state,source,options.target,plan);
        Save(Path.Combine(state,"replica-"+Key(options.target)[..16]+"-"+DateTime.UtcNow.Ticks+".json"),
            new {source,options.target,receipt=new Receipt(DateTimeOffset.UtcNow,plan)});
    }

    static void Copy(string state,string source,string target,Dictionary<string,Entry> plan)
    {
        var list=Path.Combine(state,Guid.NewGuid()+".files");
        File.WriteAllLines(list,plan.Keys);
        string Call(params string[] args)=>Run("rclone",args.Concat(new[]{"--timeout","90s","--retries","3","--checkers","2"}),state,true);
        var rows=JsonSerializer.Deserialize<Row[]>(Call("lsjson",source,"-R","--files-only","--files-from-raw",list,"--hash","--hash-type","sha256"))!;
        var found=rows.ToDictionary(r=>r.Path,StringComparer.OrdinalIgnoreCase);
        Require(found.Count==plan.Count && plan.All(p=>found.TryGetValue(p.Key,out var r) && r.Path==p.Key && r.Size==p.Value.Size && r.Hashes?["sha256"]==p.Value.Sha256),"Source does not match receipts");
        Call("mkdir",target);
        void Verify(bool complete)
        {
            var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(var line in Call("hashsum","SHA-256",target,"--download","--files-from-raw",list).Split('\n',StringSplitOptions.RemoveEmptyEntries))
            {
                var path=line.TrimEnd('\r')[66..];
                Require(seen.Add(path) && plan.TryGetValue(path,out var expected) && line[..64]==expected.Sha256,"Replica conflict. No replacement allowed.");
            }
            Console.WriteLine($"Readback matched {seen.Count}/{plan.Count}");
            Require(!complete || seen.Count==plan.Count,"Missing replica objects");
        }
        Verify(false);
        Run("rclone",["copy",source,target,"--files-from-raw",list,"--ignore-existing","--immutable","--transfers","2","--checkers","2","--stats","15s","--stats-one-line","--stats-log-level","NOTICE","--timeout","90s"],state);
        Verify(true);
    }

    public static void Test(string work)
    {
        var dir=Directory.CreateDirectory(Path.Combine(work,Guid.NewGuid().ToString())).FullName;
        var src=Directory.CreateDirectory(Path.Combine(dir,"source")).FullName;
        var dst=Path.Combine(dir,"target");
        Directory.CreateDirectory(Path.Combine(src,"part"));
        File.WriteAllText(Path.Combine(src,"ignored"),"unlisted");
        var plan=new Dictionary<string,Entry>();
        foreach(var path in new[]{"part/a file.zip","part/photo.xmp","catalog.sqlite"})
        {
            File.WriteAllText(Path.Combine(src,path),path);
            plan.Add(path,Hash(Path.Combine(src,path)));
        }
        Directory.CreateDirectory(dst);
        var existing=Path.Combine(dst,"catalog.sqlite");
        var partial=new Dictionary<string,Entry>{{"catalog.sqlite",plan["catalog.sqlite"]}};
        Copy(dir,src,dst,partial);
        Copy(dir,src,dst,plan);
        Copy(dir,src,dst,plan);
        Require(!File.Exists(Path.Combine(dst,"ignored")),"Unlisted file copied");
        File.WriteAllText(existing,"invalid.sqlite");
        try { Copy(dir,src,dst,plan); }
        catch(InvalidDataException e) when(e.Message.StartsWith("Replica conflict"))
        { Require(File.ReadAllText(existing)=="invalid.sqlite","Conflict overwritten"); Console.WriteLine("Replica tests passed"); return; }
        throw new Exception("Conflict accepted");
    }
}
