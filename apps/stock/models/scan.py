"""Скан-движок ТСД — чистая машина состояний потоков склада (без IO).

Это «мозг» терминала сбора данных: каждый скан штрихкода продвигает
контекст по явным состояниям, а в конце выдаёт список исполненных
строк для одной атомарной проводки (``scan_service.commit`` в полосе).

Потоки (``ScanFlow``):

* ``receive`` — приёмка: товар → (ячейка) → количество, строки идут в
  приходную накладную;
* ``move`` — внутреннее перемещение: ячейка-источник → товар →
  ячейка-приёмник → количество;
* ``putaway`` — размещение после приёмки: то же, что ``move``, но
  приёмник по умолчанию берётся из подсказки ``placement_service.suggest``;
* ``pick`` — отбор по заказу: ячейка → товар/партия → количество;
* ``pack`` — упаковка: товар → контейнер-тара (короб на паллету);
* ``ship`` — отгрузка: подтверждение уезда собранных строк к партнёру;
* ``container_move`` — перевозка тары целиком: контейнер → приёмник;
* ``count`` — инвентаризация: ячейка → товар → фактическое количество;
* ``inquiry`` — справка «что за штрихкод» без движения запаса.

Разрешение штрихкода (``ScanResolution``) приходит извне — из
``BarcodeService.resolve``/GS1: продукт, фасовка, партия, серия,
ячейка, контейнер. Машина оперирует только распознанными сущностями
и набранными шагами, поэтому тестируется без БД.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from core.utils.time import CalendarDay


class ScanFlow(StrEnum):
    RECEIVE = "receive"
    MOVE = "move"
    PUTAWAY = "putaway"
    PICK = "pick"
    PACK = "pack"
    SHIP = "ship"
    CONTAINER_MOVE = "container_move"
    COUNT = "count"
    INQUIRY = "inquiry"


class ScanStep(StrEnum):
    """Ожидаемый ввод на текущем шаге — «что сканировать дальше»."""

    START = "start"
    LOCATION = "location"
    PRODUCT = "product"
    QUANTITY = "quantity"
    DEST = "dest"
    CONTAINER = "container"
    REVIEW = "review"
    DONE = "done"


class ScanEntityKind(StrEnum):
    """Какая сущность распознана в штрихкоде."""

    PRODUCT = "product"
    PACKAGING = "packaging"
    LOT = "lot"
    LOCATION = "location"
    CONTAINER = "container"
    DOCUMENT = "document"
    """Накладная/ордер — скан документа открывает его исполнение."""
    RESOURCE = "resource"
    """Техника/терминал — скан привязывает ресурс к оператору."""
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ScanResolution:
    """Результат распознавания одного штрихкода.

    ``entity_id`` — id сущности (product/location/...), ``entity_kind`` —
    её тип; GS1-поля (`lot_id`, `quantity`, `packaging_id`) подмешиваются,
    когда штрихкод нёс их в себе (SSCC-паллета, GTIN+партия+вес).
    """

    entity_kind: ScanEntityKind
    entity_id: str | None = None
    barcode: str = ""
    product_id: str | None = None
    lot_id: str | None = None
    serial: str | None = None
    quantity: Decimal | None = None
    packaging_id: str | None = None
    packaging_qty: Decimal | None = None
    lot_name: str | None = None
    """GS1 (10) — имя партии, когда код нёс её, но партия ещё не создана."""
    expiration_date: CalendarDay | None = None
    """GS1 (17) — срок годности из этикетки."""


@dataclass(frozen=True)
class ScanLineDraft:
    """Набранная оператором строка исполнения — будущая move_line-правка.

    ``quantity`` — фактическое количество, подтверждённое сканом.
    """

    location_id: str | None
    location_dest_id: str | None
    product_id: str
    quantity: Decimal
    lot_id: str | None = None
    serial: str | None = None
    container_id: str | None = None
    packaging_id: str | None = None
    owner_entity_id: str | None = None
    lot_name: str | None = None
    """Имя партии для заведения на приёмке, когда ``lot_id`` ещё нет."""
    expiration_date: CalendarDay | None = None
    """Срок годности новой партии (manual/GS1-ввод)."""


class ScanError(StrEnum):
    """Стабильные коды отказа машины — мапятся в `platform:errors`."""

    UNEXPECTED_STEP = "scan_unexpected_step"
    ENTITY_MISMATCH = "scan_entity_mismatch"
    LOCATION_REQUIRED = "scan_location_required"
    LOCATION_INVALID = "scan_location_invalid"
    QUANTITY_REQUIRED = "scan_quantity_required"
    NOTHING_TO_COMMIT = "scan_nothing_to_commit"
    NOT_FOUND = "scan_barcode_not_found"


@dataclass(frozen=True)
class ScanStepResult:
    """Исход одного шага машины: новый контекст или отказ."""

    context: ScanContext
    error: ScanError | None = None
    hint: str = ""


@dataclass(frozen=True)
class ScanContext:
    """Состояние скан-сессии оператора — иммутабельно.

    Поля — «заполненные слоты» текущего потока: источник, товар,
    приёмник, количество, тара. ``lines`` — уже набранные строки
    исполнения (многостроковые потоки: приняли паллету из трёх SKU).
    ``step`` — что машина ждёт следующим сканом.
    """

    flow: ScanFlow
    step: ScanStep = ScanStep.START
    source_id: str | None = None
    product_id: str | None = None
    lot_id: str | None = None
    serial: str | None = None
    quantity: Decimal | None = None
    packaging_id: str | None = None
    dest_id: str | None = None
    container_id: str | None = None
    lines: tuple[ScanLineDraft, ...] = ()
    owner_entity_id: str | None = None
    lot_name: str | None = None
    """Введённое имя партии — заводится на коммите по политике типа операции."""
    expiration_date: CalendarDay | None = None


# --- машина состояний --------------------------------------------------------

_FLOW_SEQUENCE: dict[ScanFlow, tuple[ScanStep, ...]] = {
    ScanFlow.RECEIVE: (
        ScanStep.PRODUCT, ScanStep.DEST, ScanStep.QUANTITY, ScanStep.REVIEW,
    ),
    ScanFlow.MOVE: (
        ScanStep.LOCATION, ScanStep.PRODUCT, ScanStep.DEST,
        ScanStep.QUANTITY, ScanStep.REVIEW,
    ),
    ScanFlow.PUTAWAY: (
        ScanStep.PRODUCT, ScanStep.LOCATION, ScanStep.DEST,
        ScanStep.QUANTITY, ScanStep.REVIEW,
    ),
    ScanFlow.PICK: (
        ScanStep.LOCATION, ScanStep.PRODUCT, ScanStep.QUANTITY,
        ScanStep.REVIEW,
    ),
    ScanFlow.PACK: (
        ScanStep.PRODUCT, ScanStep.CONTAINER, ScanStep.QUANTITY,
        ScanStep.REVIEW,
    ),
    ScanFlow.SHIP: (
        ScanStep.LOCATION, ScanStep.REVIEW,
    ),
    ScanFlow.CONTAINER_MOVE: (
        ScanStep.CONTAINER, ScanStep.DEST, ScanStep.REVIEW,
    ),
    ScanFlow.COUNT: (
        ScanStep.LOCATION, ScanStep.PRODUCT, ScanStep.QUANTITY,
        ScanStep.REVIEW,
    ),
    ScanFlow.INQUIRY: (ScanStep.DONE,),
}

_STEP_ENTITIES: dict[ScanStep, frozenset[ScanEntityKind]] = {
    ScanStep.LOCATION: frozenset(
        {ScanEntityKind.LOCATION, ScanEntityKind.CONTAINER}
    ),
    ScanStep.PRODUCT: frozenset(
        {ScanEntityKind.PRODUCT, ScanEntityKind.PACKAGING,
         ScanEntityKind.LOT}
    ),
    ScanStep.DEST: frozenset(
        {ScanEntityKind.LOCATION, ScanEntityKind.CONTAINER}
    ),
    ScanStep.CONTAINER: frozenset({ScanEntityKind.CONTAINER}),
}
"""Какие типы сущностей принимает каждый шаг ввода."""

_SKIP_SLOT: dict[ScanStep, str] = {
    ScanStep.PRODUCT: "product_id",
    ScanStep.QUANTITY: "quantity",
}
"""Слоты строки исполнения, пропускаемые при заполнении.

Только слоты, которые ``_emit_line`` сбрасывает: их значение всегда
свежее — приехало со сканом этой строки (GS1/фасовка/серийник) или
из действия карточки сущности. Ячейки (LOCATION/DEST/CONTAINER)
между строками удерживаются и всегда подтверждаются явным сканом —
перескан той же ячейки повторяет направление, скан другой меняет
его; молчаливый пропуск заморозил бы направление навсегда.
"""


def _advance(step: ScanStep, seq: tuple[ScanStep, ...]) -> ScanStep:
    """Следующий ожидаемый шаг в последовательности потока."""
    if step == ScanStep.START:
        return seq[0]
    try:
        idx = seq.index(step)
    except ValueError:
        return step
    return seq[min(idx + 1, len(seq) - 1)]


def _skip_filled(ctx: ScanContext, seq: tuple[ScanStep, ...]) -> ScanContext:
    """Шаг, чей слот строки уже заполнен, считается пройденным.

    Слот заполняется до визита шага, когда значение приехало раньше
    самого шага: количество — с GS1/фасовкой/серийником, товар —
    из действия карточки сущности. Ждать второй подачи того же
    значения — лишний жест оператора.
    """
    step = ctx.step
    while True:
        slot = _SKIP_SLOT.get(step)
        nxt = _advance(step, seq)
        if slot is None or getattr(ctx, slot) is None or nxt == step:
            break
        step = nxt
    return replace(ctx, step=step) if step != ctx.step else ctx


def _apply_resolution(
    ctx: ScanContext, res: ScanResolution
) -> ScanContext:
    """Положить распознанную сущность в слот текущего шага."""
    match ctx.step:
        case ScanStep.LOCATION:
            return replace(ctx, source_id=res.entity_id)
        case ScanStep.PRODUCT:
            # Партия/серия из GS1 доезжают вместе с товаром; скан
            # партии отдельным кодом тоже наполняет слоты.
            product_id = res.product_id or (
                res.entity_id
                if res.entity_kind == ScanEntityKind.PRODUCT
                else ctx.product_id
            )
            lot_id = res.lot_id or (
                res.entity_id
                if res.entity_kind == ScanEntityKind.LOT
                else None
            )
            serial = res.serial
            # В пересчёте количество с этикетки не подставляем: GS1 (37)
            # — то, что написали на коробе, а не то, что оператор
            # физически насчитал. Исключение — серийник: его скан и
            # есть физический факт «одна штука».
            label_qty = (
                res.quantity
                if res.quantity is not None
                else res.packaging_qty
            )
            return replace(
                ctx,
                product_id=product_id,
                lot_id=lot_id or ctx.lot_id,
                serial=serial or ctx.serial,
                lot_name=res.lot_name or ctx.lot_name,
                expiration_date=res.expiration_date or ctx.expiration_date,
                quantity=(
                    ctx.quantity
                    if ctx.flow == ScanFlow.COUNT and serial is None
                    else (
                        label_qty
                        if label_qty is not None
                        else ctx.quantity
                    )
                ),
                packaging_id=res.packaging_id or ctx.packaging_id,
            )
        case ScanStep.DEST:
            return replace(ctx, dest_id=res.entity_id)
        case ScanStep.CONTAINER:
            return replace(ctx, container_id=res.entity_id)
        case _:
            return ctx


def _emit_line(ctx: ScanContext) -> ScanContext:
    """Снять набранные слоты в строку исполнения и очистить их.

    Многостроковые потоки: после ``REVIEW`` оператор может сканировать
    следующий товар — слоты продукта/количества сбрасываются, источник,
    приёмник и тара остаются: их шаги подтверждаются повторным сканом
    (переборка внутри одной зоны не переспрашивает ячейки), а удержанное
    значение показывает оператору текущее направление.
    """
    # Контейнер — это локация: для pack приёмником строки становится
    # сама тара (товар уезжает «внутрь короба»). Поле container_id в
    # строке не заполняем — на коммите оно означает «перевезти тару
    # целиком», а не «упаковать в неё».
    dest = ctx.dest_id
    if ctx.flow == ScanFlow.PACK and ctx.container_id is not None:
        dest = ctx.container_id
    # _validate_ready выше гарантирует заполненные слоты для всех
    # потоков, которые снимают строку: пустых значений здесь не бывает.
    assert ctx.product_id is not None and ctx.quantity is not None
    line = ScanLineDraft(
        location_id=ctx.source_id,
        location_dest_id=dest,
        product_id=ctx.product_id,
        quantity=ctx.quantity,
        lot_id=ctx.lot_id,
        serial=ctx.serial,
        container_id=None,
        packaging_id=ctx.packaging_id,
        owner_entity_id=ctx.owner_entity_id,
        lot_name=ctx.lot_name,
        expiration_date=ctx.expiration_date,
    )
    return replace(
        ctx,
        lines=(*ctx.lines, line),
        product_id=None,
        lot_id=None,
        serial=None,
        quantity=None,
        packaging_id=None,
        lot_name=None,
        expiration_date=None,
        step=ScanStep.REVIEW,
    )


def _validate_ready(ctx: ScanContext) -> ScanError | None:
    """Проверка «строку можно снять в исполнение» на шаге REVIEW."""
    match ctx.flow:
        case ScanFlow.RECEIVE | ScanFlow.MOVE | ScanFlow.PUTAWAY | ScanFlow.PICK:
            if ctx.product_id is None:
                return ScanError.ENTITY_MISMATCH
            if ctx.dest_id is None and ctx.flow != ScanFlow.PICK:
                return ScanError.LOCATION_REQUIRED
        case ScanFlow.PACK:
            if ctx.product_id is None or ctx.container_id is None:
                return ScanError.ENTITY_MISMATCH
        case ScanFlow.CONTAINER_MOVE:
            if ctx.container_id is None or ctx.dest_id is None:
                return ScanError.LOCATION_REQUIRED
        case ScanFlow.COUNT:
            if ctx.source_id is None or ctx.product_id is None:
                return ScanError.ENTITY_MISMATCH
        case _:
            return None
    if ctx.flow in {
        ScanFlow.RECEIVE, ScanFlow.MOVE, ScanFlow.PUTAWAY,
        ScanFlow.PICK, ScanFlow.PACK, ScanFlow.COUNT,
    }:
        # «Посчитал — пусто» для пересчёта это валидный физический
        # ответ: нулевой факт и есть найденная недостача. Движению
        # ноль бессмысленен — отклоняем.
        zero_ok = ctx.flow == ScanFlow.COUNT
        if ctx.quantity is None or (
            ctx.quantity < 0 if zero_ok else ctx.quantity <= 0
        ):
            return ScanError.QUANTITY_REQUIRED
    return None


def scan_step(ctx: ScanContext, res: ScanResolution) -> ScanStepResult:
    """Один скан: распознанное значение → новый контекст.

    Чистая функция: не трогает БД и не проводит запас — только
    двигает машину. Неожиданный тип сущности для текущего шага
    возвращает ``ScanError.UNEXPECTED_STEP``/``ENTITY_MISMATCH``,
    контекст при этом не меняется (оператор может пересканировать).
    """
    if res.entity_kind == ScanEntityKind.UNKNOWN:
        return ScanStepResult(ctx, ScanError.NOT_FOUND, res.barcode)
    seq = _FLOW_SEQUENCE[ctx.flow]
    if ctx.flow == ScanFlow.INQUIRY:
        # Справочный поток: любой распознанный код — ответ без записи.
        return ScanStepResult(replace(ctx, step=ScanStep.DONE))
    if ctx.step == ScanStep.DONE:
        return ScanStepResult(ctx, ScanError.UNEXPECTED_STEP, "flow_done")
    if ctx.step == ScanStep.START:
        ctx = replace(ctx, step=seq[0])
    if ctx.step == ScanStep.REVIEW:
        # В review принимаем скан следующего товара (новая строка)
        # либо явный commit снаружи (не через scan_step). Потоки без
        # шага PRODUCT (ship, container_move) товар в review не ждут —
        # иначе машина ушла бы в шаг, из которого нет выхода.
        if (
            ScanStep.PRODUCT in seq
            and seq[0] == ScanStep.LOCATION
            and res.entity_kind in _STEP_ENTITIES[ScanStep.LOCATION]
        ):
            # Обход многоячеечного задания: оператор дошёл до
            # следующей ячейки и сканирует её до commit — сессия
            # переоткрывает источник и ждёт товар той ячейки,
            # направление (dest) удерживается как подтверждённое.
            ctx2 = _apply_resolution(
                replace(ctx, step=ScanStep.LOCATION), res
            )
            return ScanStepResult(
                _skip_filled(
                    replace(ctx2, step=_advance(ScanStep.LOCATION, seq)),
                    seq,
                )
            )
        if (
            ScanStep.PRODUCT in seq
            and res.entity_kind in _STEP_ENTITIES[ScanStep.PRODUCT]
        ):
            ctx2 = _apply_resolution(
                replace(ctx, step=ScanStep.PRODUCT), res
            )
            ctx2 = _skip_filled(
                replace(ctx2, step=_advance(ScanStep.PRODUCT, seq)), seq
            )
            if ctx2.step == ScanStep.REVIEW:
                err = _validate_ready(ctx2)
                if err is not None:
                    return ScanStepResult(ctx2, err)
                ctx2 = _emit_line(ctx2)
            return ScanStepResult(ctx2)
        return ScanStepResult(ctx, ScanError.UNEXPECTED_STEP, "expect_commit")
    allowed = _STEP_ENTITIES.get(ctx.step)
    if allowed is not None and res.entity_kind not in allowed:
        return ScanStepResult(ctx, ScanError.UNEXPECTED_STEP, ctx.step.value)
    if ctx.step == ScanStep.QUANTITY:
        # Количество приходит числом через scan_quantity — скан-шаг
        # в QUANTITY не принимает сущности.
        return ScanStepResult(ctx, ScanError.UNEXPECTED_STEP, "quantity")
    ctx2 = _apply_resolution(ctx, res)
    ctx2 = _skip_filled(replace(ctx2, step=_advance(ctx.step, seq)), seq)
    if ctx2.step == ScanStep.REVIEW:
        err = _validate_ready(ctx2)
        if err is not None:
            return ScanStepResult(ctx2, err)
        # ship коммитит строки документа, container_move — слоты тары:
        # синтетическая строка не нужна ни там, ни там.
        if ctx.flow not in {ScanFlow.SHIP, ScanFlow.CONTAINER_MOVE}:
            ctx2 = _emit_line(ctx2)
    return ScanStepResult(ctx2)


def scan_quantity(ctx: ScanContext, quantity: Decimal) -> ScanStepResult:
    """Числовой ввод количества (клавиатура ТСД или вес с GS1).

    Пересчёт принимает ``0``: «в ячейке пусто» — это и есть находка
    инвентаризации, записываемая в ``inventory_quantity`` как факт.
    """
    if ctx.step == ScanStep.START:
        ctx = replace(ctx, step=_FLOW_SEQUENCE[ctx.flow][0])
    if ctx.step != ScanStep.QUANTITY:
        return ScanStepResult(ctx, ScanError.UNEXPECTED_STEP, ctx.step.value)
    if quantity < 0 or (quantity == 0 and ctx.flow != ScanFlow.COUNT):
        return ScanStepResult(ctx, ScanError.QUANTITY_REQUIRED)
    seq = _FLOW_SEQUENCE[ctx.flow]
    ctx2 = replace(ctx, quantity=quantity, step=_advance(ctx.step, seq))
    if ctx2.step == ScanStep.REVIEW:
        err = _validate_ready(ctx2)
        if err is not None:
            return ScanStepResult(ctx2, err)
        if ctx.flow != ScanFlow.SHIP:
            ctx2 = _emit_line(ctx2)
    return ScanStepResult(ctx2)


def scan_lot(
    ctx: ScanContext,
    *,
    lot_name: str | None,
    serial: str | None,
    expiration_date: CalendarDay | None,
) -> ScanStepResult:
    """Ручной ввод партии/серийника/срока — поля не из штрихкода.

    Допустимо, когда товар уже распознан (слот ``product_id`` занят) и
    партия ещё не задана сканом: на приёмке партии могут не быть
    нанесены на упаковку — оператор переписывает номер и срок с
    бумажной этикетки. Заведение партии — на коммите, по политике
    ``create_lots``/``use_existing_lots`` типа операции.
    """
    if ctx.product_id is None:
        return ScanStepResult(ctx, ScanError.UNEXPECTED_STEP, "product")
    name = lot_name or serial
    if name is None or name.strip() == "":
        return ScanStepResult(ctx, ScanError.ENTITY_MISMATCH, "lot_name")
    return ScanStepResult(
        replace(
            ctx,
            lot_name=name.strip(),
            serial=serial or ctx.serial,
            expiration_date=expiration_date or ctx.expiration_date,
        )
    )


def scan_commit_ready(ctx: ScanContext) -> ScanError | None:
    """Можно ли коммитить набранное в одну атомарную проводку.

    ``ship`` коммитит уже собранные строки документа — своих строк
    у него нет. ``container_move`` держит тарe/приёмник в слотах —
    строка строится на коммите. Остальные потоки требуют хотя бы
    одну набранную строку исполнения.
    """
    if ctx.flow == ScanFlow.SHIP:
        return None
    if ctx.flow == ScanFlow.CONTAINER_MOVE:
        if ctx.container_id is None or ctx.dest_id is None:
            return ScanError.NOTHING_TO_COMMIT
        return None
    if not ctx.lines:
        return ScanError.NOTHING_TO_COMMIT
    return None
