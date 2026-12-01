; Sarae Live Studio NSIS hooks (bundle.windows.nsis.installerHooks in tauri.conf.json).
;
; Studio can register the OBS Virtual Camera driver shipped in <install dir>\obs-virtualcam\ (one UAC prompt, from
; the app). Uninstalling removes that registration, but only when it still points into this install folder: a camera
; registered by a real OBS Studio install is never touched.

!macro NSIS_HOOK_PREUNINSTALL
  SetRegView 64
  ReadRegStr $0 HKLM "SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}\InprocServer32" ""
  SetRegView lastused
  StrLen $1 "$INSTDIR\obs-virtualcam\"
  StrCpy $2 $0 $1
  ${If} $2 == "$INSTDIR\obs-virtualcam\"
    ExecShellWait "runas" "$SYSDIR\cmd.exe" '/c regsvr32.exe /u /s "$INSTDIR\obs-virtualcam\obs-virtualcam-module32.dll" & regsvr32.exe /u /s "$INSTDIR\obs-virtualcam\obs-virtualcam-module64.dll"' SW_HIDE
  ${EndIf}
!macroend
