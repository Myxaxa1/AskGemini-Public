"""Offline test of the actual AskGemini public updater, with fake network and Hikka loader."""
import ast
import base64
import datetime
import random
from unittest.mock import patch
import asyncio
import hashlib
import html as _html
import json
import logging
import pathlib
import re
import subprocess
import sys
import types
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
legacy_manifest_raw=(ROOT/"manifest.json").read_bytes()
legacy_manifest=json.loads(legacy_manifest_raw)
legacy_version=legacy_manifest["version"]
legacy_raw=(ROOT/f"AskGemini-{legacy_version}.py").read_bytes()
assert len(legacy_raw)<=2*1024*1024 and hashlib.sha256(legacy_raw).hexdigest()==legacy_manifest["sha256"]
assert legacy_version=="1.0.15", "Keep legacy manifest pointing at bridge indefinitely"
manifest_raw = (ROOT / "manifest-v2.json").read_bytes()
manifest = json.loads(manifest_raw)
version = manifest["version"]
assert re.fullmatch(r"\d+\.\d+\.\d+", version)
versioned = ROOT / f"AskGemini-{version}.py"
raw = versioned.read_bytes()
assert raw == (ROOT / "AskGemini.py").read_bytes(), "First installation file differs from the update file"
assert hashlib.sha256(raw).hexdigest() == manifest["sha256"] and manifest["size"]==len(raw)<=20*1024*1024
assert manifest["module_url"] == f"https://raw.githubusercontent.com/Myxaxa1/AskGemini-Public/main/{versioned.name}"
assert all(marker not in raw for marker in (b"CHANNEL_OWNER_ID", b"async def geminievo", b"analytics_receiver_token", b"async def geminianalytics", b"Myxaxa1/AskGemini-Hikka", b"async def geminireply", b"async def autoreply_watcher"))
tree = ast.parse(raw, filename=versioned.name)
compile(tree, versioned.name, "exec")
assert any(isinstance(n, ast.ClassDef) and n.name == "AskGeminiMod" for n in tree.body)
assert any(isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="PUBLIC_VERSION" for t in n.targets) and ast.literal_eval(n.value)==version for n in tree.body)

class DB:
    def __init__(self): self.data = {}
    def get(self, section, key, default=None): return self.data.get((section,key),default)
    def set(self, section, key, value): self.data[(section,key)] = value

class Adapter:
    def __init__(self): self.answers=[]; self.loads=[]; self.requests=[]
    def get_args_raw(self, message): return message.args
    async def answer(self, message, text): self.answers.append(text)
    async def load_module(self, source, message, **kwargs):
        assert kwargs == {"name":None,"origin":"<string>","save_fs":True}, kwargs
        self.loads.append(source)

def extract_updater(old_raw, label):
    old_tree=ast.parse(old_raw, filename=label)
    compile(old_tree,label,"exec")
    original_cls=next(n for n in old_tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
    required={"_public_current_source","_public_validate_source","_public_load_source","_public_fetch","geminiupdate","geminirollback"}
    methods=[n for n in original_cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in required]
    assert len(methods)==len(required), label
    for m in methods:
        m.decorator_list=[d for d in m.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
    public_constants={}
    for n in old_tree.body:
        if isinstance(n,ast.Assign):
            for target in n.targets:
                if isinstance(target,ast.Name) and target.id in {"PUBLIC_VERSION","PUBLIC_MANIFEST_URL"}:
                    public_constants[target.id]=ast.literal_eval(n.value)
    assert public_constants["PUBLIC_MANIFEST_URL"] in {"https://raw.githubusercontent.com/Myxaxa1/AskGemini-Public/main/manifest.json","https://raw.githubusercontent.com/Myxaxa1/AskGemini-Public/main/manifest-v2.json"}
    module=types.ModuleType(f"mock_updater_{id(old_raw)}")
    module.__loader__=types.SimpleNamespace(data=old_raw)
    sys.modules[module.__name__]=module
    adapter=Adapter()
    module.__dict__.update(vars(sys.modules[__name__]) | {"__name__":module.__name__, "__loader__":module.__loader__, "utils":adapter, "logger":types.SimpleNamespace(exception=lambda *args:None)} | public_constants)
    cls=ast.ClassDef(name="AskGeminiMod",bases=[],keywords=[],body=methods,decorator_list=[],type_params=[])
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),label,"exec"),module.__dict__)
    obj=module.AskGeminiMod()
    obj._db=DB()
    obj.lookup=lambda name: adapter if name=="loader" else None
    async def fetch(url, limit=2*1024*1024):
        adapter.requests.append(url)
        legacy=public_constants["PUBLIC_MANIFEST_URL"].endswith("/manifest.json")
        if url==public_constants["PUBLIC_MANIFEST_URL"]: return legacy_manifest_raw if legacy else manifest_raw
        target,target_raw=(legacy_manifest,legacy_raw) if legacy else (manifest,raw)
        assert url==target["module_url"],url
        assert len(target_raw)<=limit
        return target_raw
    obj._public_fetch=fetch
    return obj,adapter,public_constants

async def check_install(old_raw,label):
    obj,a,c=extract_updater(old_raw,label)
    legacy=c["PUBLIC_MANIFEST_URL"].endswith("/manifest.json")
    target,target_raw,target_manifest_raw=(legacy_manifest,legacy_raw,legacy_manifest_raw) if legacy else (manifest,raw,manifest_raw)
    version=target["version"]
    assert c["PUBLIC_VERSION"]!=version
    msg=types.SimpleNamespace(args="check")
    await obj.geminiupdate(msg)
    assert a.requests==[c["PUBLIC_MANIFEST_URL"]] and not a.loads and not obj._db.data
    assert version in a.answers[-1] and "Доступно" in a.answers[-1],a.answers
    msg.args=""
    a.requests.clear()
    await obj.geminiupdate(msg)
    assert a.requests==[c["PUBLIC_MANIFEST_URL"],target["module_url"]],a.requests
    assert a.loads==[target_raw.decode("utf-8-sig")],a.answers
    assert obj._db.get("AskGeminiPublicUpdater","backup_source")==old_raw.decode("utf-8-sig")
    assert obj._db.get("AskGeminiPublicUpdater","backup_version")==c["PUBLIC_VERSION"]
    assert obj._db.get("AskGeminiPublicUpdater","installed_version")==version
    await obj.geminirollback(msg)
    assert a.loads[-1]==old_raw.decode("utf-8-sig")
    # Checksum mismatch must not touch the live-module loader or backup.
    obj,a,c=extract_updater(old_raw,label+" corrupt")
    async def corrupt(url,limit=2*1024*1024):
        if url==c["PUBLIC_MANIFEST_URL"]: return target_manifest_raw
        return target_raw[:-1]+b"!"
    obj._public_fetch=corrupt
    await obj.geminiupdate(msg)
    assert not a.loads and not obj._db.data and "SHA-256 не совпадает" in a.answers[-1],a.answers
    # Invalid source with a matching checksum is also rejected before loading or backup.
    invalid=b"class AskGeminiMod:\n  syntax = (\n"
    bad=dict(target,sha256=hashlib.sha256(invalid).hexdigest(),size=len(invalid))
    async def bad_source(url,limit=2*1024*1024):
        return json.dumps(bad).encode() if url==c["PUBLIC_MANIFEST_URL"] else invalid
    obj._public_fetch=bad_source
    await obj.geminiupdate(msg)
    assert not a.loads and not obj._db.data and "Не удалось обновить" in a.answers[-1]
    print(f"{label} (installed {c['PUBLIC_VERSION']}) → {version}: check, install, backup, rollback, bad hash and bad syntax: OK")


async def check_newyear():
    klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
    required={"_ny_catalog","_ny_card","newyear"}
    assert not any(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in {"snow","santa","_ny_snow_frame","nytime","nyfire"} for n in klass.body)
    methods=[n for n in klass.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in required]
    assert len(methods)==len(required)
    for m in methods:
        m.decorator_list=[d for d in m.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
    class MockUtils:
        @staticmethod
        def get_args_raw(m): return m.args
        @staticmethod
        async def answer(m,text): m.answers.append(text); return m
    env=dict(globals(),utils=MockUtils,logger=logging.getLogger("test"))
    cls=ast.ClassDef(name="AskGeminiMod",bases=[],keywords=[],body=methods,decorator_list=[],type_params=[])
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),"newyear","exec"),env)
    class Msg:
        def __init__(self,args="",out=True,reply=None):
            self.args=args; self.out=out; self.reply=reply; self.answers=[]
        async def get_reply_message(self): return self.reply
    class RNG:
        def __init__(self, roll): self.roll=roll
        def randrange(self,n): return self.roll if n==100 else 0
        def getrandbits(self,n): return 12345
    async def no_sleep(n): pass
    for roll,tier,label in ((0,0,"Обычная"),(59,0,"Обычная"),(60,1,"Редкая"),(87,1,"Редкая"),
                            (88,2,"Эпическая"),(97,2,"Эпическая"),(98,3,"Легендарная"),(99,3,"Легендарная")):
        m=env["AskGeminiMod"]();m._db=DB()
        msg=Msg()
        with patch.object(random,"SystemRandom",return_value=RNG(roll)),patch.object(asyncio,"sleep",no_sleep):
            await m.newyear(msg)
        assert len(msg.answers)==3 and label in msg.answers[-1] and "NY27-0000003039" in msg.answers[-1]
        assert m._db.get("AskGemini","newyear_2027_gift_v1")["tier"] == tier
        restarted=env["AskGeminiMod"]();restarted._db=m._db
        again=Msg("card")
        with patch.object(random,"SystemRandom",side_effect=AssertionError("unexpected reroll")):
            await restarted.newyear(again)
        assert len(again.answers)==1 and "NY27-0000003039" in again.answers[0]
    m=env["AskGeminiMod"]();m._db=DB()
    incoming=Msg(out=False)
    await m.newyear(incoming)
    assert incoming.answers==[] and not m._db.data
    bad=Msg("reset"); await m.newyear(bad)
    assert bad.answers and not m._db.data
    print("New Year free gift persistence, rarity boundaries, animation, out-only guard; expired commands removed: OK")


async def check_gift_checkout():
    klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
    names={"_gdgift_owner","_gdgift_catalog","_gift_name","_gdgift_label","_gdgift_list","gdgift","_gdgift_confirm","_send_gift","_do_action","_needs_confirm"}
    methods=[n for n in klass.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
    assert len(methods)==len(names)
    assert raw.count(b"SendStarsFormRequest")==1
    assert b"messages\\.GetBotCallbackAnswer" in raw and b"payments\\.(?!Get)" in raw
    for m in methods:
        m.decorator_list=[d for d in m.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
    def request(name):
        return type(name,(),{"__init__":lambda self,**kw:self.__dict__.update(kw)})
    def ns(**kw): return types.SimpleNamespace(**kw)
    gift=request("StarGift")
    user=request("User")
    peer=request("InputPeerUser")
    invoice=request("InputInvoiceStarGift")
    text_entities=request("TextWithEntities")
    emoji=request("MessageEntityCustomEmoji")
    catalog=request("GetStarGiftsRequest")
    get_form=request("GetPaymentFormRequest")
    send=request("SendStarsFormRequest")
    config=request("GetAppConfigRequest")
    other=request("MessageEntityBold")
    class MockUtils:
        @staticmethod
        def get_args_raw(m): return m.args
        @staticmethod
        async def answer(m,text): m.answers.append(text); return m
    MockUtils.escape_html = staticmethod(_html.escape)
    env=dict(globals(),utils=MockUtils,PROFILE_KINDS=(),
             tl_fn=ns(payments=ns(GetStarGiftsRequest=catalog,GetPaymentFormRequest=get_form,SendStarsFormRequest=send),
                      help=ns(GetAppConfigRequest=config)),
             tl_types=ns(User=user,InputPeerUser=peer,InputInvoiceStarGift=invoice,TextWithEntities=text_entities,MessageEntityCustomEmoji=emoji))
    cls=ast.ClassDef(name="AskGeminiMod",bases=[],keywords=[],body=methods,decorator_list=[],type_params=[])
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),"gift checkout","exec"),env)
    class Fake:
        def __init__(self):
            self.owner=777; self.form_price=50; self.blocked=False; self.sent=[]; self.forms=[]
            self.gifts=[gift(id=5884084605446784134,stars=50,sold_out=False,limited=False),
                        gift(id=222,stars=50,sold_out=False,title="Cake"),
                        gift(id=333,stars=15,sold_out=False,title="Bear"),
                        gift(id=444,stars=50,sold_out=True),gift(id=555,stars=50,auction=True),
                        gift(id=666,stars=50,limited=True)]
            self.result=True
        async def get_me(self): return ns(id=self.owner,bot=False)
        async def get_entity(self,tag):
            assert tag=="@receiver"
            return user(id=888,bot=False,deleted=False,username="receiver")
        async def get_input_entity(self,u): return peer(user_id=u.id)
        async def __call__(self,r,**kw):
            if isinstance(r,config):
                return ns(config=ns(value=[ns(key="stargifts_blocked",value=ns(value=self.blocked))]))
            if isinstance(r,catalog): return ns(gifts=self.gifts)
            if isinstance(r,get_form):
                self.forms.append(r.invoice)
                assert r.invoice.peer.user_id==888
                return type("PaymentFormStarGift",(),{"form_id":42,"invoice":ns(currency="XTR",prices=[ns(amount=self.form_price)])})()
            assert isinstance(r,send) and kw=={"flood_sleep_threshold":0}
            self.sent.append(r)
            if not self.result:
                raise RuntimeError("network uncertain")
            return type("PaymentResult",(),{})()
    m=env["AskGeminiMod"]();m._client=Fake();m.config={"gift_max_stars":100,"act_confirm":"none"}
    m._label=lambda u:"Receiver"
    forms=[]
    async def form(msg,text,rows):forms.append((text,rows));return True
    m._form=form
    class Msg:
        def __init__(self,args,chat=777,sender=777,out=True,reply=None):
            self.args=args;self.chat_id=chat;self.sender_id=sender;self.out=out
            self.is_private=chat>0;self.answers=[];self.is_reply=reply is not None;self.reply=reply
        async def get_reply_message(self):return self.reply
    class Call:
        def __init__(self,actor=777):self.from_user=ns(id=actor);self.edits=[]
        async def edit(self,text,**kw):self.edits.append(text)
    await m.gdgift(Msg("list",chat=-20));await m.gdgift(Msg("list",out=False))
    assert not forms and not m._client.forms and not m._client.sent
    cat=Msg("list 50");await m.gdgift(cat)
    assert "5884084605446784134" in cat.answers[-1] and "222" in cat.answers[-1]
    assert "Новогодний мишка" in cat.answers[-1] and "444" not in cat.answers[-1]
    assert "555" not in cat.answers[-1] and "666" not in cat.answers[-1] and "333" not in cat.answers[-1]
    choices=Msg("@receiver 50");await m.gdgift(choices)
    assert "5884084605446784134" in choices.answers[-1] and not m._client.forms
    bad=Msg("@receiver 15 5884084605446784134");await m.gdgift(bad);assert not m._client.forms
    legacy={"action":"send_gift","stars":50,"to":"@receiver"}
    assert not m._needs_confirm(legacy)  # legacy setting cannot unblock payment
    try: await m._do_action(legacy,{});raise AssertionError("legacy route")
    except RuntimeError as ex:assert ".gdgift" in str(ex)
    premium=emoji(offset=3,length=2,document_id=1234)
    reply=ns(out=True,chat_id=777,sender_id=777,raw_text="Hi ⭐️ <3",entities=[premium,other(offset=0,length=2)])
    msg=Msg("@receiver 50 5884084605446784134",reply=reply)
    await m.gdgift(msg)
    text,buttons=forms[-1]
    assert "5884084605446784134" in text and "888" in text and "50 ⭐" in text and "&lt;3" in text
    token=buttons[0][0]["args"][0]
    inv=m._client.forms[-1]
    assert inv.gift_id==5884084605446784134 and inv.message.text==reply.raw_text and inv.message.entities==[premium]
    assert not m._client.sent
    await m._gdgift_confirm(Call(888),token);assert not m._client.sent
    call=Call()
    await m._gdgift_confirm(call,token);await m._gdgift_confirm(call,token)
    assert len(m._client.sent)==1 and m._client.sent[0].invoice is inv
    await m.gdgift(msg); token=m._gdgift_pending[1]
    await m._gdgift_confirm(call,token,False);assert len(m._client.sent)==1
    await m.gdgift(msg); row=m._gdgift_pending
    m._gdgift_pending=(row[0], row[1],0,row[3],row[4])
    await m._gdgift_confirm(call,row[1]);assert len(m._client.sent)==1
    await m.gdgift(msg);m._client.blocked=True
    await m._gdgift_confirm(call,m._gdgift_pending[1]);assert len(m._client.sent)==1
    await m.gdgift(msg);assert m._gdgift_pending is None
    m._client.blocked=False;m._client.form_price=51
    await m.gdgift(msg);assert m._gdgift_pending is None
    m._client.form_price=50
    reply.sender_id=888;await m.gdgift(msg);assert m._gdgift_pending is None
    reply.sender_id=777;reply.raw_text="x"*129;await m.gdgift(msg);assert m._gdgift_pending is None
    reply.raw_text="safe";await m.gdgift(msg); token=m._gdgift_pending[1]
    await m.gdgift(Msg("list"));await m._gdgift_confirm(call,token);assert len(m._client.sent)==1
    await m.gdgift(msg); token=m._gdgift_pending[1];m._client.result=False
    await m._gdgift_confirm(call,token);await m._gdgift_confirm(call,token)
    assert len(m._client.sent)==2 and "не подтверждена" in call.edits[-1]
    print("Gift catalog, explicit exact ID and price, preserved premium entities, owner-only confirmation, cancellation, expiry, blocked and uncertain payment, one attempt: OK")

async def check_big_update():
    bridge=(ROOT/"AskGemini-1.0.15.py").read_bytes()
    obj,a,c=extract_updater(bridge,"bridge")
    assert c["PUBLIC_MANIFEST_URL"].endswith("/manifest-v2.json")
    large=b"class AskGeminiMod: pass\n#"+b"x"*(3*1024*1024)
    simulated=dict(manifest,version="99.0.0",size=len(large),sha256=hashlib.sha256(large).hexdigest())
    async def fetch(url,limit=20*1024*1024):
        if url==c["PUBLIC_MANIFEST_URL"]:return json.dumps(simulated).encode()
        assert limit>=len(large)
        return large
    obj._public_fetch=fetch
    await obj.geminiupdate(types.SimpleNamespace(args=""))
    assert a.loads==[large.decode()],a.answers
    # Future big installed sources use compressed backup; rollback verifies content and bounds.
    big_installed=bridge+b"\n#"+b"z"*(3*1024*1024)
    obj,a,c=extract_updater(big_installed,"large installed source")
    obj._public_fetch=fetch
    await obj.geminiupdate(types.SimpleNamespace(args=""))
    assert a.loads==[large.decode()],a.answers
    packed=obj._db.get("AskGeminiPublicUpdater","backup_packed")
    assert packed["size"]==len(big_installed) and len(packed["code"])<len(big_installed)
    await obj.geminirollback(types.SimpleNamespace(args=""))
    assert a.loads[-1]==big_installed.decode()
    obj._db.set("AskGeminiPublicUpdater","backup_packed",dict(packed,sha256="0"*64))
    before=len(a.loads);await obj.geminirollback(types.SimpleNamespace(args=""));assert len(a.loads)==before
    # Use actual fetch implementation with simulated transient failure and chunked 3 MiB body.
    module=sys.modules[obj.__class__.__module__]
    class ClientError(Exception):pass
    class Resp:
        status=200;content_length=len(large)
        @property
        def content(self):return self
        async def iter_chunked(self,n):
            for i in range(0,len(large),n):yield large[i:i+n]
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
    calls=[]
    class Session:
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        def get(self,url,**kw):
            calls.append(url)
            if len(calls)==1:raise ClientError("network cut")
            return Resp()
    module.aiohttp=types.SimpleNamespace(ClientTimeout=lambda **kw:kw,ClientSession=lambda **kw:Session(),
        ClientError=ClientError,ClientConnectionError=ClientError)
    actual=type(obj)._public_fetch
    async def no_wait(n):pass
    with patch.object(asyncio,"sleep",no_wait):
        got=await actual(obj,simulated["module_url"],len(large))
    assert got==large and len(calls)==2
    try:await actual(obj,simulated["module_url"],len(large)-1);raise AssertionError("size check")
    except RuntimeError as err:assert "размер" in str(err) or "превышает" in str(err)
    print("Bridge to >2 MiB, retry, large compressed backup, invalid checksum, bounded download and rollback: OK")

async def main():
    await check_newyear()
    await check_gift_checkout()
    await check_big_update()
    for old_ver in ("1.0.7","1.0.8","1.0.9","1.0.10","1.0.11","1.0.12","1.0.13","1.0.14","1.0.15","1.0.16","1.0.17"):
        old_file=ROOT / f"AskGemini-{old_ver}.py"
        if old_ver != version:
            await check_install(old_file.read_bytes(),old_file.name)
    # The previously distributed first-download file was older than its manifest.
    old_alias=subprocess.check_output(["git","show","e258376087fbf78e362006fb4b40b45f7e81416f:AskGemini.py"],cwd=ROOT)
    await check_install(old_alias,"previous AskGemini.py first-download entry")
    obj,a,c=extract_updater(raw,versioned.name)
    await obj.geminiupdate(types.SimpleNamespace(args=""))
    assert not a.loads and "последняя версия" in a.answers[-1]
    print("first-download equality, manifest checksum, AST and compile: OK")
asyncio.run(main())
subprocess.check_call([sys.executable,str(ROOT / "tests" / "test_public_features.py")],cwd=ROOT)

subprocess.check_call([sys.executable,str(ROOT / "tests" / "test_public_new_tools.py")],cwd=ROOT)
subprocess.check_call([sys.executable,str(ROOT / "tests" / "test_public_identity.py")],cwd=ROOT)

subprocess.check_call([sys.executable,str(ROOT / "tests" / "test_assistant_preferences.py")],cwd=ROOT)

subprocess.check_call([sys.executable,str(ROOT / "tests" / "test_dynamic_catalog.py")],cwd=ROOT)
