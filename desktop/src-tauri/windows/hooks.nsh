; Удаление приложения снимает регистрацию IDE-агента в Zed и JetBrains и его стабильный бинарь.
!macro NSIS_HOOK_PREUNINSTALL
  ExecWait '"$INSTDIR\linnex-agent.exe" uninstall'
!macroend
