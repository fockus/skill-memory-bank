# Disposable agent container for the skill-benchmark pilot (tools/skill_benchmark/README.md § Pilot).
# Holds Pi (pinned), python and git, the runner, the ported task roster and the skill at two refs.
# Built by pilot.sh from a staging context. At run time only /out is mounted and no host variable
# is passed in; no credential ever enters it. The agent phase runs on an internal network whose
# only peer is the relay to the host model proxy. Task code is graded elsewhere (pilot/grade.py).
FROM node:22-bookworm-slim

ARG PI_VERSION=1.10.0
ARG BASELINE_REF=unknown

RUN apt-get update \
 && apt-get install -y --no-install-recommends bash ca-certificates git jq python3 \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g "@earendil-works/pi-coding-agent@${PI_VERSION}" \
 && npm cache clean --force

# The skill as a two-commit repo: tag `baseline` (BASELINE_REF) and tag `head` (the working tree
# pilot.sh snapshotted), so run.py can `git archive <tag>` per arm.
COPY skill-baseline.tar skill-head.tar /tmp/
# /out is a host mount owned by another uid: git (run.py and the agent, whatever HOME) must accept it.
RUN set -e; git config --system --add safe.directory '*'; \
    git config --global user.name benchmark; git config --global user.email benchmark@localhost; \
    mkdir -p /opt/skill-repo; cd /opt/skill-repo; git init -q; \
    tar -x -f /tmp/skill-baseline.tar; git add -A; git commit -q -m "skill ${BASELINE_REF}"; git tag baseline; \
    git rm -q -r --cached . ; find . -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +; \
    tar -x -f /tmp/skill-head.tar; git add -A; git commit -q --allow-empty -m "skill working tree"; git tag head; \
    rm /tmp/skill-*.tar; chown -R node:node /opt/skill-repo

# Pi resolves the pinned @tintinweb/pi-subagents peers (typebox, pi-ai, pi-tui) from its own install.
ENV NODE_PATH=/usr/local/lib/node_modules/@earendil-works/pi-coding-agent/node_modules:/usr/local/lib/node_modules

COPY run.py agents.py scoring.py mb_team_ext_usage.py tasks.json /opt/bench/
COPY statements/ /opt/bench/statements/
COPY pilot/ /opt/bench/pilot/

USER node
WORKDIR /home/node
ENTRYPOINT ["python3", "/opt/bench/run.py"]
