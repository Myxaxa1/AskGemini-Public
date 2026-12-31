"""Offline test of the actual AskGemini public updater, with fake network and Hikka loader."""
import ast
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

ROOT = pathlib.Path(__file__).resolve().parents[1]
manifest_raw = (ROOT / "manifest.json").read_bytes()
manifest = json.loads(manifest_raw)
version = manifest["version"]
assert re.fullmatch(r"\d+\.\d+\.\d+", version)
versioned = ROOT / f"AskGemini-{version}.py"
raw = versioned.read_bytes()
assert raw == (ROOT / "AskGemini.py").read_bytes(), "First installation file differs from the update file"
assert hashlib.sha256(raw).hexdigest() == manifest["sha256"]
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
    required={"_public_current_source","_public_validate_source","_public_load_source","geminiupdate","geminirollback"}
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
    assert public_constants["PUBLIC_MANIFEST_URL"]=="https://raw.githubusercontent.com/Myxaxa1/AskGemini-Public/main/manifest.json"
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
        if url==public_constants["PUBLIC_MANIFEST_URL"]: return manifest_raw
        assert url==manifest["module_url"],url
        return raw
    obj._public_fetch=fetch
    return obj,adapter,public_constants

async def check_install(old_raw,label):
    obj,a,c=extract_updater(old_raw,label)
    assert c["PUBLIC_VERSION"]!=version
    msg=types.SimpleNamespace(args="check")
    await obj.geminiupdate(msg)
    assert a.requests==[c["PUBLIC_MANIFEST_URL"]] and not a.loads and not obj._db.data
    assert version in a.answers[-1] and "Доступно" in a.answers[-1],a.answers
    msg.args=""
    a.requests.clear()
    await obj.geminiupdate(msg)
    assert a.requests==[c["PUBLIC_MANIFEST_URL"],manifest["module_url"]],a.requests
    assert a.loads==[raw.decode("utf-8-sig")],a.answers
    assert obj._db.get("AskGeminiPublicUpdater","backup_source")==old_raw.decode("utf-8-sig")
    assert obj._db.get("AskGeminiPublicUpdater","backup_version")==c["PUBLIC_VERSION"]
    assert obj._db.get("AskGeminiPublicUpdater","installed_version")==version
    await obj.geminirollback(msg)
    assert a.loads[-1]==old_raw.decode("utf-8-sig")
    # Checksum mismatch must not touch the live-module loader or backup.
    obj,a,c=extract_updater(old_raw,label+" corrupt")
    async def corrupt(url,limit=2*1024*1024):
        if url==c["PUBLIC_MANIFEST_URL"]: return manifest_raw
        return raw+b"\n# modified"
    obj._public_fetch=corrupt
    await obj.geminiupdate(msg)
    assert not a.loads and not obj._db.data and "SHA-256 не совпадает" in a.answers[-1],a.answers
    # Invalid source with a matching checksum is also rejected before loading or backup.
    invalid=b"class AskGeminiMod:\n  syntax = (\n"
    bad=dict(manifest,sha256=hashlib.sha256(invalid).hexdigest())
    async def bad_source(url,limit=2*1024*1024):
        return json.dumps(bad).encode() if url==c["PUBLIC_MANIFEST_URL"] else invalid
    obj._public_fetch=bad_source
    await obj.geminiupdate(msg)
    assert not a.loads and not obj._db.data and "Не удалось обновить" in a.answers[-1]
    print(f"{label} (installed {c['PUBLIC_VERSION']}) → {version}: check, install, backup, rollback, bad hash and bad syntax: OK")


async def check_newyear():
    klass=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
    required={"_ny_catalog","_ny_card","newyear","_ny_snow_frame","snow","santa"}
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
    await m.newyear(incoming);await m.snow(incoming);await m.santa(incoming)
    assert incoming.answers==[] and not m._db.data
    bad=Msg("reset"); await m.newyear(bad)
    assert bad.answers and not m._db.data
    zone=datetime.timezone(datetime.timedelta(hours=3))
    m._local_now=lambda: datetime.datetime(2026,12,31,23,59,50,tzinfo=zone)
    snow=Msg()
    with patch.object(asyncio,"sleep",no_sleep):
        await m.snow(snow)
    assert len(snow.answers)==3 and "00:00:10" in snow.answers[-1]
    m._local_now=lambda: datetime.datetime(2027,1,1,0,0,0,tzinfo=zone)
    assert "С Новым 2027 годом" in m._ny_snow_frame(0)
    async def sender(): return types.SimpleNamespace(first_name="<Костя>")
    santa=Msg(reply=types.SimpleNamespace(get_sender=sender))
    await m.santa(santa)
    assert "&lt;Костя&gt;" in santa.answers[-1] and "Праздничное поздравление от GDO" in santa.answers[-1]
    print("New Year free gift persistence, rarity boundaries, animation, countdown, greetings and out-only guard: OK")

async def main():
    await check_newyear()
    for old_ver in ("1.0.7","1.0.8","1.0.9","1.0.10"):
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
