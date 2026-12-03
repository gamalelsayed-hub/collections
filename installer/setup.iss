#ifndef AppVersion
  #define AppVersion "0"
#endif

[Setup]
AppId={{C2DDF7BD-7B9E-4360-A7A4-9A48057F1538}
AppName=برنامج المطابقة والتحصيل
AppVersion={#AppVersion}
AppPublisher=Altameer
DefaultDirName={localappdata}\Programs\Collections
DefaultGroupName=برنامج المطابقة والتحصيل
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=Collections-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
UninstallDisplayIcon={app}\Collections.exe

[Tasks]
Name: "desktopicon"; Description: "أيقونة على سطح المكتب"; Flags: checkedonce

[Files]
Source: "..\dist\Collections\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\برنامج المطابقة والتحصيل"; Filename: "{app}\Collections.exe"
Name: "{userdesktop}\برنامج المطابقة والتحصيل"; Filename: "{app}\Collections.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Collections.exe"; Description: "تشغيل البرنامج"; Flags: nowait postinstall skipifsilent

[Code]
{ The program (and its hidden helper process) is closed before the files are replaced; otherwise Windows answers
  "DeleteFile failed; code 5. Access is denied" on Collections.exe. The data lives in the user's own folder and is
  not touched. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code, Try: Integer;
begin
  for Try := 1 to 3 do
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM Collections.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
  end;
  Result := '';
end;
