"""Local stdio-to-IAM Function URL bridge for MCP-capable editors."""

import json
import os
import sys
import urllib.request
from urllib.parse import urlsplit

import botocore.session
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest


def main():
    url = os.environ["MCP_URL"]
    hostname = urlsplit(url).hostname
    if not hostname or ".lambda-url." not in hostname:
        raise ValueError("MCP_URL must be an AWS Lambda Function URL")
    region = hostname.split(".lambda-url.", 1)[1].split(".", 1)[0]
    session = botocore.session.get_session()

    for line in sys.stdin:
        message = None
        try:
            message = json.loads(line)
            credentials = session.get_credentials()
            if credentials is None:
                raise RuntimeError("No AWS credentials available")
            body = json.dumps(message).encode("utf-8")
            request = AWSRequest(
                method="POST", url=url, data=body,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            SigV4Auth(credentials.get_frozen_credentials(), "lambda", region).add_auth(request)
            with urllib.request.urlopen(urllib.request.Request(
                url, data=body, headers=dict(request.headers), method="POST",
            ), timeout=35) as response:
                payload = response.read()
            if payload:
                print(payload.decode("utf-8"), flush=True)
        except Exception as exc:
            print(f"MCP request failed: {exc}", file=sys.stderr, flush=True)
            if isinstance(message, dict) and message.get("id") is not None:
                print(json.dumps({
                    "jsonrpc": "2.0", "id": message["id"],
                    "error": {"code": -32603, "message": "MCP endpoint unavailable"},
                }), flush=True)


if __name__ == "__main__":
    main()