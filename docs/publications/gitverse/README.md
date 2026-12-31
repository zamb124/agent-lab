# GitVerse

- Волна: 1
- Статус: история загружена, удалённые ветки main совпадали 2026-12-31 в 17:44 UTC
- Куда: https://gitverse.ru/zambas/agent-lab
- Дата первой отправки: в журнале не указана
- Номер заявления: к репозиторию не относится
- Публичная заявка MCP: [GitVerse Marketplace №36](../mcp/README.md#gitverse-neuraldeep-и-docker)

31 декабря повторный запрос `git ls-remote` для GitVerse и GitHub вернул на обеих ветках main `660494cc4`.

Закрытый репозиторий платформы. 28 декабря в 13:15 UTC на GitVerse и GitHub ветки `main` указывали на `3b3c94a3b`. Локальная `12bb485aa` на тот момент была на три коммита впереди. Это проверка совпадения удалённых веток. Подтверждение сборки в CI и справка провайдера остаются отдельными шагами.

Тексты и реквизиты — `docs/publications/kit/texts.md`. Логотип — `docs/publications/kit/logo.svg`.

## Шаги

1. [x] Организация создана: https://gitverse.ru/linnex. Договор об отчуждении права обществу ещё не подписан, поэтому это ещё не канон для реестра.
2. [x] SSH-ключ `~/.ssh/id_ed25519.pub` принят, вход `git@gitverse.ru` отвечает как `zambas`.
3. [x] Репозиторий https://gitverse.ru/zambas/agent-lab. В него отправлены ветки и теги с GitHub. У `origin` два push URL: GitHub и GitVerse. `git push` с этой машины пишет в оба.
4. [ ] Сборка релиза, которую укажем в заявлении, идёт в CI GitVerse, не в GitHub Actions. Секреты репозитория: на GitHub 99 имён. 66 записаны через API с продакшена, ещё четыре вставлены в форму руками: `KUBECONFIG_B64`, `PUSH__FCM_CREDENTIALS_JSON`, `PROXY__PROXIES`, `MAIL_ISPMANAGER_BASE_URL`. Нет на сервере, GitHub значения не отдаёт: подпись Apple и macOS, `GHCR_TOKEN`, `SERVER_SSH_KEY`, Selectel, YooMoney, Grist, MinIO и ещё несколько имён, которые текущие workflow не читают. Деплой кластера по-прежнему запускается на GitHub.
5. [ ] Положить в этот каталог справку провайдера с адресом площадки. Адрес потом совпадёт с заявлением в реестр.

Текущий шаг: 4.
