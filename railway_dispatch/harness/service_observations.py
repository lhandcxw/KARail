"""Local service-call journal; no conversation, task attribution or execution."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time

from .contracts import portable_copy
from .ownership import WorkspaceBusy, WorkspaceLock
from .schema import ensure_schema


def _encode(value):
    return json.dumps(portable_copy(value),ensure_ascii=False,sort_keys=True,allow_nan=False)


class ServiceObservationStore:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._db() as db:ensure_schema(db,'service_observations')
        self.recover_abandoned()

    @contextmanager
    def _db(self,*,write=False):
        db=sqlite3.connect(self.path,timeout=15,isolation_level=None);db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            if write:db.execute('BEGIN IMMEDIATE')
            yield db
            if write:db.commit()
        except BaseException:
            if write:db.rollback()
            raise
        finally:db.close()

    def _ticket(self,identifier):
        return WorkspaceLock(self.path.parent/'observation_locks',identifier).hold()

    @contextmanager
    def call(self,identifier,*,transport,method,name,arguments):
        if not all(isinstance(value,str) and value.strip() for value in (identifier,transport,method)) or not isinstance(name,str):
            raise ValueError('Service request identifiers required')
        try:encoded=_encode(arguments)
        except (TypeError,ValueError):encoded=_encode({'arguments_unavailable':True,'type':type(arguments).__name__})
        with self._ticket(identifier) as guard:
            now=time.time()
            with self._db(write=True) as db:
                db.execute('''INSERT INTO service_requests(id,transport,method,name,arguments,state,created,updated)
                    VALUES(?,?,?,?,?,'running',?,?)''',(identifier,transport,method,name,encoded,now,now))
                db.execute('INSERT INTO service_events(request_id,kind,payload,created) VALUES(?,?,?,?)',
                    (identifier,'lifecycle',_encode({'state':'running'}),now))
            trace=ServiceCall(self,guard,identifier)
            try:yield trace
            finally:
                if not trace.finished:trace.finish('interrupted',{'reason':'scope_ended_without_complete_receipt'})

    def record(self,guard,identifier,kind,payload):
        guard.assert_held(identifier)
        if kind not in ('tool','protocol'):raise ValueError('Unknown service observation kind')
        with self._db(write=True) as db:
            row=db.execute('SELECT state FROM service_requests WHERE id=?',(identifier,)).fetchone()
            if row is None or row['state']!='running':raise ValueError('Service call is no longer running')
            db.execute('INSERT INTO service_events(request_id,kind,payload,created) VALUES(?,?,?,?)',
                (identifier,kind,_encode(payload),time.time()))

    def finish(self,guard,identifier,state,summary):
        guard.assert_held(identifier)
        if state not in ('completed','failed','interrupted'):raise ValueError('Invalid service terminal state')
        with self._db(write=True) as db:
            changed=db.execute("UPDATE service_requests SET state=?,result_summary=?,updated=? WHERE id=? AND state='running'",
                (state,_encode(summary),time.time(),identifier)).rowcount
            if changed!=1:raise ValueError('Service call is no longer running')
            db.execute('INSERT INTO service_events(request_id,kind,payload,created) VALUES(?,?,?,?)',
                (identifier,'lifecycle',_encode({'state':state,'summary':summary}),time.time()))

    def recover_abandoned(self):
        with self._db() as db:rows=list(db.execute("SELECT id FROM service_requests WHERE state='running'"))
        for row in rows:
            try:
                with self._ticket(row['id']) as guard:
                    with self._db() as db:state=db.execute('SELECT state FROM service_requests WHERE id=?',(row['id'],)).fetchone()[0]
                    if state=='running':self.finish(guard,row['id'],'interrupted',{'reason':'process_execution_position_released'})
            except WorkspaceBusy:pass

    def list(self,*,after=0,limit=50):
        if any(isinstance(v,bool) or not isinstance(v,int) for v in (after,limit)) or after<0 or not 1<=limit<=100:
            raise ValueError('Invalid service observation cursor or limit')
        with self._db() as db:
            rows=db.execute('''SELECT seq,id,transport,method,name,state,result_summary,created,updated
                FROM service_requests WHERE seq>? ORDER BY seq LIMIT ?''',(after,limit))
            return [dict(row,result_summary=json.loads(row['result_summary'])) for row in rows]

    def read(self,identifier):
        with self._db() as db:
            row=db.execute('SELECT * FROM service_requests WHERE id=?',(identifier,)).fetchone()
            if row is None:raise KeyError('Service request not found')
            events=[dict(event,payload=json.loads(event['payload'])) for event in db.execute(
                'SELECT seq,kind,payload,created FROM service_events WHERE request_id=? ORDER BY seq',(identifier,))]
        return {'observation_scope':'local_service','request':dict(row,arguments=json.loads(row['arguments']),
            result_summary=json.loads(row['result_summary'])),'events':events}


class ServiceCall:
    def __init__(self,store,guard,identifier):
        self.store,self.guard,self.id,self.finished=store,guard,identifier,False

    def record(self,kind,payload):self.store.record(self.guard,self.id,kind,payload)

    def finish(self,state,summary):
        self.store.finish(self.guard,self.id,state,summary)
        self.finished=True
