"""Bounded Drive pacing for the organizer only. Never persist raw rclone diagnostics."""
import contextlib, re, sqlite3, subprocess, time

def classify(stderr):
    text=stderr.decode('utf8',errors='replace')
    if re.search(r'invalid_grant|storageQuotaExceeded|dailyLimitExceeded|insufficientPermissions|insufficientFilePermissions',text,re.I):
        return 'access-or-quota',0
    if re.search(r'(?i)rateLimitExceeded|rate limit exceeded|too many requests|(?:http(?:/\S+)?|status(?: code)?|error)[: ]+429\b|quotaExceeded',text):
        delays=re.findall(r'(?i)retry[- ]after[:= ]+(\d+)',text)
        return 'throttle',max([0]+list(map(int,delays)))
    if re.search(r'(?i)timed? out|i/o timeout|deadline exceeded|connection reset|unexpected EOF|(?:http(?:/\S+)?|error)[: ]+50[0234]\b',text):
        return 'transient',0
    return 'ok',0

class Pace:
    def __init__(self,cfg,path,pressure=None):
        self.pressure=pressure
        self.upload=cfg.get('uploadMiBPerSecond',10)
        if not isinstance(self.upload,int) or not 1<=self.upload<=20:raise ValueError('Invalid upload cap')
        self.workers=cfg['transfers']
        self.tps=cfg['transactionsPerSecond']
        self.max_workers=cfg['maxTransfers']
        self.max_tps=cfg['maxTransactionsPerSecond']
        self.attempts=cfg['maxAttempts']
        self.grow=cfg['cleanBatchesToIncrease']
        if not (1<=self.workers<=self.max_workers<=8 and 1<=self.tps<=self.max_tps<=12 and
                1<=self.attempts<=7 and 1<=self.grow<=10):
            raise ValueError('Invalid organizer rate settings')
        self.path=path
        self.clean=self.strikes=0
        self.dirty=False
        self.until=0

    def record(self,op,status,elapsed,code,workers,tps):
        with contextlib.closing(sqlite3.connect(self.path,timeout=15)) as db,db:
            db.execute("pragma synchronous=normal")
            db.execute("""create table if not exists operations(
                at real,op text,status text,elapsed real,exit_code integer,workers integer,tps integer,
                next_workers integer,next_tps integer,resume_at real)""")
            db.execute('insert into operations values(?,?,?,?,?,?,?,?,?,?)',
                       (time.time(),op,status,elapsed,code,workers,tps,self.workers,self.tps,self.until))

    def batch_ok(self):
        if self.dirty:
            self.dirty=False
            return
        self.strikes=0
        self.clean+=1
        if self.clean>=self.grow:
            self.clean=0
            self.workers=min(self.max_workers,self.workers+1)
            self.tps=min(self.max_tps,self.tps+1)

    def run(self,*args):
        op=args[0]
        if op not in ('copy','copyto','mkdir','check','lsjson','cat'):raise ValueError('Unexpected operation')
        if op in ('copy','copyto') and not {'--immutable','--ignore-existing'}.issubset(args):
            raise ValueError('Immutable transfers required')
        for attempt in range(self.attempts):
            delay=self.until-time.time()
            if delay>0:time.sleep(delay)
            self.until=0
            if self.pressure and self.pressure():
                self.workers=min(self.workers,2)
                self.tps=min(self.tps,3)
                self.dirty=True
                self.clean=0
                print('Organizer yielding to primary Drive traffic',flush=True)
            workers,tps=self.workers,self.tps
            cmd=['rclone',*map(str,args),'--transfers',str(workers),'--checkers',str(workers),
                 '--tpslimit',str(tps),'--tpslimit-burst','1','--timeout','90s','--contimeout','20s',
                 '--retries','1','--low-level-retries','3','--log-level','DEBUG','--stats','0']
            if op=='copy':cmd.extend(['--bwlimit',str(self.upload)+'M'])
            start=time.monotonic()
            p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            status,hint=classify(p.stderr)
            if p.returncode and status=='ok':status='failed'
            if status in ('throttle','transient'):
                self.dirty=True
                self.clean=0
                self.strikes=min(6,self.strikes+1)
                self.workers=max(1,workers//2)
                self.tps=max(1,tps//2)
                delay=max(hint,min(300,(15 if status=='throttle' else 5)*2**(self.strikes-1)))
                self.until=time.time()+delay
                print('Drive backoff',status,delay,'seconds',self.workers,'transfers',self.tps,'TPS',flush=True)
            self.record(op,status,time.monotonic()-start,p.returncode,workers,tps)
            if not p.returncode:return p.stdout
            if status not in ('throttle','transient') or attempt+1==self.attempts:
                raise RuntimeError(f'Drive {op} failed ({status}, exit {p.returncode})')
