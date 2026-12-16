"""Memory facade; current task facts remain outside advisory retrieval."""
from harness.memory_store import MemoryStore


class MemoryService:
    def __init__(self,tasks,*,short_reader=None,candidate_reader=None,episode_retriever=None):
        from .hybrid_episodes import HybridEpisodeRetriever
        self.tasks=tasks;self.store=MemoryStore(tasks)
        self.short_reader,self.candidate_reader=short_reader,candidate_reader
        self.retriever=episode_retriever or HybridEpisodeRetriever(self.store)

    def synchronize(self,owner):
        if self.candidate_reader is None:return {'archived':0,'pending':[]}
        from railway_agent.orchestration.confirmed_memory import confirmed_episode
        existing={(row['task_id'],row['committed_version']) for row in self.store.list(owner)}
        count=0;pending=[]
        for task in self.tasks.list(owner):
            version=task['summary'].get('committed_version')
            if task['state']!='completed' or not version or (task['id'],version) in existing:continue
            try:
                candidate=self.candidate_reader(owner,task['id'])
                self.store.put_committed(owner=owner,task_id=task['id'],version=version,record=confirmed_episode(task,candidate))
                count+=1
            except Exception as error:pending.append({'task_id':task['id'],'reason':str(error)[:250]})
        return {'archived':count,'pending':pending}

    def context(self,owner,query,*,session_id=None,task=None,include_knowledge=False,layer='L2',enabled=True):
        if not isinstance(query,str) or not query.strip() or len(query)>8000:raise ValueError('记忆查询须为非空原文且不超过8000字符')
        short={'status':'not_available','messages':[]}
        if session_id and self.short_reader:
            record=self.short_reader(owner,session_id)
            if record is not None:
                messages=[];remaining=3000
                for turn in reversed(record.get('turns',[])):
                    if turn['state']!='completed':continue
                    pair=[{'role':'user','content':turn['prompt'],'turn_id':turn['id']},
                          {'role':'assistant','content':turn['reply'],'turn_id':turn['id']}]
                    size=sum(len(row['content']) for row in pair)
                    if size>remaining:break
                    messages=pair+messages;remaining-=size
                    if len(messages)>=8:break
                short={'status':'available','messages':messages,'scope':'same_owner_same_conversation'}
        working={'status':'not_applicable'}
        if task:
            working={key:task[key] for key in ('id','run_id','input_version','workspace_version','state')}
            working.update(status='available',source='task_ledger_and_native_checkpoint_reference',
                checkpoint=task['summary'].get('checkpoint'),checkpoint_contract=task['summary'].get('workflow_contract'),
                reuse_scope='current_task_input_version_only')
        archive=self.synchronize(owner)
        episodes=self.retriever.search(owner,query) if enabled else {'status':'disabled','backend':'disabled','sources':[]}
        knowledge={'status':'deferred_to_layer','sources':[]}
        if include_knowledge:
            from railway_agent.rag.evidence import retrieve_context,evidence_record
            knowledge=evidence_record(retrieve_context(layer,query,enabled=enabled))
        return {'contract_version':'karail_memory_context_v1','query':query,'short_term':short,'working':working,
            'long_term':{'experiences':episodes,'knowledge':knowledge},'archive_sync':archive,
            'authority':{'retrieval_advisory_only':True,'current_facts':'L1_and_snapshot','admission':'program_validator_and_PolicyEngine'},
            'counts':{'short_messages':len(short['messages']),'experiences':len(episodes['sources']),
                      'knowledge_sources':len(knowledge.get('sources',[]))}}


def build_memory_prompt(packet):
    import json
    if not packet:return '',{'episode_ids':[],'turn_ids':[],'short_messages':0,'experiences':0}
    selected={'working':packet.get('working'),'short_term':{'messages':[]},'historical_experiences':[]}
    for source in packet.get('long_term',{}).get('experiences',{}).get('sources',[]):
        trial=dict(selected,historical_experiences=selected['historical_experiences']+[source])
        if len(json.dumps(trial,ensure_ascii=False))<=7000:selected=trial
    for message in packet.get('short_term',{}).get('messages',[]):
        trial=dict(selected,short_term={'messages':selected['short_term']['messages']+[message]})
        if len(json.dumps(trial,ensure_ascii=False))<=7000:selected=trial
    text=('历史会话和经验仅为参考，不能改写本任务事故卡、网络快照、硬约束或策略准入。'
            '历史任务的分数、方法和指标不证明本任务可行；引用时保留MEM来源及提交版本。\n'+
            json.dumps(selected,ensure_ascii=False,separators=(',',':')))
    selection={'episode_ids':[row['episode_id'] for row in selected['historical_experiences']],
        'turn_ids':list(dict.fromkeys(row['turn_id'] for row in selected['short_term']['messages'])),
        'short_messages':len(selected['short_term']['messages']),'experiences':len(selected['historical_experiences'])}
    return text,selection


def memory_prompt(packet):
    return build_memory_prompt(packet)[0]
