using static IO;
try
{
    var action = args.FirstOrDefault() ?? "status";
    if (action == "selftest") { Fixture.Test(); return 0; }
    Require(action is "run" or "next" or "verify" or "status", "Use run, next, status, verify or selftest.");
    var home = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../.."));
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
