; Inno Setup 脚本：将打包好的 PDF 阅读器制作成 Windows 安装程序
; 用 Inno Setup Compiler 编译（ISCC.exe installer.iss）

#define MyAppName "PDF 阅读器"
#define MyAppVersion "1.1.9"
#define MyAppPublisher "zmt"
#define MyAppCopyright "Copyright (C) 2026 zmt"
#define MyAppExeName "PDF阅读器.exe"

[Setup]
AppId={{8F3A2B14-5C7D-4E9A-B2F1-3D6E8A9C0B47}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright={#MyAppCopyright}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=installer
OutputBaseFilename=PDF阅读器安装程序-{#MyAppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
MinVersion=10.0

[Languages]
Name: "chinese"; MessagesFile: "compiler:Default.isl"

[Messages]
; 安装向导欢迎页显示作者署名
WelcomeLabel2=这将把 [name/ver] 安装到您的电脑。%n%n作者：zmt%n%n建议关闭其他应用程序后再继续。

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"; Flags: checkedonce
Name: "associate"; Description: "关联 .pdf 文件（双击 PDF 用本程序打开）"; GroupDescription: "附加任务:"; Flags: checkedonce

[Files]
Source: "dist\PDF阅读器\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; 文件关联（可选任务）
Root: HKA; Subkey: "Software\Classes\.pdf"; ValueType: string; ValueName: ""; ValueData: "zmt.PDFReader"; Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\zmt.PDFReader"; ValueType: string; ValueName: ""; ValueData: "PDF 文档"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\zmt.PDFReader\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\zmt.PDFReader\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
