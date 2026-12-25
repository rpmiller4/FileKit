using System.Text.RegularExpressions;
using static IO;

record PrimaryRates(int transfers, int transactionsPerSecond, int maxTransfers, int maxTransactionsPerSecond, int cleanGroupsToIncrease);

sealed class PrimaryPace
{
    readonly PrimaryRates settings;
    public int Transfers { get; private set; }
    public int Tps { get; private set; }
    int clean, strikes;
    bool dirty;
    public PrimaryPace(PrimaryRates rates)
    {
        Require(rates.transfers >= 1 && rates.transfers <= rates.maxTransfers && rates.maxTransfers <= 8 &&
                rates.transactionsPerSecond >= 1 && rates.transactionsPerSecond <= rates.maxTransactionsPerSecond &&
                rates.maxTransactionsPerSecond <= 12 && rates.cleanGroupsToIncrease is >= 1 and <= 10,
                "Invalid primary upload rates");
        settings=rates;
        Transfers=rates.transfers;
        Tps=rates.transactionsPerSecond;
    }
    public int Backoff(bool throttle,int hint)
    {
        clean=0;
        dirty=true;
        Transfers=Math.Max(1,Transfers/2);
        Tps=Math.Max(1,Tps/2);
        int delay=Math.Min(300,(throttle ? 15 : 5) << Math.Min(6,strikes));
        strikes=Math.Min(6,strikes+1);
        return Math.Max(delay,hint);
    }
    public void Verified()
    {
        if(dirty) { dirty=false; return; }
        strikes=0;
        if(++clean<settings.cleanGroupsToIncrease) return;
        clean=0;
        Transfers=Math.Min(settings.maxTransfers,Transfers+1);
        Tps=Math.Min(settings.maxTransactionsPerSecond,Tps+1);
    }
}

sealed class DriveSignals
{
    public bool Throttle, Timeout, Transient, Permanent;
    public int Hint;
    public string? Limit;
    public void Observe(string line)
    {
        const RegexOptions opt=RegexOptions.IgnoreCase;
        if(line.Contains("userRateLimitExceeded",StringComparison.OrdinalIgnoreCase)) Limit="userRateLimitExceeded";
        else if(line.Contains("rateLimitExceeded",StringComparison.OrdinalIgnoreCase))
            Limit ??= line.Contains("Previous quota: Requests per minute'",StringComparison.OrdinalIgnoreCase)
                ? "project-requests-per-minute" : "rateLimitExceeded";
        else if(Regex.IsMatch(line,@"429 Too Many|(?:http(?:/\S+)?|status(?: code)?|error)[: ]+429\b",opt)) Limit ??="HTTP-429";
        Permanent |= Regex.IsMatch(line,"invalid_grant|storageQuotaExceeded|dailyLimitExceeded|insufficientPermissions|insufficientFilePermissions",opt);
        Throttle |= Limit!=null || Regex.IsMatch(line,"quotaExceeded|rate limit exceeded|too many requests",opt);
        Timeout |= Regex.IsMatch(line,"timed? out|i/o timeout|deadline exceeded",opt);
        Transient |= Regex.IsMatch(line,@"connection reset|unexpected EOF|5[0-9][0-9] (Internal|Service|Bad Gateway)|temporarily unavailable|error 50[0234]\b",opt);
        var match=Regex.Match(line,@"retry[- ]after[:= ]+(\d+)",opt);
        if(match.Success && int.TryParse(match.Groups[1].Value,out int hint)) Hint=Math.Max(Hint,hint);
    }
    public bool Congested => !Permanent && (Throttle || Timeout || Transient);
}
