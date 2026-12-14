"""Command-line entry point for starting the ASL FastAPI server."""

import argparse

import uvicorn

from asl.server.app import create_app


def main() -> None:
    """Parse CLI arguments and launch the ASL HTTP/WebSocket server."""
    parser = argparse.ArgumentParser(
        description="Start the Arachne Spacecraft Laboratory server.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db-path", default="results/asl_experiments.db")
    parser.add_argument("--export-dir", default="results/exports")
    args = parser.parse_args()

    app = create_app(db_path=args.db_path, export_dir=args.export_dir)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
