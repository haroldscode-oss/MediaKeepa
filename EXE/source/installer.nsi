Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
Name "MediaKeepa"
OutFile "${OUTPUT}"
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 16
InstallDir "$LOCALAPPDATA\Programs\MediaKeepa"
BrandingText "MediaKeepa Desktop  1.2"
VIProductVersion "1.2.0.0"
VIAddVersionKey "ProductName" "MediaKeepa"
VIAddVersionKey "FileDescription" "MediaKeepa Setup"
VIAddVersionKey "FileVersion" "1.2.0"
VIAddVersionKey "LegalCopyright" "MediaKeepa"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MediaKeepaDesktop"
!define MUI_ICON "${BUILD}\MediaKeepa.ico"
!define MUI_UNICON "${BUILD}\MediaKeepa.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${BUILD}\wizard.bmp"
!define MUI_WELCOMEPAGE_TITLE "Install MediaKeepa"
!define MUI_WELCOMEPAGE_TEXT "Download media, separate vocals and music, and remove image backgrounds in a dedicated window on this PC.$\r$\n$\r$\nSetup installs for your Windows account and adds desktop and Start menu shortcuts.$\r$\n$\r$\nKeep your internet connection on. A new installation downloads about 470 MB of tools and models. Allow 1.5 GB of free space."
!define MUI_FINISHPAGE_RUN "$INSTDIR\App\MediaKeepa.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open MediaKeepa"
!define MUI_FINISHPAGE_TITLE "MediaKeepa is ready"
!define MUI_FINISHPAGE_TEXT "Your media tools are installed. Open MediaKeepa from your desktop or Start menu.$\r$\n$\r$\nOnline downloads need internet access. Audio separation and background removal run on this computer."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Var stageDir
Var stageName
Var setupMutex

!macro checkAppClosed
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\MediaKeepaDesktop.1") p.r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_OK|MB_ICONEXCLAMATION "Close MediaKeepa and try again." /SD IDOK
        SetErrorLevel 5
        Abort
    ${EndIf}
!macroend

Function .onInit
    StrCpy $INSTDIR "$LOCALAPPDATA\Programs\MediaKeepa"
    ${IfNot} ${IsNativeAMD64}
    ${OrIfNot} ${AtLeastWin10}
        MessageBox MB_OK "MediaKeepa needs Windows 10 or newer on an x64 PC." /SD IDOK
        SetErrorLevel 2
        Abort
    ${EndIf}
    System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\MediaKeepaDesktop.Setup.1") p.r0 ?e'
    Pop $1
    StrCpy $setupMutex $0
    ${If} $1 = 183
        MessageBox MB_OK "MediaKeepa Setup is already running." /SD IDOK
        SetErrorLevel 3
        Abort
    ${EndIf}
    !insertmacro checkAppClosed
FunctionEnd

!macro prepare label description
    StrCpy $stageName "${description}"
    DetailPrint "$stageName"
    nsExec::ExecToLog '"$stageDir\python\python.exe" -B -u prepare.py "${label}"'
    Pop $0
    StrCmp $0 "0" +2 0
    Goto failed
!macroend

Section "MediaKeepa"
    SetShellVarContext current
    SetRegView 64
    StrCpy $stageName "Preparing the application folder"
    CreateDirectory "$INSTDIR"
    ; Use only a new staging folder under the fixed per-user installation root.
    GetTempFileName $stageDir "$INSTDIR"
    IfErrors failed
    Delete "$stageDir"
    CreateDirectory "$stageDir"
    IfErrors failed
    SetOutPath "$stageDir"
    SetDetailsPrint textonly
    DetailPrint "Installing the application and private Python runtime..."
    SetDetailsPrint listonly
    File /r /x "__pycache__" /x "tests" /x "bin" "${STAGE}\*.*"
    SetDetailsPrint both
    StrCpy $stageName "Checking Microsoft Edge WebView2"
    DetailPrint "$stageName"
    ExecWait '"$stageDir\MediaKeepa.exe" --check-webview' $0
    ${If} $0 != 0
        InitPluginsDir
        File /oname=$PLUGINSDIR\WebView2Setup.exe "${BUILD}\wvsetup.exe"
        DetailPrint "Installing the Microsoft WebView2 runtime..."
        ExecWait '"$PLUGINSDIR\WebView2Setup.exe" /silent /install' $0
        ExecWait '"$stageDir\MediaKeepa.exe" --check-webview' $0
        StrCmp $0 "0" +2 0
        Goto failed
    ${EndIf}
    !insertmacro prepare "yt-dlp" "Downloading the media downloader..."
    !insertmacro prepare "Node.js" "Installing the JavaScript runtime..."
    !insertmacro prepare "FFmpeg" "Installing FFmpeg and FFprobe..."
    !insertmacro prepare "Background" "Setting up background removal..."
    !insertmacro prepare "Audio" "Setting up vocal and music separation..."
    !insertmacro prepare "check" "Checking the installed tools..."
    SetOutPath "$INSTDIR"
    StrCpy $stageName "Finishing installation"
    IfFileExists "$INSTDIR\App\*.*" 0 activate
    IfFileExists "$INSTDIR\App\MediaKeepa.exe" 0 failed
    IfFileExists "$INSTDIR\App\desktop.py" 0 failed
    IfFileExists "$INSTDIR\Previous\*.*" failed
    ClearErrors
    Rename "$INSTDIR\App" "$INSTDIR\Previous"
    IfErrors failed
activate:
    ClearErrors
    Rename "$stageDir" "$INSTDIR\App"
    IfErrors rollback
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    SetOutPath "$INSTDIR\App"
    CreateShortcut "$DESKTOP\MediaKeepa.lnk" "$INSTDIR\App\MediaKeepa.exe"
    CreateShortcut "$SMPROGRAMS\MediaKeepa.lnk" "$INSTDIR\App\MediaKeepa.exe"
    WriteRegStr HKCU "${KEY}" "DisplayName" "MediaKeepa"
    WriteRegStr HKCU "${KEY}" "DisplayVersion" "1.2.0"
    WriteRegStr HKCU "${KEY}" "Publisher" "MediaKeepa"
    WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\App\MediaKeepa.exe"
    WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
    IfFileExists "$INSTDIR\Previous\desktop.py" 0 done
    RMDir /r "$INSTDIR\Previous"
    Goto done
rollback:
    IfFileExists "$INSTDIR\Previous\desktop.py" 0 failed
    Rename "$INSTDIR\Previous" "$INSTDIR\App"
failed:
    SetOutPath "$INSTDIR"
    StrCmp $stageDir "" +2
    RMDir /r "$stageDir"
    MessageBox MB_ICONSTOP|MB_OK "Setup could not finish this step.$\r$\n$stageName$\r$\n$\r$\nClose MediaKeepa, check your connection and disk space, and run Setup again." /SD IDOK
    SetErrorLevel 1
    Abort
done:
SectionEnd

Function un.onInit
    !insertmacro checkAppClosed
    StrCmp $INSTDIR "$LOCALAPPDATA\Programs\MediaKeepa" +2 0
    Abort
FunctionEnd

Section "Uninstall"
    SetShellVarContext current
    SetRegView 64
    IfFileExists "$INSTDIR\App\desktop.py" 0 +2
    RMDir /r "$INSTDIR\App"
    Delete "$DESKTOP\MediaKeepa.lnk"
    Delete "$SMPROGRAMS\MediaKeepa.lnk"
    DeleteRegKey HKCU "${KEY}"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
