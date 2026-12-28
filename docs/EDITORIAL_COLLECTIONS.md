**Бомбические (03.12.2026):** самостоятельный bomb/long не поглощать накопителем; для готового ведущего допустим promote_linked_primary с decision=bomb (приоритет меняется, группа сохраняется). Для свободного неведущего collecting допустим collection_release_member с decision=bomb после явного утверждения. Не менять защищённого ведущего collecting.

# ХПИИ — тематические накопители и редакционные серии

## Зачем

Сортировщик сохраняет содержательные события, которым недостаточно материала или самостоятельной ценности для отдельной статьи, и объединяет их в тематические накопители: обычные релизы моделей, инструменты, научные исследования, сделки, внедрения, пользовательские эксперименты и другие темы. Применяется [политика отбора и серий](EDITORIAL_SELECTION_POLICY.md). Когда вместе они складываются в **самостоятельный интересный материал**,
главред открывает подборку редактору. Число участников не задано: 3–6 —
обычный ориентир, не квота и не повод добавлять слабую историю.

**Крупный, эффектный, проверенный самостоятельный сюжет** рекомендуется в обычный
`hot` / `full`, даже если рядом есть похожий накопитель. Мелкий и
неинтересный даже для подборки — кандидат на отклонение. Нельзя автоматически переводить все события в подборки. Hot требует обоснованной срочности и утверждения главреда. Обычный релиз сначала оценивается для обзора; сильный самостоятельный релиз не задерживается.

## Повторяемые серии

Использовать те же группы и заявки, без новой схемы данных. Оперативные накопители (релизы, сделки, обновления) — ориентир 1–3 дня; долгосрочные (эксперименты, исследования, инструменты) — по содержанию. В note фиксировать тему, актуальность, общий вопрос, фактические ограничения и условие готовности. Не вводить автоматическое истечение или обязательный ежедневный выпуск. Каждый выпуск — отдельный уникальный group; опубликованные и занятые группы не переоткрывать. Имя серии и индивидуальный заголовок — редакционные ориентиры, не новые рубрики или поля. На каждом разборе предлагать готовые выпуски, а для утративших ценность — штатную альтернативу/отклонение с отдельным одобрением. Не разбирать существующий накопитель в обход защищённого контракта; если нужная операция не поддерживается, передать техштабу.

## Текущие данные и блокировка

- `data/site_news_pool.json` сохраняет старые неизменяемые `sequence/pool_id`
  и `queued/in_review/approved/rejected`. Новый статус здесь **не вводится**.
- `data/editorial_collections.json` — отдельный реестр тем, этапов и членов.
  Содержит `collecting` и `ready_for_editor`, пояснение и точные пары
  `sequence/pool_id`.
- `data/editorial_routing.json` обеспечивает **реальную техническую блокировку**.
  Для `collecting`: ведущий `defer/hold`, остальные `linked_secondary/hold`.
  Для `ready_for_editor`: ведущий `linked_primary/long`, остальные по-прежнему
  `linked_secondary/hold`. Автономный редактор не забирает связанные группы.
- `scripts/editorial_collections.py --check` проверяет, что обе структуры
  полностью совпадают и не ссылаются на изменённые ID или уже занятую
  новость внутри `collecting`.

Никакой ведущий материал из `collecting` не должен попадать ни в ручной,
ни в автономный, ни в короткий редактор до явного решения главреда.
**Набранная четвёрка сама по себе не означает готовность.**

## Обязательная ежедневная работа сортировщика

1. Прочитать все `queued`, действующую маршрутизацию и накопители, сверить
   архив сайта, опубликованные и ожидающие материалы и «Новости коротко».
2. Оценить каждое подходящее событие: самостоятельная яркая/значимая история (полная), содержательный элемент обзора (накопитель), самостоятельная краткая новость (short) или пустяк (отклонение).
3. Предложить пополнение существующей **смысловой** темы либо новую группу.
   Не собирать просто «всё про Claude»; подборке нужен общий сюжет и несколько
   отличающихся опытов.
4. Проверить первоисточники, уникальность и полноценность демонстраций.
   Выявить уже опубликованные элементы. Подозрительное демо оставлять с
   явной оговоркой в `note`, не представлять непроверенное достижение как факт.
5. Если группа дозрела по качеству, предложить `ready_for_editor`.
   До явного согласия главреда **не открывать редакторскую очередь**.
6. На следующем разборе возвращаться к `collecting` и свободным `ready_for_editor`,
   не теряя их из-за давности и не плодя параллельные подборки на ту же тему.

Разрешено пополнять накопитель любым числом элементов в пределах 1–30;
для первого кандидата даже одиночный элемент допустим, но редактору его
не открывать как готовую подборку без самостоятельной смысловой ценности.

## Как записывать решения (только после прямого одобрения главреда)

Используется тот же **неизменяемый request + SHA-bound receipt** в
`data/editorial_triage/requests/<unique>.json` и
`data/editorial_triage/receipts/<same>.json`. Штатный
`.github/workflows/hpii-triage-requests.yml` применяет одним коммитом
**реестр, маршруты, пул и квитанцию**. Никаких правок реестров в обход
обработчика, самостоятельной публикации и автоутверждения текста.

### Создать, пополнить, переименовать или открыть накопитель

Один запрос `collection_upsert` передаёт **полный итоговый состав**.
Чтобы пополнить, перечислить прежних участников и новые. Для открытия
заменить `state` на `ready_for_editor`, только после утверждения главредом.

```json
{
  "schema_version": 1,
  "action": "collection_upsert",
  "worker": "hpii-morning-triage",
  "approval": "explicit_chief_editor_chat_command",
  "collection": {
    "group": "ai_local_gadgets_20261125",
    "title": "Небольшие ИИ-эксперименты на слабых устройствах",
    "state": "collecting",
    "primary_sequence": 100,
    "members": [
      {"sequence":100, "pool_id":"n-0123456789abcdef"},
      {"sequence":109, "pool_id":"n-fedcba9876543210"}
    ],
    "note": "Иллюстративные ID: сверить точные исходники и смысловые пересечения."
  }
}
```

Значения в примере **не реальные**. Отбирать ID и номера из свежего
`main/data/site_news_pool.json`. `members` строго по возрастанию `sequence`.
Ведущий номер принадлежит группе и может быть любым из участников.

Готовность означает достаточность материала для статьи, а не заморозку состава.
После явного одобрения главреда `collection_upsert` может пополнять как
`collecting`, так и `ready_for_editor`, пока **все прежние и новые участники
включая ведущего имеют статус `queued`**. Для готовой группы передать полный
итоговый состав, сохранить ведущего, его приоритет и `state: ready_for_editor`.
Ведущий остаётся `linked_primary/long`, новые вторичные — `linked_secondary/hold`.
Если редактор успел захватить ведущего (`in_review`), либо любой участник
закрыт или занят, заявка отклоняется целиком. При конфликте записи в main
штатный обработчик перечитывает актуальный пул и маршруты перед повтором;
пополнение и захват не могут перезаписать друг друга.
Отдельно согласованное изменение состояния без пополнения допускается лишь
для свободных `queued`. Условная готовность без полноценной проверки —
основание остаться в `collecting`.

### Вывести внезапно ставший большим эксперимент из накопителя

После одобрения главредом `collection_release_member` переводит *не ведущий*
сюжет в самостоятельный `full` или `hot`:

```json
{
  "schema_version": 1,
  "action": "collection_release_member",
  "worker": "hpii-morning-triage",
  "approval": "explicit_chief_editor_chat_command",
  "group": "ai_local_gadgets_20261125",
  "member": {"sequence":109, "pool_id":"n-fedcba9876543210"},
  "decision": "hot"
}
```

Вывод ведущего требует отдельного решения с выбором новой ведущей истории;
обработчик намеренно **отказывает**, чтобы не потерять всю группу.

## Безопасность

- Только явное утверждение главреда разрешает новую заявку.
- Нельзя включать уже `in_review/approved/rejected` в новую группу,
  менять их маршруты или тихо исключать существующих членов.
- Нельзя забирать `hot` в накопитель под предлогом будущего выпуска.
- Обычные триаж-заявки не должны менять зарегистрированную группу, нарушая
  этап накопления: обработчик выдаст `rejected`.
- До квитанции `status=applied` и проверки `data/editorial_routing.json`
  не объявлять новую группу накопленной или открытой.
- Группы из прежнего формата `linked_primary/linked_secondary` не считаются
  накопителями, пока они не внесены в отдельный реестр.
- Открытие `ready_for_editor` **не означает** публикацию, утверждение статьи,
  заказ обложки или запуск внеочередного слота.

## Первые две группы (25 ноября)

- `ai_low_compute_retro_hardware_20261125`: №206, 326, 403, 481;
  ведущая №481. Требуется перепроверить старый Pentium и пояснять, что
  IBM PC XT обращается к удалённой Claude.
- `ai_created_worlds_20261125`: №376, 482, 535, 536;
  ведущая №376. Требуется проверить демонстрации №535 и №536.

Обе стартуют в `collecting` без автоматического назначения редактору.

### Chief-approved revision and disbanding (HPII 2.0)

`collection_revise` is a single immutable triage request with a reason:
`expected` contains the complete before-snapshot of each affected managed
group, `replacement` contains the surviving groups, and `standalone` lists
all freed members with their exact sequence, pool ID and decision
(`reject_after_verification`, `defer`, `short`, or `full`). Each affected
member must occur exactly once in the replacement or standalone partition.
A ready group may retain its ready primary; this mechanism cannot open a new
group or change a ready primary. Excluded members go directly to hold, never
through the long/short queues. A separately specified `legacy` group may
detach queued secondaries only when the exact approved leader, article ID
and complete route membership still match. Brief reserves and active
verification are protected. No source records are deleted. Changed
membership, reservations or malformed partitions reject the entire request.

`cancel_auto_approval` is a separate revision-/claim-/blob-bound request for
an explicitly cancelled autonomous draft. The triage worker first records
the canonical rejection on editorial-intake and preserves the exact former
approval in `auto_decision_history`. No existing draft, cover, or article is
deleted. A handoff or eligible cover approval blocks this operation. Only
after the intake commit is confirmed may the main pool transition to
rejected/hold; it is never requeued. The two-ref operation deliberately
fails closed: if main changes after the intake rejection, the rejection
remains effective and the main reservation is rechecked, not forced.
