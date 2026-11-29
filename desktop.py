"""Windows executable entry point."""
import os
import socket
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn


def run():
    data_dir = Path(os.environ["LOCALAPPDATA"]) / "Automation Desk"
    os.environ.setdefault("DESK_DB_PATH", str(data_dir / "desk.db"))
    os.environ.setdefault("DESK_OUTPUT_ROOT", str(data_dir / "output"))
    os.environ.setdefault("DESK_CREDENTIALS_DIR", str(data_dir / "credentials"))
    Path(os.environ["DESK_DB_PATH"]).parent.mkdir(parents=True, exist_ok=True)

    from main import app

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", int(os.environ.get("DESK_PORT", "0"))))
        listener.listen()
        host, port = listener.getsockname()
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, ws="none"))

        def open_when_ready():
            while not server.started and not server.should_exit:
                time.sleep(0.1)
            if server.started:
                webbrowser.open(f"http://{host}:{port}")

        print(f"Automation Desk data folder: {data_dir}", flush=True)
        if not os.environ.get("DESK_NO_BROWSER"):
            threading.Thread(target=open_when_ready, daemon=True).start()
        server.run(sockets=[listener])


if __name__ == "__main__":
    run()
