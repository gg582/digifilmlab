!include "MUI2.nsh"

Name "digiFilmLab"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\digiFilmLab"
RequestExecutionLevel user
!define MUI_ICON "dist_win\digifilmlab.ico"
!define MUI_UNICON "dist_win\digifilmlab.ico"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "English"

Section "Install"
    SetOutPath "$INSTDIR"
    File "dist_win\digiFilmLab.exe"
    File /nonfatal "dist_win\*.dll"
    File "dist_win\digifilmlab.py"
    File "dist_win\digifilmlab.ico"
    File "dist_win\README.md"
    File "dist_win\SCENARIO_RANKINGS.md"
    SetOutPath "$INSTDIR\bin"
    File /r "dist_win\bin\*.*"
    SetOutPath "$INSTDIR\profiles"
    File /r "dist_win\profiles\*.*"
    CreateShortCut "$SMPROGRAMS\digiFilmLab.lnk" "$INSTDIR\digiFilmLab.exe" "" "$INSTDIR\digifilmlab.ico"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Uninstall"
    Delete "$SMPROGRAMS\digiFilmLab.lnk"
    RMDir /r "$INSTDIR"
SectionEnd
