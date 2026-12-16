"""Reference identity validation against the current immutable source context."""
import re

ID_PATTERN = r'LIGHT-KB-[A-Za-z0-9_-]+'


def normalize_verified_source_footer(text, sources):
    """Match legacy document/article footers, never guess an unknown reference.

    Only exact supplied titles and their own locators can map to IDs. This
    validates provenance identity; it does not grade the factual answer body.
    Returns (normalized_text, ids, valid, mapping_kind).
    """
    # 本地生成可能将结束标记解码为普通文本；仅移除末尾的已知边界标记。
    text = re.sub(r'<\|im_end\|>\s*$', '', text).rstrip()
    allowed = {s['citation_id'] for s in sources}
    cited = set(re.findall(ID_PATTERN, text))
    if cited - allowed:
        return text, cited, False, 'rejected_unknown_id'
    footer = re.search(r'(?:依据|出处|来源)[：:]([\s\S]*)$', text)
    if not footer:
        # ID-only square brackets are already the preferred format.
        return text, cited, bool(cited), 'supplied_ids'
    remaining = footer.group(1)
    remaining = re.sub(ID_PATTERN, '', remaining)
    remaining = re.sub(r'【(?:依据|证据|来源)】', '', remaining)
    remaining = re.sub(r'本次检索片段|本次原文|本次提供的原文资料', '', remaining)
    matched = []
    # Longer titles first avoids matching a substring of another title.
    for title in sorted({s.get('title', '') for s in sources} - {''}, key=len, reverse=True):
        if title in remaining:
            matched.extend(s for s in sources if s.get('title') == title)
            remaining = remaining.replace(title, '')
    if cited and matched:
        matched = [s for s in matched if s['citation_id'] in cited]
    # 页码和年份只能由已匹配来源定位/标题支持，不接受模型补造的版本或页码。
    pages = set(re.findall(r'第(\d+)页', remaining))
    if pages:
        supported = {str(s.get('locator', {}).get('pdf_page')) for s in matched}
        if not pages <= supported:
            return text, cited, False, 'rejected_page_mismatch'
        matched = [s for s in matched if str(s.get('locator', {}).get('pdf_page')) in pages]
        remaining = re.sub(r'第\d+页', '', remaining)
    years = set(re.findall(r'(\d{4})年(?:资料|版本)?', remaining))
    if years:
        supported = {year for s in matched for year in re.findall(r'(\d{4})年', s.get('title', ''))}
        if not years <= supported:
            return text, cited, False, 'rejected_version_mismatch'
        remaining = re.sub(r'\d{4}年(?:资料|版本)?', '', remaining)
    articles = set(re.findall(r'第[零〇一二三四五六七八九十百千万\d]+条', remaining))
    if articles:
        # Bind article numbers to the matched document, not any other source.
        if not matched:
            return text, cited, False, 'rejected_unbound_article'
        located = []
        found = set()
        for s in matched:
            article = s.get('locator', {}).get('article')
            if not article:
                m = re.match(r'第[零〇一二三四五六七八九十百千万\d]+条', s.get('excerpt', ''))
                article = m.group() if m else None
            if article in articles:
                located.append(s)
                found.add(article)
        if found != articles:
            return text, cited, False, 'rejected_article_mismatch'
        matched = located
        for article in articles:
            remaining = remaining.replace(article, '')
    if '缩略语表' in remaining:
        if not matched or not all('缩略语' in s.get('locator', {}).get('table', '') for s in matched):
            return text, cited, False, 'rejected_table_mismatch'
        remaining = remaining.replace('缩略语表', '')
        table_matched = True
    else:
        table_matched = False
    # A locator such as "表2 缩略语和名词" may be emitted without the space.
    # Compare the entire table locator; do not accept arbitrary table numbers.
    for table in {s.get('locator', {}).get('table', '') for s in matched} - {''}:
        compact_table = re.sub(r'\s+', '', table)
        compact_remaining = re.sub(r'\s+', '', remaining)
        if compact_table in compact_remaining:
            remaining = compact_remaining.replace(compact_table, '')
            table_matched = True
    remaining = re.sub(r'[\s。，,；;、.（）()\[\]\-]+', '', remaining)
    if remaining:
        return text, cited, False, 'rejected_extra_metadata'
    matched_ids = {s['citation_id'] for s in matched}
    if matched_ids and cited - matched_ids:
        return text, cited, False, 'rejected_id_metadata_conflict'
    ids = cited or matched_ids
    if not ids:
        return text, ids, False, 'rejected_missing_source'
    # A document title without a locator is ambiguous across multiple units.
    if not cited and len({s.get('unit_id', s['citation_id']) for s in matched}) > 1 and not articles and not table_matched:
        return text, ids, False, 'rejected_ambiguous_document'
    normalized = text[:footer.start()].rstrip() + '\n\n依据：' + '；'.join('[' + i + ']' for i in sorted(ids)) + '。'
    return normalized, ids, True, 'supplied_ids' if cited else 'verified_source_metadata'
