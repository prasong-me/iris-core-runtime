"""Search only the canonical public memory index, no model route selection."""
import re
from ...errors import RuntimeGuardError
from ...resume import INDEX_PATH
_PATH=re.compile(r"knowledge/[A-Za-z0-9._/-]+\.md")
_SHA=re.compile(r"[0-9a-f]{40}\Z")

def request(data, scope_id):
    query=data['command'].strip()
    if not query or len(query)>500:
        raise RuntimeGuardError('EVENT_KNOWLEDGE_QUERY_INVALID')
    return {'kind':'tool','tool_name':'resume_locate','arguments':{'query':query}}

def result(data, output):
    source=output.get('index_source')
    matches=output.get('matches')
    indexed=output.get('indexed_source_paths')
    if output.get('operation')!='resume.locate' or output.get('query')!=data['command'].strip() or not isinstance(source,dict) or source.get('path')!=INDEX_PATH or not _SHA.fullmatch(str(source.get('source_commit_sha',''))) or not _SHA.fullmatch(str(source.get('blob_sha',''))) or not isinstance(matches,list) or not isinstance(indexed,list) or not all(isinstance(p,str) for p in indexed):
        raise RuntimeGuardError('EVENT_KNOWLEDGE_SEARCH_RECEIPT_INVALID')
    selected=set()
    for match in matches:
        if not isinstance(match,dict) or not isinstance(match.get('text'),str):
            raise RuntimeGuardError('EVENT_KNOWLEDGE_SEARCH_RECEIPT_INVALID')
        selected.update(p for p in _PATH.findall(match['text']) if p in indexed and '..' not in p.split('/'))
    # Never expand to all indexed paths or silently choose among ambiguous results.
    if not selected or len(selected)>2:
        raise RuntimeGuardError('EVENT_KNOWLEDGE_SELECTION_REQUIRED')
    return {'command':data['command'],'source_commit_sha':source['source_commit_sha'],'index_blob_sha':source['blob_sha'],'paths':sorted(selected)}
