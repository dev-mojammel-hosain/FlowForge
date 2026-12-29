"""FlowForge FastAPI service.

Business rules and authorization live here, under /api/v1 in later batches.
This package currently exposes only the internal loopback boundary: a liveness
and readiness probe, typed error envelopes, request correlation IDs and a
lifespan-managed database pool.
"""
SERVICE_NAME = "flowforge-api"
SERVICE_VERSION = "0.1.0"
