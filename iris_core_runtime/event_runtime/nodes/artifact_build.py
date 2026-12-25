"""Build one safe report artifact from the verified-format model output."""
from hashlib import sha256
from html import escape
from ...errors import RuntimeGuardError

def run(data):
    if data.get('verification')!='FORMAT_AND_RECEIPT_ONLY' or data.get('semantic_verified') is not False:
        raise RuntimeGuardError('EVENT_BUILD_INPUT_INVALID')
    answer=data['answer']
    if len(answer.encode('utf-8')) > 30000 or len(data['evidence_refs'])>40 or any(len(ref)>500 for ref in data['evidence_refs']):
        raise RuntimeGuardError('EVENT_ARTIFACT_LIMIT_EXCEEDED')
    refs=''.join('<li>'+escape(ref)+'</li>' for ref in data['evidence_refs'])
    html='<!doctype html><html lang="th"><head><meta charset="utf-8"><title>IRIS Report</title></head><body><main><h1>IRIS Report</h1><pre>'+escape(answer)+'</pre><h2>Evidence references (host reported)</h2><ul>'+refs+'</ul></main></body></html>'
    raw=html.encode('utf-8')
    if len(raw)>100000: raise RuntimeGuardError('EVENT_ARTIFACT_LIMIT_EXCEEDED')
    digest=sha256(raw).hexdigest()
    return {'name':'report.html','artifact_sha256':digest,'bytes':len(raw),'html':html,'verification':data['verification'],'semantic_verified':False}
