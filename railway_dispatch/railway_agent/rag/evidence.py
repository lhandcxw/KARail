"""统一分层检索、引用记录与提示边界；检索文本不直接改变求解约束。"""
import hashlib
import json
import logging

from config import DispatchEnvConfig
from railway_agent.prompts.prompt_loader import PromptLoader

logger = logging.getLogger(__name__)


def retrieve_context(layer, query, accident_card=None, enabled=True):
    routes = DispatchEnvConfig.get("rag.routes")
    if layer not in routes:
        raise ValueError(f"未配置知识路由: {layer}")
    if not isinstance(query, str) or not isinstance(enabled, bool):
        raise ValueError("query 必须为字符串，enabled 必须为布尔值")
    context = {"layer": layer, "query": query, "status": "disabled", "sources": [], "content": ""}
    if not enabled or not DispatchEnvConfig.get(f"rag.context.layers.{layer}"):
        return context
    context["status"] = "no_match"
    if not query.strip():
        return context
    try:
        from railway_agent.rag_retriever import get_retriever
        result = get_retriever().retrieve_for_layer(
            layer, query, accident_card, top_k=DispatchEnvConfig.get("rag.context.top_k"))
        if not result.get("relevance_gate"):
            return context
        route = routes[layer]
        seen = set()
        max_chars = DispatchEnvConfig.get("rag.context.max_chars")
        for doc in result.get("documents", []):
            if not isinstance(doc, dict):
                continue
            category = doc.get("category", "")
            text = doc.get("content", "")
            if (category not in route["allowed_categories"] or category in route["blocked_categories"]
                    or not isinstance(text, str) or not text.strip()):
                continue
            title = str(doc.get("title", ""))
            path = doc.get("source_path", "")
            if not isinstance(path, str) or not path.strip():
                continue
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            identity = hashlib.sha256(f"{category}\n{path}\n{title}\n{digest}".encode("utf-8")).hexdigest()
            if identity in seen:
                continue
            source = {"citation_id": f"{layer}-KB-{identity[:12]}", "category": category,
                      "title": title, "source_path": path, "content_sha256": digest,
                      "excerpt": text[:DispatchEnvConfig.get("rag.context.excerpt_chars")]}
            encoded = json.dumps(context["sources"] + [source], ensure_ascii=False)
            if len(encoded) > max_chars:
                continue
            seen.add(identity)
            context["sources"].append(source)
            if len(context["sources"]) >= DispatchEnvConfig.get("rag.context.top_k"):
                break
        if context["sources"]:
            context["content"] = json.dumps(context["sources"], ensure_ascii=False)
            context["status"] = "retrieved"
    except Exception:
        logger.warning("[%s] 知识检索不可用", layer, exc_info=True)
        context.update(status="unavailable", sources=[], content="")
    return context


def evidence_record(context):
    return {key: value for key, value in context.items() if key != "content"}


def evidence_prompt(context, structured=True):
    policy = PromptLoader.get_system_prompt("evidence_policy")
    if not structured:
        lines = [policy, f"参考知识层级：{context['layer']}；检索状态：{context['status']}"]
        for source in context["sources"]:
            lines.append(f"[{source['citation_id']}] {source['title']}（{source['source_path']}）\n{source['excerpt']}")
        return "\n".join(lines)
    payload = {"layer": context["layer"], "status": context["status"], "sources": context["sources"]}
    return policy + "\n" + json.dumps(payload, ensure_ascii=False)
