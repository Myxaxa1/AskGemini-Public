"""Public FLUX, scoped dialog and help through the actual user entry points. Offline."""
import ast
import base64
import io
import asyncio
import datetime
import hashlib
import json
import html as _html
import logging
from pathlib import Path
import re
from unittest.mock import patch
import time
from types import SimpleNamespace
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "AskGemini.py"
logger = logging.getLogger("test")
NOW = datetime.datetime(2027,1,1,12,0,tzinfo=datetime.timezone.utc)
class DB:
    def __init__(self): self.data={}
    def get(self,ns,k,default=None): return self.data.get((ns,k),default)
    def set(self,ns,k,v): self.data[(ns,k)]=v
class MessageMediaPhoto:
    def __init__(self,ttl=None): self.ttl_seconds=ttl
class Chat:
    def __init__(self,id=-10,forum=False,noforwards=False):
        self.id,self.forum,self.noforwards=id,forum,noforwards
class Channel(Chat): pass
class Msg:
    seq=500
    def __init__(self,request="",chat=None,top=None,reply=None,out=False):
        Msg.seq += 1
        self.id=Msg.seq; self.request=request; self.chat=chat or Chat()
        self.chat_id=self.chat.id;self.is_private=self.chat_id>0;self.answers=[];self.out=out
        self.reply=reply
        self.reply_to=SimpleNamespace(forum_topic=True,reply_to_top_id=top) if self.chat.forum else None
    async def get_chat(self):return self.chat
    async def get_input_chat(self):return self.chat
    async def get_reply_message(self):return self.reply
    async def respond(self,text):self.answers.append(text)
async def answer(m,text):m.answers.append(text);return m
utils=SimpleNamespace(answer=answer,escape_html=_html.escape,
                      get_args_raw=lambda m:m.request,get_chat_id=lambda m:m.chat_id)
class Telegram:
    async def get_me(self):return SimpleNamespace(id=99)
tg_utils=SimpleNamespace(get_peer_id=lambda obj:getattr(obj,"id",None))

class DialogMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_command_cross_context_scope_clear_and_no_action_replay(self):
        src=SOURCE.read_text(encoding="utf-8")
        tree=ast.parse(src)
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
        names={"gemini","_gemini","geminido","_handle","_gdo_dialog_answer","_gdo_information","_gdo_text_question","_gdo_fresh_question",
               "_gdo_memory_scope","_dialog_enabled","_dialog_scope","_dialog_rows","_dialog_safe_text",
               "_dialog_remember","_dialog_context","_dialog_followup","_dialog_search_query","_dialog_clear",
               "_strip_answer_links","_chunks","geminiclear"}
        nodes=[n for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
        assert {n.name for n in nodes}==names
        for n in nodes:n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
        constants=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id in {"WEB_HINT","SAVE_HINT","TG_LIMIT","REFUSAL_RE","UNSURE_RE","RETRY_NUDGE"} for x in n.targets)]
        klass=ast.ClassDef(name="Dialog",bases=[],keywords=[],decorator_list=[],body=nodes)
        env=dict(globals(),tg_utils=SimpleNamespace(get_display_name=lambda e:"чат"))
        exec(compile(ast.fix_missing_locations(ast.Module(body=constants+[klass],type_ignores=[])),"dialog","exec"),env)
        m=env["Dialog"]();m._history={};m._gdo_seen_commands={};m._premium=False
        m.config={"dialog_context":True,"api_key":"test","keep_history":False,"quick_actions":True,
                  "web_search":"off","show_left":False,"show_model":False,"model":"test"}
        m.strings={"thinking":"думать","no_key":"нет ключа","no_q":"нет вопроса","cleared":"очищено"}
        m._client=Telegram();m._last_engines={};m._notice=""
        m._plan=lambda:{"paid":False,"icon":"✨","label":"free"};m._plan_notice=lambda:"";m._decorate=lambda t:t
        m._clock_answer=lambda q:None;m._is_fx_request=lambda q:False;m._quick_plan=lambda q:None
        m._local_now=lambda:NOW;m._is_inline=lambda m:False;m._edit=answer
        m._gdo_memory_context=lambda *a:"";m._analytics_count=lambda *a:None
        async def falsity(*args):return False
        async def nothing(*args):return None
        async def empty(*args):return ""
        async def currency(*args):return "",None
        async def forbidden(*args):raise AssertionError("ambient messages must not be read for dialogue")
        m._gdo_local_tools=falsity;m._get_media=nothing
        m._currency_context=currency;m._reply_brief=empty;m._chat_context=empty
        plans=[];model=[];queries=[]
        async def ask(cid,prompt,images,notify,opts=None):
            model.append((cid,prompt,opts))
            return "Ответ о персонаже",[]
        async def plan(prompt,ctx,notify):
            plans.append(prompt)
            return [],"В этой истории главный герой Гарри Поттер, второй персонаж Рон."
        async def search(q):
            queries.append(q)
            return "Сведения о сериале Гарри Поттер",["источник"]
        m._ask=ask;m._plan_loop=plan;m._web_context=search
        def msg(q,command=".gdo",chat=None,top=None,out=True):
            z=Msg(q,chat=chat or Chat(-77),top=top,out=out)
            z.raw_text=command+" "+q
            return z
        first=msg("назови главных героев романа Гарри Поттер")
        await m.geminido(first)
        self.assertEqual(len(plans),1)
        self.assertIn("Рон",first.answers[-1])
        m._chat_context=forbidden
        follow=msg("а кто из них главный?")
        await m.geminido(follow)
        self.assertEqual(len(plans),1)
        self.assertIn("главный герой Гарри Поттер",model[-1][1])
        self.assertTrue(model[-1][2]["no_history"])
        second=msg("а что известно о новом сериале?",command=".cl")
        await m.gemini(second)
        self.assertIn("назови главных героев романа Гарри Поттер",queries[-1])
        self.assertIn("Ответ о персонаже",model[-1][1])
        self.assertTrue(model[-1][2]["no_history"])
        third=msg("когда он выйдет?")
        await m.geminido(third)
        self.assertEqual(len(plans),1)
        self.assertIn("новом сериале",model[-1][1])
        self.assertIn("новом сериале",queries[-1])
        self.assertEqual(m._dialog_search_query("что такое нейтрино",m._dialog_rows("-77:0")),"что такое нейтрино")
        # Ordinary Gemini shares the same history, but another chat/topic never sees it.
        await m.gemini(msg("что думаешь о нём?",command=".gemini"))
        self.assertIn("новом сериале",model[-1][1])
        await m.gemini(msg("новая тема",command=".gemini",chat=Chat(-88)))
        self.assertNotIn("Гарри Поттер",model[-1][1])
        forum=Channel(id=-100777,forum=True)
        await m.gemini(msg("Вопрос в теме один",command=".gemini",chat=forum,top=11))
        await m.gemini(msg("другая тема",command=".gemini",chat=forum,top=12))
        self.assertNotIn("Вопрос в теме один",model[-1][1])
        # The model planner doesn't receive old conversation when asked to take an action.
        m._chat_context=empty
        count=len(plans)
        await m.geminido(msg("отправь сообщение сюда"))
        self.assertEqual(len(plans),count+1)
        self.assertNotIn("Ответ о персонаже",plans[-1])
        scope="-77:0"
        self.assertTrue(m._dialog_rows(scope))
        m._dialog_remember(scope,9999,"мой пароль: abc","ответ")
        self.assertFalse(any(x["id"]==9999 for x in m._dialog_rows(scope)))
        # Ignore future turns, expired turns, and a late response from before clear.
        self.assertFalse(m._dialog_rows(scope,first.id))
        before=msg(""," .geminiclear")
        await m.geminiclear(before)
        self.assertFalse(m._dialog_rows(scope))
        m._dialog_remember(scope,first.id,"старый запрос","старый ответ")
        self.assertFalse(m._dialog_rows(scope))
        m._dialog_remember(scope,before.id+1,"тест","ответ")
        self.assertTrue(m._dialog_rows(scope))
        m._dialog_recent[scope][-1]["t"]-=5401
        self.assertFalse(m._dialog_rows(scope))
        self.assertTrue(m._dialog_rows("-88:0"))
        m.config["dialog_context"]=False
        self.assertFalse(m._dialog_rows("-88:0"))

class FluxTests(unittest.IsolatedAsyncioTestCase):
    """Actual .gdo entrypoint, no API credentials or network needed."""
    ACCOUNT = "ab" * 16
    TOKEN = "cf_example_test_only_1234567890"
    PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")

    def setUp(self):
        src = SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(src)
        cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
        names = {"geminido","_bio","_dialog_safe_text","_gdo_current_peer_topic","_gdo_topic_id"} | {
            n.name for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name.startswith("_flux_")
        }
        nodes=[]
        for n in cls.body:
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names:
                n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
                nodes.append(n)
        module = ast.Module(body=[
            next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="_FluxError"),
            ast.ClassDef(name="Module",bases=[],keywords=[],body=nodes,decorator_list=[])
        ],type_ignores=[])
        env=dict(globals())
        self.posts=[]; self.files=[]; self.prompts=[]; self.old=[]; self.http=200
        self.payload=json.dumps({"success":True,"result":{"image":base64.b64encode(self.PNG).decode()}}).encode()
        owner=self
        class Response:
            def __init__(self):
                self.status=owner.http
                self.content=self
                self.headers={"Content-Type":"application/json"}
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def iter_chunked(self,n):
                if owner.payload is None:
                    raise asyncio.TimeoutError()
                yield owner.payload[:10]
                yield owner.payload[10:]
        class Session:
            def __init__(self,**kw): pass
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            def post(self,url,**kw):
                owner.posts.append((url,kw))
                return Response()
        class Form:
            def __init__(self): self.fields={}
            def add_field(self,key,value,**kw):self.fields[key]=(value,kw)
        env["aiohttp"]=SimpleNamespace(ClientSession=Session,ClientTimeout=lambda **kw:kw,ClientError=OSError,FormData=Form)
        exec(compile(ast.fix_missing_locations(module),str(SOURCE),"exec"),env)
        self.m=env["Module"]()
        self.m.config={"flux_account_id":self.ACCOUNT,"flux_api_token":self.TOKEN,"flux_daily_limit":3,"api_key":"gemini_test_secret"}
        self.m.strings={"no_key":"Нет Gemini API"}
        self.m._db=DB();self.m._gdo_seen_commands={}
        self.m._keys=lambda:["gemini_test_secret"]
        async def change(msg,text): return await answer(msg,text)
        self.m._edit=change
        async def old(msg,req):
            self.old.append(req)
            await answer(msg,"old route")
            return True
        self.m._gdo_local_tools=old
        async def continuation(*args):return False
        async def ask(chat,question,images,notify,opts):
            self.prompts.append((chat,question,images,opts))
            return self.gemini_answer,[]
        self.gemini_answer='{"prompt":"A cyberpunk cat, cinematic blue light"}'
        self.m._ask=ask
        async def send(peer,file,**kw):
            self.files.append((peer,file.read(),file.name,kw))
            self.last_file=file
            return SimpleNamespace(id=777)
        self.downloads=[]; self.deleted=[]
        self.ref_bytes=b"\xff\xd8\xff"+b"reference image test"+b"\xff\xd9"
        async def download(source,typ,**kw):
            self.downloads.append((source,typ,kw))
            return self.ref_bytes
        self.m._client=SimpleNamespace(send_file=send,download_media=download)
    async def command(self,text,**kw):
        msg=Msg(text,out=True,**kw)
        async def delete():
            self.deleted.append(msg.id)
        msg.delete=delete
        await self.m.geminido(msg)
        return msg
    def photo(self,chat_id=123,top=None,**kw):
        photo=SimpleNamespace(id=888,sizes=[SimpleNamespace(w=320,h=400,type="m"),
                                            SimpleNamespace(w=800,h=1000,type="x")])
        source=SimpleNamespace(id=44,chat_id=chat_id,photo=photo,media=MessageMediaPhoto(),
                               reply_to=SimpleNamespace(reply_to_top_id=top) if top else None,
                               raw_text="PRIVATE CAPTION",out=True)
        for k,v in kw.items():setattr(source,k,v)
        return source
    def no_pillow(self):
        import builtins
        original=builtins.__import__
        def imports(name,*args,**kw):
            if name=="PIL":raise ImportError("Pillow unavailable in test")
            return original(name,*args,**kw)
        return patch("builtins.__import__",side_effect=imports)

    async def test_real_entrypoint_and_forum_memory_only(self):
        chat=Chat(-10,forum=True)
        msg=await self.command("нарисуй кота с подарком и отправь сюда",chat=chat,top=42,
                               reply=SimpleNamespace(raw_text="PRIVATE REPLY"))
        self.assertEqual(self.deleted,[msg.id])
        self.assertFalse(any("отправлена" in a for a in msg.answers))
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.posts[0][0],"https://api.cloudflare.com/client/v4/accounts/"+self.ACCOUNT+"/ai/run/@cf/black-forest-labs/flux-1-schnell")
        self.assertEqual(self.posts[0][1]["headers"],{"Authorization":"Bearer "+self.TOKEN})
        self.assertEqual(self.posts[0][1]["json"],{"prompt":"A cyberpunk cat, cinematic blue light","steps":4})
        self.assertFalse(self.posts[0][1]["allow_redirects"])
        self.assertEqual(self.prompts[0][1],"кота с подарком")
        self.assertIsNone(self.prompts[0][2]);self.assertTrue(self.prompts[0][3]["no_history"])
        self.assertNotIn(self.TOKEN,repr(self.prompts))
        self.assertNotIn("PRIVATE REPLY",repr(self.prompts))
        self.assertEqual(self.files[0][:3],(chat,self.PNG,"flux.png"))
        self.assertEqual(self.files[0][3]["reply_to"],42)
        self.assertTrue(self.last_file.closed)
        self.assertEqual(self.old,[])
        await self.m.geminido(msg)
        self.assertEqual(len(self.posts),1)

    async def test_optional_blank_and_unrelated_commands(self):
        self.m.config["flux_api_token"]=""
        chat=Chat(123)
        src=SimpleNamespace(id=55,chat_id=123,raw_text="Создай изображение зимней улицы",media=None)
        for text, reply in (("нарисуй космос",None),("создай логотип",None),
                            ("дорисуй ему усы",self.photo()),("сделай",src),
                            ("нарисуй по этому промпту",src)):
            msg=await self.command(text,chat=chat,reply=reply)
            self.assertIn("подключи FLUX",msg.answers[-1])
            self.assertIn("flux_account_id",msg.answers[-1])
        msg=await self.command("сгенерируй видео")
        self.assertIn("Генерация видео пока не поддерживается",msg.answers[-1])
        self.assertEqual(self.old,[])
        self.assertEqual(self.posts,[]);self.assertEqual(self.prompts,[]);self.assertEqual(self.downloads,[])
        msg=await self.command("flux статус")
        self.assertIn("flux_account_id",msg.answers[-1])
        self.assertNotIn(self.ACCOUNT,msg.answers[-1])
        self.m.config["flux_api_token"]=self.TOKEN
        for text in ("погода в Москве","план: нарисуй космос","отправь @friend: нарисуй кота","нарисуй кота и поставь на аватар"):
            await self.command(text)
            self.assertEqual(self.old[-1],text)
        self.assertEqual(self.posts,[]);self.assertEqual(self.prompts,[])

    async def test_legacy_generation_removed(self):
        tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
        names={n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        for name in ("geminisvg","_parse_svg","_gdo_create_image"):
            self.assertNotIn(name,names)
        self.assertNotIn("cairosvg",SOURCE.read_text(encoding="utf-8").lower())
        self.m.config["flux_daily_limit"]=8
        await self.command("создай логотип кофейни")
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.old,[])
        msg=await self.command("сгенерируй видео")
        self.assertIn("Генерация видео пока не поддерживается",msg.answers[-1])
        self.assertEqual(len(self.posts),1)

    async def test_invalid_key_or_missing_gemini_and_privacy(self):
        self.m.config["flux_account_id"]="evil.example/path"
        msg=await self.command("flux кот")
        self.assertIn("Проверь",msg.answers[-1])
        self.m.config["flux_account_id"]=self.ACCOUNT
        self.m.config["api_key"]=""
        msg=await self.command("flux кот")
        self.assertIn("Нет Gemini",msg.answers[-1])
        self.m.config["api_key"]="gemini_test_secret"
        msg=await self.command("flux "+self.TOKEN)
        self.assertIn("личные данные",msg.answers[-1])
        self.assertEqual(self.prompts,[]);self.assertEqual(self.posts,[])

    async def test_no_retry_quota_and_http_failure(self):
        self.m.config["flux_daily_limit"]=1
        self.http=429
        msg=await self.command("flux кот")
        self.assertIn("квоту",msg.answers[-1])
        self.assertNotIn(self.TOKEN,repr(msg.answers))
        msg=await self.command("flux собака")
        self.assertIn("лимит FLUX",msg.answers[-1])
        self.assertEqual(len(self.posts),1)
        self.assertEqual(len(self.prompts),1)
        self.assertEqual(self.files,[])
        self.assertFalse(self.m._flux_busy)

    async def test_blocked_prompt_and_bad_provider_payload(self):
        self.gemini_answer='{"blocked":true}'
        msg=await self.command("flux кот")
        self.assertIn("не разрешила",msg.answers[-1])
        self.assertEqual(self.posts,[])
        self.gemini_answer='{"prompt":"A cat"}'
        self.payload=json.dumps({"success":True,"result":{"image":"not base64!"}}).encode()
        msg=await self.command("flux кот")
        self.assertIn("не вернул изображение",msg.answers[-1])
        self.assertEqual(len(self.posts),1);self.assertEqual(self.files,[])

    async def test_unknown_topic_and_uncertain_send(self):
        msg=await self.command("flux кот",chat=Chat(-10,forum=True))
        self.assertIn("тему",msg.answers[-1])
        self.assertEqual(self.posts,[])
        async def rejected(*args,**kw):
            raise OSError(self.TOKEN)
        self.m._client.send_file=rejected
        msg=await self.command("flux кот")
        self.assertIn("не подтвердил",msg.answers[-1])
        self.assertNotIn(self.TOKEN,repr(msg.answers))
        self.assertEqual(len(self.posts),1)
        self.assertFalse(self.m._flux_busy)
        self.assertEqual(self.deleted,[])

    async def test_reply_uses_exact_image_with_klein_multipart_and_removes_status(self):
        chat=Chat(123)
        source=self.photo()
        self.gemini_answer='{"prompt":"Place the same man on a beach, keep his face"}'
        with self.no_pillow():
            msg=await self.command("нарисуй будто он стоит на пляже",chat=chat,reply=source)
        self.assertEqual(self.downloads,[(source,bytes,{"thumb":"m"})])
        self.assertEqual(len(self.posts),1)
        url,kw=self.posts[0]
        self.assertTrue(url.endswith("/ai/run/@cf/black-forest-labs/flux-2-klein-4b"))
        self.assertNotIn("json",kw)
        fields=kw["data"].fields
        self.assertEqual(fields["input_image_0"],(self.ref_bytes,{"filename":"reference.jpg","content_type":"image/jpeg"}))
        self.assertTrue(fields["prompt"][0].startswith("Edit reference image 0"))
        self.assertIn("beach",fields["prompt"][0])
        self.assertEqual(fields["height"][0],"1024")
        self.assertIsNone(self.prompts[0][2])
        self.assertIn("EDIT",self.prompts[0][3]["system"])
        self.assertNotIn("PRIVATE CAPTION",repr(self.prompts))
        self.assertEqual(self.files[0][3]["reply_to"],source.id)
        self.assertEqual(self.deleted,[msg.id])
        self.assertNotIn(source.id,self.deleted)

    async def test_reference_required_and_protected_or_cross_chat_not_downloaded(self):
        chat=Chat(123)
        for req,source in (
            ("нарисуй будто он стоит на пляже",None),
            ("подрисуй усы",None),
            ("подрисуй усы",self.photo(noforwards=True)),
            ("нарисуй кота",self.photo(chat_id=987)),
            ("нарисуй кота",self.photo(media=MessageMediaPhoto(ttl=4))),
        ):
            msg=await self.command(req,chat=chat,reply=source)
            self.assertTrue(any("фото" in text.lower() for text in msg.answers))
        self.assertEqual(self.prompts,[]);self.assertEqual(self.posts,[])
        self.assertEqual(self.downloads,[]);self.assertEqual(self.deleted,[])

    async def test_forum_reference_and_long_description(self):
        chat=Chat(-10,forum=True)
        with self.no_pillow():
            bad=await self.command("подрисуй усы",chat=chat,top=42,reply=self.photo(chat_id=-10,top=43))
            self.assertIn("другой теме",bad.answers[-1])
            msg=await self.command("подрисуй усы",chat=chat,top=42,reply=self.photo(chat_id=-10,top=42))
        self.assertEqual(self.deleted,[msg.id])
        self.assertEqual(self.files[-1][3]["reply_to"],44)
        long="лес, " * 1400
        await self.command("нарисуй "+long)
        self.assertEqual(self.prompts[-1][1],long.strip())
        self.assertGreater(len(self.prompts[-1][1]),4096)
        count=len(self.posts)
        oversize=await self.command("нарисуй "+("лес, "*3300))
        self.assertIn("16000",oversize.answers[-1])
        self.assertEqual(len(self.posts),count)


    async def test_reply_long_prompt_and_natural_wording_use_flux(self):
        chat=Chat(123)
        original="Создай высокодетализированное кинематографическое изображение зимней улицы, неоновое освещение."
        src=SimpleNamespace(id=55,chat_id=123,raw_text=original,media=None)
        self.m.config["flux_daily_limit"]=12
        for command in ("нарисуй по этому промпту","сделай","сгенерируй фото по этому промту","нарисуй","создай изображение","сделай это","выполни промпт","сделай на основе этого промпта"):
            msg=await self.command(command,chat=chat,reply=src)
            self.assertEqual(self.prompts[-1][1],original)
            self.assertTrue(self.posts[-1][0].endswith("flux-1-schnell"))
            self.assertEqual(self.files[-1][3]["reply_to"],src.id)
            self.assertIn(msg.id,self.deleted)
        await self.command(original,chat=chat)
        self.assertIn("кинематографическое",self.prompts[-1][1])
        self.assertEqual(len(self.posts),9)
        self.assertEqual(self.old,[])
        self.assertEqual(self.downloads,[])

    async def test_ambiguous_unrelated_and_protected_text(self):
        chat=Chat(123)
        text=SimpleNamespace(id=55,chat_id=123,raw_text="удали это фото",media=None)
        self.m.config["flux_daily_limit"]=1
        await self.command("нарисуй лес",chat=chat)
        await self.command("сделай",chat=chat,reply=text)
        await self.command("сделай по этому сообщению",chat=chat,reply=text)
        self.assertEqual(self.old,["сделай","сделай по этому сообщению"])
        text.raw_text="Создай изображение зимней улицы"
        self.m.config["flux_daily_limit"]=8
        text.noforwards=True
        msg=await self.command("нарисуй по этому промпту",chat=chat,reply=text)
        self.assertIn("Защищённое",msg.answers[-1])
        text.noforwards=False
        text.chat_id=987
        msg=await self.command("сделай",chat=chat,reply=text)
        self.assertIn("том же чате",msg.answers[-1])
        self.assertEqual(len(self.posts),1)
        self.assertEqual(len(self.prompts),1)
        for req in ("создай канал и картинку","сделай таблицу","скинь видео"):
            await self.command(req,chat=chat)
            self.assertEqual(self.old[-1],req)



    async def test_full_length_replied_prompt_not_truncated(self):
        chat=Chat(123)
        text="Создай изображение " + ("свет, цвет, отражения, " * 500) + "финальная деталь"
        src=SimpleNamespace(id=55,chat_id=123,raw_text=text,media=None)
        msg=await self.command("нарисуй по этому промпту",chat=chat,reply=src)
        self.assertGreater(len(text),4096)
        self.assertEqual(self.prompts[0][1],text)
        self.assertEqual(self.posts[0][1]["json"]["prompt"],"A cyberpunk cat, cinematic blue light")
        self.assertIn(msg.id,self.deleted)
        src.raw_text="Создай изображение " + ("лес, "*3300)
        msg=await self.command("нарисуй по этому промпту",chat=chat,reply=src)
        self.assertIn("16000",msg.answers[-1])
        self.assertEqual(len(self.posts),1)
        self.assertEqual(len(self.prompts),1)


    async def test_overlong_generated_prompt_is_condensed_once(self):
        original=self.m._ask
        replies=iter(['{"prompt":"' + ("light, " * 400) + '"}','{"prompt":"A detailed winter night, blue lights"}'])
        async def varied(*args,**kw):
            self.gemini_answer=next(replies)
            return await original(*args,**kw)
        self.m._ask=varied
        msg=await self.command("нарисуй зимнюю улицу")
        self.assertEqual(len(self.prompts),2)
        self.assertEqual(self.prompts[0][1],self.prompts[1][1])
        self.assertIn("under 1500 characters",self.prompts[1][3]["system"])
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.posts[0][1]["json"]["prompt"],"A detailed winter night, blue lights")
        self.assertIn(msg.id,self.deleted)


class PublicHelpTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_help_public_sections_setup_and_callback_identity(self):
        tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
        names={"_menu","_help_buttons","_help_page_cb","geminihelp","_flux_status","_flux_credentials","_flux_valid_credentials","_flux_input_limit"}
        nodes=[n for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
        assert {n.name for n in nodes}==names
        for n in nodes:n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
        constants=[n for n in cls.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=="HELP_SECTIONS" for x in n.targets)]
        klass=ast.ClassDef(name="Help",bases=[],keywords=[],decorator_list=[],body=constants+nodes)
        env=dict(globals())
        exec(compile(ast.fix_missing_locations(ast.Module(body=[klass],type_ignores=[])),"help","exec"),env)
        m=env["Help"]()
        m.config={"api_key":"never-show-this-gemini-key","flux_account_id":"ab"*16,"flux_api_token":"never-show-cloudflare-token"}
        m._client=Telegram()
        m._plan_line=lambda:"Тариф: тест"
        m._decorate=lambda t:t
        m._install_frame=lambda n:"installation"
        calls=[];installs=[]
        async def form(message,body,rows):
            calls.append((body,rows));return True
        async def install(message):installs.append(True)
        async def edit(message,body):calls.append((body,[]))
        m._form=form;m._play_install=install;m._edit=edit
        def msg(arg="",uid=99):
            z=Msg(arg,out=True);z.sender_id=uid
            return z
        await m.geminihelp(msg())
        body,rows=calls[-1]
        self.assertIn(".geminihelp gdo",body)
        self.assertIn(".geminihelp flux",body)
        self.assertEqual(len([b for row in rows for b in row]),9)
        self.assertLess(len(body),1600)
        for key,_ in m.HELP_SECTIONS:
            content=m._menu(section=key)
            self.assertLess(len(content),3000)
            self.assertIn(".geminihelp</code>",content)
            for forbidden in (".snow",".santa",".nytime",".nytimer",".nyfire",".geminievo",".geminireply","never-show-this-gemini-key","never-show-cloudflare-token","ab"*16):
                self.assertNotIn(forbidden,content)
        await m.geminihelp(msg("flux"))
        for phrase in ("Use REST API","Create a Workers AI API Token","Read и Edit","Account ID","flux_account_id","flux_api_token","16000",".gdo нарисуй"):
            self.assertIn(phrase,calls[-1][0])
        await m.geminihelp(msg("gifts"))
        self.assertIn(".gdgift list 50",calls[-1][0])
        self.assertIn(".gdgift @username 50 ID",calls[-1][0])
        self.assertIn(".newyear",calls[-1][0])
        await m.geminihelp(msg("память"))
        self.assertIn("dialog_context",calls[-1][0]);self.assertIn(".geminiclear",calls[-1][0])
        count=len(calls)
        await m._help_page_cb(SimpleNamespace(from_user=SimpleNamespace(id=77)),"settings",99)
        self.assertEqual(len(calls),count)
        await m._help_page_cb(SimpleNamespace(from_user=SimpleNamespace(id=99)),"settings",99)
        self.assertIn(".geminiupdate check",calls[-1][0])
        self.assertIn(".geminirollback",calls[-1][0])
        await m._help_page_cb(SimpleNamespace(from_user=SimpleNamespace(id=99)),"dev",99)
        self.assertNotIn(".geminievo",calls[-1][0])
        async def no_inline(*args):return False
        m._form=no_inline
        fallback=msg("search")
        await m.geminihelp(fallback)
        self.assertIn(".geminiweb",fallback.answers[-1])
        install_msg=msg("install")
        await m.geminihelp(install_msg)
        self.assertEqual(installs,[True])
        self.assertEqual(install_msg.answers,["installation"])

if __name__=="__main__":
    unittest.main()
