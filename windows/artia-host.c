/* Dipanggil Chrome saat Artia Downloader tertutup: buka Artia Downloader.exe di folder yang sama, lalu selesai. */
#include <windows.h>

static int readall(HANDLE h, void *buf, DWORD n) {
    DWORD got, done = 0;
    while (done < n) {
        if (!ReadFile(h, (char *)buf + done, n - done, &got, NULL) || !got) return 0;
        done += got;
    }
    return 1;
}

int main(void) {
    static char msg[4096];
    static WCHAR path[MAX_PATH * 2], cmd[MAX_PATH * 2 + 32];
    DWORD len = 0, out;
    HANDLE in = GetStdHandle(STD_INPUT_HANDLE), so = GetStdHandle(STD_OUTPUT_HANDLE);
    if (!readall(in, &len, 4) || len > sizeof msg || !readall(in, msg, len)) return 1;
    DWORD n = GetModuleFileNameW(NULL, path, MAX_PATH * 2);
    while (n && path[n - 1] != L'\\') n--;
    path[n] = 0;
    wsprintfW(cmd, L"\"%s", path);
    lstrcatW(cmd, L"Artia Downloader.exe\" --background");
    lstrcatW(path, L"Artia Downloader.exe");
    STARTUPINFOW si = {sizeof si};
    PROCESS_INFORMATION pi;
    /* Lepas dari job milik Chrome supaya Artia Downloader tidak ikut ditutup. */
    DWORD fl = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP;
    BOOL ok = CreateProcessW(path, cmd, NULL, NULL, FALSE, fl | CREATE_BREAKAWAY_FROM_JOB, NULL, NULL, &si, &pi)
           || CreateProcessW(path, cmd, NULL, NULL, FALSE, fl, NULL, NULL, &si, &pi);
    const char *reply = ok ? "{\"ok\":true}" : "{\"ok\":false}";
    len = lstrlenA(reply);
    WriteFile(so, &len, 4, &out, NULL);
    WriteFile(so, reply, len, &out, NULL);
    return 0;
}
