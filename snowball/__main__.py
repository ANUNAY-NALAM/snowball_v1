"""uv run python -m snowball [--host 127.0.0.1] [--port 8000]"""

import argparse

import uvicorn

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Snowball dashboard + daily scheduler.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run("snowball.api:app", host=args.host, port=args.port)
