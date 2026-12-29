// Minimal cross-arch Windows GUI launcher for digiFilmLab
#include <windows.h>
#include <string>

int WINAPI WinMain(HINSTANCE, HINSTANCE, LPSTR lpCmdLine, int) {
    char exePath[MAX_PATH];
    GetModuleFileNameA(NULL, exePath, MAX_PATH);
    std::string dir(exePath);
    size_t pos = dir.find_last_of("\\/");
    if (pos != std::string::npos) dir = dir.substr(0, pos);

    std::string cmd = "pythonw \"" + dir + "\\digifilmlab.py\"";
    if (lpCmdLine && lpCmdLine[0] != '\0') {
        cmd += " ";
        cmd += lpCmdLine;
    }

    STARTUPINFOA si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    if (!CreateProcessA(NULL, &cmd[0], NULL, NULL, FALSE, 0, NULL, dir.c_str(), &si, &pi)) {
        // Fallback to python.exe if pythonw is unavailable
        std::string cmd2 = "python \"" + dir + "\\digifilmlab.py\"";
        if (lpCmdLine && lpCmdLine[0] != '\0') { cmd2 += " "; cmd2 += lpCmdLine; }
        if (!CreateProcessA(NULL, &cmd2[0], NULL, NULL, FALSE, 0, NULL, dir.c_str(), &si, &pi)) {
            MessageBoxA(NULL,
                "Could not launch Python 3 with PyGObject (GTK3).\n"
                "Please install MSYS2/GTK3 Python or run bin\\digifilmlab-engine.exe from CLI.",
                "digiFilmLab", MB_OK | MB_ICONERROR);
            return 1;
        }
    }
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return 0;
}
