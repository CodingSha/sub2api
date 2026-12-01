# 使用当前源码、嵌入新版前端后交叉编译的Linux/amd64二进制。
ARG APP_BASE=sub2api:process-20261129-v2
FROM ${APP_BASE}
COPY --chmod=755 sub2api /app/sub2api
