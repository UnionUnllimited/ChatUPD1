import os, tempfile, unittest, time
from pathlib import Path

class CoreTests(unittest.TestCase):
    def setUp(self):
        import core
        self.tmp=tempfile.TemporaryDirectory(); self.c=core
        core.DATA=Path(self.tmp.name); core.DB=core.DATA/'media.sqlite3'; core.init()
    def tearDown(self): self.tmp.cleanup()
    def test_queue_and_recovery(self):
        c=self.c
        with c.db() as db:
            db.execute('INSERT INTO accounts VALUES (?)',('test',))
            db.execute('INSERT INTO videos VALUES (?,?,?)',('abc','/tmp/test.mp4','hash'))
            db.execute('INSERT INTO sounds VALUES (?,?)',('track',1))
        c.cookie_path('test').write_text('[]')
        jid=c.enqueue('abc','test',int(time.time()),'caption','auto')
        with self.assertRaises(ValueError): c.enqueue('abc','test',int(time.time()),'caption','auto')
        self.assertEqual(c.claim()['id'],jid); self.assertIsNone(c.claim())
        c.init()
        with c.db() as db: self.assertEqual(db.execute('SELECT status FROM jobs').fetchone()[0],'review')
    def test_path_validation(self):
        for name in ('../other','..','abc/def',''):
            with self.assertRaises(ValueError): self.c.account_name(name)
    def test_pause(self):
        with self.c.db() as db: db.execute('INSERT INTO settings VALUES (?,?)',('paused','1'))
        self.assertIsNone(self.c.claim())
if __name__=='__main__': unittest.main()
