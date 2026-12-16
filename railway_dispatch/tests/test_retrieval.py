"""Exercise keyword routing and the metadata shared by keyword and vector lookup."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from railway_agent.rag.knowledge_loader import KnowledgeLoader
from railway_agent.rag.keyword_retriever import ThreeStageRetriever
from railway_agent import rag_retriever


class RetrievalTests(unittest.TestCase):
    def test_original_imports_and_query_validation(self):
        self.assertIs(rag_retriever.KnowledgeLoader, KnowledgeLoader)
        self.assertIs(rag_retriever.ThreeStageRetriever, ThreeStageRetriever)
        with TemporaryDirectory() as root:
            retriever = rag_retriever.RAGRetriever(root, enable_hybrid=False)
            self.assertEqual(retriever.retrieve("区间封锁", top_k=0), [])
            with self.assertRaises(ValueError):
                retriever.retrieve_for_layer("L1", "区间封锁", top_k=True)

    def test_keyword_metadata_comes_from_loaded_store_and_is_independent(self):
        import numpy as np
        from railway_agent.rag.vector_store import VectorStore

        with TemporaryDirectory() as root:
            folder = Path(root) / "indexes" / "embeddings"
            folder.mkdir(parents=True)
            index = folder / "operations.index"
            store = VectorStore(dim=2)
            store.add(np.array([[1, 0]], dtype=np.float32), [{"id": "a", "keywords": ["列车"]}])
            store.save(str(index))
            retriever = rag_retriever.RAGRetriever(root)
            original = VectorStore.load

            def load(instance, *args, **kwargs):
                loaded = original(instance, *args, **kwargs)
                # Simulate a concurrent file replacement after successful loading.
                index.with_suffix(".meta.json").write_text("[]", encoding="utf-8")
                return loaded

            with patch("railway_agent.rag.local_embedder.get_embedder") as get_embedder, \
                    patch.object(VectorStore, "load", load):
                get_embedder.return_value.dim = 2
                get_embedder.return_value.index_identity = None
                searcher = retriever._init_hybrid_searcher()
            docs = searcher._documents["operations"]
            self.assertEqual(docs[0]["id"], "a")
            docs[0]["keywords"].clear()
            self.assertEqual(searcher._vector_stores["operations"].metadata_snapshot()[0]["keywords"], ["列车"])
