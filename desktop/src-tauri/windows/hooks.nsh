; Sarae Live Studio NSIS hooks (bundle.windows.nsis.installerHooks in tauri.conf.json).
;
; Studio registers the OBS Virtual Camera driver shipped in <install dir>\obs-virtualcam\ when the operator asks (one
; UAC prompt, from the app): it copies the files to $PROGRAMFILES64\Sarae Virtual Camera\ and registers them there
; (agent-core obs/camera_driver.py). Uninstalling removes that registration and folder, but only when the
; registration points there (or into the install folder, where versions up to 0.4.1 registered it): a camera
; registered by a real OBS Studio install is never touched.
;
; Upgrading runs the old version's uninstaller first, in place (_?=$INSTDIR, so $EXEDIR is the install folder), or
; with /UPDATE: the camera must stay registered then, or every update would cost the operator the driver.

; Versions up to 0.4.1 registered the camera from <install dir>\obs-virtualcam\, so any app that has listed cameras
; since boot (TikTok LIVE Studio, browsers, chat apps) keeps that DLL loaded, and writing the new one failed with
; "Error opening file for writing". A loaded DLL cannot be overwritten or deleted but can be renamed: move it aside
; (the apps keep using it) so the new file can be written. The moved file is deleted by a later install or uninstall.
!macro SARAE_MOVE_LOCKED_DLL NAME
  ${If} ${FileExists} "$INSTDIR\obs-virtualcam\${NAME}"
    ClearErrors
    Delete "$INSTDIR\obs-virtualcam\${NAME}"
    ${If} ${Errors}
      GetTempFileName $R9 "$INSTDIR\obs-virtualcam"
      Delete $R9
      ClearErrors
      Rename "$INSTDIR\obs-virtualcam\${NAME}" $R9
      ${If} ${Errors}
        DetailPrint "Khong doi ten duoc $INSTDIR\obs-virtualcam\${NAME}"
      ${EndIf}
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  Push $R9
  Delete "$INSTDIR\obs-virtualcam\*.tmp"
  !insertmacro SARAE_MOVE_LOCKED_DLL "obs-virtualcam-module64.dll"
  !insertmacro SARAE_MOVE_LOCKED_DLL "obs-virtualcam-module32.dll"
  Pop $R9
!macroend

!macro SARAE_UNREGISTER_CAMERA DIR
  StrLen $1 "${DIR}"
  StrCpy $2 $0 $1
  ${If} $2 == "${DIR}"
    ExecShellWait "runas" "$SYSDIR\cmd.exe" '/c regsvr32.exe /u /s "${DIR}obs-virtualcam-module32.dll" & regsvr32.exe /u /s "${DIR}obs-virtualcam-module64.dll" & rmdir /s /q "$PROGRAMFILES64\Sarae Virtual Camera"' SW_HIDE
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ${If} $UpdateMode <> 1
  ${AndIf} $EXEDIR != $INSTDIR
    SetRegView 64
    ReadRegStr $0 HKLM "SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}\InprocServer32" ""
    SetRegView lastused
    !insertmacro SARAE_UNREGISTER_CAMERA "$PROGRAMFILES64\Sarae Virtual Camera\"
    !insertmacro SARAE_UNREGISTER_CAMERA "$INSTDIR\obs-virtualcam\"
    Delete "$INSTDIR\obs-virtualcam\*.tmp"
  ${EndIf}
!macroend
