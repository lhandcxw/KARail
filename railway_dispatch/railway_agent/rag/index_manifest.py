"""嵌入身份与索引摘要；索引维护时停止服务，构建完成后重启。"""
import hashlib
import importlib.metadata
import json
import os
import tempfile
from pathlib import Path

MANIFEST_VERSION = 1


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def embedding_identity(model_path, dimension, max_length, dtype):
    root = Path(model_path)
    if not root.is_dir():
        raise ValueError("索引身份记录要求已解析的本地嵌入模型目录")
    weights = sorted(root.rglob("*.safetensors")) or sorted(root.rglob("pytorch_model*.bin"))
    if not weights:
        raise ValueError("嵌入模型目录缺少权重文件")
    files = sorted(set(weights + list(root.rglob("*.json")) + list(root.rglob("*.model"))
                       + list(root.rglob("*.txt")) + list(root.rglob("*.py"))))
    return {"dimension": dimension, "max_length": max_length, "normalize": True, "dtype": dtype,
            "files": {path.relative_to(root).as_posix(): file_sha256(path) for path in files},
            "packages": {name: importlib.metadata.version(name)
                         for name in ("sentence-transformers", "transformers", "torch")}}


def validate_index_manifest(index_path, meta_path, identity):
    index, metadata = Path(index_path), Path(meta_path)
    manifest_path = index.parent / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("索引缺少身份清单，请重新构建知识索引")
    with manifest_path.open(encoding="utf-8") as handle:
        manifest = json.load(handle)
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != MANIFEST_VERSION
            or manifest.get("embedding") != identity or not isinstance(manifest.get("indexes"), dict)):
        raise ValueError("索引身份或清单版本不匹配，请重新构建知识索引")
    record = manifest["indexes"].get(index.name)
    if (not isinstance(record, dict) or record.get("metadata_file") != metadata.name
            or record.get("index_sha256") != file_sha256(index)
            or record.get("metadata_sha256") != file_sha256(metadata)):
        raise ValueError("索引或元数据摘要不匹配，请重新构建知识索引")


def write_index_manifest(index_pairs, identity, output_dir):
    records = {}
    for index_path, meta_path in index_pairs:
        index, metadata = Path(index_path), Path(meta_path)
        with metadata.open(encoding="utf-8") as handle:
            documents = json.load(handle)
        records[index.name] = {"metadata_file": metadata.name, "count": len(documents),
                               "index_sha256": file_sha256(index), "metadata_sha256": file_sha256(metadata)}
    payload = {"schema_version": MANIFEST_VERSION, "embedding": identity, "indexes": records}
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output_dir, delete=False) as handle:
            temporary_path = handle.name
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(temporary_path, Path(output_dir) / "manifest.json")
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)
