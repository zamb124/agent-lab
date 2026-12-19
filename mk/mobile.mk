# Общая точка входа для mobile/scripts. Без параметров — только справка.
.PHONY: mobile mobile-test mobile-ios-resume mobile-android-resume mobile-ios-files mobile-android-files mobile-ios-company mobile-android-company mobile-ios-notification mobile-push-check mobile-check mobile-build mobile-internal mobile-rustore-apk

mobile:
	@echo "Сборки · .cursor/skills/mobile-engineer/SKILL.md"
	@echo "  make mobile-test    — проверить все варианты без ключей и сети"
	@echo "  make mobile-{ios,android}-resume — проверить перезапуск после make test-up"
	@echo "  make mobile-{ios,android}-files — проверить системный выбор файла и восстановление"
	@echo "  make mobile-{ios,android}-company — смена компании с диалогом и документом"
	@echo "  make mobile-ios-notification — смена компании из баннера iOS Simulator (по умолчанию simctl)"
	@echo "  make mobile-push-check [PRODUCT=...] — проверить настройки Web Push, APNs и Firebase без отправки"
	@echo "  make mobile-check   — проверить инструменты, подпись и номера в Play internal [PLATFORM=ios|android]"
	@echo "  make mobile-build PRODUCT=agents PLATFORM=ios VERSION=1.0.1 BUILD=3"
	@echo "  make mobile-internal PRODUCT=agents PLATFORM=android VERSION=1.0.1 BUILD=3"
	@echo "  make mobile-rustore-apk PRODUCT=agents BUILD=1"
	@echo "PRODUCT=$$(node -p 'Object.keys(require("./mobile/config/products.json")).join("|")')   PLATFORM=ios|android   Номера в примерах замени на актуальные."
	@echo "Только mobile-internal загружает новую сборку в TestFlight или Google Play internal."
	@echo "Для RuStore укажи существующий versionCode из Google Play. Публикации нет."

mobile-test:
	@node --test mobile/scripts/prepare.test.ts mobile/scripts/discovery.test.ts

mobile-ios-resume mobile-android-resume mobile-ios-files mobile-android-files mobile-ios-company mobile-android-company:
	@LINNEX_SIM_COMPANY=$(if $(filter %-company,$@),1,0) LINNEX_SIM_FILES=$(if $(filter %-files %-company,$@),1,0) bash mobile/scripts/native-resume.sh $(word 2,$(subst -, ,$@))

mobile-ios-notification:
	@LINNEX_SIM_COMPANY=1 LINNEX_SIM_FILES=1 LINNEX_SIM_PUSH=$${LINNEX_SIM_PUSH:-simctl} bash mobile/scripts/native-resume.sh ios

mobile-push-check:
	@uv run python -m mobile.scripts.check_push

mobile-check: mobile-test
	@bash mobile/scripts/check-release.sh

# GNU Make экспортирует параметры командной строки. Передаём их как аргументы без подстановки в код shell.
mobile-build mobile-internal: mobile-test
	@test -n "$$PRODUCT" && test -n "$$PLATFORM" && test -n "$$VERSION" && test -n "$$BUILD" || \
		{ echo "Нужны PRODUCT, PLATFORM, VERSION и BUILD. Справка — make mobile" >&2; exit 2; }
	@bash mobile/scripts/internal.sh "$$PRODUCT" "$$PLATFORM" "$$VERSION" "$$BUILD" "$(@:mobile-%=%)"

mobile-rustore-apk:
	@test -n "$$PRODUCT" && test -n "$$BUILD" || \
		{ echo "Нужны PRODUCT и BUILD из Play. Справка — make mobile" >&2; exit 2; }
	@uv run python mobile/scripts/play_apk.py "$$PRODUCT" "$$BUILD" "$$HOME/Downloads/RuStore"
