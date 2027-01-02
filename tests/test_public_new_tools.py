"""Offline regression for GDO's new direct tools, request routing and provider boundaries."""
import ast,asyncio,datetime,hashlib,html as _html,io,json,logging,os,re,shutil,tempfile,time,types,unittest,wave
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlparse
from types import SimpleNamespace as NS
SOURCE=Path(__file__).resolve().parents[1]/"AskGemini.py"
TREE=ast.parse(SOURCE.read_text())
CLASS=next(x for x in TREE.body if isinstance(x,ast.ClassDef) and x.name=="AskGeminiMod")
NAMES={"geminido","_gdo_explicit_tools","_gdo_cont_scope","_gdo_cont_rows","_gdo_cont_new","_gdo_cont_remember_gift","_gdo_gift_follow_flags","_gdo_gift_follow","_gdo_video_audio","_gdo_no_speech","_gdo_explicit_reset","_gdo_calculation","_gdo_media_task","_gdo_local_search","_gdo_fresh_question",
       "_gdo_text_question","_gdo_topic_id","_chat_context","_dialog_safe_text","_gdo_take_callback","_gdo_pending_take",
       "_provider_lock","_ask","_ask_inner_entry","_tts","_gemini_file_url","_media_stream","_upload","_delete_files","_gift_read_all","_gdo_weather","_clock_answer",
       "_gdo_read_intent","_gdo_send_topic_args","_gdo_topic_reply","_gdo_file_sent","_start_plan","_mention",
       "_quick_plan","_gdo_dialog_answer","_dialog_followup","_dialog_search_query","_dialog_context","_strip_answer_links","_handle"}
nodes=[n for n in CLASS.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in NAMES]
assert {n.name for n in nodes}==NAMES
for n in nodes:n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
async def answer(m,text):
    m.answers.append(text); return m
utils=NS(get_args_raw=lambda m:m.q,get_chat_id=lambda m:m.chat_id,answer=answer,escape_html=lambda s:_html.escape(str(s)))
tg_utils=NS(get_peer_id=lambda m:m.id)
aiohttp=NS(ClientTimeout=lambda **kw:kw,ClientError=OSError)
class Ambiguous(Exception):pass
env=dict(globals(),_Ambiguous=Ambiguous,WHO_WORDS_N=set(),_nn=lambda s:s,WEB_HINT=re.compile(r"web"),
         MAX_MEDIA_BYTES=15*1024*1024,BASE="https://generativelanguage.googleapis.com/v1beta",logger=logging.getLogger(__name__),
         REFUSAL_RE=re.compile("REFUSAL"),UNSURE_RE=re.compile("UNSURE"),RETRY_NUDGE="retry")
obj=ast.Module(body=[ast.ClassDef(name="Subject",bases=[],keywords=[],decorator_list=[],body=nodes)],type_ignores=[])
exec(compile(ast.fix_missing_locations(obj),"<overnight methods>","exec"),env)
Subject=env["Subject"]

class Msg:
    seq=100
    def __init__(self,q="",chat=-77,topic=None,reply=None,out=True,**kw):
        Msg.seq+=1;self.id=Msg.seq;self.q=q;self.chat_id=chat;self.sender_id=777;self.out=out
        self.chat=NS(id=chat,forum=topic is not None);self.answers=[];self.reply=reply
        self.reply_to=NS(forum_topic=True,reply_to_top_id=topic,reply_to_msg_id=getattr(reply,"id",topic)) if topic is not None else None
        self.is_private=chat>0
        self.__dict__.update(kw)
    async def get_chat(self):return self.chat
    async def get_input_chat(self):return self.chat
    async def get_reply_message(self):return self.reply
def source(**kw):
    d=dict(id=10,chat_id=-77,raw_text="Привет мир",voice=None,video_note=None,photo=None,document=None,
           sender_id=123,out=False,reply_to=None,noforwards=False,ttl_period=None)
    d.update(kw);return NS(**d)
def fixture():
    m=Subject();m.config={"api_key":"test-key","act_context":8,"quick_actions":True}
    m.strings={"no_key":"NO_KEY"};m._gdo_seen_commands={};m._gdo_gift_follow=AsyncMock(return_value=False)
    m._gdo_direct_read=AsyncMock(return_value=False);m._flux_command=AsyncMock(return_value=False)
    m._gdo_local_tools=AsyncMock(return_value=False);m._gdo_memory_scope=AsyncMock(return_value="-77:0")
    m._client=NS(send_file=AsyncMock(return_value=NS(id=44)))
    m.VIDEO_MIME={"video/mp4":"video/mp4"};m.AUDIO_MIME={"audio/ogg":"audio/ogg"}
    m._gdo_video_audio=AsyncMock(return_value=None)
    m._get_media=AsyncMock(return_value=("audio/ogg",b"data"))
    m._ask=AsyncMock(return_value=("Итог",[]))
    return m

class TestTools(unittest.IsolatedAsyncioTestCase):
    async def test_real_command_local_math_and_owner(self):
        m=fixture()
        for q,correct in [("посчитай 15% от 4500","675"),("вычисли (2+3)*4","20"),("калькулятор 0,1+0,2","0.3"),("посчитай -3//2","-2")]:
            msg=Msg(q);await m.geminido(msg);self.assertIn(correct,msg.answers[-1])
        for q in ["посчитай 1/0","посчитай 2^999999","посчитай 1 000+2"]:
            msg=Msg(q);await m.geminido(msg);self.assertIn("⚠️",msg.answers[-1])
        msg=Msg("посчитай 2+2",out=False)
        await m.geminido(msg);self.assertFalse(msg.answers)
        m._ask.assert_not_awaited();m._flux_command.assert_not_awaited()
        self.assertIsNone(m._gdo_calculation("посчитай сколько сообщений в чате"))
        self.assertIsNone(m._gdo_calculation("посчитай __import__('os')"))
    async def test_real_command_transcription_and_translation(self):
        m=fixture();voice=source(voice=True,document=NS(mime_type="audio/ogg",size=500,attributes=[NS(duration=12)]))
        m._gdo_gift_follow=AsyncMock(side_effect=AssertionError("explicit reply must precede gift continuation"))
        msg=Msg("расшифруй",reply=voice);await m.geminido(msg)
        self.assertIn("Расшифровка",msg.answers[-1]);self.assertIn("Итог",msg.answers[-1])
        args=m._ask.await_args.args
        self.assertEqual(args[2],[("audio/ogg",b"data")]);self.assertTrue(args[4]["no_history"])
        self.assertNotIn("Привет мир",args[1])
        msg=Msg("переведи на английский",reply=source());await m.geminido(msg)
        args=m._ask.await_args.args
        self.assertIn("английский",args[1]);self.assertIn("Привет мир",args[1]);self.assertIsNone(args[2])
        self.assertIn("Перевод",msg.answers[-1])
        msg=Msg("кратко",reply=voice);await m.geminido(msg);self.assertIn("Кратко",msg.answers[-1])
        before=m._ask.await_count
        msg=Msg("сколько слов",reply=source());await m.geminido(msg)
        self.assertIn("2</b> слов",msg.answers[-1]);self.assertEqual(m._ask.await_count,before)
    async def test_picture_and_long_output(self):
        m=fixture();m._get_media.return_value=("image/jpeg",b"img");m._ask.return_value=("x"*4001,[])
        src=source(photo=True);msg=Msg("извлеки текст",reply=src);await m.geminido(msg)
        self.assertIn("полный результат",msg.answers[-1])
        args=m._client.send_file.await_args
        self.assertEqual(args.args[1].getvalue(),b"x"*4001);self.assertEqual(args.kwargs["reply_to"],src.id)
        self.assertEqual(m._ask.await_args.args[2],[("image/jpeg",b"img")])
    async def test_protected_foreign_topic_and_size(self):
        m=fixture()
        for src,topic in [
            (source(noforwards=True,voice=True),None),(source(chat_id=-88,voice=True),None),
            (source(voice=True,ttl_period=1),None),
            (source(voice=True,reply_to=NS(forum_topic=True,reply_to_top_id=22)),21),
            (source(voice=True,document=NS(size=51*1024*1024,mime_type="audio/ogg",attributes=[])),None),
            (source(voice=True,document=NS(size=100,mime_type="audio/ogg",attributes=[NS(duration=601)])),None)]:
            msg=Msg("расшифруй",topic=topic,reply=src);await m.geminido(msg);self.assertIn("⚠️",msg.answers[-1])
        m._ask.assert_not_awaited();m._get_media.assert_not_awaited()
        msg=Msg("расшифруй");await m.geminido(msg);self.assertIn("Ответь",msg.answers[-1])
    async def test_large_media_bounds(self):
        for mime,limit in (("video/mp4",100),("audio/ogg",50)):
            m=fixture();doc=NS(mime_type=mime,size=limit*1024*1024,attributes=[NS(duration=600)])
            msg=Msg("расшифруй",reply=source(document=doc))
            await m.geminido(msg)
            self.assertIn("Расшифровка",msg.answers[-1])
            self.assertEqual(m._ask.await_args.args[2],[(mime,(doc,doc.size))])
            m._get_media.assert_not_awaited()
            m._ask.reset_mock()
            doc.size+=1
            msg=Msg("расшифруй",reply=source(document=doc))
            await m.geminido(msg)
            self.assertIn(str(limit)+" МиБ",msg.answers[-1])
            m._ask.assert_not_awaited()
        m=fixture();msg=Msg("извлеки текст",reply=source(document=NS(mime_type="image/jpeg",size=13*1024*1024)))
        await m.geminido(msg);self.assertIn("12 МиБ",msg.answers[-1]);m._ask.assert_not_awaited()
    async def test_large_file_uses_upload_and_cleanup(self):
        m=Subject();m.config={"keep_history":False};m._history={}
        descriptor=(NS(),100*1024*1024)
        uploaded=("video/mp4",{"name":"files/test"})
        m._upload=AsyncMock(return_value=uploaded);m._delete_files=AsyncMock()
        m._ask_inner=AsyncMock(return_value=("ok",[]))
        opts={}
        result=await m._ask_inner_entry(1,"q",[("video/mp4",descriptor)],None,opts)
        self.assertEqual(result,("ok",[]))
        m._upload.assert_awaited_once_with("video/mp4",descriptor)
        self.assertEqual(opts["_orig"],[("video/mp4",descriptor)])
        m._delete_files.assert_awaited_once_with([uploaded])
    async def test_stream_closes_and_detects_mismatch(self):
        m=Subject()
        class Stream:
            def __init__(self):self.chunks=iter([b"abc",b"de"]);self.closed=False
            def __aiter__(self):return self
            async def __anext__(self):
                try:return next(self.chunks)
                except StopIteration:raise StopAsyncIteration
            async def close(self):self.closed=True
        for expected in (5,4,6):
            stream=Stream();m._client=NS(iter_download=lambda *a,**kw:stream)
            if expected==5:self.assertEqual([x async for x in m._media_stream(NS(),expected)],[b"abc",b"de"])
            else:
                with self.assertRaises(RuntimeError):[x async for x in m._media_stream(NS(),expected)]
            self.assertTrue(stream.closed)
    async def test_video_audio_first_and_retry(self):
        m=fixture();doc=NS(mime_type="video/mp4",size=500,attributes=[NS(duration=20)])
        m._get_media.return_value=("video/mp4",b"video")
        m._gdo_video_audio.return_value=("audio/wav",b"speech")
        msg=Msg("расшифруй",reply=source(document=doc))
        m._ask.side_effect=[("[неразборчиво]",[]),("Слышное слово",[])]
        await m.geminido(msg)
        self.assertIn("Слышное слово",msg.answers[-1])
        self.assertEqual(m._ask.await_args_list[0].args[2],[("audio/wav",b"speech")])
        self.assertEqual(m._ask.await_args_list[1].args[2],[("video/mp4",b"video")])
        m._ask.reset_mock();m._ask.side_effect=None;m._ask.return_value=("Привет [неразборчиво]",[])
        msg=Msg("расшифруй",reply=source(document=doc));await m.geminido(msg)
        self.assertIn("Привет",msg.answers[-1]);m._ask.assert_awaited_once()
        m._ask.reset_mock();m._gdo_video_audio.return_value=None;m._ask.return_value=("[неразборчиво]",[])
        msg=Msg("расшифруй",reply=source(document=doc));await m.geminido(msg)
        self.assertIn("отделить не удалось",msg.answers[-1]);self.assertEqual(m._ask.await_count,2)
    @unittest.skipUnless(shutil.which("ffmpeg"),"ffmpeg not installed in test environment")
    async def test_real_ffmpeg_audio_extraction(self):
        m=Subject()
        with tempfile.TemporaryDirectory() as d:
            src=os.path.join(d,"fixture.mp4")
            proc=await asyncio.create_subprocess_exec(shutil.which("ffmpeg"),"-v","error","-f","lavfi","-i","color=size=64x64:rate=5",
                "-f","lavfi","-i","sine=frequency=450:sample_rate=44100","-t","1","-c:v","mpeg4","-c:a","aac",src)
            self.assertEqual(await proc.wait(),0)
            raw=Path(src).read_bytes()
            for streaming in (False,True):
                async def stream(*a):
                    for i in range(0,len(raw),1024):yield raw[i:i+1024]
                m._media_stream=stream
                result=await m._gdo_video_audio(("video/mp4",(NS(),len(raw)) if streaming else raw))
                self.assertIsNotNone(result);self.assertEqual(result[0],"audio/wav")
                with wave.open(io.BytesIO(result[1]),"rb") as wav:
                    self.assertEqual(wav.getframerate(),16000);self.assertEqual(wav.getnchannels(),1);self.assertGreater(wav.getnframes(),8000)
                    self.assertGreater(max(wav.readframes(wav.getnframes())),0)
        self.assertIsNone(await m._gdo_video_audio(("video/mp4",b"invalid")))
    async def test_read_only_gift_followup_scoped(self):
        class User:
            def __init__(self,id):self.id=id
        env["tl_types"]=NS(User=User,Channel=User)
        m=fixture();m.GDO_CONT_TTL=600
        m._gdo_gift_follow=Subject._gdo_gift_follow.__get__(m,Subject)
        me=User(77);m._client.get_input_entity=AsyncMock(return_value=me);m._client.get_entity=AsyncMock(return_value=me)
        m._gift_report=AsyncMock(return_value="Оценка")
        msg=Msg("подарки @owner")
        self.assertFalse(await m._gdo_gift_follow(msg,msg.q))
        scope=await m._gdo_cont_scope(msg)
        m._gdo_cont_remember_gift(scope,msg.id,me,{"estimate":False,"rub":False,"detailed":False},[msg.id])
        other=Msg("а в рублях?",chat=-88)
        self.assertFalse(await m._gdo_gift_follow(other,other.q));m._gift_report.assert_not_awaited()
        same=Msg("а в рублях?")
        self.assertTrue(await m._gdo_gift_follow(same,same.q))
        self.assertEqual(m._gift_report.await_args.args,(me,True,True,False))
        unrelated=Msg("объясни HTTP")
        self.assertFalse(await m._gdo_gift_follow(unrelated,unrelated.q))
        again=Msg("подробно")
        self.assertFalse(await m._gdo_gift_follow(again,again.q))
    async def test_gift_pagination_expanded_and_partial(self):
        m=Subject()
        for count in (3101,10000,10001):
            async def page(obj,offset,limit):
                start=int(offset or 0);end=min(start+limit,count)
                return NS(count=count,gifts=[NS(saved_id=i+1,gift=NS(id=i+1,stars=15)) for i in range(start,end)],
                          next_offset=str(end) if end<count else "")
            m._gift_saved_page=AsyncMock(side_effect=page)
            gifts,complete,reason=await m._gift_read_all(NS())
            self.assertEqual(len(gifts),min(count,10000))
            self.assertEqual(complete,count<=10000)
            self.assertEqual(m._gift_saved_page.await_count,min(100,(count+99)//100))
            if count>10000:self.assertIn("10 000",reason)
    async def test_scope_and_explicit_search(self):
        m=fixture()
        h=lambda top:NS(forum_topic=True,reply_to_top_id=top)
        msg=Msg("найди в чате: проект",topic=21)
        rows=[source(id=10,raw_text="same project",reply_to=h(21)),
              source(id=11,raw_text="other topic",reply_to=h(22)),
              source(id=12,raw_text="protected",reply_to=h(21),noforwards=True),
              source(id=13,raw_text="мой пароль secret",reply_to=h(21)),
              source(id=msg.id+1,raw_text="future message",reply_to=h(21))]
        async def it(*a,**kw):
            for r in rows:yield r
        m._client.iter_messages=it
        m._gdo_current_peer_topic=AsyncMock(return_value=(msg.chat,msg.chat,21))
        m._client.get_messages=AsyncMock(return_value=rows)
        text=await m._chat_context(msg.chat,msg)
        self.assertIn("same project",text)
        for banned in ("other topic","protected","future message","пароль"):
            self.assertNotIn(banned,text)
        self.assertEqual(m._client.get_messages.await_args.kwargs["offset_id"],msg.id)
        await m.geminido(msg)
        self.assertIn("same project",msg.answers[-1]);self.assertNotIn("other topic",msg.answers[-1])
        m._ask.assert_not_awaited()

class TestSafety(unittest.IsolatedAsyncioTestCase):
    async def test_provider_lock_text_and_voice(self):
        m=Subject();entered=asyncio.Event();release=asyncio.Event();order=[]
        async def text(*a):
            order.append("text in");entered.set();await release.wait();order.append("text out");return "ok",[]
        async def tts(*a):
            order.append("voice");return b"ok",24000,"model"
        m._ask_inner_entry=text;m._tts_inner=tts
        a=asyncio.create_task(m._ask(1,"q"));await entered.wait()
        b=asyncio.create_task(m._tts("q","Kore"));await asyncio.sleep(0)
        self.assertEqual(order,["text in"])
        release.set();await a;await b
        self.assertEqual(order,["text in","text out","voice"])
        self.assertFalse(m._provider_lock().locked())
    async def test_callback_and_pending_scope(self):
        m=fixture();orig=Msg("set profile");ctx={"message":orig,"memory_scope":"-77:0"}
        r={"ctx":ctx,"t":time.time()};m._asks={"a":r}
        self.assertIs(m._gdo_take_callback(NS(from_user=NS(id=888)),"a",120),False)
        self.assertIn("a",m._asks)
        self.assertIs(m._gdo_take_callback(NS(from_user=NS(id=777)),"a",120),r)
        self.assertNotIn("a",m._asks)
        m._asks["a"]=dict(r,t=time.time()-121)
        self.assertIsNone(m._gdo_take_callback(NS(from_user=NS(id=777)),"a",120))
        m._pending=r
        self.assertIsNone(await m._gdo_pending_take(Msg(chat=-88)))
        self.assertIs(m._pending,r)
        self.assertIs(await m._gdo_pending_take(Msg()),r)
        self.assertIsNone(m._pending)
    async def test_preflight_invalid_recipient_and_topic(self):
        m=fixture();m._prepare_actions=AsyncMock();m._edit=AsyncMock();m._run_plan=AsyncMock()
        async def target(ref,ctx):
            if ref=="@missing":raise ValueError()
            return NS(id=-77)
        m._target=target
        ctx={"message":Msg(),"entity":NS(id=-77)}
        await m._start_plan(None,[{"action":"send_message","to":"here","text":"first"},{"action":"send_message","to":"@missing","text":"second"}],ctx)
        m._run_plan.assert_not_awaited();self.assertIn("не удалось подтвердить адресата",m._edit.await_args.args[1])
        msg=Msg(topic=31);ctx={"message":msg,"entity":msg.chat}
        self.assertEqual(m._gdo_send_topic_args(ctx,msg.chat),{"reply_to":31})
        with self.assertRaises(RuntimeError):m._gdo_send_topic_args(ctx,NS(id=-88),True)
        msg.reply_to.reply_to_peer_id=999
        with self.assertRaises(RuntimeError):m._gdo_send_topic_args(ctx,msg.chat)
        self.assertFalse(m._gdo_file_sent(None));self.assertFalse(m._gdo_file_sent([NS(id=1)],2))
        self.assertTrue(m._gdo_file_sent([NS(id=1),NS(id=2)],2))
    async def test_missing_method_and_mention(self):
        names={n.name for n in CLASS.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        called={n.func.attr for n in ast.walk(CLASS) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)
                and isinstance(n.func.value,ast.Name) and n.func.value.id=="self" and n.func.attr.startswith("_")}
        self.assertEqual(called-names,{"_client"})
        m=Subject();m._reply_entity=AsyncMock(return_value=NS(username="valid_user"))
        self.assertEqual(await m._mention({}),"@valid_user")
        m._reply_entity.return_value=NS(username=None)
        with self.assertRaises(RuntimeError):await m._mention({})
    async def test_google_upload_boundary(self):
        m=Subject()
        for bad in ["http://generativelanguage.googleapis.com/upload/v1beta/files","https://evil.example/upload/v1beta/files",
                    "https://generativelanguage.googleapis.com.evil.example/upload/v1beta/files","https://user@generativelanguage.googleapis.com/upload/v1beta/files",None]:
            self.assertFalse(m._gemini_file_url(bad))
        self.assertTrue(m._gemini_file_url("https://generativelanguage.googleapis.com/upload/v1beta/files?upload_id=abc"))
        m.config={"api_key":"original"}
        class Resp:
            def __init__(self,status,headers=None,data=None): self.status=status;self.headers=headers or {};self.data=data
            async def __aenter__(self):return self
            async def __aexit__(self,*a):pass
            async def json(self,**kw):return self.data
        class Session:
            def __init__(self,mode):self.mode=mode;self.calls=[];self.deleted=[]
            async def __aenter__(self):return self
            async def __aexit__(self,*a):pass
            def post(self,url,**kw):
                self.calls.append((url,kw))
                if len(self.calls)==1:
                    host="evil.example" if self.mode=="redirect" else "generativelanguage.googleapis.com"
                    return Resp(200,{"X-Goog-Upload-URL":"https://"+host+"/upload/v1beta/files?upload_id=abc"})
                return Resp(200,data={"file":{"name":"files/test","uri":"https://generativelanguage.googleapis.com/v1beta/files/test","state":"FAILED" if self.mode=="failed" else "ACTIVE"}})
            def delete(self,url,**kw):self.deleted.append((url,kw));return Resp(200)
        for mode in ("redirect","failed","ok"):
            session=Session(mode);aiohttp.ClientSession=lambda **kw:session;m._session=lambda **kw:session
            if mode=="ok":
                mime,data=await m._upload("audio/ogg",b"abc");self.assertEqual(data["_file_key"],"original")
                m.config["api_key"]="new"
                await m._delete_files([(mime,data)])
                self.assertEqual(session.deleted[0][1]["headers"]["x-goog-api-key"],"original")
                self.assertNotIn("x-goog-api-key",session.calls[1][1]["headers"])
            else:
                with self.assertRaises(RuntimeError):await m._upload("audio/ogg",b"abc")
                self.assertEqual(len(session.calls),1 if mode=="redirect" else 2)
                self.assertEqual(len(session.deleted),0 if mode=="redirect" else 1)

        class StreamResp(Resp):
            async def __aenter__(self):
                self.received=[chunk async for chunk in self.stream]
                return self
        class StreamingSession(Session):
            def post(self,url,**kw):
                result=super().post(url,**kw)
                if len(self.calls)==2:
                    self.stream_result=StreamResp(result.status,result.headers,result.data)
                    self.stream_result.stream=kw["data"]
                    return self.stream_result
                return result
        async def chunks(doc,size):
            yield b"abc"
            yield b"de"
        m._media_stream=chunks
        session=StreamingSession("ok");aiohttp.ClientSession=lambda **kw:session;m._session=lambda **kw:session
        mime,data=await m._upload("video/mp4",(NS(),5))
        self.assertEqual(session.calls[0][1]["headers"]["X-Goog-Upload-Header-Content-Length"],"5")
        self.assertEqual(session.calls[1][1]["headers"]["Content-Length"],"5")
        self.assertEqual(session.stream_result.received,[b"abc",b"de"])
        await m._delete_files([(mime,data)])
        self.assertEqual(len(session.deleted),1)

class TestRouting(unittest.IsolatedAsyncioTestCase):
    async def test_direct_and_fresh(self):
        m=fixture()
        m._is_inline=lambda _:False;m._dialog_rows=lambda *a:[];m._is_fx_request=lambda _:False;m._semantic_context=AsyncMock(return_value="")
        m._edit=AsyncMock();m._start_plan=AsyncMock();m._gdo_information=AsyncMock(return_value="актуально")
        m._gdo_dialog_answer=AsyncMock(return_value=("обычный ответ",False))
        m._dialog_remember=lambda *a:None;m._my_profile_snapshot=AsyncMock();m._local_now=lambda:datetime.datetime.now(datetime.timezone.utc)
        m._reply_brief=AsyncMock(return_value="");m._chat_context=AsyncMock(return_value="");m._gdo_memory_context=lambda *a:"";m._premium=False
        m._plan_loop=AsyncMock(return_value=([{"action":"send_message","to":"here","text":"hello"}],""))
        for q in ("объясни HTTP","что такое нейтрино","как удалить чат"):
            await m._handle(Msg(),q,{"message":Msg(q),"chat_id":-77})
        self.assertEqual(m._gdo_dialog_answer.await_count,3);m._plan_loop.assert_not_awaited();m._gdo_information.assert_not_awaited()
        await m._handle(Msg(),"что случилось вчера",{"message":Msg(),"chat_id":-77})
        m._gdo_information.assert_awaited_once()
        await m._handle(Msg(),"отправь сообщение сюда",{"message":Msg(),"chat_id":-77})
        self.assertTrue(m._plan_loop.await_count);m._start_plan.assert_awaited_once()
        m._chat_context.assert_not_awaited()
        self.assertFalse(m._gdo_text_question("покажи мой профиль"));self.assertFalse(m._gdo_text_question("расскажи о моих сообщениях"))
        self.assertEqual(m._gdo_read_intent("сколько сообщений написал я"),"count-me")
        self.assertEqual(m._gdo_read_intent("кто сколько написал"),"count-both")
    async def test_weather_natural_order_and_daily_period(self):
        m=Subject()
        m._weather_resolve=AsyncMock(return_value=(dict(name="Москва",admin1="Москва",country="Россия",latitude=55,longitude=37),[]))
        data={"timezone":"Europe/Moscow","current":{"temperature_2m":1,"time":"2027-01-02T03:00","weather_code":0},
              "daily":{"time":["2027-01-0"+str(x) for x in range(2,9)],"temperature_2m_min":[-x for x in range(7)],
                       "temperature_2m_max":[x for x in range(7)],"weather_code":[0]*7,"precipitation_probability_max":[10]*7}}
        class WeatherSession:
            async def __aenter__(self):return self
            async def __aexit__(self,*a):pass
            def get(self,url,params):
                self.params=params
                class Response:
                    status=200
                    async def __aenter__(self):return self
                    async def __aexit__(self,*a):pass
                    async def json(self,**kw):return data
                return Response()
        session=WeatherSession();m._session=lambda *a:session
        result=await m._gdo_weather("погода завтра в Москве")
        self.assertIn("Завтра",result);self.assertIn("03.01",result);self.assertNotIn("Сейчас:",result)
        self.assertEqual(session.params["forecast_days"],2);self.assertEqual(m._weather_resolve.await_args.args[1],"Москве")
        result=await m._gdo_weather("погода в Москве на неделю")
        self.assertIn("08.01",result);self.assertEqual(session.params["forecast_days"],7)
        result=await m._gdo_weather("в Москве погода послезавтра")
        self.assertIn("04.01",result)
        m._local_now=lambda:datetime.datetime(2027,1,2,0,0,tzinfo=datetime.timezone.utc)
        self.assertIn("09:00",m._clock_answer("сколько времени в Токио"))
        self.assertIn("03:30",m._clock_answer("время по UTC+3:30"))

if __name__=="__main__":unittest.main()
