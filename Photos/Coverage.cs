using System.Text.Json;
using static IO;

static class Coverage
{
    public static void Write(string home,string root)
    {
        var plan=Read<JsonElement>(Path.Combine(root,"selection.json"));
        var lost = new HashSet<string>();
        var map=new Dictionary<string,(string Tag,long? Verified)>();
        foreach(var file in Directory.GetFiles(root,"part-???.json"))
        {
            var part=Read<Part>(file);
            string tag=Path.GetFileNameWithoutExtension(file);
            if (part.files.Any(f => !File.Exists(Path.Combine(root, tag, f.Key)) ||
                new FileInfo(Path.Combine(root, tag, f.Key)).Length != f.Value.Size)) lost.Add(tag);
            string proof=Path.Combine(root,tag+".checked.json");
            long? when=null;
            if(File.Exists(proof))
            {
                var r=Read<Receipt>(proof);
                Require(r.Files.Count==part.files.Count && part.files.All(k=>r.Files.GetValueOrDefault(k.Key)==k.Value),"Receipt mismatch");
                when=r.CheckedUtc.ToUnixTimeMilliseconds();
            }
            foreach(var a in part.assets) map.Add(a.GetProperty("id").GetString()!,(tag,when));
        }
        var rows=plan.GetProperty("assets").EnumerateArray().Select((a,i)=>{
            var versions=a.GetProperty("parts");
            var info=map.GetValueOrDefault(a.GetProperty("id").GetString()!);
            return new {
                n=i+1, date=DateTimeOffset.Parse(a.GetProperty("created").GetString()!).ToString("yyyy-MM-dd HH:mm:ss"),
                kind=a.GetProperty("video").GetBoolean()?"Video":versions.TryGetProperty("motion",out _)?"Live Photo":"Photo",
                edited=versions.TryGetProperty("edited",out _), motionEdit=versions.TryGetProperty("editedMotion",out _),
                bytes=versions.EnumerateObject().Sum(v=>v.Value.GetProperty("size").GetInt64()),
                batch=info.Tag, verified=info.Verified, missing=info.Tag!=null && lost.Contains(info.Tag)
            };
        }).ToArray();
        var template=File.ReadAllText(Path.Combine(home,"Photos","coverage.html"));
        var output=Path.Combine(root,"Coverage.html");
        var text=template.Replace("/*DATA*/[]",JsonSerializer.Serialize(rows));
        var tmp=output+"."+Guid.NewGuid()+".tmp";
        File.WriteAllText(tmp,text);
        File.Move(tmp,output,true);
        var python=Path.Combine(home,".tools/session/Scripts/python.exe");
        string events=File.Exists(python) ? Run(python, ["-I",Path.Combine(home,"Photos/map_events.py"),root],home,true) : "{}";
        var counts=Path.Combine(home,"state/photos/library-counts.local.json");
        var grid=File.ReadAllText(Path.Combine(home,"Photos","completion.html"))
            .Replace("/*DATA*/[]",JsonSerializer.Serialize(rows))
            .Replace("/*EVENTS*/{}",JsonSerializer.Serialize(JsonSerializer.Deserialize<JsonElement>(events)))
            .Replace("/*COUNTS*/null", File.Exists(counts)?JsonSerializer.Serialize(Read<JsonElement>(counts)):"null")
            .Replace("/*STAMP*/0",DateTimeOffset.UtcNow.ToUnixTimeMilliseconds().ToString());
        string primary=Path.Combine(root,"Completion.html");
        File.WriteAllText(tmp,grid);
        File.Move(tmp,primary,true);
        Console.WriteLine(primary);
        Console.WriteLine(output);
    }
}
