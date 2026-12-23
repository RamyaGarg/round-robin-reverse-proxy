"""Tiny demo backend used to verify round-robin distribution.

Run two instances:
    python -m backend.demo_backend 9101
    python -m backend.demo_backend 9102
Every response echoes which backend answered, so a proxy hitting the pool
shows alternating `server` values.
"""
import sys

from fastapi import FastAPI

app = FastAPI()
PORT = 9101


@app.get("/hello")
def hello():
    return {"server": f"demo-backend:{PORT}", "message": "hello from demo backend"}


@app.get("/echo/{suffix:path}")
def echo(suffix: str):
    return {"server": f"demo-backend:{PORT}", "path": f"/echo/{suffix}"}


@app.get("/v1/items")
def items():
    return {"server": f"demo-backend:{PORT}", "items": [1, 2, 3]}


if __name__ == "__main__":
    import uvicorn
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9101
    PORT = port
    uvicorn.run(app, host="127.0.0.1", port=port)
