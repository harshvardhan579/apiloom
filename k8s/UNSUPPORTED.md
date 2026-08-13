# Kubernetes is intentionally unsupported

APILoom 0.1.0-alpha runs workflows inside the API process. Kubernetes rolling updates, eviction, HPA scale-down, and multiple replicas can interrupt or duplicate active work. The old production-looking Deployment, Service, and HPA examples were removed because they did not provide a durable queue, safe termination, migration job, required encryption configuration, database lifecycle, network policy, ingress/TLS guidance, or tested scale-down semantics.

Use the loopback-bound Docker Compose deployment documented in the project README. Do not infer Kubernetes production readiness from this repository.
