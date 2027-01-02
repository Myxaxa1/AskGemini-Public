"""Dynamic Gemini model discovery and honest quota/plan regressions. Offline fake HTTP."""
import ast,asyncio,datetime,hashlib,html as _html,json,logging,re,time,unittest,copy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,Mock
ROOT=Path(__file__).resolve().parents[1]
src=(ROOT/"AskGemini.py").read_text()
tree=ast.parse(src);compile(tree,"AskGemini.py","exec")
assert "MODEL_LIMITS" not in src and "DEFAULT_LIMITS" not in src
cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
names={"_model_id","_catalog_model_row","_catalog_chat","_catalog_snapshot","_catalog_refresh","_catalog_family","_catalog_rank",
       "_api_ids","_api_all_ids","_pick","_assistant_pick_profile","_assistant_profile_kind","_limit_for","_detail_block","geminimodels",
       "geminilimit","geminiplan","_plan","_plan_card","_plan_line","_plan_set","_parse_date","_set_model","_set_state","_state","_ask_inner",
       "_tts_models","_kid"}
nodes=[n for n in cls.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
for n in nodes:n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
assign=[n for n in cls.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="_KEEP" for t in n.targets)]
constants=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ("NON_CHAT","PLANS","BASE") for t in n.targets)]
api_error=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="_ApiError")
exec(compile(ast.fix_missing_locations(ast.Module(body=constants+[api_error,ast.ClassDef(name="AskGeminiMod",bases=[],keywords=[],decorator_list=[],body=assign+nodes)],type_ignores=[])),"catalog","exec"))
logger=logging.getLogger(__name__)
class DB:
 def __init__(self):self.data={}
 def get(self,a,b,d=None):return copy.deepcopy(self.data.get((a,b),d))
 def set(self,a,b,v):self.data[a,b]=copy.deepcopy(v)
class Msg:
 def __init__(self,args=""):self.args=args;self.answers=[]
 async def respond(self,t):self.answers.append(t)
async def answer(m,t):m.answers.append(t);return m
utils=NS(get_args_raw=lambda m:m.args,answer=answer,escape_html=_html.escape)
def row(name,methods=("generateContent",),title=None,base=None,**extra):
 return {"name":"models/"+name,"displayName":title or name,"baseModelId":base or name,"supportedGenerationMethods":list(methods),"inputTokenLimit":1048576,"outputTokenLimit":8192,**extra}
class Response:
 def __init__(self,data,status=200):self.data=data;self.status=status
 async def json(self,**kw):return self.data
 async def __aenter__(self):return self
 async def __aexit__(self,*args):pass
class Session:
 def __init__(self,m):self.m=m
 async def __aenter__(self):return self
 async def __aexit__(self,*args):pass
 def get(self,url,params,headers,**kw):
  assert url==BASE+"/models"
  assert kw["allow_redirects"] is False
  self.m.calls.append((headers["x-goog-api-key"],dict(params)))
  page=params.get("pageToken","")
  return self.m.pages[headers["x-goog-api-key"]][page]
def fixture():
 m=AskGeminiMod();m._db=DB();m.strings={"name":"AskGemini","no_key":"NO_KEY"}
 m.config={"api_key":"A","api_keys":"B","model":"auto","daily_limit":0,"auto_switch":True,"auto_key":True,"keep_history":False,"tts_model":""}
 m._cool={};m._keys=lambda:["A","B"];m._quota_state=lambda *a:(False,0);m._key_dead=lambda k,n:m._quota_state(k,n)[0]
 m._can=lambda model,kinds:not(model.startswith("gemma-") and "audio" in kinds)
 m._decorate=lambda t:t;m._fmt=str;m._bar=lambda used,total:("bar",int(100*used/total));m._local_group_usage=lambda k:{"gemini-9.2-flash":{"req":3}}
 m._record=Mock();m._ensure_key=AsyncMock();m._call_rot=AsyncMock(return_value={"candidates":[{"content":{"parts":[{"text":"ok"}]},"finishReason":"STOP"}]})
 m.calls=[];m.pages={"A":{"":Response({"models":[row("gemini-9.2-flash"),row("gemini-9.4-pro"),row("gemini-9.2-flash-image"),row("gemini-9.5-flash-preview"),row("gemini-9.0-flash-lite"),row("embedding-new",("embedContent",)),row("gemini-9.1-flash-tts")],"nextPageToken":"p"}),"p":Response({"models":[row("gemini-10.0-flash"),row("gemini-10.0-flash-001",base="gemini-10.0-flash"),row("gemini-secret-experimental"),row("gemini-unknown",("countTokens",)),row("gemini-11.0-flash",title="<script>alert(1)</script>"),{"name":"models/../../evil","supportedGenerationMethods":["generateContent"]}]})},
             "B":{"":Response({"models":[row("gemini-7.7-flash")]})}}
 m._session=lambda total=None:Session(m)
 return m
class Tests(unittest.IsolatedAsyncioTestCase):
 async def test_pagination_new_model_and_key_isolation(self):
  m=fixture();rows,stale=await m._catalog_refresh();self.assertFalse(stale);self.assertEqual(len(m.calls),2)
  self.assertIn("gemini-11.0-flash",rows);self.assertNotIn("../../evil",rows)
  names=await m._api_ids()
  self.assertIn("gemini-secret-experimental",names);self.assertNotIn("gemini-unknown",names)
  self.assertNotIn("gemini-9.2-flash-image",names);self.assertNotIn("embedding-new",names);self.assertNotIn("gemini-9.1-flash-tts",names)
  self.assertEqual(len(m.calls),2)
  m.config["api_key"]="B";self.assertEqual(await m._api_ids(),["gemini-7.7-flash"])
  self.assertEqual(m.calls[-1][0],"B")
  m.config["api_key"]="A";self.assertIn("gemini-11.0-flash",await m._api_ids());self.assertEqual(len(m.calls),3)
 async def test_failed_refresh_only_same_key_stale(self):
  m=fixture();await m._catalog_refresh();m.pages["A"][""]=Response({},429)
  rows,stale=await m._catalog_refresh(force=True);self.assertTrue(stale);self.assertIn("gemini-11.0-flash",rows)
  m.config["api_key"]="B";m.pages["B"][""]=Response({},403)
  rows,stale=await m._catalog_refresh(force=True);self.assertTrue(stale);self.assertEqual(rows,{})
 async def test_repeated_page_token_rejects_partial(self):
  m=fixture();m.pages["A"]["p"]=Response({"models":[row("gemini-42-flash")],"nextPageToken":"p"})
  rows,stale=await m._catalog_refresh();self.assertTrue(stale);self.assertEqual(rows,{})
 async def test_dynamic_pick_unknown_cost_and_alias_dedup(self):
  m=fixture();self.assertEqual(await m._pick([],[],set()),"gemini-11.0-flash")
  self.assertEqual(await m._pick([],[],set(),profile="fast"),"gemini-9.0-flash-lite")
  self.assertNotIn("pro",await m._pick([],[],set(),profile="reasoning"))
  self.assertEqual(await m._pick(["gemini-11.0-flash"],["gemini-10.0-flash"],set()),"gemini-9.2-flash")
  m._plan_set("tier1");self.assertEqual(await m._pick([],[],set(),profile="coding"),"gemini-9.4-pro")
 async def test_auto_request_uses_real_id_and_keeps_config(self):
  m=fixture();opts={};a,_=await m._ask_inner(321,"explain",None,None,[],set(),opts)
  self.assertEqual(a,"ok");self.assertEqual(opts["used_model"],"gemini-11.0-flash")
  self.assertEqual(m._call_rot.await_args.args[0],"gemini-11.0-flash");self.assertEqual(m.config["model"],"auto")
  self.assertFalse(m._plan()["paid"])
 async def test_auto_empty_does_not_send_invalid_model(self):
  m=fixture();m.pages["A"][""]=Response({},403)
  with self.assertRaises(RuntimeError):await m._ask_inner(321,"q",None,None,[],set(),{})
  m._call_rot.assert_not_awaited()
 async def test_manual_model_still_works_during_catalog_failure(self):
  m=fixture();m.config["model"]="my-explicit-model";m.pages["A"][""]=Response({},403)
  a,_=await m._ask_inner(321,"q",None,None,[],set(),{});self.assertEqual(a,"ok")
  self.assertEqual(m._call_rot.await_args.args[0],"my-explicit-model")
 async def test_selection_and_ui_safe(self):
  m=fixture();msg=Msg();await m.geminimodels(msg);text="".join(msg.answers)
  self.assertIn("gemini-11.0-flash",text);self.assertIn("Квота проекта неизвестна",text)
  self.assertIn("&lt;script&gt;",text);self.assertNotIn("<script>",text)
  self.assertNotIn("embedding-new",text);self.assertIn("Контекст, не квота",text)
  msg=Msg("all");await m.geminimodels(msg);self.assertIn("embedding-new","".join(msg.answers))
  msg=Msg("set gemini-11.0-flash");await m.geminimodels(msg);self.assertEqual(m.config["model"],"gemini-11.0-flash")
  msg=Msg("set evil");await m.geminimodels(msg);self.assertEqual(m.config["model"],"gemini-11.0-flash")
  msg=Msg("set auto");await m.geminimodels(msg);self.assertEqual(m.config["model"],"auto")
 async def test_quota_only_manual_and_plan_check_no_generation(self):
  m=fixture();self.assertEqual(m._limit_for("gemini-9.2-flash"),0)
  msg=Msg("gemini-9.2-flash 20");await m.geminilimit(msg);self.assertEqual(m._limit_for("gemini-9.2-flash"),20);self.assertEqual(m._limit_for("gemini-11.0-flash"),0)
  msg=Msg("500");await m.geminilimit(msg);self.assertIn("конкретный ID","".join(msg.answers))
  m._plan_set("tier1",detected=True);self.assertFalse(m._plan()["paid"])
  msg=Msg("check");await m.geminiplan(msg);self.assertFalse(m._plan()["paid"]);m._call_rot.assert_not_awaited()
  self.assertIn("Тариф","".join(msg.answers))
 async def test_tts_from_live_catalog(self):
  m=fixture();self.assertEqual(await m._tts_models(),["gemini-9.1-flash-tts"])
if __name__=="__main__":unittest.main()
