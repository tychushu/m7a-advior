"""Isolated Chrome fixture. No live Gemini or game account, disposable profile and CDP port."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import os,socket,tempfile,sys,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import install
with socket.socket() as sock:
 sock.bind(('127.0.0.1',0))
 port=sock.getsockname()[1]
chrome=sorted((Path.home()/'Library/Caches/ms-playwright').glob('chromium-*/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing'))[-1]
ext=install.LIVE/"extension"
page_html="""<html><body><article></article><form>
<div role="textbox" contenteditable="true"></div>
<button type=button aria-label="Open input menu to select tools and upload types">+</button>
<input type=file accept="image/jpeg">
<button type=button aria-label="Send message">send</button>
</form>
<script>
let count=0,lastSize=0;
document.querySelector('input').onchange=e=>{
 lastSize=e.target.files[0].size;document.body.append(document.createElement('uploader-file-preview'));
};
document.querySelector('[aria-label="Send message"]').onclick=()=>{
 const textbox=document.querySelector('[role=textbox]');
 let user=document.createElement('section');user.dataset.testId='user-query';user.innerText=textbox.innerText;document.querySelector('article').append(user);
 textbox.innerText='';count++;document.querySelector('uploader-file-preview')?.remove();
};
window.reply=call=>{
 let r=document.createElement('section'),c=document.createElement('code');
 r.dataset.testId='model-response';c.innerText=JSON.stringify(call);r.append(c);document.querySelector('article').append(r)
};
</script></body></html>"""
game_html="""<body style="margin:0"><video autoplay muted width=1280 height=720></video>
<script>
let c=document.createElement('canvas');c.width=1280;c.height=720;
let ctx=c.getContext('2d');ctx.fillStyle='navy';
setInterval(()=>ctx.fillRect(0,0,1280,720),100);window.clicks=0;
document.querySelector('video').srcObject=c.captureStream(10);document.onclick=()=>window.clicks++;
</script></body>"""
with tempfile.TemporaryDirectory(dir='/Users/tycushu/ramdisk') as profile, tempfile.TemporaryDirectory(dir=install.HOME) as testdir, sync_playwright() as pw:
 import shutil
 test=Path(testdir)
 shutil.copytree(install.LIVE.parent,test/"runtime")
 host=test/"runtime/adapter/host.sh"
 code=host.with_name("bridge.py")
 code.write_text(code.read_text().replace("import dc_input",f"""import dc_input
cd.PORT={port}
cd.LOCK_PATH=ROOT/'test.lock'
cd.GUARD_PATH=ROOT/'test.guard'"""))
 hosts=Path(profile)/"NativeMessagingHosts";hosts.mkdir()
 spec=json.loads((install.HOME/"profile/NativeMessagingHosts"/(install.NAME+".json")).read_text())
 spec["path"]=str(host)
 (hosts/(install.NAME+".json")).write_text(json.dumps(spec))
 b=pw.chromium.launch_persistent_context(profile,headless=True,executable_path=chrome,
     viewport={'width':1280,'height':720},args=['--load-extension='+str(ext),'--disable-extensions-except='+str(ext),
     f'--remote-debugging-port={port}','--disable-background-networking','--no-first-run','--autoplay-policy=no-user-gesture-required','--host-resolver-rules=MAP * ~NOTFOUND'])
 def route(r):
  url=r.request.url
  if url=='https://gemini.google.com/app/test': r.fulfill(content_type='text/html',body=page_html)
  elif url=='https://sr.mihoyo.com/cloud': r.fulfill(content_type='text/html',body=game_html)
  else:r.abort()
 b.route('https://**/*',route)
 try:
  game=b.pages[0];game.goto('https://sr.mihoyo.com/cloud')
  gem=b.new_page();gem.goto('https://gemini.google.com/app/test')
  gem.on("pageerror",lambda e:print('error',e))
  ui=b.new_page();ui.goto(install.ORIGIN+'popup.html')
  tab=ui.evaluate("async()=> (await chrome.tabs.query({}))[1].id")
  print('tab',tab,ui.url)
  def cmd(a,**kw):return ui.evaluate('m=>chrome.runtime.sendMessage(m)',dict(action=a,tab=tab,**kw))
  print(cmd('start',mode='ask'));gem.wait_for_timeout(1400);print(gem.locator("body").inner_text()[-180:]);print(cmd('status'))
  assert cmd("status").get("active")
  assert 'SR-' in gem.locator('[role=textbox]').inner_text()
  gem.locator('[aria-label="Send message"]').click()
  def reply(name,**args):
   gem.evaluate('m=>window.reply(m)',dict(gf_tool=name,args=args))
  reply('sr_lookup',kind='role',query='云璃')
  gem.wait_for_function('count===2',timeout=12000)
  print('lookup OK')
  reply('sr_observe')
  gem.wait_for_function('count===3',timeout=16000)
  print('uploaded',gem.evaluate('lastSize'))
  assert gem.evaluate('lastSize')>1000
  token=json.loads(gem.locator('section[data-test-id="user-query"]').last.inner_text().splitlines()[1])['frame']
  reply('sr_click',x=444,y=345,frame=token);gem.wait_for_timeout(4100)
  s=cmd('status');print(s);assert s['pending'] and game.evaluate('clicks')==0
  cmd('approve',approval=s['approval'])
  gem.wait_for_function('count===4',timeout=16000)
  assert game.evaluate('clicks')==1
  reply('sr_click',x=444,y=345,frame=token);gem.wait_for_timeout(4200)
  assert game.evaluate('clicks')==1 and not cmd('status').get('active')
  gem.wait_for_timeout(500)
  assert not (host.parent/"test.lock").exists()
  print('PASS single approval + stale replay rejected',cmd('status'))
  for mode,case in [("auto","unknown"),("auto","multi"),("view","readonly")]:
   gem.reload()
   cmd("start",mode=mode)
   gem.wait_for_timeout(900)
   gem.locator('[aria-label="Send message"]').click()
   if case=="unknown":
    reply("run", command="disabled")
   elif case=="multi":
    gem.evaluate("""()=>{window.reply({gf_tool:"sr_observe",args:{}});let c=document.querySelector("code");c.after(c.cloneNode(true))}""")
   else:
    reply("sr_observe")
    gem.wait_for_function('count===2',timeout=16000)
    tok=json.loads(gem.locator('section[data-test-id="user-query"]').last.inner_text().splitlines()[1])['frame']
    reply("sr_click",x=5,y=5,frame=tok)
   gem.wait_for_timeout(4200)
   assert not cmd("status").get("active") and game.evaluate('clicks')==1
   assert cmd("status").get("lastStop",{}).get("reason")
   print("PASS", case)
  gem.reload()
  cmd("start",mode="auto")
  gem.wait_for_timeout(900)
  gem.locator('[aria-label="Send message"]').click()
  reply("sr_observe")
  gem.wait_for_function('count===2',timeout=16000)
  tok=json.loads(gem.locator('section[data-test-id="user-query"]').last.inner_text().splitlines()[1])['frame']
  reply("sr_click",x=9999,y=10,frame=tok)
  gem.wait_for_function('count===3',timeout=16000)
  assert cmd("status").get("active")
  assert "拒绝（未执行输入）" in gem.locator('section[data-test-id="user-query"]').last.inner_text()
  reply("sr_observe")
  gem.wait_for_function('count===4',timeout=16000)
  print("PASS recoverable refused")
  cmd("stop")
  gem.wait_for_timeout(400)
  assert cmd("status").get("lastStop",{}).get("reason")=="已停止并断开本机服务"
  cmd("resume",mode="auto")
  gem.wait_for_function('count===5',timeout=16000)
  assert cmd("status").get("active")
  assert "续接观察" in gem.locator('section[data-test-id="user-query"]').last.inner_text()
  print("PASS resume in existing chat")
 finally:
  if 'cmd' in locals():print('final',cmd('status'),gem.locator('body').inner_text()[-155:]);cmd('stop')
  b.close()
