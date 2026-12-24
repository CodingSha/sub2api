# 仅叠加续跑分流，继承已经核实的生产依赖，不引入候选评审编排。
FROM sha256:72eef184399084dde1149675a8ab59ba38a59f72f065a0106fddc3ab0385946e
ARG SOURCE_COMMIT
LABEL org.opencontainers.image.revision="${SOURCE_COMMIT}"
LABEL com.apsat.zhiyongli.release="v116"
LABEL com.apsat.zhiyongli.release-scope="stable-production-resume"
COPY --chown=1000:1000 tools/zhiyongli/rebuild/production_runner.py tools/zhiyongli/rebuild/quality_agent_resume_contract.cjs /app/tools/zhiyongli/rebuild/
