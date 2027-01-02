"""Offline test of GDO's Alya-inspired utilities through the real .gdo entry point."""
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
import random
from unittest.mock import patch
import time
from types import SimpleNamespace
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "AskGemini.py"
logger = logging.getLogger("test")
UTC = datetime.timezone.utc
ZONE = datetime.timezone(datetime.timedelta(hours=3))
NOW = datetime.datetime(2026, 12, 31, 11, 0, tzinfo=ZONE)

class DB:
    def __init__(self): self.data = {}
    def get(self, ns, k, default): return self.data.get((ns,k), default)
    def set(self, ns, k, value): self.data[(ns,k)] = value

class GetScheduledHistoryRequest:
    def __init__(self, peer, hash): self.peer, self.hash = peer, hash
class DeleteScheduledMessagesRequest:
    def __init__(self, peer, id): self.peer, self.id = peer, id
class InputPeerSelf: pass
class InputStickerSetShortName:
    def __init__(self,short_name): self.short_name=short_name
class GetStickerSetRequest:
    def __init__(self,stickerset,hash): self.stickerset=stickerset
class InstallStickerSetRequest:
    def __init__(self,stickerset,archived): self.stickerset=stickerset;self.archived=archived
class GetEmojiStickersRequest:
    def __init__(self,hash): self.hash=hash
class StickerSetInstallResultSuccess: pass
class StickerSetInstallResultArchive: pass
class DocumentAttributeCustomEmoji:
    def __init__(self,alt): self.alt=alt
tl_fn = SimpleNamespace(messages=SimpleNamespace(GetScheduledHistoryRequest=GetScheduledHistoryRequest,
                                                DeleteScheduledMessagesRequest=DeleteScheduledMessagesRequest))
tl_fn.messages.GetEmojiStickersRequest=GetEmojiStickersRequest
tl_fn.messages.InstallStickerSetRequest=InstallStickerSetRequest
tl_types = SimpleNamespace(InputPeerSelf=InputPeerSelf)
class MessageMediaPhoto:
    def __init__(self, ttl=None): self.ttl_seconds=ttl
class MessageMediaDocument:
    def __init__(self, ttl=None): self.ttl_seconds=ttl

class Chat:
    def __init__(self, id=-10, forum=False, noforwards=False):
        self.id,self.forum,self.noforwards=id,forum,noforwards

class User:
    def __init__(self,id=123,bot=False): self.id,self.bot=id,bot

class Channel:
    def __init__(self,id=-100123,broadcast=False,forum=False):
        self.id,self.forum=id,forum; self.broadcast=broadcast; self.megagroup=not broadcast

tl_types.User=User;tl_types.Chat=Chat;tl_types.Channel=Channel
class Entity:
    def __init__(self,offset,length,**kwargs): self.offset=offset;self.length=length;self.__dict__.update(kwargs)
class Bold(Entity): pass
class Code(Entity): pass
class CustomEmoji(Entity): pass
tl_types.MessageEntityBold=Bold;tl_types.MessageEntityCode=Code;tl_types.MessageEntityCustomEmoji=CustomEmoji

class Msg:
    seq=500
    def __init__(self, request="", chat=None, top=None, reply=None, out=False):
        Msg.seq += 1
        self.id=Msg.seq; self.request=request; self.chat=chat or Chat()
        self.chat_id=self.chat.id; self.is_private=self.chat_id>0; self.answers=[]; self.out=out
        self.reply=reply
        self.reply_to=SimpleNamespace(forum_topic=True,reply_to_top_id=top) if self.chat.forum else None
    async def get_chat(self): return self.chat
    async def get_input_chat(self): return self.chat
    async def get_reply_message(self): return self.reply

class MediaMsg:
    def __init__(self, id=1, media=None, text="caption", out=True, top=None, noforwards=False, grouped=None):
        self.id=id; self.media=media; self.raw_text=text; self.out=out
        self.photo=SimpleNamespace(id=777) if isinstance(media,MessageMediaPhoto) else None
        self.document=SimpleNamespace(id=778) if isinstance(media,MessageMediaDocument) else None
        self.noforwards=noforwards; self.grouped_id=grouped
        self.reply_to=SimpleNamespace(forum_topic=True,reply_to_top_id=top) if top is not None else None
        self.edits=[]; self.bad=False
    async def edit(self, text, **kw):
        self.edits.append((text,kw))
        if self.bad: raise RuntimeError("edit failed")
        self.raw_text=text
        return self

async def answer(m,text): m.answers.append(text); return m
utils=SimpleNamespace(answer=answer, escape_html=_html.escape,
                      get_args_raw=lambda m:m.request, get_chat_id=lambda m:m.chat_id)
tg_utils=SimpleNamespace(get_peer_id=lambda obj: getattr(obj,"id",None))

class IdentityCountTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="AskGeminiMod")
        names={"geminido","_gdo_read_intent","_gdo_direct_read","_gdo_current_peer_topic","_gdo_topic_id",
               "_valid_message_total","_srv_count","_scan_count","_count_chat","_count_messages","_stories_intent","_my_stories","_story_pages",
               "_target","_who_spec","_side_ok","_search_kw","_kind_key","_kind_filter","_kind_ok",
               "_date_arg","_fmt","_label","_progress","_person","_full","_my_profile_snapshot","_who_is","_fields"}
        nodes=[]
        for n in cls.body:
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names:
                n.decorator_list=[d for d in n.decorator_list if isinstance(d,ast.Name) and d.id=="staticmethod"]
                nodes.append(n)
        code=ast.Module(body=[ast.ClassDef(name="Module",bases=[],keywords=[],body=nodes,decorator_list=[])],type_ignores=[])
        env=dict(globals())
        class InputUserSelf: pass
        class GetFullUserRequest:
            def __init__(self,id):self.id=id
        env.update(tl_types=SimpleNamespace(User=User,Chat=Chat,Channel=Channel,InputUserSelf=InputUserSelf),
                   tl_fn=SimpleNamespace(users=SimpleNamespace(GetFullUserRequest=GetFullUserRequest)),
                   tg_utils=SimpleNamespace(get_display_name=lambda x:x.first_name,get_peer_id=lambda x:x.id),
                   _nn=lambda x:str(x).lower().strip(),WHO_BOTH_N={"both",""},WHO_ME_N={"me","я","себя"},
                   WHO_THEM_N={"them"},KIND_WORDS=[],KIND_FILTER={},KIND_TITLE={"any":("сообщение","сообщений")},
                   SCAN_PAGE_WAIT=0)
        exec(compile(ast.fix_missing_locations(code),str(SOURCE),"exec"),env)
        self.m=env["Module"]()
        self.m.config={"scan_limit":5}
        self.m._gdo_seen_commands={}
        self.me=User(99); self.me.first_name="Kostyan"; self.me.last_name=""; self.me.username="owner"; self.me.is_self=True
        self.peer=User(987);self.peer.first_name="Other";self.peer.forum=False
        self.total=2147483647;self.history=3;self.scans=[];self.reads=[];self.profile_requests=[]
        parent=self
        class Client:
            async def get_me(self):return parent.me
            async def get_messages(self,ent,limit=0,**kw):
                parent.reads.append((ent,kw));return SimpleNamespace(total=parent.total)
            async def iter_messages(self,ent,limit,**kw):
                parent.scans.append((ent,limit));assert limit==6
                for i in range(min(limit,parent.history)):
                    yield SimpleNamespace(id=i+1,out=(i%2==0),date=NOW,action=None)
            async def __call__(self,r):
                assert isinstance(r,GetFullUserRequest) and isinstance(r.id,InputUserSelf)
                parent.profile_requests.append(r);return SimpleNamespace(full_user=SimpleNamespace(about="owner bio"))
        self.m._client=Client()
        async def edit(msg,text):return await answer(msg,text)
        self.m._edit=edit
        async def unexpected(*args):raise AssertionError("direct requests must not use planner")
        self.m._gdo_gift_follow=unexpected
        async def gift(me):return "Подарков: 0"
        self.m._gift_profile_count=gift

    async def command(self,text,reply=None):
        msg=Msg(text,chat=self.peer,reply=reply,out=True)
        await self.m.geminido(msg)
        return msg.answers[-1]

    async def test_self_never_current_interlocutor(self):
        result=await self.command("кто я?",reply=SimpleNamespace(sender_id=self.peer.id))
        self.assertIn("Kostyan",result);self.assertIn("99",result);self.assertNotIn("Other",result)
        for text in ("расскажи обо мне","мой профиль","досье на меня"):
            result=await self.command(text)
            self.assertIn("owner bio",result);self.assertIn("Kostyan",result);self.assertNotIn("Other",result)
        self.assertEqual(len(self.profile_requests),3)
        result=await self.command("расскажи о себе")
        self.assertIn("помощник AskGemini",result)
        self.assertEqual(len(self.profile_requests),3)
        person=await self.m._person({"user":"me"},{"entity":self.peer})
        self.assertIs(person,self.me)
        result=await self.m._who_is({"user":"me"},{"entity":self.peer})
        self.assertIn("owner bio",result)
        self.assertIsNone(self.m._gdo_read_intent("напиши Васе: кто я?"))
        self.assertIsNone(self.m._gdo_read_intent("кто он?"))
        self.assertIsNone(self.m._gdo_read_intent("измени мой профиль"))
        self.assertIsNone(self.m._gdo_read_intent("сколько сообщений в чате с Васей"))

    async def test_max_int_unknown_and_bounded_scan(self):
        result=await self.command("узнай сколько сообщений в чате")
        self.assertIn("всего: <b>3</b>",result);self.assertNotIn("2 147 483 647",result)
        self.assertEqual(self.scans,[(self.peer,6)])
        self.history=20
        result=await self.command("сколько сообщений в этом чате?")
        self.assertIn("в просмотренной истории: <b>5</b>",result)
        self.assertIn("последние 5",result);self.assertNotIn("всего: <b>5</b>",result)
        self.total=42
        result=await self.command("посчитай сколько всего сообщений в чате")
        self.assertIn("всего: <b>42</b>",result);self.assertEqual(len(self.scans),2)
        self.total=0
        self.assertIn("всего: <b>0</b>",await self.command("сколько сообщений тут"))
        for invalid in (None,2147483647,-1,True,"12"):
            self.assertIsNone(self.m._valid_message_total(invalid))


    async def test_all_story_stats_and_metric_totals(self):
        env=self.m._my_stories.__func__.__globals__
        class StoryItem:
            def __init__(self,id):
                self.id=id; self.date=NOW+datetime.timedelta(days=id)
        class Active:
            def __init__(self,peer):self.peer=peer
        class Pinned:
            def __init__(self,peer,offset_id,limit):self.offset_id=offset_id
        class Archive(Pinned):pass
        class Views:
            def __init__(self,peer,id):self.ids=id
        env["tl_types"].StoryItem=StoryItem
        env["tl_types"].InputPeerSelf=InputPeerSelf
        env["tl_fn"].stories=SimpleNamespace(GetPeerStoriesRequest=Active,GetPinnedStoriesRequest=Pinned,
                     GetStoriesArchiveRequest=Archive,GetStoriesViewsRequest=Views)
        class Stories:
            def __init__(self):
                self.offsets=[];self.views=[];self.archives=0;self.short=False
            async def __call__(self,r):
                if isinstance(r,Active):
                    return SimpleNamespace(stories=SimpleNamespace(stories=[StoryItem(7)]))
                if isinstance(r,Archive):
                    self.archives+=1
                    return SimpleNamespace(count=1,stories=[StoryItem(8)])
                if isinstance(r,Pinned):
                    self.offsets.append(r.offset_id)
                    ids=[7,6,5,4] if not r.offset_id else [3,2,1]
                    return SimpleNamespace(count=7,stories=[StoryItem(i) for i in ids])
                if isinstance(r,Views):
                    self.views.append(r.ids)
                    return SimpleNamespace(views=[SimpleNamespace(views_count=i*10,
                        reactions_count=(None if self.short and i==1 else i),forwards_count=0) for i in r.ids])
                raise AssertionError(type(r))
        client=Stories();self.m._client=client
        result=await self.command("расскажи про все мои истории")
        self.assertIn("· 7 (профиль)",result);self.assertEqual(result.count("📅"),7)
        self.assertEqual(client.offsets,[0,4]);self.assertEqual(client.archives,0)
        self.assertEqual(client.views[-1],[7,6,5,4,3,2,1])
        result=await self.command("сколько просмотров у меня на всех историях")
        self.assertIn("Просмотры: <b>280</b>",result);self.assertNotIn("Реакции:",result)
        self.assertNotIn("📅",result)
        result=await self.command("сколько лайков на всех моих историях?")
        self.assertIn("Реакции: <b>28</b>",result);self.assertNotIn("Просмотры:",result)
        client.short=True
        result=await self.command("сколько лайков на всех моих историях?")
        self.assertIn("не менее 27",result);self.assertIn("6/7",result)
        result=await self.command("расскажи про все мои истории с архивом")
        self.assertIn("· 8 (с архивом)",result);self.assertEqual(client.archives,1)
        self.assertIsNone(self.m._stories_intent("удали все мои истории"))
        self.assertIsNone(self.m._stories_intent("сколько просмотров у него на всех историях"))



if __name__=="__main__":unittest.main()
