; Bộ cài "Đổi tên và cắt ảnh" – Inno Setup 6.5+
; Tạo file cài đặt:  ISCC.exe installer\setup.iss   (hoặc chạy build_setup.bat ở thư mục gốc)
; Trước đó phải có dist\DoiTenVaCatAnh\ do PyInstaller tạo (installer\app.spec).

#define AppName "Đổi tên và cắt ảnh"
#define AppVersion "1.4.3"
#define AppExe "DoiTenVaCatAnh.exe"
#define Img "..\assets\installer"

[Setup]
; Giữ nguyên AppId của bản cài trước (27/11) để bản mới cài đè lên, không tạo hai bản song song
AppId={{8E4B2C1A-5D7F-4B0E-9A61-3C2F7D1E0B42}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
VersionInfoVersion={#AppVersion}.0
VersionInfoDescription=Bộ cài {#AppName}
VersionInfoProductName={#AppName}

; Mặc định cài cho riêng người dùng: không cần quyền quản trị, không hiện hộp UAC.
; Hộp chọn chế độ cho phép cài cho mọi người dùng; máy đã có bản cũ thì tự theo chế độ của bản cũ.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UsePreviousPrivileges=yes
DefaultDirName={autopf}\DoiTenVaCatAnh
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableDirPage=no
ShowLanguageDialog=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no

; Giao diện
WizardStyle=modern
WizardSizePercent=115
WizardImageFile={#Img}\wizard_100.bmp,{#Img}\wizard_150.bmp,{#Img}\wizard_200.bmp,{#Img}\wizard_250.bmp
WizardSmallImageFile={#Img}\wizard_small_100.bmp,{#Img}\wizard_small_150.bmp,{#Img}\wizard_small_200.bmp,{#Img}\wizard_small_250.bmp
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}

; Đầu ra
OutputDir=..\release
OutputBaseFilename=Setup-DoiTenVaCatAnh-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "vi"; MessagesFile: "compiler:Default.isl,Vietnamese.isl"

[Messages]
WelcomeLabel2=Trình cài đặt sẽ đưa [name/ver] vào máy tính của bạn chỉ trong vài bước.%n%nPhần mềm chạy hoàn toàn trên máy của bạn: đổi tên file hàng loạt có xem trước và hoàn tác, kiểm tra quy chuẩn đặt tên, đóng dấu, chỉnh màu và cắt ảnh cả thư mục.%n%nBạn nên đóng các phần mềm khác trước khi tiếp tục.
BeveledLabel={#AppName} {#AppVersion}

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Khi cài đè bản cũ: dọn thư viện cũ để không lẫn tệp giữa hai phiên bản
Type: filesandordirs; Name: "{app}\_internal"
; Bản 27/11 dùng tên exe có dấu và một thư mục riêng trong Start Menu
Type: files; Name: "{app}\{#AppName}.exe"
Type: filesandordirs; Name: "{autoprograms}\{#AppName}"

[Files]
Source: "..\dist\DoiTenVaCatAnh\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
