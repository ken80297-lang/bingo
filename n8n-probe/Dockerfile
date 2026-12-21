FROM n8nio/n8n:latest
ENV N8N_DIAGNOSTICS_ENABLED=false N8N_VERSION_NOTIFICATIONS_ENABLED=false N8N_TEMPLATES_ENABLED=false N8N_PERSONALIZATION_ENABLED=false N8N_LOG_LEVEL=warn
COPY --chown=node:node Bingo-API.json probe.cjs /opt/probe/
USER node
ENTRYPOINT ["node","/opt/probe/probe.cjs"]
