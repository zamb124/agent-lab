"""Стартовые страницы компании. Идентичность не зависит от языка и правок текста."""

from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

from core.models.i18n_models import Language


@dataclass(frozen=True)
class StarterPage:
    wiki_page_id: str
    title: str
    markdown: str


def starter_page_id(company_id: str, key: str) -> str:
    return f"wpg_{uuid5(NAMESPACE_URL, f'wiki/{company_id}/{key}').hex[:24]}"


def starter_pages(company_id: str, company_name: str, language: Language) -> tuple[StarterPage, ...]:
    home = starter_page_id(company_id, "home")
    team = starter_page_id(company_id, "team")
    project = starter_page_id(company_id, "project")
    meeting = starter_page_id(company_id, "meeting")
    if language == Language.EN:
        return (
            StarterPage(home, f"Welcome to {company_name}", f"""
Start with a question a new teammate might ask. Write the answer here so the next person can find it.

## Explore the examples

[Your first week](wiki:{team}) — a checklist for a new teammate.

[Project brief · Beacon](wiki:{project}) — a pilot with a measurable goal.

[Meeting notes · Pilot launch](wiki:{meeting}) — a decision, the reasoning and the next step.

> [!INFO] **Make this space yours**
> These are editable examples. Replace the text or move a page to the trash. Type `/` on a blank line to add a block.

## Our team

- We help …
- Our main goal this month is …
- For help, contact …
"""),
            StarterPage(team, "Your first week", f"""
> [!INFO] Example onboarding plan for the fictional Beacon team.

## On day one

- [ ] Introduce yourself in [Sync](/sync). Tell us what you want to learn.
- [ ] Read the [project brief](wiki:{project}) and leave a question in the comments.
- [ ] Find the interview guide in [Documents](/documents) or ask your buddy for a copy.

## By Friday

Join a customer call. Write down one thing that surprised you and share it with the team.

> [!TOGGLE] What should I write?
>
> **Observation** — A customer copied the order number three times.
>
> **Question** — Could the confirmation message include a tracking link?
"""),
            StarterPage(project, "Project brief · Beacon", f"""
> [!INFO] Example project · Help customers track a delivery without calling support.

## How we measure success

| Signal | Today | Target |
| --- | --- | --- |
| Calls per 100 orders | 18 | 10 |
| Lookups under a minute | 60% | 90% |

## Pilot

1. Add a tracking link to the order confirmation.
2. Test with ten customers from one pickup point.
3. After a week, compare the results with the baseline.

**Scope** — Keep the existing checkout. See the [launch decision](wiki:{meeting}).

Assign the work and deadlines in [Worktracker](/worktracker). Keep the reasoning and results here.
"""),
            StarterPage(meeting, "Meeting notes · Pilot launch", f"""
Example meeting · [Beacon project brief](wiki:{project})

> [!SUCCESS] **Decision** — Start with one pickup point on Monday. Expand only after reviewing the first ten orders.

## Why one location?

Two locations use different notification templates. Testing one lets us check the link before changing both.

## Next steps

- **Maya** — Test the message on a phone by Friday.
- **Alex** — Review the first ten orders on Wednesday and share results in [Sync](/sync).

## Open question

What should the customer see if a delivery is delayed? Add a proposal in the comments.
"""),
        )
    return (
        StarterPage(home, f"Добро пожаловать в {company_name}", f"""
Что обычно спрашивают новички в первый день? Запишите ответ здесь, чтобы следующий коллега нашёл его сам.

## Посмотрите примеры

[Первая неделя в команде](wiki:{team}) — чек-лист для нового коллеги.

[Паспорт проекта «Маяк»](wiki:{project}) — план пилота с измеримой целью.

[Итоги встречи по запуску](wiki:{meeting}) — решение, его причины и следующие шаги.

> [!INFO] **Настройте Wiki под себя**
> Примеры можно редактировать или отправить в корзину. Чтобы добавить блок, наберите `/` в пустой строке.

## О нашей команде

- Мы помогаем …
- Главная цель на этот месяц …
- За помощью можно обратиться к …
"""),
        StarterPage(team, "Первая неделя в команде", f"""
> [!INFO] Пример плана адаптации в вымышленной команде «Маяк».

## В первый день

- [ ] Представьтесь в [Sync](/sync). Расскажите, чему хотите научиться.
- [ ] Прочитайте [паспорт проекта](wiki:{project}) и оставьте вопрос в комментариях.
- [ ] Найдите памятку для интервью в [Документах](/documents) или попросите её у наставника.

## До пятницы

Побывайте на звонке с клиентом. Запишите, что вас удивило, и поделитесь наблюдением с командой.

> [!TOGGLE] Как оформить наблюдение?
>
> **Факт** — Клиент трижды скопировал номер заказа.
>
> **Вопрос** — Можно ли добавить ссылку для отслеживания прямо в подтверждение заказа?
"""),
        StarterPage(project, "Паспорт проекта «Маяк»", f"""
> [!INFO] Пример проекта · Поможем клиентам узнать, где заказ, без звонка в поддержку.

## Как измерим успех

| Показатель | Сейчас | Цель |
| --- | --- | --- |
| Звонки на 100 заказов | 18 | 10 |
| Статус найден за минуту | 60% | 90% |

## План пилота

1. Добавить ссылку для отслеживания в подтверждение заказа.
2. Проверить её с десятью клиентами одного пункта выдачи.
3. Через неделю сравнить результаты с исходными показателями.

**Границы проекта** — Оформление заказа оставляем как есть. Подробности в [итогах встречи](wiki:{meeting}).

Назначьте исполнителей и сроки в [Трекере задач](/worktracker). Здесь сохраните обоснование и результаты.
"""),
        StarterPage(meeting, "Итоги встречи по запуску", f"""
Пример встречи · [Паспорт проекта «Маяк»](wiki:{project})

> [!SUCCESS] **Решение** — В понедельник запускаем пилот в одном пункте выдачи. Расширяем его после разбора первых десяти заказов.

## Почему один пункт?

У двух пунктов разные шаблоны уведомлений. Проверим ссылку на одном шаблоне, прежде чем менять оба.

## Следующие шаги

- **Маша** — До пятницы проверить сообщение на телефоне.
- **Саша** — В среду разобрать первые десять заказов и поделиться результатами в [Sync](/sync).

## Открытый вопрос

Что увидит клиент при задержке доставки? Предложите формулировку в комментариях.
"""),
    )
