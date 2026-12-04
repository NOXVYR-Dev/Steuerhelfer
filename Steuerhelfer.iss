#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{E47364D9-9A27-4992-B0E6-21C7BF5B386C}
AppName=Steuerhelfer
AppVersion={#AppVersion}
AppPublisher=Steuerhelfer
DefaultDirName={localappdata}\Programs\Steuerhelfer
DefaultGroupName=Steuerhelfer
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Steuerhelfer-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
UninstallDisplayIcon={app}\Steuerhelfer.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\Steuerhelfer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Steuerhelfer"; Filename: "{app}\Steuerhelfer.exe"
Name: "{autodesktop}\Steuerhelfer"; Filename: "{app}\Steuerhelfer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Steuerhelfer.exe"; Description: "Steuerhelfer starten"; Flags: postinstall nowait skipifsilent
Filename: "{app}\Steuerhelfer.exe"; Flags: nowait skipifnotsilent; Check: UpdaterNeedsInstallerLaunch

[Code]
function UpdaterNeedsInstallerLaunch: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/CLOSEAPPLICATIONS') = 0 then
    begin
      Result := True;
      Exit;
    end;
end;

