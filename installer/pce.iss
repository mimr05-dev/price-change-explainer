; Inno Setup script: builds PriceChangeExplainer-Setup-<version>.exe from dist\PriceChangeExplainer
; iscc /DAppVersion=1.0.0 installer\pce.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6E0F3A52-6C7E-4D0B-9B2C-5A1D0C3E7F01}
AppName=Price Change Explainer
AppVersion={#AppVersion}
AppPublisher=Mohamed Irsshad (student project)
DefaultDirName={autopf}\PriceChangeExplainer
DefaultGroupName=Price Change Explainer
OutputDir=..\dist
OutputBaseFilename=PriceChangeExplainer-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayName=Price Change Explainer

[Files]
Source: "..\dist\PriceChangeExplainer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Price Change Explainer"; Filename: "{app}\PriceChangeExplainer.exe"
Name: "{group}\Uninstall Price Change Explainer"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Price Change Explainer"; Filename: "{app}\PriceChangeExplainer.exe"

[Run]
Filename: "{app}\PriceChangeExplainer.exe"; Description: "Start Price Change Explainer"; Flags: nowait postinstall skipifsilent

[Code]
// Updating keeps the user's settings and logs (they live in %APPDATA%\PriceChangeExplainer).
// Uninstalling asks whether to remove them too; the default answer is No.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if MsgBox('Also remove my data (settings and run log)?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{userappdata}\PriceChangeExplainer'), True, True, True);
end;
