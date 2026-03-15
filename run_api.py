#!/usr/bin/env python3
"""Entry point for the API server."""

import uvicorn


def main():
    uvicorn.run(
        "api.app:app",
        host="0.0.0.0",
        port=8000,
        reload=False,  # MUST be False — reload kills background evolution threads
    )


if __name__ == "__main__":
    main()
