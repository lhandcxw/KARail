"""Confirmed episodic memory and rebuildable embedding cache in product state."""
import hashlib
import json
import sqlite3

from .contracts import TaskConflict
from .serialization import storage_json


def text_digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class MemoryStore:
    def __init__(self,tasks):
        self.tasks=tasks

    @staticmethod
    def insert_committed(db,*,owner,task_id,version,record):
        task=db.execute('SELECT * FROM tasks WHERE id=? AND owner=?',(task_id,owner)).fetchone()
        committed=db.execute("SELECT * FROM workspace_versions WHERE version=? AND task_id=? AND actor=? AND kind='confirmed'",(version,task_id,owner)).fetchone()
        if (task is None or committed is None or task['state']!='completed'
                or json.loads(task['summary']).get('committed_version')!=version
                or record.get('candidate_sha256')!=json.loads(task['summary']).get('candidate_sha256')):
            raise TaskConflict('长期经验只接受匹配提交回执的已完成任务')
        identifier='episode_'+text_digest(storage_json([task_id,version]))[:32]
        encoded=storage_json(record);content=record['content'];fingerprint=text_digest(content)
        prior=db.execute('SELECT record FROM memory_episodes WHERE id=?',(identifier,)).fetchone()
        if prior is not None:
            if prior['record']!=encoded:raise TaskConflict('已确认经验内容不允许静默改写')
            return identifier
        db.execute('INSERT INTO memory_episodes VALUES(?,?,?,?,?,?,?,?)',
            (identifier,owner,task_id,version,content,fingerprint,encoded,committed['created']))
        return identifier

    def put_committed(self,*,owner,task_id,version,record):
        with self.tasks._db(write=True) as db:
            return self.insert_committed(db,owner=owner,task_id=task_id,version=version,record=record)

    def list(self,owner):
        with self.tasks._db() as db:
            rows=db.execute('SELECT * FROM memory_episodes WHERE owner=? ORDER BY created,id',(owner,)).fetchall()
            result=[]
            for row in rows:
                if text_digest(row['content'])!=row['content_sha256']:raise TaskConflict('长期经验内容摘要不一致')
                result.append(dict(row,record=json.loads(row['record'])))
            return result

    def vectors(self,owner,embedder_id):
        import numpy as np
        with self.tasks._db() as db:
            rows=db.execute('''SELECT v.* FROM memory_vectors v JOIN memory_episodes e ON e.id=v.episode_id
                WHERE e.owner=? AND v.embedder_id=? AND v.content_sha256=e.content_sha256''',(owner,embedder_id)).fetchall()
        result={}
        for row in rows:
            vector=np.frombuffer(row['vector'],dtype='<f4').copy()
            if len(vector)==row['dim'] and np.isfinite(vector).all():result[row['episode_id']]=vector
        return result

    def put_vector(self,owner,episode,embedder_id,vector):
        import numpy as np
        vector=np.asarray(vector,dtype='<f4')
        if vector.ndim!=1 or not len(vector) or not np.isfinite(vector).all():raise ValueError('记忆向量须为有限一维数值')
        with self.tasks._db(write=True) as db:
            row=db.execute('SELECT content_sha256 FROM memory_episodes WHERE id=? AND owner=?',(episode['id'],owner)).fetchone()
            if row is None:raise KeyError('经验不存在或不属于当前客户端')
            if row['content_sha256']!=episode['content_sha256']:raise TaskConflict('经验向量对应的原文已变化')
            db.execute('INSERT OR REPLACE INTO memory_vectors VALUES(?,?,?,?,?)',
                (episode['id'],embedder_id,row['content_sha256'],len(vector),sqlite3.Binary(vector.tobytes())))
