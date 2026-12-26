Unicode true
!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!ifndef VERSION
  !error "Beri nomor versi: makensis /DVERSION=1.2.3 windows/setup.nsi"
!endif
Name "Artia Downloader"
OutFile "Artia-Downloader-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Artia Downloader"
RequestExecutionLevel user
SetCompressor /SOLID lzma
VIProductVersion ${VERSION}.0
VIAddVersionKey ProductName "Artia Downloader"
VIAddVersionKey FileDescription "Pemasang Artia Downloader"
VIAddVersionKey FileVersion "${VERSION}"
VIAddVersionKey CompanyName "Artia Corp"
VIAddVersionKey LegalCopyright "© 2026 Artia Corp. Semua hak dilindungi."
BrandingText "Artia Corp"
!define UN "Software\Microsoft\Windows\CurrentVersion\Uninstall\Artia Downloader"
!define HOST "NativeMessagingHosts\id.artia.host"
!define MUI_ICON "..\artia.ico"
!define MUI_UNICON "..\artia.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\Artia Downloader.exe"
!define MUI_FINISHPAGE_TEXT "Artia Downloader sudah terpasang.$\r$\n$\r$\nSelanjutnya, klik tombol $\"Pasang di Chrome$\" di Artia Downloader supaya unduhan Chrome ditangani otomatis."
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipIfUpdate
!insertmacro MUI_PAGE_LICENSE "..\LICENSE.txt"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipIfUpdate
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Indonesian"

; Dipakai pembaruan otomatis di dalam aplikasi:
;   /UPDATE    tanpa halaman lisensi dan halaman penutup
;   /RELAUNCH  buka aplikasi lagi setelah selesai
;   /S         tanpa jendela sama sekali
Var Update
Var Relaunch

Function .onInit
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "ArtiaDownloaderSetup") p .r1 ?e'
  Pop $0
  ${If} $0 = 183                                  ; pemasang lain sedang berjalan
    Abort
  ${EndIf}
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/UPDATE" $1
  ${IfNot} ${Errors}
    StrCpy $Update 1
  ${EndIf}
  ClearErrors
  ${GetOptions} $0 "/RELAUNCH" $1
  ${IfNot} ${Errors}
    StrCpy $Relaunch 1
  ${EndIf}
FunctionEnd

Function SkipIfUpdate
  ${If} $Update = 1
    Abort
  ${EndIf}
FunctionEnd

Function .onInstSuccess
  ${If} $Relaunch = 1
    Exec '"$INSTDIR\Artia Downloader.exe"'
  ${EndIf}
FunctionEnd

!macro CloseApp EXE DIR
  ; Tanpa /F: aplikasi menyimpan daftar unduhan dulu. Folder _internal baru bisa diganti namanya
  ; setelah aplikasi benar-benar tertutup, jadi itu tandanya (maks. 30 detik). $4 = 1 jika berhasil.
  nsExec::Exec 'taskkill /IM "${EXE}"'
  Pop $2
  StrCpy $1 0
  StrCpy $4 1
  RMDir /r "${DIR}\_lama"
  ${DoWhile} ${FileExists} "${DIR}\_internal\*.*"
    ClearErrors
    Rename "${DIR}\_internal" "${DIR}\_lama"
    ${IfNot} ${Errors}
      ${ExitDo}
    ${EndIf}
    IntOp $1 $1 + 1
    ${If} $1 > 60
      StrCpy $4 0
      ${ExitDo}
    ${EndIf}
    Sleep 500
  ${Loop}
!macroend

Section
  ${If} $Update = 1
    SetAutoClose true
  ${EndIf}
  ; Salin dulu ke samping, supaya aplikasi hanya perlu tertutup sesaat dan versi lama tetap utuh kalau gagal.
  RMDir /r "$INSTDIR\_baru"
  ClearErrors
  SetOutPath "$INSTDIR\_baru"
  File /r "build\Artia Downloader\*"
  SetOutPath "$INSTDIR"
  ${If} ${Errors}
    RMDir /r "$INSTDIR\_baru"
    SetErrorLevel 2
    Abort "Gagal menyalin file. Periksa ruang disk, lalu coba lagi."
  ${EndIf}
  !insertmacro CloseApp "Artia Downloader.exe" "$INSTDIR"
  ${If} $4 = 0
    RMDir /r "$INSTDIR\_baru"
    SetErrorLevel 3
    Abort "Artia Downloader masih terbuka. Tutup aplikasinya, lalu jalankan pemasang ini lagi."
  ${EndIf}
  Rename "$INSTDIR\_baru\_internal" "$INSTDIR\_internal"
  Delete "$INSTDIR\Artia Downloader.exe"
  Rename "$INSTDIR\_baru\Artia Downloader.exe" "$INSTDIR\Artia Downloader.exe"
  RMDir /r "$INSTDIR\_baru"
  RMDir /r "$INSTDIR\_lama"
  ; Copot versi lama yang masih bernama Lajur. Daftar unduhannya tetap ada dan dipindahkan aplikasi.
  StrCpy $0 "$LOCALAPPDATA\Programs\Lajur"
  ${If} ${FileExists} "$0\Hapus Lajur.exe"
    !insertmacro CloseApp "Lajur.exe" "$0"
    ExecWait '"$0\Hapus Lajur.exe" /S _?=$0'
    RMDir /r "$0"
  ${EndIf}
  SetOverwrite try                                ; penghubung Chrome mungkin sedang dipakai
  File "build\artia-host.exe"
  SetOverwrite on
  File "artia-host.json"
  File "..\LICENSE.txt"
  SetOutPath "$INSTDIR\extension"
  File "..\extension\*.*"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Hapus Artia Downloader.exe"
  ${If} $Update != 1
    CreateShortcut "$DESKTOP\Artia Downloader.lnk" "$INSTDIR\Artia Downloader.exe"
  ${EndIf}
  CreateShortcut "$SMPROGRAMS\Artia Downloader.lnk" "$INSTDIR\Artia Downloader.exe"
  WriteRegStr HKCU "Software\Google\Chrome\${HOST}" "" "$INSTDIR\artia-host.json"
  WriteRegStr HKCU "Software\Microsoft\Edge\${HOST}" "" "$INSTDIR\artia-host.json"
  WriteRegStr HKCU "${UN}" DisplayName "Artia Downloader"
  WriteRegStr HKCU "${UN}" DisplayVersion "${VERSION}"
  WriteRegStr HKCU "${UN}" Publisher "Artia Corp"
  WriteRegStr HKCU "${UN}" DisplayIcon "$INSTDIR\Artia Downloader.exe"
  WriteRegStr HKCU "${UN}" UninstallString '"$INSTDIR\Hapus Artia Downloader.exe"'
  WriteRegDWORD HKCU "${UN}" NoModify 1
  WriteRegDWORD HKCU "${UN}" NoRepair 1
SectionEnd

Section Uninstall
  !insertmacro CloseApp "Artia Downloader.exe" "$INSTDIR"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\_lama"
  RMDir /r "$INSTDIR\_baru"
  RMDir /r "$INSTDIR\extension"
  RMDir /r "$APPDATA\Artia Downloader\modul-torrent"
  Delete "$INSTDIR\LICENSE.txt"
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
