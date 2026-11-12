# factobot (Python)

Python client for the factobot daemon. Inspect AI tasks and scorers for the benchmark will live here too.

```python
from factobot import Client

with Client() as client:  # FACTOBOT_SOCKET, or the default runtime-dir socket
    print(client.status()["game"]["tick"])
```

The wire protocol is specified in [`docs/protocol.md`](../docs/protocol.md).
