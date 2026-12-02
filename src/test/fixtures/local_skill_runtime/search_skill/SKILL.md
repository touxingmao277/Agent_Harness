---
name: isolated-search-e2e
description: Fixed acceptance fixture for the isolated local search runtime.
version: 1.0.0
erp_agent:
  kind: local_executable
  protocol: json_v1
  runtime: python_stdlib
  entrypoint: scripts/search.py
  input_schema: local_web_search_request_v1
  output_schema: local_web_search_results_v1
  timeout_seconds: 30
  max_output_bytes: 200000
  network_policy: public_web_v1
  dependencies: []
---

# Isolated Search E2E

Deployment acceptance fixture for the dedicated Docker runtime and controlled
public-web egress proxy.
