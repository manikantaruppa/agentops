MCP Servers (Slack + Jira)

This directory contains the Docker Compose setup for the external MCP servers
used by AgentOps. These are the primary tool providers; local tools are the
fallback when MCP is disabled or fails and strict mode is off.

Services
- Slack MCP: https://github.com/korotovsky/slack-mcp-server
- Jira MCP: https://github.com/sooperset/mcp-atlassian

Quick start
1) Copy env templates and fill in real values:
   - `cp backend/mcp_servers/slack.env.example backend/mcp_servers/slack.env`
   - `cp backend/mcp_servers/atlassian.env.example backend/mcp_servers/atlassian.env`
2) Start servers:
   - `docker compose -f backend/mcp_servers/docker-compose.yml up -d`
3) Point the backend to the MCP URLs in `backend/.env`:
   - `MCP_PRIMARY_ENABLED=true`
   - `MCP_PRIMARY_STRICT=true` (disable fallback while debugging)
   - `MCP_SLACK_URL=http://127.0.0.1:13080/sse`
   - `MCP_JIRA_URL=http://127.0.0.1:9000/mcp`

Slack scopes (common requirements)
If the Slack MCP server logs `missing_scope`, update the Slack app scopes and
reinstall it. Typical bot scopes needed for this server are:
- `chat:write`
- `channels:read`
- `groups:read`
- `im:read`
- `users:read`

Notes
- The backend logs whether a call uses MCP primary or the fallback local tools.
- With `MCP_PRIMARY_STRICT=true`, any MCP failure returns an error and the
  fallback is not used.
