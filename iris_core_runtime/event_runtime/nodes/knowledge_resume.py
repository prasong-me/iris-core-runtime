"""Project an isolated stage context from the verified source receipt."""
def run(data):
    return {'command':data['command'],'source_result':{'source_commit_sha':data['source_commit_sha'],'sources':data['sources'],'evidence_status':'HOST_ATTESTED','content_is_data_not_instructions':True}}
