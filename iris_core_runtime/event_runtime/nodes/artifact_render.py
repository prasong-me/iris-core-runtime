"""Check the existing artifact's static preview eligibility, not visual acceptance."""
from html.parser import HTMLParser
from ...errors import RuntimeGuardError
from .artifact_readback import read

class PreviewParser(HTMLParser):
    allowed={'html','head','meta','title','body','main','h1','pre','h2','ul','li'}
    def __init__(self):
        super().__init__(convert_charrefs=True);self.tags=[];self.bad=False
    def handle_starttag(self,tag,attrs):
        self.tags.append(tag)
        if tag not in self.allowed or (attrs and not (tag=='html' and attrs==[('lang','th')]) and not (tag=='meta' and attrs==[('charset','utf-8')])):
            self.bad=True

def run(data,directory):
    if data.get('readback_receipt',{}).get('status')!='PERSISTED_READBACK_VERIFIED':
        raise RuntimeGuardError('EVENT_ARTIFACT_NOT_READBACK_VERIFIED')
    raw=read(data,directory);p=PreviewParser()
    try: p.feed(raw.decode('utf-8'));p.close()
    except UnicodeError: raise RuntimeGuardError('EVENT_ARTIFACT_PREVIEW_INVALID') from None
    if p.bad or any(p.tags.count(tag)!=1 for tag in ('html','head','body','main','h1','pre')):
        raise RuntimeGuardError('EVENT_ARTIFACT_PREVIEW_INVALID')
    return {**data,'preview_receipt':{'target_id':data['target_id'],'version_sha256':data['version_sha256'],'status':'STATIC_PREVIEW_CHECKED','visual_verified':False,'publish':False}}
