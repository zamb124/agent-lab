#!/usr/bin/env bash
# Для оператора кластера. Проверка и выпуск виджета System с внешней кнопкой.
# Без --apply проверяет права и дубликаты. PRIVATE_DIR должен иметь режим 0700.
# Ключ agents:read действует в компании, хранить только на доверенном сервере.
# bash deploy/scripts/provision-system-embed.sh USER_ID FLOW_ID DOMAIN TITLE [--apply PRIVATE_DIR]
# shellcheck source=deploy/scripts/_common.sh
source "$(dirname "$0")/_common.sh"
set -euo pipefail
set +x
umask 077
if [[ $# != 4 && ( $# != 6 || ${5:-} != --apply ) ]]; then
  log_error "Нужны USER_ID FLOW_ID DOMAIN TITLE [--apply PRIVATE_DIR]"
  exit 2
fi
mode=${5:-check}
output=${6:-}
if [[ $mode == --apply ]]; then
  [[ -d $output && ! -L $output && -O $output ]] || exit 2
  python3 -c 'import os, sys; sys.exit(bool(os.stat(sys.argv[1]).st_mode & 0o077))' "$output"
  if [[ -e "$output/Issuer-Token.txt" || -e "$output/Embed-ID.txt" ]]; then
    log_skip "Файл уже существует. Повторный выпуск отключён"
    exit 0
  fi
fi
frontend_available() {
  kubectl -n "$PLATFORM_NS" wait deploy/frontend --for=condition=available --timeout=10s
}
check_step "frontend доступен" frontend_available
result=$(mktemp "${output:-${TMPDIR:-/tmp}}/.embed-result.XXXXXX")
trap 'if ! grep -q "^CREATED " "$result"; then rm -f "$result"; fi' EXIT
kubectl -n "$PLATFORM_NS" exec -i deployment/frontend -c frontend -- python - "$1" "$2" "$3" "$4" "$mode" >"$result" <<'PY'
import asyncio
import re
import sys
import uuid

from oxyde import atomic

from apps.flows.src.models.flow_config import FlowConfig
from apps.frontend.config import get_frontend_settings
from apps.frontend.di import FrontendDi
from apps.frontend.models import ApiKeyCreate
from apps.frontend.realtime.company_operations import op_api_keys_create
from apps.frontend.realtime.embed_operations import CreateEmbedConfigRequest, op_embed_configs_create
from core.authz.models import AuthzObject
from core.context import reset_context, set_context
from core.di import ProcessIdentity, open_di
from core.di.platform_tokens import bind_membership_revocation_registry, bind_token_services
from core.identity.system_bootstrap import build_system_admin_job_context
from core.models.api_key import ApiKeyRecord
from core.models.embed_models import EmbedConfig
from core.models.identity_models import Company
from core.request_scope import require_company_admin, require_company_viewer

actor, flow_id, domain, title, mode = sys.argv[1:]
if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}", domain):
    raise ValueError("Expected DNS name")
origins = [f"https://{domain}", f"https://www.{domain}"]
key_name = f"{domain} — Flow UI Issuer"

async def provision(di, user):
    if not di.authz_service.enabled or user.user_id != actor or user.status != "active":
        raise RuntimeError("Verify System administrator and OpenFGA")
    scope = await require_company_admin(di.authz_service)
    await require_company_viewer(di.authz_service)
    await di.authz_service.require_can_edit(
        AuthzObject.flow(flow_id, company_id=scope.company_id), user_id=user.user_id
    )
    flow = await FlowConfig.current_for_flow(flow_id)
    if scope.company_id != "system" or flow is None or flow.name != title:
        raise RuntimeError("Company or flow mismatch")
    payload = CreateEmbedConfigRequest(
        name=f"{domain} — {title}", flow_id=flow_id, allowed_origins=origins,
        assistant_title=title, theme="auto", show_launcher=False,
    )
    async with atomic(using="shared"):
        company = await Company.objects.filter(company_id=scope.company_id).for_update().get()
        if company.status != "active":
            raise RuntimeError("Inactive company")
        rows = await EmbedConfig.list_unordered_window_for_company(scope.company_id, limit=1001, offset=0)
        if len(rows) > 1000:
            raise RuntimeError("Check existing widgets manually")
        widgets = [w for w in rows if w.name == payload.name or set(origins).intersection(w.allowed_origins)]
        keys = await ApiKeyRecord.objects.filter(company_id=scope.company_id, name=key_name, revoked=False).all()
        if keys or widgets:
            print("EXISTS", len(widgets), len(keys))
            return
        if mode != "--apply":
            print("READY", scope.company_id, flow_id, domain)
            return
        config = await op_embed_configs_create(payload, user=user, di=di)
        key = await op_api_keys_create(ApiKeyCreate(name=key_name, scopes=["agents:read"]), user=user, di=di)
        if not key.secret or not key.secret.startswith("hum_"):
            raise RuntimeError("Missing issuer secret")
    print("CREATED", config.embed_id, key.secret, flush=True)

async def main():
    async with open_di(
        FrontendDi,
        settings=get_frontend_settings(),
        identity=ProcessIdentity(service_name="frontend", files_route_segment="frontend"),
        database="shared_url",
        lifecycle=(bind_token_services, bind_membership_revocation_registry),
    ) as di:
        run = f"embed-provision:{uuid.uuid4().hex}"
        context = await build_system_admin_job_context(trace_id=run, session_id=run)
        token = set_context(context)
        try:
            await provision(di, context.user)
        finally:
            reset_context(token)

asyncio.run(main())
PY
ready_to_provision() {
  grep -q '^READY system ' "$result"
}
valid_result() {
  grep -Eq '^CREATED embed_[0-9a-f]{16} hum_[A-Za-z0-9_-]+$' "$result"
}
if grep -q '^EXISTS ' "$result"; then
  log_skip "Виджет или ключ уже существует. Повторный выпуск отключён"
elif [[ $mode == check ]]; then
  check_step "Проверка прав и привязки Flow" ready_to_provision
else
  check_step "Получены ID и ключ" valid_result
  set -C
  awk '/^CREATED / {print $3}' "$result" >"$output/Issuer-Token.txt"
  awk '/^CREATED / {print $2}' "$result" >"$output/Embed-ID.txt"
  trap - EXIT
  rm -f "$result"
  log_ok "Создан $(cat "$output/Embed-ID.txt"). Ключ записан в закрытый каталог"
fi
