; Per-user installer for My Launcher plus the engine it drives.
; Built by .github/workflows/build-mylauncher.yml with:
;   makensis /DVERSION=... /DSTAGE=<folder> /DOUTFILE=<path> MyLauncher.nsi
Unicode true
!include "MUI2.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif

Name "My Launcher"
OutFile "${OUTFILE}"
; Fixed folder, no directory page: the uninstaller deletes this whole folder,
; so it must never be a folder the user already keeps other files in.
InstallDir "$LOCALAPPDATA\Programs\MyLauncher"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\MyLauncher.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start My Launcher"

!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Install"
  SetOutPath "$INSTDIR"
  File /r "${STAGE}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateShortcut "$SMPROGRAMS\My Launcher.lnk" "$INSTDIR\MyLauncher.exe"
  CreateShortcut "$DESKTOP\My Launcher.lnk" "$INSTDIR\MyLauncher.exe"

  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher" "DisplayName" "My Launcher"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\My Launcher.lnk"
  Delete "$DESKTOP\My Launcher.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher"
  ; Settings, saves and caches live in %LOCALAPPDATA%\larp and %APPDATA%, not here, and stay.
  RMDir /r "$INSTDIR"
SectionEnd
