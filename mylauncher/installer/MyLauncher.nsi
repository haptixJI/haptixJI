; Per-user installer for My Launcher plus the engine it drives.
; Built by .github/workflows/build-mylauncher.yml with:
;   makensis /DVERSION=... /DSTAGE=<folder> /DOUTFILE=<path> MyLauncher.nsi
Unicode true
!include "MUI2.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif

Name "haptixJI"
OutFile "${OUTFILE}"
; Fixed folder, no directory page: the uninstaller deletes this whole folder,
; so it must never be a folder the user already keeps other files in.
InstallDir "$LOCALAPPDATA\Programs\haptixJI"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!ifdef ICON
  !define MUI_ICON "${ICON}"
  !define MUI_UNICON "${ICON}"
!endif
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\haptixJI.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start haptixJI"
!define OLDDIR "$LOCALAPPDATA\Programs\MyLauncher"

!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Install"
  ; Earlier versions were called My Launcher and lived in their own folder.
  ; Carry their files (runtimes already downloaded) over, then remove them.
  IfFileExists "${OLDDIR}\vodka.exe" 0 no_old_install
    CreateDirectory "$INSTDIR"
    CopyFiles /SILENT "${OLDDIR}\*.*" "$INSTDIR"
    Delete "$INSTDIR\MyLauncher.exe"
    Delete "$INSTDIR\Uninstall.exe"
  no_old_install:

  SetOutPath "$INSTDIR"
  File /r "${STAGE}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  RMDir /r "${OLDDIR}"
  Delete "$SMPROGRAMS\My Launcher.lnk"
  Delete "$DESKTOP\My Launcher.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MyLauncher"

  CreateShortcut "$SMPROGRAMS\haptixJI.lnk" "$INSTDIR\haptixJI.exe"
  CreateShortcut "$DESKTOP\haptixJI.lnk" "$INSTDIR\haptixJI.exe"

  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI" "DisplayName" "haptixJI"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\haptixJI.lnk"
  Delete "$DESKTOP\haptixJI.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\haptixJI"
  ; Settings, saves and caches live in %LOCALAPPDATA%\larp and %APPDATA%, not here, and stay.
  RMDir /r "$INSTDIR"
SectionEnd
