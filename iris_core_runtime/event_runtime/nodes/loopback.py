"""Loopback node: acknowledge the job and expose next action without inventing work."""
def run(data):
    return {**data,'next_action':'RETURN_TO_EXISTING_QUEUE'}
