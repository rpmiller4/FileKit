using static IO;
try
{
    var action = args.FirstOrDefault() ?? "status";
    if (action == "selftest") { Fixture.Test(); return 0; }
    Require(action is "run" or "next" or "verify" or "status" or "archive", "Use run, next, status, verify or selftest.");
    var home = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../.."));
    Environment.SetEnvironmentVariable("FILEKIT_VOLUME",null);
    if(action=="archive" && args.ElementAtOrDefault(1)=="drive-audit")
    {
        Require(args.Length<=3,"Use archive drive-audit [YYYY-MM]");
        Run(Path.Combine(home,".tools/session/Scripts/python.exe"),
            ["-I",Path.Combine(home,"Photos/drive_audit.py"),..args.Skip(2)],home);
        return 0;
    }
    if (action=="archive" && args.Length>=2 && args[1]=="photos")
    {
        Require(args.Length==2 || (args.Length==4 && args[2]=="--after" && int.TryParse(args[3],out int prior) && prior is >=1 and <=999),"Use archive photos [--after NUMBER]");
        Archive.PhotosFirst(home,args.Length==4 ? int.Parse(args[3]) : 0);
        return 0;
    }
    if(action=="archive" && args.Length>=3 && args[1]=="volume")
    {
        Require(int.TryParse(args[2],out var volume) && volume is >=1 and <=999,"Use archive volume NUMBER [status|run|send|verify|map|publish]");
        Environment.SetEnvironmentVariable("FILEKIT_VOLUME",volume.ToString());
        args=["archive",..args.Skip(3)];
        Require(args.Length<2 || !args[1].StartsWith("replica-"),"Replica is configured for the original archive only");
    }
    if (action=="archive" && args.Length==2 && args[1].StartsWith("replica-"))
    {
        if (args[1]=="replica-test") Replica.Test(Path.Combine(home,"state/photos/tests"));
        else Replica.Execute(home,args[1]);
        return 0;
    }
    if (action == "archive" && args.ElementAtOrDefault(1) == "extract")
    {
        Require(args.Length == 3 && int.TryParse(args[2],out _), "Use archive extract ITEM_NUMBER");
        Run(Path.Combine(home, ".tools/session/Scripts/python.exe"), ["-I", Path.Combine(home, "Photos/extract.py"), args[2]], home);
        return 0;
    }
    if (action == "archive") { new Archive(home).Execute(args.ElementAtOrDefault(1) ?? "status"); return 0; }
    var cfg = Read<Settings>(Path.Combine(home, "photos.settings.json"));
    string state = Path.Combine(home, "state", "photos");
    var login = Path.Combine(state, "account.local.json");
    string root = Path.Combine(state, Key(cfg.Destination)[..16]);
    Directory.CreateDirectory(root);
    var account = File.Exists(login) ? Read<Account>(login) : null;
    bool acquire = action is "run" or "next";
    if (acquire) Require(account != null, "Sign in locally using SignIn-Photos.ps1 first.");
    var id = acquire ? Key(account!.email.Trim().ToLowerInvariant()) :
        File.Exists(Path.Combine(root, "selection.json")) ? Read<Plan>(Path.Combine(root, "selection.json")).AccountId : "";
    var source = acquire ? new Apple(home, state, account!, cfg) : null;
    int completed = 0;
    if (action == "next")
    {
        while (File.Exists(Path.Combine(root, $"batch-{completed + 1:D3}.verified.json"))) completed++;
    }
    new Pilot(root, cfg, id, source, new Drive(root, cfg.Transfers)).Execute(acquire ? "run" : action, action == "next" ? completed + 1 : null);
    return 0;
}
catch (Exception ex)
{
    Console.Error.WriteLine("STOPPED | " + ex.Message);
    return 1;
}
