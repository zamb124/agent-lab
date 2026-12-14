"""Общий формат участника индекса подписок на входящие события в Redis."""

def trigger_index_member(*, company_id: str, flow_id: str, trigger_id: str) -> str:
    return f"{company_id}|{flow_id}|{trigger_id}"


def parse_trigger_index_member(member: str) -> tuple[str, str, str] | None:
    parts = member.split("|", 2)
    if len(parts) != 3:
        return None
    company_id, flow_id, trigger_id = parts
    if not company_id or not flow_id or not trigger_id:
        return None
    return company_id, flow_id, trigger_id
