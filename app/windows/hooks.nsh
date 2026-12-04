; Subtle's installer hooks (tauri.windows.conf.json). The install folder also holds
; what is not the installer's (run.cmd's venv: the app before the installer lived in
; %LOCALAPPDATA%\Subtle), so they touch core\ only, and only when it is Subtle's.

!macro SUBTLE_CLEAR_CORE
  ; The shell first, as the template does right after (it asks; passive mode closes it).
  !insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
  ${If} ${FileExists} "$INSTDIR\core\subtle-core.exe"
    ; Its core then saves a running meeting and quits: wait for that as the shell does
    ; at Quit (2 minutes), then end whatever still runs from core\, such as
    ; `subtle-core mcp`, the MCP server Claude Desktop keeps (and may restart meanwhile).
    ; Their files are in use until then. nsExec truncates a command past 1024 characters.
    DetailPrint "Waiting for Subtle to save and quit..."
    System::Call 'Kernel32::SetEnvironmentVariable(t "SUBTLE_CORE_DIR", t "$INSTDIR\core")'
    nsExec::Exec /TIMEOUT=150000 `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$$dir = $$env:SUBTLE_CORE_DIR + '\'; function Mine { @(Get-CimInstance Win32_Process -Filter 'Name=''subtle-core.exe''' | Where-Object { $$_.ExecutablePath -and $$_.ExecutablePath.StartsWith($$dir, [StringComparison]::OrdinalIgnoreCase) }) }; $$cores = @(Mine | Where-Object { $$_.CommandLine -like '* --core*' } | ForEach-Object { Get-Process -Id $$_.ProcessId -ErrorAction SilentlyContinue }); if ($$cores) { $$cores | Wait-Process -Timeout 120 -ErrorAction SilentlyContinue }; Mine | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }"`
    Pop $0
    ; An earlier version's files must not stay beside this one's: Python takes a package's
    ; version from the first of its .dist-info folders it lists, and transcribe-cpp checks it.
    RMDir /r "$INSTDIR\core"
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro SUBTLE_CLEAR_CORE
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro SUBTLE_CLEAR_CORE
!macroend
