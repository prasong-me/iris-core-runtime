"""Record node: create immutable artifact identity for the same job."""
from ..contracts import sha

def run(data):
    return {**data,'artifact_sha256':sha(data)}
