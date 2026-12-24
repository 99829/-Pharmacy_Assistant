"""Chat with the bot from the terminal, through the real webhook + WebSocket.

    uvicorn app.main:app            (in one terminal)
    python -m scripts.chat_cli --phone 919876543210
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid

import httpx
from websockets.sync.client import connect

from app.channels.simulator import make_payload
from app.config import get_settings


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Terminal chat with the ordering bot")
    parser.add_argument("--phone", default="919876543210", help="pharmacy phone (default: City Pharmacy)")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--trace", action="store_true", help="print the agent trace too")
    parser.add_argument("--email", default="admin@demo.com", help="staff login (the trace is staff-only)")
    parser.add_argument("--password", default="Admin@12345")
    args = parser.parse_args()

    secret = get_settings().simulator_webhook_secret.get_secret_value()
    with httpx.Client(base_url=args.url, timeout=30) as http:
        login = http.post("/api/auth/login", json={"email": args.email, "password": args.password})
        login.raise_for_status()
        token = login.json()["access_token"]
    # messages go in through the real webhook; we watch the chat like staff do (replies + trace)
    ws_url = args.url.replace("http", "ws", 1) + f"/ws/admin/chat/{args.phone}?token={token}"
    print(f"Chatting as {args.phone}. Type 'quit' to exit.\n")
    with connect(ws_url) as ws, httpx.Client(base_url=args.url, timeout=30) as http:
        while True:
            try:
                text = input("you > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text.lower() in {"quit", "exit"}:
                break
            if not text:
                continue
            payload = make_payload(args.phone, text, f"cli-{uuid.uuid4().hex[:12]}", int(time.time()))
            http.post("/api/channels/simulator/webhook", json=payload,
                      headers={"X-Simulator-Secret": secret}).raise_for_status()
            reply = json.loads(ws.recv(timeout=60))
            while reply.get("direction") != "OUT":  # skip the echo of our own message
                reply = json.loads(ws.recv(timeout=60))
            print(f"\nbot > {reply['text']}\n")
            if args.trace and reply.get("trace"):
                for step in reply["trace"]["steps"]:
                    print("   ·", json.dumps(step, ensure_ascii=False, default=str))
                print(f"   total {reply.get('latency_ms')} ms\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
