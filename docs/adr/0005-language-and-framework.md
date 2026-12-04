# 0005. Language and web framework

## Decision

The project is written in Python. The API uses FastAPI and runs on the uvicorn server.

## Why

Python has good libraries for data and maps, such as shapely and the built-in sqlite3 module. FastAPI checks the request inputs for us. It also writes the interactive page at `/docs` from the code.

## What we give up

Python is slower than some other languages for heavy computing. This does not matter at the current size.

## When to revisit

If the API becomes too slow for the number of requests it gets. Or if the team that looks after it works mainly in another language.
