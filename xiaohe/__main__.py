import os
import secrets
import socket
from pathlib import Path
from urllib.parse import quote
import uvicorn
from .api import create_app

def main():
    port = int(os.getenv("XIAOHE_PORT", "8765"))
    configured = os.getenv("XIAOHE_TOKEN")
    token = configured or secrets.token_urlsafe(32)
    directory = Path(os.getenv("XIAOHE_DATA_DIR", str(Path.home() / ".xiaohe-agent")))
    if not configured:
        print(f"小荷助手：在本机浏览器打开 http://127.0.0.1:{port}/?launch_token={quote(token, safe='')}", flush=True)
    else:
        print(f"小荷助手本地服务：http://127.0.0.1:{port}/", flush=True)
    config = uvicorn.Config(create_app(directory, token=token), host="127.0.0.1", port=port, access_log=False, proxy_headers=False)
    server = uvicorn.Server(config)
    inherited = os.getenv("XIAOHE_LISTEN_FD")
    if inherited is not None:
        with socket.socket(fileno=int(inherited)) as sock:
            if sock.getsockname()[:2] != ("127.0.0.1", port):
                raise ValueError("继承的监听端口与本地配置不匹配")
            server.run(sockets=[sock])
    else:
        server.run()

if __name__ == "__main__":
    main()
