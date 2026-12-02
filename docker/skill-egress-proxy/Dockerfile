ARG PYTHON_BASE_IMAGE
FROM ${PYTHON_BASE_IMAGE}
RUN useradd --uid 65532 --create-home skillproxy
WORKDIR /app
COPY src/agent/skills/egress_proxy.py /app/egress_proxy.py
COPY docker/skill-egress-proxy/entrypoint.py /app/entrypoint.py
USER 65532:65532
EXPOSE 3128
ENTRYPOINT ["python", "-I", "-B", "/app/entrypoint.py"]
