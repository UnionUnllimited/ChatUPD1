"""One explicitly approved job. No retries on uncertain outcomes."""
import json, os, sys
from core import cookie_path

def main():
    job=json.loads(sys.stdin.read())
    from tiktokautouploader import upload_tiktok
    if not cookie_path(job['account']).is_file(): raise RuntimeError('Login required')
    os.chdir(cookie_path(job['account']).parent)
    # Stop on challenges rather than send account challenge images to external services.
    import tiktokautouploader.function as upstream
    def stop_challenge(*args,**kwargs):
        raise RuntimeError('TikTok challenge: manual review required')
    if hasattr(upstream,'_solve_captcha_if_needed'): upstream._solve_captcha_if_needed=stop_challenge
    # Do not let a background worker launch an interactive login.
    if hasattr(upstream,'_load_or_create_cookies'):
        original=upstream._load_or_create_cookies
        def load_existing(accountname,proxy):
            if not cookie_path(accountname).exists() or upstream.check_expiry(accountname):
                raise RuntimeError('Session expired; run login manually')
            return original(accountname,proxy)
        upstream._load_or_create_cookies=load_existing
    kwargs=dict(video=job['rendered'],description=job['caption'],accountname=job['account'],sound_name=job['sound'] or None,sound_aud_vol='mix',copyrightcheck=True,headless=True)
    result=upload_tiktok(**kwargs)
    # Return values differ across upstream versions. Do not equate no exception with verified post.
    print('TITAN_RESULT='+json.dumps({'result':str(result)[:300]}),flush=True)

if __name__=='__main__': main()
