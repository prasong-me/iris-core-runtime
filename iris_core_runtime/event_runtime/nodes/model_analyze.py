"""Model node: provide only stage context; model cannot route or run tools."""
def request(data):
    context={'command':data['command']}
    if 'source_result' in data:
        context['source_result']=data['source_result']
    return {'kind':'model','instruction':'Analyze the user command with only this stage context. Return a JSON object containing answer and evidence_refs (list of strings). Say when evidence is missing. Do not claim external execution.','context':context}
