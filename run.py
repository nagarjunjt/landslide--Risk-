"""Entry point to start the GeoRisk Full-Stack FastAPI Web GIS server."""

import argparse

from backend.config import DEFAULT_HOST, DEFAULT_PORT
from backend.server import run_server


def main():
    parser = argparse.ArgumentParser(description="GeoRisk — Landslide Intelligence Full-Stack Server")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind host (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Bind port (default: {DEFAULT_PORT})")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
