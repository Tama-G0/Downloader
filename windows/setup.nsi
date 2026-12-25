Unicode true
!include MUI2.nsh
!include LogicLib.nsh
Name "Artia Downloader"
OutFile "Artia-Downloader-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Artia Downloader"
RequestExecutionLevel user
SetCompressor /SOLID lzma
VIProductVersion 1.2.0.0
VIAddVersionKey ProductName "Artia Downloader"
VIAddVersionKey FileDescription "Pemasang Artia Downloader"
VIAddVersionKey FileVersion "1.2.0"
VIAddVersionKey LegalCopyright ""
!define UN "Software\Microsoft\Windows\CurrentVersion\Uninstall\Artia Downloader"
!define HOST "NativeMessagingHosts\id.artia.host"
!define MUI_ICON "..\artia.ico"
!define MUI_UNICON "..\artia.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\Artia Downloader.exe"
!define MUI_FINISHPAGE_TEXT "Artia Downloader sudah terpasang.$\r$\n$\r$\nSelanjutnya, klik tombol $\"Pasang di Chrome$\" di Artia Downloader supaya unduhan Chrome ditangani otomatis."
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Indonesian"

!macro CloseApp EXE DIR
  ; Tanpa /F: aplikasi menyimpan daftar unduhan dulu. Tunggu sampai benar-benar tertutup (maks. 20 detik).
  nsExec::Exec 'taskkill /IM "${EXE}"'
  Pop $2
  StrCpy $1 0
  ${DoWhile} ${FileExists} "${DIR}\${EXE}"
    ClearErrors
    FileOpen $3 "${DIR}\${EXE}" a
    ${IfNot} ${Errors}
      FileClose $3
      ${ExitDo}
    ${EndIf}
    IntOp $1 $1 + 1
    ${If} $1 > 40
      ${ExitDo}
    ${EndIf}
    Sleep 500
  ${Loop}
  Sleep 500
!macroend

Section
  !insertmacro CloseApp "Artia Downloader.exe" "$INSTDIR"
  ; Copot versi lama yang masih bernama Lajur. Daftar unduhannya tetap ada dan dipindahkan aplikasi.
  StrCpy $0 "$LOCALAPPDATA\Programs\Lajur"
  ${If} ${FileExists} "$0\Hapus Lajur.exe"
    !insertmacro CloseApp "Lajur.exe" "$0"
    ExecWait '"$0\Hapus Lajur.exe" /S _?=$0'
    RMDir /r "$0"
  ${EndIf}
  RMDir /r "$INSTDIR\_internal"
  SetOutPath "$INSTDIR"
  File /r "build\Artia Downloader\*"
  File "build\artia-host.exe"
  File "artia-host.json"
  SetOutPath "$INSTDIR\extension"
  File "..\extension\*.*"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Hapus Artia Downloader.exe"
  CreateShortcut "$SMPROGRAMS\Artia Downloader.lnk" "$INSTDIR\Artia Downloader.exe"
  CreateShortcut "$DESKTOP\Artia Downloader.lnk" "$INSTDIR\Artia Downloader.exe"
  WriteRegStr HKCU "Software\Google\Chrome\${HOST}" "" "$INSTDIR\artia-host.json"
  WriteRegStr HKCU "Software\Microsoft\Edge\${HOST}" "" "$INSTDIR\artia-host.json"
  WriteRegStr HKCU "${UN}" DisplayName "Artia Downloader"
  WriteRegStr HKCU "${UN}" DisplayVersion "1.2.0"
  WriteRegStr HKCU "${UN}" DisplayIcon "$INSTDIR\Artia Downloader.exe"
  WriteRegStr HKCU "${UN}" UninstallString '"$INSTDIR\Hapus Artia Downloader.exe"'
  WriteRegDWORD HKCU "${UN}" NoModify 1
  WriteRegDWORD HKCU "${UN}" NoRepair 1
SectionEnd

Section Uninstall
  !insertmacro CloseApp "Artia Downloader.exe" "$INSTDIR"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\extension"
  Delete "$INSTDIR\Artia Downloader.exe"
  Delete "$INSTDIR\artia-host.exe"
  Delete "$INSTDIR\artia-host.json"
  Delete "$INSTDIR\Hapus Artia Downloader.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Artia Downloader.lnk"
  Delete "$DESKTOP\Artia Downloader.lnk"
  DeleteRegKey HKCU "Software\Google\Chrome\${HOST}"
  DeleteRegKey HKCU "Software\Microsoft\Edge\${HOST}"
  DeleteRegKey HKCU "${UN}"
SectionEnd
