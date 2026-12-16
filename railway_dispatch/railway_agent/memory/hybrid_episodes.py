"""Owner-filtered confirmed experience using the existing hybrid search engine."""
from collections import OrderedDict
import json
import threading

from harness.memory_store import text_digest


class HybridEpisodeRetriever:
    def __init__(self,store,*,embedder_factory=None):
        self.store=store;self.embedder_factory=embedder_factory or self._embedder
        self._lock=threading.RLock();self._indexes=OrderedDict()

    @staticmethod
    def _embedder():
        from railway_agent.rag.local_embedder import get_embedder,init_embedder
        if not init_embedder():raise RuntimeError('本地记忆嵌入模型不可用')
        return get_embedder()

    @staticmethod
    def _documents(rows):
        return [{'id':row['id'],'title':str(row['record']['facts'].get('scene_category',''))+' 已确认调度经验',
            'keywords':[str(row['record']['facts'].get(key,'')) for key in ('scene_category','fault_type','location_code')],
            'text':row['content']} for row in rows]

    def search(self,owner,query,*,top_k=3):
        rows=self.store.list(owner)
        if not rows:return {'status':'no_match','backend':'not_needed','sources':[]}
        docs=self._documents(rows)
        try:
            with self._lock:
                from railway_agent.rag.hybrid_searcher import HybridSearcher
                from railway_agent.rag.vector_store import VectorStore
                import numpy as np
                embedder=self.embedder_factory();identity=text_digest(json.dumps(embedder.index_identity,sort_keys=True))
                key=(owner,identity,tuple((row['id'],row['content_sha256']) for row in rows))
                if key not in self._indexes:
                    vectors=self.store.vectors(owner,identity);prepared=[]
                    for row in rows:
                        vector=vectors.get(row['id'])
                        if vector is None or len(vector)!=embedder.dim:
                            vector=embedder.encode(row['content'],normalize=True)
                            self.store.put_vector(owner,row,identity,vector)
                        prepared.append(vector)
                    index=VectorStore(dim=embedder.dim);index.add(np.asarray(prepared),[{'id':row['id']} for row in rows])
                    searcher=HybridSearcher();searcher.initialize(embedder,{'confirmed_memory':index},{'confirmed_memory':docs})
                    self._indexes[key]=searcher
                    while len(self._indexes)>4:self._indexes.popitem(last=False)
                self._indexes.move_to_end(key)
                ranked=self._indexes[key].search(query,top_k=top_k,categories=['confirmed_memory'],use_cross_ref=False)
            backend,status='existing_hybrid_keyword_vector','retrieved' if ranked else 'no_match'
            error=None
        except Exception as failure:
            from railway_agent.rag.hybrid_searcher import KeywordMatcher
            scores=KeywordMatcher().compute_bm25(query,docs,[doc['title']+' '+doc['text'] for doc in docs])
            ranked=[{'doc':doc,'score':float(score),'keyword_score':float(score),'vector_score':None}
                    for doc,score in sorted(zip(docs,scores),key=lambda item:item[1],reverse=True) if score>0][:top_k]
            backend,status,error='keyword_fallback','degraded',str(failure)[:300]
        lookup={row['id']:row for row in rows};sources=[]
        for match in ranked:
            row=lookup[match['doc']['id']]
            sources.append({'citation_id':'MEM-'+row['id'][8:20],'episode_id':row['id'],'task_id':row['task_id'],
                'committed_version':row['committed_version'],'content_sha256':row['content_sha256'],
                'constraint_profile_fingerprint':row['record'].get('constraint_profile_fingerprint'),
                'advisory_only':True,'current_incident_fact_authority':False,'excerpt':row['content'][:1200],
                'score':float(match['score']),'keyword_score':float(match['keyword_score']),
                'vector_score':None if match['vector_score'] is None else float(match['vector_score'])})
        return {'status':status,'backend':backend,'sources':sources,**({'error':error} if error else {})}
