"""Read selected canonical paths from the exact index commit."""
import re
from ...errors import RuntimeGuardError
from ...resume import INDEX_PATH, REPOSITORY
_SHA=re.compile(r"[0-9a-f]{40}\Z")

def request(data,scope_id):
    return {'kind':'tool','tool_name':'resume_reconstruct','arguments':{'scope_id':scope_id,'paths':data['paths'],'source_commit_sha':data['source_commit_sha'],'sources_only':True}}

def result(data,output):
    index=output.get('index_source')
    sources=output.get('sources')
    if output.get('operation')!='resume.reconstruct' or output.get('repository')!=REPOSITORY or output.get('source_commit_sha')!=data['source_commit_sha'] or not isinstance(index,dict) or index.get('path')!=INDEX_PATH or index.get('blob_sha')!=data['index_blob_sha'] or index.get('source_commit_sha')!=data['source_commit_sha'] or not isinstance(sources,list):
        raise RuntimeGuardError('EVENT_KNOWLEDGE_READ_RECEIPT_INVALID')
    mapped={}
    for item in sources:
        if not isinstance(item,dict) or not isinstance(item.get('path'),str) or item['path'] not in data['paths'] or item['path'] in mapped or item.get('source_commit_sha')!=data['source_commit_sha'] or not _SHA.fullmatch(str(item.get('blob_sha',''))) or not isinstance(item.get('content'),str) or len(item['content'])>16000 or type(item.get('content_truncated')) is not bool:
            raise RuntimeGuardError('EVENT_KNOWLEDGE_READ_RECEIPT_INVALID')
        mapped[item['path']]={k:item[k] for k in ('path','blob_sha','source_commit_sha','content','content_truncated')}
    if set(mapped)!=set(data['paths']):
        raise RuntimeGuardError('EVENT_KNOWLEDGE_READ_RECEIPT_INVALID')
    return {'command':data['command'],'source_commit_sha':data['source_commit_sha'],'sources':[mapped[p] for p in data['paths']]}
