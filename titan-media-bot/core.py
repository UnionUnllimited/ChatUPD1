import hashlib, json, os, re, sqlite3, subprocess, time, uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(os.getenv('MEDIA_DATA', '/data')).resolve()
DB = DATA / 'media.sqlite3'
TZ = ZoneInfo(os.getenv('TZ', 'Europe/Moscow'))

@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        with c: yield c
    finally: c.close()

def init():
    for sub in ('videos','sessions','inbox','ready'): (DATA/sub).mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.executescript('''PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS accounts(name TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS videos(id TEXT PRIMARY KEY, path TEXT NOT NULL, sha TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS sounds(name TEXT PRIMARY KEY, rank INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, video TEXT NOT NULL UNIQUE, account TEXT NOT NULL, due INTEGER NOT NULL, caption TEXT NOT NULL, sound TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued', detail TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')
        c.execute("UPDATE jobs SET status='review',detail='Interrupted; verify TikTok before taking action' WHERE status='running'")

def account_name(s):
    s=s.strip().lstrip('@')
    if not re.fullmatch(r'[A-Za-z0-9_.]{1,24}', s) or s in ('.','..'): raise ValueError('Некорректное имя аккаунта')
    return s

def cookie_path(name): return DATA/'sessions'/f'TK_cookies_{account_name(name)}.json'

def filehash(path):
    with open(path,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def probe(path):
    r=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,check=True,timeout=30)
    d=json.loads(r.stdout)
    if not any(s['codec_type']=='video' for s in d['streams']): raise ValueError('Нет видеопотока')
    duration=float(d['format']['duration'])
    if not 3 <= duration <= 180: raise ValueError('Допустимая длительность 3–180 секунд')
    return duration

def add_video(path):
    path=Path(path); probe(path); sha=filehash(path)
    with db() as c:
        old=c.execute('SELECT id FROM videos WHERE sha=?',(sha,)).fetchone()
        if old: return old['id'],False
        vid=uuid.uuid4().hex[:12]; dst=DATA/'videos'/f'{vid}.mp4'
        import shutil
        shutil.copyfile(path,dst)
        c.execute('INSERT INTO videos VALUES (?,?,?)',(vid,str(dst),sha))
    return vid,True

def render(src,dst,start=0,length=None):
    duration=probe(src)
    if not 0 <= start < duration or (length is not None and (length<3 or start+length>duration+0.15)):
        raise ValueError('Проверь границы нарезки')
    temp=dst.with_suffix('.tmp.mp4')
    cmd=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-ss',str(start),'-i',str(src)]
    if length is not None: cmd+=['-t',str(length)]
    cmd+=['-map','0:v:0','-an','-vf','scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30','-c:v','libx264','-preset','veryfast','-crf','21','-threads','2','-pix_fmt','yuv420p','-movflags','+faststart',str(temp)]
    try:
        subprocess.run(cmd,check=True,timeout=300,capture_output=True)
        temp.replace(dst)
    finally: temp.unlink(missing_ok=True)
    return dst

def parse_due(s):
    if s=='now': return int(time.time())
    d=datetime.strptime(s,'%Y-%m-%d_%H:%M').replace(tzinfo=TZ)
    if d.timestamp()<time.time()-60: raise ValueError('Время уже прошло')
    return int(d.timestamp())

def enqueue(video,account,due,caption,sound):
    account=account_name(account)
    if not caption.strip() or len(caption)>2000: raise ValueError('Описание: 1–2000 символов')
    if not cookie_path(account).exists(): raise ValueError('Сначала авторизуй аккаунт')
    with db() as c:
        if not c.execute('SELECT 1 FROM accounts WHERE name=?',(account,)).fetchone(): raise ValueError('Аккаунт не добавлен')
        if not c.execute('SELECT 1 FROM videos WHERE id=?',(video,)).fetchone(): raise ValueError('Нет видео с таким ID')
        if sound=='auto':
            row=c.execute('SELECT name FROM sounds ORDER BY rank,name LIMIT 1').fetchone()
            if not row: raise ValueError('Сначала добавь список звуков /sounds')
            sound=row['name']
        try:
            return c.execute('INSERT INTO jobs(video,account,due,caption,sound) VALUES (?,?,?,?,?)',(video,account,due,caption,sound)).lastrowid
        except sqlite3.IntegrityError: raise ValueError('Эта запись уже есть в очереди; повторная публикация отключена')

def claim():
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute("SELECT 1 FROM settings WHERE key='paused' AND value='1'").fetchone(): return None
        j=c.execute("SELECT jobs.*,videos.path FROM jobs JOIN videos ON videos.id=jobs.video WHERE status='queued' AND due<=? ORDER BY due,id LIMIT 1",(int(time.time()),)).fetchone()
        if j: c.execute("UPDATE jobs SET status='running' WHERE id=?",(j['id'],))
        return dict(j) if j else None

def finish(jid,status,detail=''):
    with db() as c: c.execute('UPDATE jobs SET status=?,detail=? WHERE id=?',(status,detail[:500],jid))
