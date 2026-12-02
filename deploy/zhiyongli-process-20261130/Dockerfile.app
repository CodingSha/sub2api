# 使用当前源码、嵌入新版前端后交叉编译的Linux/amd64二进制。
ARG APP_BASE=sub2api:process-20261129-v2
FROM ${APP_BASE}
ARG APP_VERSION
ARG APP_COMMIT
COPY --chmod=755 sub2api /app/sub2api
# 镜像标签只标识制品；应用版本必须与源码VERSION及真实提交一致。
RUN test -n "${APP_VERSION}" && test -n "${APP_COMMIT}" && \
    /app/sub2api -version 2>&1 | grep -F "Sub2API ${APP_VERSION} (commit: ${APP_COMMIT}, built:"
LABEL org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${APP_COMMIT}" \
      org.opencontainers.image.source="https://github.com/CodingSha/sub2api"
