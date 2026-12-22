# Общая точка входа для mobile/scripts. Без параметров — только справка.
.PHONY: mobile mobile-test mobile-ios-resume mobile-android-resume mobile-ios-files mobile-android-files mobile-ios-company mobile-android-company mobile-ios-notification mobile-android-notification mobile-ios-delivery mobile-android-delivery mobile-ios-timer-replay mobile-android-timer-replay mobile-firebase-test mobile-push-check mobile-check mobile-build mobile-internal mobile-rustore-apk

mobile:
	@echo "Сборки · .cursor/skills/mobile-engineer/SKILL.md"
	@echo "  make mobile-test    — проверить все варианты без ключей и сети"
	@echo "  make mobile-ios-timer-replay — пакеты сервера и журнал таймеров в двух процессах iOS Simulator"
	@echo "  make mobile-android-timer-replay — перенос, отмена и повтор после остановки обоих приложений на эмуляторе"
	@echo "  make mobile-{ios,android}-resume — проверить перезапуск после make test-up"
	@echo "  make mobile-{ios,android}-files — проверить системный выбор файла и восстановление"
	@echo "  make mobile-{ios,android}-company — смена компании с диалогом и документом"
	@echo "    LINNEX_SIM_LAUNCHES=5 LINNEX_SIM_MODEL_PROVIDER=groq — 5 холодных запусков каждого приложения с проверкой выбора модели"
	@echo "    LINNEX_SIM_SLOW=1 — проверить «Повторить» без связи и при задержке реальных ответов отдельно от замеров"
	@echo "    LINNEX_ANDROID_GPU=host — использовать графику хоста в эмуляторе Android (по умолчанию swiftshader)"
	@echo "  make mobile-ios-notification — смена компании из баннера iOS Simulator (по умолчанию simctl)"
	@echo "  make mobile-{ios,android}-delivery — получить реальный баннер без общего тестового стека"
	@echo "  make mobile-android-notification — проверить FCM на одноразовом эмуляторе с Google Play Services"
	@echo "    LINNEX_SIM_TIMER=1 — локальный таймер, LINNEX_SIM_ACTIVITY=1 — перенос и завершение с сервера, LINNEX_SIM_SLOW=1 — превью при 2 КиБ/с"
	@echo "  make mobile-firebase-test — создать или проверить отдельный проект FCM для тестов"
	@echo "  make mobile-push-check [PRODUCT=...] — проверить настройки Web Push, APNs и Firebase без отправки"
	@echo "  make mobile-check   — проверить инструменты, подпись и номера в Play internal [PLATFORM=ios|android]"
	@echo "  make mobile-build PRODUCT=agents PLATFORM=ios VERSION=1.0.1 BUILD=3"
	@echo "  make mobile-internal PRODUCT=agents PLATFORM=android VERSION=1.0.1 BUILD=3"
	@echo "  make mobile-rustore-apk PRODUCT=agents VERSION=1.1.2 BUILD=<номер> UPLOAD_TO_PLAY=1"
	@echo "PRODUCT=$$(node -p 'Object.keys(require("./mobile/config/products.json")).join("|")')   PLATFORM=ios|android|aurora   Номера в примерах замени на актуальные."
	@echo "Аврора: mobile-build с AURORA_TEST=1 для эмулятора, без флага для подписанных RPM."
	@echo "Обе сборки готовят витрину и снимки. Только mobile-internal отправляет бинарник тестировщикам."
	@echo "RuStore: с UPLOAD_TO_PLAY=1 загрузить AAB только для подписи. Без флага скачать APK по BUILD."

.PHONY: _mobile-test-python _mobile-test-node
mobile-test: _mobile-test-python _mobile-test-node

_mobile-test-python:
	@python3 -m unittest discover -s mobile/scripts -p 'test_*.py'

_mobile-test-node:
	@node --test mobile/scripts/*.test.ts

mobile-ios-resume mobile-android-resume mobile-ios-files mobile-android-files mobile-ios-company mobile-android-company:
	@LINNEX_SIM_COMPANY=$(if $(filter %-company,$@),1,0) LINNEX_SIM_FILES=$(if $(filter %-files %-company,$@),1,0) bash mobile/scripts/native-resume.sh $(word 2,$(subst -, ,$@))

mobile-ios-notification:
	@LINNEX_SIM_COMPANY=1 LINNEX_SIM_FILES=1 LINNEX_SIM_PUSH=$${LINNEX_SIM_PUSH:-simctl} bash mobile/scripts/native-resume.sh ios

mobile-ios-delivery mobile-android-delivery:
	@LINNEX_SIM_DELIVERY=1 LINNEX_SIM_FILES=1 LINNEX_SIM_PUSH=$(if $(filter mobile-ios-delivery,$@),apns,fcm) bash mobile/scripts/native-resume.sh $(word 2,$(subst -, ,$@))

mobile-ios-timer-replay:
	@LINNEX_SIM_TIMER_REPLAY=1 bash mobile/scripts/native-resume.sh ios

mobile-android-timer-replay:
	@LINNEX_ANDROID_API=$${LINNEX_ANDROID_API:-36} LINNEX_SIM_TIMER_REPLAY=1 LINNEX_SIM_DELIVERY=1 LINNEX_SIM_PUSH= bash mobile/scripts/native-resume.sh android

mobile-android-notification:
	@LINNEX_SIM_COMPANY=1 LINNEX_SIM_FILES=1 LINNEX_SIM_PUSH=fcm LINNEX_SIM_COLD=$${LINNEX_SIM_COLD:-both} bash mobile/scripts/native-resume.sh android

mobile-firebase-test:
	@uv run python -m mobile.scripts.setup_firebase

mobile-push-check:
	@uv run python -m mobile.scripts.check_push

mobile-check: mobile-test
	@bash mobile/scripts/check-release.sh

# GNU Make экспортирует параметры командной строки. Передаём их как аргументы без подстановки в код shell.
mobile-build mobile-internal: mobile-test
	@test -n "$$PRODUCT" && test -n "$$PLATFORM" && test -n "$$VERSION" && test -n "$$BUILD" || \
		{ echo "Нужны PRODUCT, PLATFORM, VERSION и BUILD. Справка — make mobile" >&2; exit 2; }
	@bash mobile/scripts/internal.sh "$$PRODUCT" "$$PLATFORM" "$$VERSION" "$$BUILD" "$(@:mobile-%=%)"

mobile-rustore-apk: $(if $(filter 1,$(UPLOAD_TO_PLAY)),mobile-test)
	@if [ "$$UPLOAD_TO_PLAY" = 1 ]; then \
		bash mobile/scripts/internal.sh "$$PRODUCT" android "$$VERSION" "$$BUILD" rustore; \
	else \
		uv run python mobile/scripts/play_apk.py "$$PRODUCT" "$$BUILD" "$$HOME/Downloads/RuStore"; \
	fi
