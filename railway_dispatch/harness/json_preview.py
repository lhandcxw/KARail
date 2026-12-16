"""Bounded JSON presentation; complete source retention is the host's responsibility."""
import hashlib

from .serialization import canonical_json, portable_copy


def _samples(value, path=()):
    # Preserve complete small rows and their paths instead of dropping later keys.
    if len(canonical_json(value)) <= 320:
        yield {'path': list(path), 'value': value}
        return
    if isinstance(value, dict):
        yield {'path': list(path), 'container': 'object', 'total_items': len(value)}
        for key, child in value.items():
            yield from _samples(child, path + (key,))
    elif isinstance(value, list):
        yield {'path': list(path), 'container': 'array', 'total_items': len(value)}
        for index, child in enumerate(value):
            yield from _samples(child, path + (index,))
    elif isinstance(value, str):
        yield {'path': list(path), 'value_type': 'string',
            'original_chars': len(value), 'prefix': value[:128]}
    else:
        yield {'path': list(path), 'value': value}


def bounded_json_preview(value, *, max_chars=1500):
    """Return valid JSON data bounded in canonical Unicode characters, not tokens.

    A projection is explicitly incomplete. Its hash always describes the complete
    canonical source, never an omitted suffix or a generated summary.
    """
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 256:
        raise ValueError('JSON预览字符上限须为不小于256的整数')
    source = portable_copy(value)
    encoded = canonical_json(source)
    result = {'contract_version': 'karail_json_preview_v1',
        'content_sha256': hashlib.sha256(encoded.encode('utf-8')).hexdigest(),
        'original_chars': len(encoded), 'truncated': False, 'data': source}
    if len(canonical_json(result)) <= max_chars:
        return result
    result['truncated'] = True
    result['data'] = {'preview_type': 'path_samples', 'samples': []}
    for sample in _samples(source):
        result['data']['samples'].append(sample)
        if len(canonical_json(result)) > max_chars:
            result['data']['samples'].pop()
            break
    if len(canonical_json(result)) > max_chars:
        raise ValueError('JSON预览元数据超过字符上限')
    return result
