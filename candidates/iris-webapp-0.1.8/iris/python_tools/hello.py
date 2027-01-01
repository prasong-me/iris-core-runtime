"""Trusted sample module for the isolated Python tool contract."""
import json
import sys

payload = json.load(sys.stdin)
message = payload.get("message", "")
if not isinstance(message, str):
    raise TypeError("message must be a string")
json.dump({"module": "hello", "message": message}, sys.stdout)
sys.stdout.write("\n")
