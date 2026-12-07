#ifndef Payload
  #error Payload is required
#endif
#ifndef Output
  #error Output is required
#endif
[Setup]
AppId={{42A4CED6-5F0D-4A6D-AB5D-9B663FCA08C1}
AppName=证迹 ForensicTool
AppVersion=2.17.1
AppPublisher=ForensicTool
AppComments=电子数据取证与案件分析工作台
DefaultDirName={localappdata}\Programs\ForensicTool
DefaultGroupName=证迹 ForensicTool
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Output}
OutputBaseFilename=ForensicTool-2.17.1-Clean-Setup-x64
SetupIconFile={#Payload}\app\assets\app.ico
UninstallDisplayIcon={app}\证迹.exe
Compression=zip/1
SolidCompression=no
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
UninstallDisplayName=证迹 ForensicTool
[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; Flags: checkedonce
[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Excludes: "*.pyc,*.pyo,__pycache__\*,direct_url.json"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userdesktop}\证迹 ForensicTool"; Filename: "{app}\证迹.exe"; WorkingDir: "{app}"; IconFilename: "{app}\app\assets\app.ico"; Tasks: desktopicon; AppUserModelID: "ForensicTool.Desktop"
Name: "{userprograms}\证迹 ForensicTool\证迹 ForensicTool"; Filename: "{app}\证迹.exe"; WorkingDir: "{app}"; IconFilename: "{app}\app\assets\app.ico"; AppUserModelID: "ForensicTool.Desktop"
Name: "{userprograms}\证迹 ForensicTool\卸载证迹"; Filename: "{uninstallexe}"
[Run]
Filename: "{app}\证迹.exe"; Description: "启动证迹 ForensicTool"; Flags: nowait postinstall skipifsilent
[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\证迹.exe"; ValueType: string; ValueData: "{app}\证迹.exe"; Flags: uninsdeletekey
[Messages]
FinishedLabel=证迹已安装完成。案件、报告及模型配置保存在独立数据目录，卸载程序时予以保留。
#include "PrivacyCleanup.iss"
