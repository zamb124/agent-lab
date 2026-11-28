"""Ячейки сырой строки ``execute_raw``: тип проверяется, иначе ошибка."""

from core.types import JsonObject


def sql_int(row: JsonObject, key: str) -> int:
    value = row[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"{key} expected int, got {type(value).__name__}")
    return value


def sql_str(row: JsonObject, key: str) -> str:
    value = row[key]
    if not isinstance(value, str):
        raise RuntimeError(f"{key} expected str, got {type(value).__name__}")
    return value


def sql_count(row: JsonObject, label: str) -> int:
    value = row["c"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"{label} count is not int")
    return value


def insert_values_sql(
    row_count: int,
    column_count: int,
    casts: tuple[str, ...] = (),
) -> str:
    """Плейсхолдеры ``($1,$2),($3,$4)`` для пачки фиксированной ширины."""
    if row_count < 1 or column_count < 1:
        raise ValueError("batch must contain rows and columns")
    if casts and len(casts) != column_count:
        raise ValueError("casts length must match column_count")
    cast_list = casts if casts else tuple("" for _ in range(column_count))
    rows: list[str] = []
    for row_index in range(row_count):
        cells = [
            f"${row_index * column_count + column + 1}{cast_list[column]}"
            for column in range(column_count)
        ]
        rows.append("(" + ",".join(cells) + ")")
    return ",".join(rows)


def counts_by_region(rows: list[JsonObject], label: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        region = row["region"]
        count = row["c"]
        if not isinstance(region, str):
            raise RuntimeError(f"{label} region is not str")
        if isinstance(count, bool) or not isinstance(count, int):
            raise RuntimeError(f"{label} count is not int")
        counts[region] = count
    return counts
