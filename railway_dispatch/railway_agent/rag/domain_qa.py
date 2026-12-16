"""QA-only retrieval of frozen original evidence; other layer indexes unchanged."""
import hashlib
import json
import logging
import re
import threading
import unicodedata
from pathlib import Path
from config import LLMConfig, DispatchEnvConfig
from railway_agent.rag.hybrid_searcher import KeywordMatcher
logger=logging.getLogger(__name__)

def is_domain_qa_request(question):
    """Exclude greeting/capability/session-plan requests from the evidence QA path.

    This is a routing guard, not a legal-topic or semantic classifier. Remaining
    questions still require successful original-text retrieval before v7 runs.
    """
    text = compact(question)
    if text in {'你好', '您好', '你好啊', '您好啊', '谢谢', '感谢', '再见', 'hello', 'hi'}:
        return False
    project_requests = ('你是谁', '你的身份', '你能做什么', '能帮我做什么', '你可以做什么',
                        '你能完成', '你有哪些功能', '介绍你的功能', '系统有哪些功能',
                        '你可以帮助我', '你能帮助我', '完成哪些任务',
                        '项目范围', '建模范围', '系统架构', '解释刚才的方案',
                        '解释上次方案', '刚才的调度结果', '上一次调度结果')
    return not any(item in text for item in project_requests)

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def compact(text):return re.sub(r'[^a-z0-9\u4e00-\u9fff]','',unicodedata.normalize('NFKC',text).lower())

class QAMatcher(KeywordMatcher):
    STOP=set('铁路 高铁 依据 根据 按照 本次 原文 规定 办法 要求 如何 怎样 什么 哪些 是否 可以 有关 相关 回答 说明 问题 进行 分别 表示 需要 属于 明确 建议 以下 规则 学习 题设 主张 真实 事件 符合 不必 有人 提出 采用 方式 必须 满足 选择 构成 版本 修订 公布'.split())
    def _expand_query(self,query):
        # Retrieval aliases, not an extension of legal applicability. Terms are
        # present in the frozen 2013 safety ordinance article 17.
        extra=[]
        if '高等级道路' in query:extra.extend(['高速公路','一级公路','快速路'])
        if '立交' in query:extra.append('立体交叉')
        return query+' '+' '.join(extra)
    def _tokenize(self,text):
        terms=[]
        for piece in super()._tokenize(unicodedata.normalize('NFKC',text).lower()):
            if piece in self.STOP:continue
            if re.fullmatch(r'[a-z][a-z0-9_-]*|\d{2,}',piece):terms.append(piece)
            elif re.fullmatch(r'[\u4e00-\u9fff]{2,}',piece):
                terms.append(piece)
                if len(piece)>2:terms.extend(piece[i:i+2] for i in range(len(piece)-1) if piece[i:i+2] not in self.STOP)
        # Preserve terms split into single characters by the word segmenter
        # (e.g. 签认); this applies equally to queries and original documents.
        for run in re.findall(r'[\u4e00-\u9fff]{2,}',text):
            terms.extend(run[i:i+2] for i in range(len(run)-1) if run[i:i+2] not in self.STOP)
        return list(dict.fromkeys(terms))

class VerifiedQARetriever:
    def __init__(self,corpus_path,manifest_sha256):
        self.path=Path(corpus_path).resolve();self.pin=manifest_sha256
        manifest_path=self.path/'manifest.json'
        if not self.pin or sha(manifest_path)!=self.pin:raise ValueError('QA语料清单哈希不符')
        manifest=json.loads(manifest_path.read_text('utf-8'))
        for member in manifest['members']:
            p=(self.path/member['path']).resolve()
            if not p.is_relative_to(self.path) or sha(p)!=member['sha256']:raise ValueError('QA语料成员校验失败: '+member['path'])
        self.domain=self.path.parent.parent
        self.sources={r['source_id']:r for r in self.read('sources.snapshot.jsonl')}
        for source in self.sources.values():
            p=(self.domain/source['raw_path']).resolve()
            if not p.is_relative_to(self.domain) or sha(p)!=source['sha256']:raise ValueError('QA原始来源哈希不符: '+source['source_id'])
        self.units=self.read('evidence_units.jsonl');self.matcher=QAMatcher()
    def read(self,name):return [json.loads(s) for s in (self.path/name).read_text('utf-8').splitlines() if s.strip()]
    def _excerpt(self,unit,focus):
        original=unit['original_text']
        if unit.get('kind')!='article':return original,0
        parts=[p.strip() for p in re.split(r'\n|\\n',original) if p.strip()]
        if len(parts)<=1:return original,0
        scores=self.matcher.compute_bm25(focus,[{} for _ in parts],parts)
        best=parts[max(range(len(parts)),key=lambda i:scores[i])]
        # Preserve enclosing units for enumerations and dependent clauses.
        if re.search(r'^[（(][一二三四五六七八九十0-9]|前[两二一]?款|前项|上述|下列|以下情形|包括|本款|该项|其[他]?|分别',best):return original,0
        return best,original.index(best)
    def retrieve(self,query):
        context={'layer':'LIGHT','query':query,'status':'no_match','sources':[],'content':'',
                 'retrieval_kind':'verified_version_bound_keyword','corpus_manifest_sha256':self.pin}
        if not isinstance(query,str) or not query.strip():return context
        focus=query;normalized=compact(query)
        named=[sid for sid,s in self.sources.items() if compact(s['title']) and compact(s['title']) in normalized]
        for sid in named:focus=focus.replace(self.sources[sid]['title'],'')
        year=re.search(r'((?:19|20)\d{2})(?:年|公布|修订)*(?:版本|版)',query)
        if year:
            named=[sid for sid in (named or list(self.sources)) if year.group(1) in self.sources[sid]['version_label']]
            if not named:return context
        focus=re.sub(r'(?:19|20)\d{2}(?:年|公布|修订|版本|版)*|以下为规则学习题设或待判断主张，不代表真实事件。','',focus)
        units=[u for u in self.units if not named or u['source_id'] in named]
        tokens=set(self.matcher._tokenize(focus))
        if not tokens:return context
        texts=[u['original_text'] for u in units]
        scores=self.matcher.compute_bm25(focus,[{} for _ in units],texts)
        full_scores=list(scores)
        # First statements carry the article's main subject; full bodies carry
        # conditions. Keep both to reduce ranking by incidental mentions.
        leads=[re.split(r'[。\n]',text,1)[0] for text in texts]
        lead_scores=self.matcher.compute_bm25(focus,[{} for _ in units],leads)
        scores=[0.55*full+0.45*lead for full,lead in zip(scores,lead_scores)]
        normalized_focus=compact(focus).replace('铁路','')
        for i,lead in enumerate(leads):
            definition=re.search(r'为([^：。]{2,16}事故)[：:]?$',lead)
            if definition:
                # Exact label match distinguishes major/particularly major
                # definitions without introducing any numeric accident rules.
                label=compact(definition.group(1)).replace('铁路','')
                scores[i]*=2 if label in normalized_focus else 0.5
        # Unknown paraphrase tokens must not overwhelm matching original terms.
        # This is lexical recall only; downstream evidence review remains needed.
        tokens={t for t in tokens if any(t in text.lower() for text in texts)}
        if not tokens:return context
        ascii_terms={t for t in tokens if re.fullmatch(r'[a-z][a-z0-9_-]*',t)}
        covered=set();max_chars=DispatchEnvConfig.get('llm.domain_qa.context_max_chars')
        for i in sorted(range(len(units)),key=lambda i:scores[i],reverse=True):
            if scores[i]<=0:continue
            unit=units[i];text=unit['original_text']
            matched={t for t in tokens if t in text.lower()}
            ascii_hits={t for t in ascii_terms if re.search(r'(?<![a-z0-9_])'+re.escape(t)+r'(?![a-z0-9_])',text.lower())}
            if ascii_terms and not ascii_hits:continue
            if len(matched)<(1 if named or ascii_hits else 2) or (not ascii_hits and len(matched)/len(tokens)<0.35):continue
            if context['sources'] and scores[i]<0.6*max(scores) and full_scores[i]<0.95 and not (ascii_hits-covered):continue
            source=self.sources[unit['source_id']];excerpt,start=self._excerpt(unit,focus)
            digest=hashlib.sha256(excerpt.encode()).hexdigest()
            identity=hashlib.sha256(json.dumps([unit['source_id'],source['sha256'],unit['unit_id'],digest],ensure_ascii=False).encode()).hexdigest()
            entry={'citation_id':'LIGHT-KB-'+identity[:12],'category':'reference','title':source['version_label'],
                'source_path':str((self.domain/source['raw_path']).resolve()),'content_sha256':digest,'excerpt':excerpt,
                'source_id':unit['source_id'],'unit_id':unit['unit_id'],'source_url':source['source_url'],
                'source_file_sha256':source['sha256'],'locator':unit.get('locator',{}),
                'original_unit_sha256':hashlib.sha256(text.encode()).hexdigest(),
                'excerpt_start':start,'excerpt_end':start+len(excerpt)}
            assert text[start:start+len(excerpt)]==excerpt
            if any(s['citation_id']==entry['citation_id'] for s in context['sources']):continue
            if len(json.dumps(context['sources']+[entry],ensure_ascii=False))>max_chars:continue
            context['sources'].append(entry);covered.update(ascii_hits)
            if len(context['sources'])>=3:break
        if context['sources']:context.update(status='retrieved',content=json.dumps(context['sources'],ensure_ascii=False))
        return context

_retriever=None
_lock=threading.Lock()
def retrieve_qa_context(query):
    global _retriever
    try:
        with _lock:
            path=LLMConfig.DOMAIN_QA_CORPUS_PATH;pin=LLMConfig.DOMAIN_QA_CORPUS_MANIFEST_SHA256
            if not path or not pin:raise ValueError('QA核验语料路径或清单哈希未配置')
            if _retriever is None:_retriever=VerifiedQARetriever(path,pin)
            elif _retriever.path!=Path(path).resolve() or _retriever.pin!=pin:raise ValueError('QA语料配置已改变，请重启后端')
        return _retriever.retrieve(query)
    except Exception:
        logger.exception('QA核验语料检索不可用')
        return {'layer':'LIGHT','query':query,'status':'unavailable','sources':[],'content':''}
