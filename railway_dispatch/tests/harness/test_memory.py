"""Real SQLite/FAISS/hybrid contracts with explicit record/embedding fixtures."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

from harness.memory_store import MemoryStore
from harness.ownership import WorkspaceLock
from harness.task_store import TaskStore,TaskConflict
from harness.workspace_store import WorkspaceStore
from railway_agent.memory.hybrid_episodes import HybridEpisodeRetriever
from railway_agent.memory.service import MemoryService,memory_prompt,build_memory_prompt


class FixtureEmbedder:
    dim=3
    index_identity={'model':'explicit-unit-fixture'}
    def __init__(self):self.encodes=0
    def encode(self,text,normalize=True):
        self.encodes+=1
        return np.array([1.,0.,0.],dtype=np.float32)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.tasks=TaskStore(self.root/'tasks.sqlite3')
        self.versions=WorkspaceStore(self.tasks);self.memory=MemoryStore(self.tasks)

    def waiting(self,owner='owner'):
        guard_context=WorkspaceLock(self.root/'locks',owner).hold()
        with guard_context as guard:
            self.versions.initialize(guard,{'fixture':True},{'stage':0},actor=owner)
            task=self.tasks.enqueue(owner=owner,session_id='session',workspace_id=owner,request_key='first',request={'user_input':'信号故障'})
            lease=self.tasks.claim_next(guard,'worker')
            self.tasks.finish_run(guard,lease,'awaiting_confirmation',{'candidate_sha256':'fixture-sha'})
        return self.tasks.read(owner,task)

    def commit(self,owner='owner'):
        task=self.waiting(owner)
        record={'candidate_sha256':'fixture-sha','facts':{'scene_category':'突发故障','fault_type':'信号故障','location_code':'XSD'},
            'content':'徐水东 XSD 信号故障，历史确认经验，仅供参考','advisory_only':True,'constraint_profile_fingerprint':'fixture'}
        with WorkspaceLock(self.root/'locks',owner).hold() as guard:
            version=self.versions.commit_task(guard,owner=owner,task_id=task['id'],expected_revision=task['revision'],
                candidate_sha256='fixture-sha',payload={'stage':1},command_key='confirm',memory_record=record)
        return task,version

    def test_only_confirmed_tasks_enter_owner_scoped_memory(self):
        task=self.waiting()
        self.assertEqual(self.memory.list('owner'),[])
        with self.assertRaises(TaskConflict):
            self.memory.put_committed(owner='owner',task_id=task['id'],version='unconfirmed',record={'content':'not admitted'})
        # A second owner has its own task and confirmed archive.
        self.commit('other');self.assertEqual(self.memory.list('owner'),[])
        self.assertEqual(len(self.memory.list('other')),1)

    def test_archive_and_commit_rollback_together(self):
        task=self.waiting();before=self.versions.read('owner')['version']
        with WorkspaceLock(self.root/'locks','owner').hold() as guard,patch.object(MemoryStore,'insert_committed',side_effect=RuntimeError('controlled archive IO failure')):
            with self.assertRaises(RuntimeError):
                self.versions.commit_task(guard,owner='owner',task_id=task['id'],expected_revision=task['revision'],
                    candidate_sha256='fixture-sha',payload={'stage':1},command_key='confirm',memory_record={'content':'fixture'})
        self.assertEqual(self.versions.read('owner')['version'],before)
        self.assertEqual(self.tasks.read('owner',task['id'])['state'],'awaiting_confirmation')

    def test_hybrid_vectors_are_cached_and_other_owners_filtered_before_ranking(self):
        self.commit();self.commit('other')
        embedder=FixtureEmbedder();retriever=HybridEpisodeRetriever(self.memory,embedder_factory=lambda:embedder)
        first=retriever.search('owner','徐水东信号故障');second=retriever.search('owner','徐水东信号故障')
        self.assertEqual(first['backend'],'existing_hybrid_keyword_vector')
        self.assertEqual(first['sources'][0]['task_id'],self.memory.list('owner')[0]['task_id'])
        self.assertEqual(embedder.encodes,3) # one document and two queries
        reopened=HybridEpisodeRetriever(self.memory,embedder_factory=lambda:embedder)
        reopened.search('owner','徐水东信号故障');self.assertEqual(embedder.encodes,4)
        self.assertTrue(second['sources'][0]['advisory_only'])
        self.assertEqual(retriever.search('no-owner','故障')['sources'],[])

    def test_embedding_failure_is_explicit_keyword_fallback(self):
        self.commit()
        def failed():raise RuntimeError('controlled embedder outage')
        result=HybridEpisodeRetriever(self.memory,embedder_factory=failed).search('owner','徐水东 信号故障')
        self.assertEqual(result['status'],'degraded');self.assertEqual(result['backend'],'keyword_fallback')
        self.assertIsNone(result['sources'][0]['vector_score'])

    def test_short_memory_is_bounded_and_working_memory_versioned(self):
        task=self.waiting()
        turns=[{'id':'first','state':'completed','prompt':'用户原文','reply':'已完成回复'},
               {'id':'failed','state':'failed','prompt':'失败草稿','reply':'不得带入'}]
        service=MemoryService(self.tasks,short_reader=lambda owner,session:{'turns':turns})
        packet=service.context('owner','信号故障',session_id='session',task=task,enabled=False)
        self.assertEqual([row['content'] for row in packet['short_term']['messages']],['用户原文','已完成回复'])
        self.assertEqual(packet['working']['input_version'],'1')
        self.assertEqual(packet['long_term']['experiences']['status'],'disabled')
        self.assertFalse(packet['authority'].get('memory_can_publish',False))
        self.assertIn('不能改写',memory_prompt(packet))

    def test_archive_content_and_vector_inputs_are_verified(self):
        self.commit();row=self.memory.list('owner')[0]
        with self.assertRaises(KeyError):self.memory.put_vector('other',row,'fixture',[1,0,0])
        with self.assertRaises(ValueError):self.memory.put_vector('owner',row,'fixture',[float('nan')])
        with self.tasks._db(write=True) as db:db.execute("UPDATE memory_episodes SET content='changed' WHERE id=?",(row['id'],))
        with self.assertRaises(TaskConflict):self.memory.list('owner')

    def test_prompt_selection_records_only_whole_injected_sources(self):
        import json
        packet={'working':{'input_version':'3'},'short_term':{'messages':[
            {'turn_id':'short','role':'user','content':'short'},
            {'turn_id':'large','role':'assistant','content':'x'*8000}]},
            'long_term':{'experiences':{'sources':[
                {'episode_id':'small','excerpt':'whole'},
                {'episode_id':'oversized','excerpt':'x'*8000}]}}}
        prompt,selection=build_memory_prompt(packet)
        parsed=json.loads(prompt.split('\n',1)[1])
        self.assertEqual(selection,{'episode_ids':['small'],'turn_ids':['short'],'short_messages':1,'experiences':1})
        self.assertEqual(parsed['historical_experiences'],[{'episode_id':'small','excerpt':'whole'}])
        self.assertLess(len(prompt),7200)
