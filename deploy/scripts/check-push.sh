#!/usr/bin/env bash
# Только наличие настроек и версии образов. Не выводить значения ключей.
set -euo pipefail
source "$(dirname "$0")/_common.sh"
$KUBECTL -n "$PLATFORM_NS" get deploy frontend realtime -o custom-columns=SERVICE:.metadata.name,IMAGE:.spec.template.spec.containers[0].image
$KUBECTL -n "$PLATFORM_NS" get secret platform-secrets -o go-template='{{range $name, $value := .data}}{{if $value}}{{$name}}{{"\n"}}{{end}}{{end}}' | grep -E '^(push-|auth-apple-)' || true
$KUBECTL -n "$PLATFORM_NS" exec deployment/realtime -- env VERIFY_PUSH="${VERIFY_PUSH:-0}" python -c '
import os
import asyncio
from core.config import get_settings
from core.push.fcm_credentials import resolve_fcm_credentials
from core.push.apns_credentials import resolve_apns_credentials
config = get_settings()
fcm = resolve_fcm_credentials(config.push)
apns = resolve_apns_credentials(config)
print("Firebase project", fcm.project_id if fcm else "missing")
print("APNs topic", apns.bundle_id if apns else "missing")
print("APNs mode", "sandbox" if config.push.apns_use_sandbox else "production")
if os.environ["VERIFY_PUSH"] == "1":
    from core.push.channels import build_push_channels
    channels = build_push_channels(config)
    assert channels.web_push, "Web Push missing"
    print("Web Push configured")
    async def verify():
        try:
            for name, provider in channels.providers.items():
                if provider.apns_push:
                    assert provider.apns_push._ensure_jwt()
                    print(name, "APNs signing OK")
                if provider.fcm_push:
                    sender = provider.fcm_push
                    token = await sender._ensure_access_token()
                    result = await sender._get_http_client().post(
                        sender._send_url,
                        headers={"Authorization": "Bearer " + token},
                        json={"validate_only": True, "message": {
                            "topic": "linnex-config-check", "data": {"check": "1"}}},
                    )
                    print(name, "FCM validate_only", result.status_code)
                    assert result.status_code == 200
                assert provider.fcm_push and provider.apns_push
        finally:
            await channels.aclose()
    asyncio.run(verify())
'
