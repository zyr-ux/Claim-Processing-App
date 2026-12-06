import os
import time
from uuid import uuid4

import pytest


API = os.getenv("CLAIMS_TEST_API")
PASSWORD = "synthetic-acceptance-password"


def call(client, method, path, status=200, *, key=None, **kwargs):
    response = client.request(
        method,
        path,
        headers={"Idempotency-Key": key or uuid4().hex},
        **kwargs,
    )
    assert response.status_code == status, (
        method,
        path,
        response.status_code,
        response.text,
    )
    if response.content and response.headers.get("content-type") == "application/json":
        return response.json()
    return response.content


def job(client, path, **kwargs):
    queued = call(client, "POST", path, 202, **kwargs)
    for _ in range(240):
        current = call(client, "GET", f"admin/import-jobs/{queued['id']}")
        if current["status"] not in {"queued", "running"}:
            assert current["status"] == "succeeded", current
            return current
        time.sleep(1)
    pytest.fail(f"Import job timed out: {queued['id']}")
