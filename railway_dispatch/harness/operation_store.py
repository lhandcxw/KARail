"""Read-only historical diagnostics; new execution uses managed dispatch tasks."""
import json
from .model_usage import summarize_model_events
from .tool_audit import summarize_tool_events

class OperationStore:
    def __init__(self,connection_factory):self._db=connection_factory

    def list(self,owner,*,after=0):
        if isinstance(after,bool) or not isinstance(after,int) or after<0:raise ValueError('无效操作游标')
        with self._db() as db:
            if after:
                rows=list(db.execute('SELECT * FROM operations WHERE owner=? AND seq>? ORDER BY seq LIMIT 100',(owner,after)))
            else:
                rows=list(reversed(list(db.execute('SELECT * FROM operations WHERE owner=? ORDER BY seq DESC LIMIT 100',(owner,)))))
            return [dict(row,summary=json.loads(row['summary'])) for row in rows]

    def detail(self,owner,identifier):
        with self._db() as db:
            row=db.execute('SELECT * FROM operations WHERE owner=? AND id=?',(owner,identifier)).fetchone()
            if row is None:raise KeyError('操作不存在或不属于当前客户端')
            events=[{'run_id':identifier,'kind':event['kind'],'payload':json.loads(event['payload'])}
                for event in db.execute('SELECT kind,payload FROM operation_events WHERE operation_id=? ORDER BY seq',(identifier,))]
        return {'operation':dict(row,summary=json.loads(row['summary'])),'resumable_dispatch_task':False,
            'models':summarize_model_events([event for event in events if event['kind']=='model']),
            'tools':summarize_tool_events([event for event in events if event['kind']=='tool'])}
