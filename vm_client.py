"""ShotRack VM test and optional Codex stdio adapter. Standard library only."""
import argparse
import getpass
import http.client
import json
import os
import ssl
import sys
from pathlib import Path


class Client:
    def __init__(self, token, ca, host="192.168.250.1", port=8765):
        self.token = token
        self.host, self.port = host, port
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_verify_locations(cafile=str(ca))
        self.version = None

    def send(self, payload):
        headers = {"Authorization": "Bearer " + self.token,
                   "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        connection = http.client.HTTPSConnection(self.host, self.port, context=self.context, timeout=120)
        try:
            connection.request("POST", "/mcp", json.dumps(payload).encode("utf-8"), headers)
            response = connection.getresponse()
            data = response.read()
            if response.status not in (200, 202):
                raise ValueError(f"HTTP {response.status} {response.reason}")
            if not data:
                return None
            result = json.loads(data)
            if payload.get("method") == "initialize":
                self.version = result.get("result", {}).get("protocolVersion")
            return result
        finally:
            connection.close()

    def check(self):
        def request(index, method, params):
            msg = {"jsonrpc": "2.0", "method": method, "params": params}
            if index:
                msg["id"] = index
            response = self.send(msg)
            if index and (not response or "error" in response or response["result"].get("isError")):
                raise ValueError("MCP check failed for " + method)
            if index:
                return response["result"]
        request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "ShotRack-check", "version": "1"}})
        request(None, "notifications/initialized", {})
        tools = request(2, "tools/list", {})["tools"]
        print("Tools:", ", ".join(t["name"] for t in tools))
        for index, name, args in [(3, "list_projects", {}), (4, "list_shots", {"project": "demo", "scene": 1}),
                                  (5, "diagnose", {"project": "demo"})]:
            result = request(index, "tools/call", {"name": name, "arguments": args})
            print(name, *[x["text"] for x in result["content"] if x.get("type") == "text"])

    def serve(self):
        for line in sys.stdin.buffer:
            if not line.strip():
                continue
            response = self.send(json.loads(line))
            if response is not None:
                print(json.dumps(response, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdio", action="store_true")
    args = parser.parse_args()
    secret = os.environ.get("SHOTRACK_TOKEN")
    if not secret:
        if args.stdio:
            raise SystemExit("SHOTRACK_TOKEN missing")
        secret = getpass.getpass("ShotRack token: ")
    client = Client(secret.strip(), Path(__file__).resolve().with_name("ca.pem"))
    try:
        if args.stdio:
            client.serve()
        else:
            client.check()
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise SystemExit(f"ShotRack connection failed: {exc}")
