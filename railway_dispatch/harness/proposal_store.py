"""Owned manual-proposal journal and atomic adoption, separate from validation."""
import json
import time

from .contracts import TaskConflict
from .serialization import storage_json


class ProposalStore:
    def __init__(self,tasks):
        self.tasks=tasks

    def read(self,owner,task_id,command_key):
        with self.tasks._db() as db:
            self.tasks._owned(db,owner,task_id)
            row=db.execute('SELECT * FROM manual_proposals WHERE owner=? AND command_key=?',(owner,command_key)).fetchone()
            if row is None:return None
            if row['task_id']!=task_id:raise TaskConflict('人工方案命令标识属于其他任务')
            return {key:json.loads(row[key]) if key in ('request','identity','summary') else row[key] for key in row.keys()}

    def list(self,owner,task_id):
        with self.tasks._db() as db:
            self.tasks._owned(db,owner,task_id)
            rows=db.execute('SELECT * FROM manual_proposals WHERE task_id=? AND owner=? ORDER BY rowid DESC LIMIT 50',(task_id,owner)).fetchall()
            return [{'id':row['id'],'state':row['state'],'base_revision':row['base_revision'],
                'command_key':row['command_key'],'created':row['created'],'summary':json.loads(row['summary']),
                **({'proposal':json.loads(row['request'])['manual_proposal']} if row['state']=='validating' else {})}
                for row in rows]

    def begin(self,guard,*,owner,task_id,expected_revision,command_key,identity,request):
        guard.assert_held(guard.workspace_id)
        with self.tasks._db(write=True) as db:
            task=self.tasks._owned(db,owner,task_id)
            workspace=db.execute('SELECT * FROM workspaces WHERE id=?',(guard.workspace_id,)).fetchone()
            if (task['workspace_id']!=guard.workspace_id or task['revision']!=expected_revision
                    or task['state'] not in ('needs_manual','awaiting_confirmation') or task['lease_token'] is not None
                    or workspace['active_task']!=task_id or workspace['version']!=task['workspace_version']):
                raise TaskConflict('人工方案须基于当前等待任务与有效工作区版本')
            db.execute('INSERT INTO manual_proposals VALUES(?,?,?,?,?,?,?,?,?,?)',
                (identity.run_id,task_id,owner,command_key,expected_revision,storage_json(request),storage_json(identity.__dict__),'validating','{}',time.time()))
            self.tasks._event(db,task_id,identity.run_id,'manual_proposal_started',{'source_run_id':task['run_id']})

    def reject(self,guard,*,owner,task_id,proposal_id,summary):
        guard.assert_held(guard.workspace_id)
        with self.tasks._db(write=True) as db:
            self.tasks._owned(db,owner,task_id)
            db.execute("UPDATE manual_proposals SET state='rejected',summary=? WHERE id=? AND task_id=?",(storage_json(summary),proposal_id,task_id))
            self.tasks._event(db,task_id,proposal_id,'manual_proposal_rejected',summary)

    def record_event(self,guard,*,owner,task_id,proposal_id,kind,payload):
        """Validation events belong to the proposal, before it becomes a task run."""
        guard.assert_held(guard.workspace_id)
        with self.tasks._db(write=True) as db:
            task=self.tasks._owned(db,owner,task_id)
            row=db.execute('SELECT state FROM manual_proposals WHERE id=? AND owner=? AND task_id=?',
                (proposal_id,owner,task_id)).fetchone()
            if task['workspace_id']!=guard.workspace_id or row is None or row['state']!='validating':
                raise TaskConflict('人工核验观测不属于当前待验证方案')
            self.tasks._event(db,task_id,proposal_id,kind,payload)

    def adopt(self,guard,*,owner,task_id,command_key,identity,request,summary):
        guard.assert_held(guard.workspace_id)
        with self.tasks._db(write=True) as db:
            proposal=db.execute('SELECT * FROM manual_proposals WHERE id=? AND owner=?',(identity.run_id,owner)).fetchone()
            task=self.tasks._owned(db,owner,task_id)
            workspace=db.execute('SELECT * FROM workspaces WHERE id=?',(guard.workspace_id,)).fetchone()
            if (proposal is None or proposal['command_key']!=command_key or proposal['state']!='validating'
                    or task['revision']!=proposal['base_revision'] or task['lease_token'] is not None
                    or task['state'] not in ('needs_manual','awaiting_confirmation')
                    or workspace['active_task']!=task_id or workspace['version']!=identity.workspace_version
                    or task['workspace_version']!=identity.workspace_version
                    or identity.input_version!=str(int(task['input_version'])+1)):
                raise TaskConflict('人工候选校验期间任务或工作区已变化')
            db.execute('INSERT OR IGNORE INTO task_inputs VALUES(?,?,?,?,?)',
                (task_id,task['input_version'],task['request'],'original_import',task['created']))
            db.execute('INSERT INTO task_inputs VALUES(?,?,?,?,?)',
                (task_id,identity.input_version,storage_json(request),'manual_timetable',time.time()))
            db.execute("UPDATE task_runs SET state='superseded',updated=? WHERE id=?",(time.time(),task['run_id']))
            db.execute('INSERT INTO task_runs VALUES(?,?,?,?,?,?,?)',
                (identity.run_id,task_id,identity.input_version,identity.workspace_version,'awaiting_confirmation',time.time(),time.time()))
            db.execute("UPDATE tasks SET state='awaiting_confirmation',input_version=?,run_id=?,request=?,summary=?,revision=revision+1,updated=? WHERE id=?",
                (identity.input_version,identity.run_id,storage_json(request),storage_json(summary),time.time(),task_id))
            db.execute("UPDATE manual_proposals SET state='accepted',summary=? WHERE id=?",(storage_json(summary),identity.run_id))
            self.tasks._event(db,task_id,identity.run_id,'manual_candidate_admitted',summary)

    def cancel(self,guard,*,owner,task_id,proposal_id,summary):
        guard.assert_held(guard.workspace_id)
        with self.tasks._db(write=True) as db:
            self.tasks._owned(db,owner,task_id)
            changed=db.execute("UPDATE manual_proposals SET state='canceled',summary=? WHERE id=? AND task_id=? AND owner=? AND state='validating'",
                (storage_json(summary),proposal_id,task_id,owner))
            if changed.rowcount:self.tasks._event(db,task_id,proposal_id,'manual_proposal_canceled',summary)
