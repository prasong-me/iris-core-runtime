"""Intake: accept one user instruction and preserve only its own stage input."""
from ...errors import RuntimeGuardError

def run(data):
    command=data.get('command')
    if not isinstance(command,str) or not command.strip() or len(command)>20000:
        raise RuntimeGuardError('EVENT_COMMAND_INVALID')
    return {'command':command}
