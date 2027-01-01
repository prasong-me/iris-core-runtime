import json
from io import StringIO
from iris.mcp.server import handle_message, serve


def test_mcp_initialize_and_tools_list():
    initialized = handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
    })
    assert initialized["result"]["protocolVersion"] == "2025-03-26"
    assert initialized["result"]["capabilities"]["tools"]["listChanged"] is False

    listed = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {item["name"] for item in listed["result"]["tools"]}
    assert {"hello", "run_command", "run_python_tool"}.issubset(names)


def test_mcp_tool_call_routes_through_existing_controller(monkeypatch):
    monkeypatch.setenv("IRIS_MCP_PERMISSIONS", "execute")
    response = handle_message({
        "jsonrpc": "2.0", "id": "call-1", "method": "tools/call",
        "params": {"name": "hello", "arguments": {"message": "from-mcp"}},
    })
    assert response["result"]["isError"] is False
    returned = json.loads(response["result"]["content"][0]["text"])
    assert returned["status"] == "succeeded"
    assert returned["output"]["message"] == "from-mcp"


def test_mcp_tool_call_fails_closed_without_permissions(monkeypatch):
    monkeypatch.setenv("IRIS_MCP_PERMISSIONS", "")
    response = handle_message({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "hello", "arguments": {"message": "denied"}},
    })
    assert response["result"]["isError"] is True
    assert "PermissionDenied" in response["result"]["content"][0]["text"]


def test_mcp_stdio_transport_handles_notifications_and_parse_errors():
    incoming = "\n".join([
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "{invalid-json",
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping"}),
    ]) + "\n"
    output = StringIO()
    serve(StringIO(incoming), output)
    messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert messages[0]["error"]["code"] == -32700
    assert messages[1]["result"] == {}
