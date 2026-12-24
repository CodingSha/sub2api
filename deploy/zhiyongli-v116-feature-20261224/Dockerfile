# 仅覆盖明确白名单；其余源码/运行时继承12月23日已验收的准确生产镜像。
FROM sha256:da52fe12e14daf19dab856a064bb98e9e266142bdd998a0bb96e7562c85b299b
ARG SOURCE_COMMIT
LABEL org.opencontainers.image.revision="${SOURCE_COMMIT}"
LABEL com.apsat.zhiyongli.release="v116"
LABEL com.apsat.zhiyongli.release-scope="feature-production-resume"
COPY --chown=1000:1000 tools/zhiyongli/rebuild/production_runner.py tools/zhiyongli/rebuild/quality_agent_resume_contract.cjs tools/zhiyongli/rebuild/stream_source.py /app/tools/zhiyongli/rebuild/
