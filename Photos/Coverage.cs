using System.Text.Json;
using static IO;

static class Coverage
{
    public static void Write(string home,string root)
    {
        var plan=Read<JsonElement>(Path.Combine(root,"selection.json"));
        var map=new Dictionary<string,(string Tag,long? Verified)>();
        foreach(var file in Directory.GetFiles(root,"part-???.json"))
        {
            var part=Read<Part>(file);
            string tag=Path.GetFileNameWithoutExtension(file);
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
                batch=info.Tag, verified=info.Verified
            };
        }).ToArray();
        var template=File.ReadAllText(Path.Combine(home,"Photos","coverage.html"));
        var output=Path.Combine(root,"Coverage.html");
        var text=template.Replace("/*DATA*/[]",JsonSerializer.Serialize(rows));
        var tmp=output+"."+Guid.NewGuid()+".tmp";
        File.WriteAllText(tmp,text);
        File.Move(tmp,output,true);
        Console.WriteLine(output);
    }
}
