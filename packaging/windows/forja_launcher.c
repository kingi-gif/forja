#define UNICODE
#define _UNICODE
#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <wchar.h>
#include <direct.h>

#define APP_VERSION L"__FORJA_VERSION__"
#define FOOTER_SIZE 16

static int file_exists(const wchar_t *p) {
    DWORD a = GetFileAttributesW(p);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

static void copy_payload(HANDLE hExe, LARGE_INTEGER fileSize, uint64_t payloadSize, const wchar_t *dest) {
    LARGE_INTEGER offset;
    offset.QuadPart = fileSize.QuadPart - FOOTER_SIZE - (LONGLONG)payloadSize;
    HANDLE hOut = CreateFileW(dest, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hOut == INVALID_HANDLE_VALUE) return;
    SetFilePointerEx(hExe, offset, NULL, FILE_BEGIN);
    unsigned char buf[65536];
    uint64_t remaining = payloadSize;
    while (remaining > 0) {
        DWORD want = remaining > sizeof(buf) ? (DWORD)sizeof(buf) : (DWORD)remaining;
        DWORD got = 0;
        if (!ReadFile(hExe, buf, want, &got, NULL) || got == 0) break;
        DWORD wrote = 0;
        WriteFile(hOut, buf, got, &wrote, NULL);
        remaining -= got;
    }
    CloseHandle(hOut);
}

static int run_wait(const wchar_t *cmdline, const wchar_t *cwd) {
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    wchar_t *mutable_cmd = _wcsdup(cmdline);
    if (!mutable_cmd) return -1;
    BOOL ok = CreateProcessW(NULL, mutable_cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, cwd, &si, &pi);
    free(mutable_cmd);
    if (!ok) return -1;
    WaitForSingleObject(pi.hProcess, 120000);
    DWORD code = 1;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return (int)code;
}

int main(void) {
    wchar_t exePath[MAX_PATH];
    if (!GetModuleFileNameW(NULL, exePath, MAX_PATH)) return 1;
    HANDLE hExe = CreateFileW(exePath, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hExe == INVALID_HANDLE_VALUE) return 1;
    LARGE_INTEGER fileSize;
    if (!GetFileSizeEx(hExe, &fileSize) || fileSize.QuadPart < FOOTER_SIZE) { CloseHandle(hExe); return 1; }
    unsigned char footer[FOOTER_SIZE];
    LARGE_INTEGER footPos;
    footPos.QuadPart = fileSize.QuadPart - FOOTER_SIZE;
    SetFilePointerEx(hExe, footPos, NULL, FILE_BEGIN);
    DWORD rd = 0;
    if (!ReadFile(hExe, footer, FOOTER_SIZE, &rd, NULL) || rd != FOOTER_SIZE || memcmp(footer, "FJPAYLD1", 8) != 0) {
        CloseHandle(hExe);
        MessageBoxW(NULL, L"El ejecutable de Forja está incompleto (falta el paquete de la app). Descárgalo de nuevo desde GitHub Releases.", L"Forja", MB_ICONERROR);
        return 1;
    }
    uint64_t payloadSize = 0;
    memcpy(&payloadSize, footer + 8, 8);
    if (payloadSize == 0 || payloadSize > (uint64_t)fileSize.QuadPart - FOOTER_SIZE) { CloseHandle(hExe); return 1; }

    wchar_t localAppData[MAX_PATH];
    if (!GetEnvironmentVariableW(L"LOCALAPPDATA", localAppData, MAX_PATH)) {
        wcscpy(localAppData, L".");
    }
    wchar_t baseDir[MAX_PATH], appDir[MAX_PATH], dataDir[MAX_PATH], stampPath[MAX_PATH], pyDir[MAX_PATH];
    _snwprintf(baseDir, MAX_PATH, L"%ls\\Forja", localAppData);
    _snwprintf(appDir, MAX_PATH, L"%ls\\app", baseDir);
    _snwprintf(dataDir, MAX_PATH, L"%ls\\data", baseDir);
    _snwprintf(stampPath, MAX_PATH, L"%ls\\.version", baseDir);
    _snwprintf(pyDir, MAX_PATH, L"%ls\\python", appDir);
    _wmkdir(baseDir);
    _wmkdir(dataDir);
    _wmkdir(appDir);

    int need_extract = 1;
    wchar_t verBuf[64];
    ZeroMemory(verBuf, sizeof(verBuf));
    HANDLE hStamp = CreateFileW(stampPath, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hStamp != INVALID_HANDLE_VALUE) {
        DWORD got = 0;
        ReadFile(hStamp, verBuf, (DWORD)(sizeof(verBuf) - sizeof(wchar_t)), &got, NULL);
        CloseHandle(hStamp);
        if (wcscmp(verBuf, APP_VERSION) == 0) need_extract = 0;
    }
    wchar_t pythonExe[MAX_PATH], pythonW[MAX_PATH];
    _snwprintf(pythonExe, MAX_PATH, L"%ls\\python.exe", pyDir);
    _snwprintf(pythonW, MAX_PATH, L"%ls\\pythonw.exe", pyDir);
    if (need_extract || !file_exists(pythonExe)) {
        wchar_t tmpDir[MAX_PATH], tmpZip[MAX_PATH];
        GetTempPathW(MAX_PATH, tmpDir);
        _snwprintf(tmpZip, MAX_PATH, L"%lsforja-payload-%lu.zip", tmpDir, (unsigned long)GetCurrentProcessId());
        copy_payload(hExe, fileSize, payloadSize, tmpZip);
        wchar_t cmd[2048];
        _snwprintf(cmd, 2048, L"tar.exe -xf \"%ls\" -C \"%ls\"", tmpZip, appDir);
        int rc = run_wait(cmd, NULL);
        if (rc != 0) {
            _snwprintf(cmd, 2048, L"powershell.exe -NoProfile -ExecutionPolicy Bypass -Command \"Expand-Archive -LiteralPath '%ls' -DestinationPath '%ls' -Force\"", tmpZip, appDir);
            rc = run_wait(cmd, NULL);
        }
        DeleteFileW(tmpZip);
        if (rc != 0 || !file_exists(pythonExe)) {
            CloseHandle(hExe);
            MessageBoxW(NULL, L"No se pudo extraer Forja. Revisa que Windows tenga tar.exe o PowerShell y vuelve a intentar.", L"Forja", MB_ICONERROR);
            return 1;
        }
        HANDLE hOut = CreateFileW(stampPath, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (hOut != INVALID_HANDLE_VALUE) {
            DWORD wrote = 0;
            WriteFile(hOut, APP_VERSION, (DWORD)(wcslen(APP_VERSION) * sizeof(wchar_t)), &wrote, NULL);
            CloseHandle(hOut);
        }
    }
    CloseHandle(hExe);

    SetEnvironmentVariableW(L"PYTHONPATH", appDir);
    const wchar_t *launcher = file_exists(pythonW) ? pythonW : pythonExe;
    wchar_t cmdline[4096];
    _snwprintf(cmdline, 4096, L"\"%ls\" -m forja.launch start --data-dir \"%ls\"", launcher, dataDir);
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessW(launcher, cmdline, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, appDir, &si, &pi)) {
        MessageBoxW(NULL, L"No se pudo iniciar Forja (python embebido no respondió).", L"Forja", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return 0;
}
