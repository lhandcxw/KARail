"""Versioned effective state in the task database's transaction boundary.

The domain adapter validates payloads and authorizes commands. This repository
owns atomic version changes, task completion and audit, not railway admission.
"""
import hashlib
import json
import time
import uuid

from .contracts import TaskConflict
from .serialization import storage_json


def digest(value):
    return hashlib.sha256(storage_json(value).encode('utf-8')).hexdigest()


class WorkspaceStore:
    def __init__(self, task_store):
        self.tasks=task_store

    def initialize(self, guard, baseline, initial_state, *, actor):
        guard.assert_held(guard.workspace_id)
        fingerprint = digest(baseline)
        with self.tasks._db(write=True) as db:
            existing = db.execute('SELECT * FROM workspace_baselines WHERE workspace_id=?',
                                  (guard.workspace_id,)).fetchone()
            if existing:
                if existing['content_sha256'] != fingerprint:
                    raise TaskConflict('Configured baseline changed; explicit workspace migration required')
                return self._read(db, guard.workspace_id)
            workspace = db.execute('SELECT * FROM workspaces WHERE id=?', (guard.workspace_id,)).fetchone()
            if workspace and (workspace['active_task'] is not None or workspace['version'] != fingerprint):
                raise TaskConflict('Existing workspace requires inspected baseline migration')
            db.execute('INSERT OR IGNORE INTO workspaces(id,version) VALUES(?,?)',
                       (guard.workspace_id, fingerprint))
            db.execute('INSERT INTO workspace_baselines VALUES(?,?,?,?)',
                       (guard.workspace_id, fingerprint, storage_json(baseline), time.time()))
            self._insert(db, guard.workspace_id, fingerprint, None, 'baseline', initial_state, actor, None, 'initialize')
            return self._read(db, guard.workspace_id)

    @staticmethod
    def _insert(db, workspace_id, version, parent, kind, payload, actor, task_id, command_key):
        db.execute('INSERT INTO workspace_versions VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (version, workspace_id, parent, kind, storage_json(payload), digest(payload),
                    actor, task_id, command_key, time.time()))

    @staticmethod
    def _read(db, workspace_id, version=None):
        row = db.execute('SELECT * FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
        if row is None:
            raise KeyError('Unknown workspace')
        selected = version or row['version']
        revision = db.execute('SELECT * FROM workspace_versions WHERE workspace_id=? AND version=?',
                              (workspace_id, selected)).fetchone()
        base = db.execute('SELECT * FROM workspace_baselines WHERE workspace_id=?', (workspace_id,)).fetchone()
        if revision is None or base is None:
            raise KeyError('Workspace effective state has not been initialized')
        payload, baseline = json.loads(revision['payload']), json.loads(base['payload'])
        if digest(payload) != revision['content_sha256'] or digest(baseline) != base['content_sha256']:
            raise TaskConflict('Workspace payload fingerprint mismatch')
        return {**dict(revision), 'payload': payload, 'baseline': baseline,
                'baseline_sha256': base['content_sha256'], 'active_task': row['active_task'],
                'current_version': row['version']}

    def read(self, workspace_id, version=None):
        with self.tasks._db() as db:
            return self._read(db, workspace_id, version)

    def commit_task(self, guard, *, owner, task_id, expected_revision, candidate_sha256,
                    payload, command_key, memory_record=None):
        """Called only after domain revalidation of the selected checkpoint candidate."""
        guard.assert_held(guard.workspace_id)
        if not isinstance(command_key, str) or not command_key.strip():
            raise ValueError('Confirmation command key required')
        with self.tasks._db(write=True) as db:
            task = self.tasks._owned(db, owner, task_id)
            prior = db.execute('SELECT * FROM workspace_versions WHERE workspace_id=? AND command_key=?',
                               (guard.workspace_id, command_key)).fetchone()
            if prior:
                if (prior['actor'] != owner or prior['task_id'] != task_id or prior['kind'] != 'confirmed'
                        or json.loads(task['summary']).get('candidate_sha256') != candidate_sha256
                        or prior['content_sha256'] != digest(payload)):
                    raise TaskConflict('Confirmation command key conflicts with prior content')
                return self._read(db, guard.workspace_id, prior['version'])
            workspace = self._read(db, guard.workspace_id)
            if (task['workspace_id'] != guard.workspace_id or workspace['active_task'] != task_id
                    or task['state'] != 'awaiting_confirmation' or task['revision'] != expected_revision
                    or task['workspace_version'] != workspace['version']
                    or json.loads(task['summary']).get('candidate_sha256') != candidate_sha256):
                raise TaskConflict('Candidate/task/workspace changed; refresh before confirming')
            version = 'wv_' + uuid.uuid4().hex
            self._insert(db, guard.workspace_id, version, workspace['version'], 'confirmed', payload,
                         owner, task_id, command_key)
            summary = dict(json.loads(task['summary']), committed_version=version)
            db.execute('UPDATE workspaces SET version=?,active_task=NULL WHERE id=?', (version, guard.workspace_id))
            db.execute("UPDATE tasks SET state='completed',summary=?,revision=revision+1,updated=? WHERE id=?",
                       (storage_json(summary), time.time(), task_id))
            db.execute("UPDATE task_runs SET state='completed',updated=? WHERE id=?", (time.time(), task['run_id']))
            self.tasks._event(db, task_id, task['run_id'], 'candidate_committed',
                              {'version': version, 'parent_version': workspace['version'],
                               'candidate_sha256': candidate_sha256})
            if memory_record is not None:
                from .memory_store import MemoryStore
                episode=MemoryStore.insert_committed(db,owner=owner,task_id=task_id,version=version,record=memory_record)
                self.tasks._event(db,task_id,task['run_id'],'memory_archived',{'episode_id':episode,'committed_version':version})
            return self._read(db, guard.workspace_id)

    def reset(self, guard, *, owner, expected_version, initial_state, command_key):
        """Restore the baseline in a new revision; never delete execution history."""
        guard.assert_held(guard.workspace_id)
        if not isinstance(command_key, str) or not command_key.strip():
            raise ValueError('Reset command key required')
        with self.tasks._db(write=True) as db:
            workspace = self._read(db, guard.workspace_id)
            prior = db.execute('SELECT * FROM workspace_versions WHERE workspace_id=? AND command_key=?',
                               (guard.workspace_id, command_key)).fetchone()
            if prior:
                if (prior['actor'] != owner or prior['kind'] != 'reset' or prior['parent_version'] != expected_version
                        or prior['content_sha256']!=digest(initial_state)):
                    raise TaskConflict('Reset command key conflicts with prior command')
                return self._read(db, guard.workspace_id, prior['version'])
            if workspace['active_task'] is not None or workspace['version'] != expected_version:
                raise TaskConflict('Workspace has an active task or changed version; finish/terminate and refresh first')
            version = 'wv_' + uuid.uuid4().hex
            self._insert(db, guard.workspace_id, version, workspace['version'], 'reset', initial_state,
                         owner, None, command_key)
            db.execute('UPDATE workspaces SET version=? WHERE id=?', (version, guard.workspace_id))
            return self._read(db, guard.workspace_id)

    def record_checkpoint_ack(self, *, owner, task_id, committed_version, acknowledged, error=None):
        """The durable workspace commit wins if checkpoint finalization is interrupted."""
        with self.tasks._db(write=True) as db:
            task=self.tasks._owned(db,owner,task_id)
            summary=json.loads(task['summary'])
            if task['state']!='completed' or summary.get('committed_version')!=committed_version:
                raise TaskConflict('No matching durable task commit to acknowledge')
            status={'recorded':bool(acknowledged),'version':committed_version}
            if error: status['error']=str(error)
            if summary.get('checkpoint_commit_ack')==status:
                return
            summary['checkpoint_commit_ack']=status
            db.execute('UPDATE tasks SET summary=?,revision=revision+1,updated=? WHERE id=?',
                       (storage_json(summary),time.time(),task_id))
            self.tasks._event(db,task_id,task['run_id'],
                'checkpoint_commit_recorded' if acknowledged else 'checkpoint_commit_pending',status)
