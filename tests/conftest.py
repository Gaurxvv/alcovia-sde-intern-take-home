import threading

import pytest

from alcovia_tools.http_handler import create_server


@pytest.fixture()
def base_url(tmp_path):
    server = create_server(
        host="127.0.0.1",
        port=0,
        data_dir="data",
        log_path=tmp_path / "actions_log.jsonl",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    yield f"http://{host}:{port}"
    server.shutdown()
    server.server_close()
