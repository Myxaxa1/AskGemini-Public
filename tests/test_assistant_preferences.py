"""Regression for opt-in conversation preferences, archive, private export and scoped models."""
import ast,asyncio,datetime,base64,html as _html,io,json,re,time,logging,unittest
from pathlib import Path
from unittest.mock import AsyncMock,Mock
from types import SimpleNamespace as NS
class DB:
    def __init__(self):self.data={}
    def get(self,a,b,d=None):return self.data.get((a,b),d)
    def set(self,a,b,v):self.data[a,b]=v
class Msg:
    seq=100
    def __init__(self,q="",chat=321,top=0,out=True,reply=None):
        Msg.seq+=1;self.id=Msg.seq;self.q=q;self.chat_id=chat;self.out=out;self.reply=reply
        self.top=top;self.answers=[]
    async def get_chat(self):return NS(forum=bool(self.top))
    async def get_reply_message(self):return self.reply
    @property
    def reply_to(self):return NS(reply_to_top_id=self.top,forum_topic=True) if self.top else None
    @property
    def is_private(self):return self.chat_id>0
async def answer(m,text):m.answers.append(text);return m
utils=NS(get_chat_id=lambda m:m.chat_id,answer=answer,get_args_raw=lambda m:m.q,escape_html=_html.escape)
logger=logging.getLogger(__name__)
BASE="https://generativelanguage.googleapis.com/v1beta"
aiohttp=NS(ClientError=OSError)
source=Path(__file__).resolve().parents[1]/"AskGemini.py"
root=ast.parse(source.read_text())
cls=next(n for n in root.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
names={"_call","_model_id","_catalog_snapshot","_catalog_family","_catalog_rank","_catalog_chat","_pick","geminido","_gdo_memory_scope","_gdo_memory_notes","_gdo_memory_key","_dialog_enabled","_dialog_rows","_dialog_safe_text","_dialog_remember","_dialog_clear","_dialog_context","_ask_inner"}
nodes=[n for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and (n.name in names or n.name.startswith("_assistant_"))]
for n in nodes:n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
exec(compile(ast.fix_missing_locations(ast.Module(body=[ast.ClassDef(name="Subject",bases=[],keywords=[],decorator_list=[],body=nodes)],type_ignores=[])),"<preferences>","exec"))
def fixture(db=None):
    m=Subject();m._db=db or DB();m.config={"dialog_context":True,"system":"safe","api_key":"test","model":"gemini-2.5-flash","auto_switch":True,"keep_history":False}
    m._client=NS(send_file=AsyncMock(return_value=NS(id=88)),get_me=AsyncMock(return_value=NS(id=321)),download_media=AsyncMock())
    m._gdo_seen_commands={};m._kid=lambda k:str(k);m._keys=lambda:["test"];m._cool={};m.strings={"no_key":"NO_KEY"};m._ask=AsyncMock(return_value=("answer",[]));m._strip_answer_links=lambda x:x;m._chunks=lambda x:[x];m._plan=lambda:{"paid":False};m._history={};m._record=Mock()
    models=["gemini-2.5-flash","gemini-3.1-flash-lite","gemini-3.1-pro","gemini-3.8-flash","gemini-3.8-flash-preview"]
    m._api_ids=AsyncMock(return_value=models)
    m._key_dead=lambda k,n:m._quota_state(k,n)[0];m._can=lambda *a:True;m._quota_state=lambda *a:(False,0)
    m._state=Mock(return_value=None);m._set_state=Mock();m._set_model=Mock()
    m._ensure_key=AsyncMock();m._call_rot=AsyncMock(return_value={"candidates":[{"content":{"parts":[{"text":"ok"}]},"finishReason":"STOP"}]})
    return m
async def cmd(m,q,**kw):
    msg=Msg(q,**kw);await m.geminido(msg)
    return msg
class Preferences(unittest.IsolatedAsyncioTestCase):
    async def test_profiles_isolated_and_actual_used_model(self):
        m=fixture()
        await cmd(m,"профиль модели fast",chat=-12,top=7)
        opts=m._assistant_request_options("-12:7","write")
        self.assertEqual(opts["assistant_profile"],"fast")
        self.assertNotIn("assistant_profile",m._assistant_request_options("-12:8","write"))
        self.assertEqual(await m._assistant_pick_profile("fast","",set()),"gemini-3.1-flash-lite")
        self.assertEqual(await m._assistant_pick_profile("auto","python",set()),"gemini-3.8-flash")
        answer,_=await m._ask_inner(-12,"write",None,None,[],set(),opts)
        self.assertEqual(answer,"ok")
        self.assertEqual(opts["used_model"],"gemini-3.1-flash-lite");self.assertEqual(opts["finish"],"STOP")
        m._set_model.assert_not_called();m._set_state.assert_not_called()
        self.assertEqual(m.config["model"],"gemini-2.5-flash")
        m._quota_state=lambda k,n:(n=="gemini-3.1-flash-lite",0)
        self.assertEqual(await m._assistant_pick_profile("fast","",set()),"gemini-3.8-flash")
        m._plan=lambda:{"paid":True}
        self.assertEqual(await m._assistant_pick_profile("coding","",set()),"gemini-3.1-pro")
    async def test_auto_profile_does_not_overthink_educational_questions(self):
        m=fixture();m._plan=lambda:{"paid":True}
        self.assertEqual(m._assistant_profile_kind("auto","объясни как работает Python",set()),"balanced")
        self.assertEqual(m._assistant_profile_kind("auto","напиши код на Python",set()),"coding")
        self.assertEqual(m._assistant_profile_kind("auto","исправь баг в скрипте",set()),"coding")
        self.assertEqual(m._assistant_profile_kind("auto","проанализируй архитектуру",set()),"reasoning")
        self.assertEqual(await m._assistant_pick_profile("auto","объясни как работает Python",set()),"gemini-3.8-flash")
    async def test_discovery_timeout_falls_back_to_configured_model(self):
        m=fixture();m._api_ids=AsyncMock(side_effect=asyncio.TimeoutError())
        opts={"assistant_profile":"auto","assistant_question":"объясни что такое Python"}
        result,_=await m._ask_inner(321,"explain",None,None,[],set(),opts)
        self.assertEqual(result,"ok");self.assertEqual(opts["used_model"],m.config["model"])
        m._set_model.assert_not_called()
    async def test_thinking_options_follow_profile_without_changing_manual_default(self):
        m=fixture();m.config.update({"fast":True,"max_tokens":1600});m._local_now=lambda:datetime.datetime.now(datetime.timezone.utc);m._headers=lambda:{}
        payloads=[]
        class Response:
            status=200;headers={}
            async def json(self,**kwargs):return {}
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
        class Session(Response):
            def post(self,url,**kwargs):
                payloads.append(kwargs["json"])
                return Response()
        m._session=lambda _:Session()
        for opts,zero in [({},True),({"assistant_kind":"reasoning"},False),({"assistant_kind":"coding"},False),({"assistant_kind":"reasoning","no_think":True},True)]:
            await m._call("gemini-2.5-flash","q",None,[],opts)
            self.assertEqual("thinkingConfig" in payloads[-1]["generationConfig"],zero)
        self.assertTrue(m.config["fast"])
    async def test_styles_saved_separately_and_no_planner_mutation(self):
        m=fixture()
        self.assertIn("✅",(await cmd(m,"стиль сохранить мой: без жаргона",chat=-12,top=7)).answers[-1])
        await cmd(m,"стиль мой",chat=-12,top=7)
        opts=m._assistant_request_options("-12:7","?",{"system":"read only","no_history":True})
        self.assertIn("read only",opts["system"]);self.assertIn("без жаргона",opts["system"])
        self.assertNotIn("system",m._assistant_request_options("-12:8","?"))
        self.assertNotIn("system",m._assistant_request_options("-12:7","?",allow_style=False))
        self.assertIn("⚠️",(await cmd(m,"стиль сохранить секрет: api key secret",chat=-12,top=7)).answers[-1])
        await cmd(m,"стиль удалить мой",chat=-12,top=7)
        self.assertNotIn("system",m._assistant_request_options("-12:7","?"))
    async def test_incoming_never_changes_settings(self):
        m=fixture()
        msg=await cmd(m,"память диалог включить",out=False)
        self.assertEqual(msg.answers,[]);self.assertEqual(m._db.data,{})
    async def test_archive_optin_reload_limits_and_clear(self):
        m=fixture();m._dialog_remember("321:0",1,"test","answer")
        self.assertEqual(m._assistant_archive_rows("321:0"),[])
        await cmd(m,"память диалог включить")
        for i in range(2,37):m._dialog_remember("321:0",i,"q"+str(i),"a"+str(i))
        m._dialog_remember("321:0",37,"password x","answer")
        m._dialog_remember("321:0",38,"hello","[nothing]") # legitimate text
        self.assertEqual(len(m._assistant_archive_rows("321:0")),30)
        n=fixture(m._db)
        self.assertEqual(len(n._dialog_rows("321:0")),30)
        self.assertNotIn(37,[r["id"] for r in n._dialog_rows("321:0")])
        self.assertEqual(n._dialog_rows("321:7"),[])
        data=n._assistant_archive_data();data["321:0"][0]["time"]=time.time()-8*86400
        self.assertEqual(len(n._dialog_rows("321:0")),29)
        n._dialog_clear(321,100)
        self.assertFalse(n._dialog_rows("321:0"))
        await cmd(n,"память диалог выключить")
        self.assertFalse(n._assistant_pref("321:0").get("archive"))
    async def test_private_export_and_import_no_overwrite(self):
        m=fixture();m._db.set("AskGemini","gdo_memory_v1",{"-12:7":{"name":"text","secret":"password s"}})
        await cmd(m,"память экспорт заметки",chat=-12,top=7)
        args=m._client.send_file.await_args.args
        self.assertEqual(args[0],"me")
        data=json.loads(args[1].getvalue());self.assertEqual(data["notes"],{"name":"text"})
        data["notes"]["name"]="changed";data["notes"]["new"]="new value"
        raw=json.dumps(data).encode();m._client.download_media.return_value=raw
        rep=NS(out=True,document=NS(size=len(raw)))
        self.assertIn("Избранном",(await cmd(m,"память импорт -12:7",chat=-12,top=7,reply=rep)).answers[-1])
        m._client.download_media.assert_not_awaited()
        self.assertIn("Добавлено: 1",(await cmd(m,"память импорт -12:7",reply=rep)).answers[-1])
        _,notes=m._gdo_memory_notes("-12:7");self.assertEqual(notes["name"],"text");self.assertEqual(notes["new"],"new value")
        self.assertIn("⚠️",(await cmd(m,"память импорт -12:8",reply=rep)).answers[-1])
        data["notes"]["bad"]="token s";m._client.download_media.return_value=json.dumps(data).encode()
        self.assertIn("⚠️",(await cmd(m,"память импорт -12:7",reply=rep)).answers[-1])
        self.assertNotIn("bad",m._gdo_memory_notes("-12:7")[1])
    async def test_one_shot_and_regeneration_do_not_replay_actions_or_record(self):
        m=fixture();m._dialog_remember("321:0",2,"old question","old answer")
        await cmd(m,"вопрос без памяти new question")
        args=m._ask.await_args.args
        self.assertIn("new question",args[1]);self.assertNotIn("old answer",args[1]);self.assertTrue(args[4]["no_history"])
        await cmd(m,"другой ответ")
        self.assertIn("old question",m._ask.await_args.args[1])
        self.assertEqual(len(m._dialog_rows("321:0")),1)
        m._dialog_remember("321:0",3,"news","latest news",True)
        count=m._ask.await_count
        self.assertIn(".cl",(await cmd(m,"другой ответ")).answers[-1])
        self.assertEqual(m._ask.await_count,count)
    async def test_archive_export_contains_no_internal_data(self):
        m=fixture();await cmd(m,"память диалог включить")
        m._dialog_remember("321:0",2,"q","a")
        await cmd(m,"память экспорт диалог")
        data=json.loads(m._client.send_file.await_args.args[1].getvalue())
        self.assertEqual(data["dialog"],[{"question":"q","answer":"a"}])
if __name__=="__main__":unittest.main()
