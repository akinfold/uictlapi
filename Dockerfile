# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM python:3.11-slim AS build

ARG TARGETARCH
WORKDIR /build

COPY pyproject.toml README.md LICENSE ./
COPY src/ src/

# Resolve target wheels on the build host so cross-builds need no emulation.
RUN case "$TARGETARCH" in \
        amd64) wheel_arch=x86_64 ;; \
        arm64) wheel_arch=aarch64 ;; \
        *) echo "Unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
    esac \
    && python -m pip wheel --no-cache-dir --no-deps --wheel-dir /wheels . \
    && python -m pip install --no-cache-dir --only-binary=:all: \
        --platform "manylinux2014_${wheel_arch}" \
        --platform "manylinux_2_17_${wheel_arch}" \
        --platform "manylinux_2_28_${wheel_arch}" \
        --implementation cp --python-version 3.11 --abi cp311 \
        --target /runtime /wheels/*.whl \
    && useradd --uid 1000 --create-home --shell /bin/bash app \
    && mkdir /app \
    && chown app:app /app

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/python \
    PATH=/opt/python/bin:$PATH \
    HOME=/home/app

# Keep target stages executable-free for rootless cross-platform builds.
COPY --from=build /runtime /opt/python
COPY --from=build /etc/passwd /etc/passwd
COPY --from=build /etc/group /etc/group
COPY --from=build --chown=1000:1000 /home/app /home/app
COPY --from=build --chown=1000:1000 /app /app

WORKDIR /app
USER app
ENTRYPOINT ["uictlapi"]
