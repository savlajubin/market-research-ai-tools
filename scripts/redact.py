"""Strip API keys from error text before it is printed or saved.

requests puts the full URL, query string included, into its exception
messages, so a timeout on `...?apikey=XYZ` would otherwise print the key
into logs and into the brief run's transcript."""

import re

_SECRET_PARAMS = re.compile(r"\b(token|apikey|api_key|apiKey|key|t)=[^&\s'\"]+")


def redact(msg) -> str:
    return _SECRET_PARAMS.sub(lambda m: f"{m.group(1)}=***", str(msg))
