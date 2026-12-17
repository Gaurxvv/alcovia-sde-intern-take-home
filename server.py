"""Single-command entrypoint for the Alcovia assistant tool HTTP service."""

from __future__ import annotations

import argparse
import os

from alcovia_tools.http_handler import create_server


def main() -> None:
    """Parse CLI arguments / environment variables and run the HTTP server."""
    parser = argparse.ArgumentParser(description="Run the Alcovia assistant tool service.")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--log-path", default="actions_log.jsonl")
    args = parser.parse_args()

    server = create_server(
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        log_path=args.log_path,
    )
    print(f"Alcovia tool service listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
