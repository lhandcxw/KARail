"""本机会话台账。用户原文、终态与回复分开保存，不存思考草稿或训练数据。"""
from contextlib import closing, contextmanager
from pathlib import Path
import json
import sqlite3
import threading
import time
import uuid

from config import DispatchEnvConfig


class ConversationStore:
    def __init__(self, path):
        self.path = Path(path)
        self._init_lock = threading.Lock()
        self._initialized = False

    def _initialize(self):
        with self._init_lock:
            if self._initialized:return
            from harness.schema import ensure_schema
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with closing(sqlite3.connect(str(self.path),timeout=5)) as db,db:
                db.execute('PRAGMA foreign_keys=ON')
                ensure_schema(db,'conversations')
                db.execute("UPDATE turns SET state='interrupted' WHERE state='running'")
                db.execute("UPDATE operations SET state='interrupted',updated=? WHERE state='running'",(time.time(),))
            self._initialized=True

    @contextmanager
    def _db(self):
        self._initialize()
        db = sqlite3.connect(str(self.path), timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def create(self, owner):
        now = time.time()
        session_id = 'chat_' + uuid.uuid4().hex
        with self._db() as db:
            if db.execute("SELECT COUNT(*) FROM conversations WHERE owner=?", (owner,)).fetchone()[0] >= 100:
                raise ValueError("本机历史已达100个会话，请删除不需要的历史后新建")
            if db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] >= 2000:
                raise ValueError("本机历史容量已满，请联系维护人员")
            db.execute("INSERT INTO conversations(id,owner,title,created,updated) VALUES(?,?,?,?,?)",
                       (session_id, owner, "新的会话", now, now))
        return session_id

    def owned(self, owner, session_id):
        with self._db() as db:
            return db.execute("SELECT 1 FROM conversations WHERE id=? AND owner=?",
                              (session_id, owner)).fetchone() is not None

    def list(self, owner):
        with self._db() as db:
            return [dict(r) for r in db.execute(
                "SELECT id,title,created,updated FROM conversations WHERE owner=? ORDER BY updated DESC LIMIT 100",
                (owner,)).fetchall()]

    def read(self, owner, session_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM conversations WHERE id=? AND owner=?", (session_id, owner)).fetchone()
            if row is None:
                return None
            turns = [dict(r) for r in db.execute(
                "SELECT id,prompt,reply,kind,state,created FROM turns WHERE session_id=? ORDER BY created,rowid",
                (session_id,)).fetchall()]
            return dict(id=row['id'], title=row['title'], entities=json.loads(row['entities']),
                        last_intent=row['intent'], turns=turns)

    def context(self, session_id):
        with self._db() as db:
            row = db.execute("SELECT entities,intent,card FROM conversations WHERE id=?", (session_id,)).fetchone()
            if row is None:
                return {}
            limit = max(0, min(40, int(DispatchEnvConfig.get('app.chat_max_messages', 40))))
            turns = db.execute(
                "SELECT prompt,reply,state FROM turns WHERE session_id=? ORDER BY created DESC,rowid DESC LIMIT ?",
                (session_id, limit)).fetchall()
            messages = []
            for turn in reversed(turns):
                messages.append(dict(role='user', content=turn['prompt']))
                if turn['state'] == 'completed' and turn['reply']:
                    messages.append(dict(role='assistant', content=turn['reply']))
            return dict(entities=json.loads(row['entities']), last_intent=row['intent'],
                        accident_card=json.loads(row['card']),
                        messages=messages[-limit:] if limit else [])

    def begin(self, session_id, request_id, prompt, kind):
        with self._db() as db:
            if db.execute("SELECT COUNT(*) FROM turns WHERE session_id=?", (session_id,)).fetchone()[0] >= 500:
                raise ValueError("当前会话已达500轮，请新建会话")
            try:
                db.execute("INSERT INTO turns(id,session_id,prompt,kind,state,created) VALUES(?,?,?,?,?,?)",
                           (request_id, session_id, prompt, kind, 'running', time.time()))
            except sqlite3.IntegrityError as error:
                raise ValueError("请求标识重复或会话已删除，请刷新会话后重试") from error
            # Admit the replacement and retire the previous chat turn in one
            # transaction. A rejected replacement leaves the prior turn intact.
            if kind == 'correction':
                db.execute("UPDATE turns SET state='canceled' "
                           "WHERE session_id=? AND id<>? AND state='running'", (session_id, request_id))
            db.execute("UPDATE conversations SET updated=?,title=CASE WHEN title='新的会话' THEN ? ELSE title END WHERE id=?",
                       (time.time(), prompt[:64], session_id))

    def finish(self, request_id, state, reply='', entities=None, intent='', accident_card=None):
        if state not in ('completed', 'failed', 'canceled'):
            raise ValueError("无效请求终态")
        if len(reply) > 64000:
            raise ValueError("回复超过历史存储上限")
        with self._db() as db:
            row = db.execute("SELECT session_id,kind FROM turns WHERE id=? AND state='running'", (request_id,)).fetchone()
            if row is None:
                return False
            changed = db.execute("UPDATE turns SET state=?,reply=? WHERE id=? AND state='running'",
                                 (state, reply, request_id))
            if changed.rowcount != 1:
                return False
            # 取消和失败不覆盖上次有效实体，也不把失败草稿放入下轮上下文。
            if state == 'completed':
                # 普通查询不清除待补充事件；主动纠正可以显式清除旧方向。
                if accident_card is None and row['kind'] != 'correction':
                    previous = db.execute('SELECT card FROM conversations WHERE id=?', (row['session_id'],)).fetchone()
                    accident_card = json.loads(previous['card'])
                db.execute("UPDATE conversations SET entities=?,intent=?,updated=?,card=? WHERE id=?",
                           (json.dumps(entities or {}, ensure_ascii=False), intent, time.time(),
                            json.dumps(accident_card, ensure_ascii=False), row['session_id']))
            return True

    def delete(self, owner, session_id):
        with self._db() as db:
            return db.execute("DELETE FROM conversations WHERE id=? AND owner=?", (session_id, owner)).rowcount == 1

    def record_observation(self,request_id,kind,payload):
        from harness.contracts import portable_copy
        if kind not in ('model','tool'):raise ValueError('未知会话观测类别')
        encoded=json.dumps(portable_copy(payload),ensure_ascii=False,allow_nan=False)
        with self._db() as db:
            return db.execute('''INSERT INTO request_events(request_id,kind,payload,created)
                SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM turns WHERE id=?)''',
                (request_id,kind,encoded,time.time(),request_id)).rowcount==1

    def observations(self,owner,session_id):
        from harness.model_usage import summarize_model_events
        from harness.tool_audit import summarize_tool_events
        with self._db() as db:
            if db.execute('SELECT 1 FROM conversations WHERE id=? AND owner=?',(session_id,owner)).fetchone() is None:
                raise KeyError('会话不存在或不属于当前客户端')
            rows=db.execute('''SELECT e.request_id,e.kind,e.payload FROM request_events e JOIN turns t ON t.id=e.request_id
                WHERE t.session_id=? ORDER BY e.seq''',(session_id,)).fetchall()
            events=[{'run_id':row['request_id'],'kind':row['kind'],'payload':json.loads(row['payload'])} for row in rows]
            turns=[dict(row) for row in db.execute('SELECT id,state,kind FROM turns WHERE session_id=? ORDER BY created,rowid',(session_id,))]
        return {'coverage':'recorded_chat_requests_only_tasks_counted_separately','session_id':session_id,
            'requests':turns,'models':summarize_model_events([row for row in events if row['kind']=='model']),
            'tools':summarize_tool_events([row for row in events if row['kind']=='tool'])}

    def observation_events(self,owner,session_id,*,after=0):
        if isinstance(after,bool) or not isinstance(after,int) or after<0:raise ValueError('无效观测游标')
        with self._db() as db:
            if db.execute('SELECT 1 FROM conversations WHERE id=? AND owner=?',(session_id,owner)).fetchone() is None:
                raise KeyError('会话不存在或不属于当前客户端')
            rows=db.execute('''SELECT e.* FROM request_events e JOIN turns t ON t.id=e.request_id
                WHERE t.session_id=? AND e.seq>? ORDER BY e.seq LIMIT 100''',(session_id,after)).fetchall()
        return [dict(row,payload=json.loads(row['payload'])) for row in rows]


_store = None
_store_lock = threading.Lock()


def get_conversation_store():
    global _store
    with _store_lock:
        if _store is None:
            relative = DispatchEnvConfig.get('app.chat_store_path', 'data/chat_history.sqlite3')
            path = Path(relative)
            if not path.is_absolute():
                path = Path(__file__).resolve().parents[1] / path
            _store = ConversationStore(path)
        return _store
