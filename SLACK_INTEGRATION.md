# Slack Integration Guide

This document describes how Slack is integrated with Agentops, how to set it up, and how to troubleshoot it.

## 1) Required Slack app configuration

Start at:
- https://api.slack.com/apps

### Event Subscriptions
- Enable Events.
- Request URL: `https://<public-domain>/slack/events`
- Bot events:
  - `app_mention`
  - `message.channels`
  - `message.im`

### Interactivity & Shortcuts
- Enable Interactivity.
- Request URL: `https://<public-domain>/slack/actions`

### OAuth Scopes (Bot Token Scopes)
- `app_mentions:read`
- `channels:history`
- `channels:read`
- `chat:write`
- `im:history`

After changing scopes or event subscriptions:
- Click Save Changes.
- Reinstall the app to the workspace.

## 2) Local development with ngrok

If running locally, expose the backend with ngrok and use the HTTPS URL in Slack.

Example:
```
ngrok http 8000
```

Then set Slack URLs:
- Events: `https://<ngrok-subdomain>.ngrok-free.dev/slack/events`
- Actions: `https://<ngrok-subdomain>.ngrok-free.dev/slack/actions`

## 3) Environment variables

Set these in `backend/.env`:
```
SLACK_BOT_TOKEN=xoxb-...
SLACK_SIGNING_SECRET=...
SLACK_ROLE_MAP={"U123":"admin","U456":"manager"}
```

Notes:
- `SLACK_ROLE_MAP` defaults to `viewer` for users not listed.
- Managers can approve Jira writes; viewers cannot.
- High-risk actions (PII detected) require `admin`.

## 4) Backend endpoints

- `POST /slack/events` receives event callbacks.
- `POST /slack/actions` receives interactive button actions.
- `GET /health/slack` verifies token via `auth.test`.

## 5) Approval flow (HITL)

1. User sends a request in Slack.
2. Governance requires approval for Jira writes.
3. Bot posts an approval card with Approve/Reject buttons.
4. Clicking Approve updates the card and resumes the run.
5. Bot posts completion message with Jira link or failure reason.

## 6) Signature verification

All Slack requests are verified using:
- `X-Slack-Request-Timestamp`
- `X-Slack-Signature`

If the signature is invalid or too old, requests are rejected with 401.
Make sure `SLACK_SIGNING_SECRET` is set.

## 7) Troubleshooting

### No events arriving
- Confirm Request URL is correct.
- Check Slack "Event Subscriptions" delivery logs.
- Ensure ngrok is running and pointing to port 8000.
- Reinstall Slack app after changes.

### Approval buttons do nothing
- Confirm Interactivity URL is set to `/slack/actions`.
- Check backend logs for `/slack/actions` requests.
- Verify `SLACK_SIGNING_SECRET` is correct.

### Bot replies but no Jira link
- Jira may be down or credentials invalid.
- Check backend logs for "Jira create issue failed".

## 8) How to find your Slack user ID

- Slack profile -> "Copy member ID"
- Or check backend logs: `"user": "UXXXX"`
