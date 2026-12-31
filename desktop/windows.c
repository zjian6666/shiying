/* Native Win32 host. The local Python service is a child owned by this window. */
#ifndef UNICODE
#define UNICODE
#endif
#define _UNICODE
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#include "WebView2.h"

#define CAP 32768
#define CLASS_NAME L"ShiyingDesktopV2"
#define WM_PICK_FOLDER (WM_APP + 1)
#define WM_USE_BROWSER (WM_APP + 2)
#define TIMER 4
#define REOPEN 12
static HWND window, button, address;
static HMODULE loader;
static HANDLE process, job, control, output;
static WCHAR root[CAP], url[128], cache[MAX_PATH + 80];
static BOOL external, quitting;
static ULONGLONG started;
static ICoreWebView2Controller *controller;
static ICoreWebView2 *web;
static EventRegistrationToken nav_token, popup_token, message_token;

static void close_handle(HANDLE *h) {
    if (*h && *h != INVALID_HANDLE_VALUE) CloseHandle(*h);
    *h = NULL;
}

static void stop_engine(void) {
    close_handle(&control);
    if (process && WaitForSingleObject(process, 2500) == WAIT_TIMEOUT)
        TerminateProcess(process, 1);
    close_handle(&job);
    close_handle(&process);
    close_handle(&output);
}

static BOOL start_engine(void) {
    SECURITY_ATTRIBUTES sa = {sizeof(sa), NULL, TRUE};
    HANDLE input = NULL, writer = NULL, err = NULL;
    BOOL ok = FALSE;
    static WCHAR exe[CAP], args[CAP], cwd[CAP];
    if (swprintf(cwd, CAP, L"%ls\\app", root) < 0 ||
        swprintf(exe, CAP, L"%ls\\python\\python.exe", cwd) < 0 ||
        swprintf(args, CAP, L"\"%ls\" -I -B -u -X utf8 \"%ls\\server.py\" --desktop", exe, cwd) < 0)
        return FALSE;
    if (!CreatePipe(&input, &control, &sa, 0) || !CreatePipe(&output, &writer, &sa, 0)) goto done;
    if (!SetHandleInformation(control, HANDLE_FLAG_INHERIT, 0) ||
        !SetHandleInformation(output, HANDLE_FLAG_INHERIT, 0)) goto done;
    err = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    if (err == INVALID_HANDLE_VALUE) goto done;
    STARTUPINFOW si = {0};
    PROCESS_INFORMATION pi = {0};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = input;
    si.hStdOutput = writer;
    si.hStdError = err;
    if (!CreateProcessW(exe, args, NULL, NULL, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED,
                        NULL, cwd, &si, &pi)) goto done;
    process = pi.hProcess;
    job = CreateJobObjectW(NULL, NULL);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits)) ||
            !AssignProcessToJobObject(job, process)) close_handle(&job);
    }
    ok = ResumeThread(pi.hThread) != (DWORD)-1;
    CloseHandle(pi.hThread);
done:
    close_handle(&err);
    close_handle(&input);
    close_handle(&writer);
    return ok;
}

static void size_web(void) {
    RECT rc;
    GetClientRect(window, &rc);
    if (controller) ICoreWebView2Controller_put_Bounds(controller, rc);
    if (button) MoveWindow(button, (rc.right - 180) / 2, rc.bottom / 2 + 40, 180, 40, TRUE);
    if (address) MoveWindow(address, (rc.right - 300) / 2, rc.bottom / 2 - 10, 300, 28, TRUE);
}

static void close_view(void) {
    if (web) {
        ICoreWebView2_remove_NavigationStarting(web, nav_token);
        ICoreWebView2_remove_NewWindowRequested(web, popup_token);
        ICoreWebView2_remove_WebMessageReceived(web, message_token);
        ICoreWebView2_Release(web);
        web = NULL;
    }
    if (controller) {
        ICoreWebView2Controller_Close(controller);
        ICoreWebView2Controller_Release(controller);
        controller = NULL;
    }
}

static void show_browser(void) {
    if (external || quitting) return;
    external = TRUE;
    close_view();
    button = CreateWindowExW(0, L"BUTTON", L"重新打开下载页面", WS_VISIBLE | WS_CHILD | WS_TABSTOP,
                            0, 0, 180, 40, window, (HMENU)(INT_PTR)REOPEN, GetModuleHandleW(NULL), NULL);
    address = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", url,
                            WS_VISIBLE | WS_CHILD | WS_TABSTOP | ES_CENTER | ES_READONLY,
                            0, 0, 300, 28, window, NULL, GetModuleHandleW(NULL), NULL);
    SendMessageW(address, WM_SETFONT, (WPARAM)GetStockObject(DEFAULT_GUI_FONT), TRUE);
    SendMessageW(button, WM_SETFONT, (WPARAM)GetStockObject(DEFAULT_GUI_FONT), TRUE);
    SetWindowPos(window, NULL, 0, 0, 620, 370, SWP_NOMOVE | SWP_NOZORDER);
    size_web();
    InvalidateRect(window, NULL, TRUE);
    ShellExecuteW(window, L"open", url, NULL, NULL, SW_SHOWNORMAL);
}

static void fallback(void) {
    if (!quitting && !external) PostMessageW(window, WM_USE_BROWSER, 0, 0);
}

static void choose_folder(void) {
    if (!web || quitting) return;
    IFileOpenDialog *dialog = NULL;
    if (FAILED(CoCreateInstance(&CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER,
                                 &IID_IFileOpenDialog, (void **)&dialog))) return;
    FILEOPENDIALOGOPTIONS opts = 0;
    IFileOpenDialog_GetOptions(dialog, &opts);
    IFileOpenDialog_SetOptions(dialog, opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST);
    IFileOpenDialog_SetTitle(dialog, L"选择下载目录");
    if (SUCCEEDED(IFileOpenDialog_Show(dialog, window))) {
        IShellItem *item = NULL;
        if (SUCCEEDED(IFileOpenDialog_GetResult(dialog, &item))) {
            PWSTR path = NULL;
            if (SUCCEEDED(IShellItem_GetDisplayName(item, SIGDN_FILESYSPATH, &path))) {
                if (web && !quitting) ICoreWebView2_PostWebMessageAsString(web, path);
                CoTaskMemFree(path);
            }
            IShellItem_Release(item);
        }
    }
    IFileOpenDialog_Release(dialog);
}

/* Each callback object lives for the entire process. */
#define CALLBACK_OBJECT(T, fn, object) \
    static HRESULT STDMETHODCALLTYPE fn##_qi(T *self, REFIID iid, void **out) { \
        if (!out) return E_POINTER; \
        *out = NULL; \
        if (!IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &IID_##T)) return E_NOINTERFACE; \
        *out = self; return S_OK; \
    } \
    static ULONG STDMETHODCALLTYPE fn##_add(T *self) { (void)self; return 2; } \
    static ULONG STDMETHODCALLTYPE fn##_release(T *self) { (void)self; return 1; } \
    static T##Vtbl object##_vtbl = { fn##_qi, fn##_add, fn##_release, fn }; \
    static T object = { &object##_vtbl }

static HRESULT STDMETHODCALLTYPE navigation(ICoreWebView2NavigationStartingEventHandler *self,
                                             ICoreWebView2 *sender, ICoreWebView2NavigationStartingEventArgs *args) {
    (void)self; (void)sender;
    LPWSTR target = NULL;
    if (FAILED(ICoreWebView2NavigationStartingEventArgs_get_Uri(args, &target)) ||
        !target || wcscmp(target, url))
        ICoreWebView2NavigationStartingEventArgs_put_Cancel(args, TRUE);
    CoTaskMemFree(target);
    return S_OK;
}
CALLBACK_OBJECT(ICoreWebView2NavigationStartingEventHandler, navigation, nav_callback);

static HRESULT STDMETHODCALLTYPE popup(ICoreWebView2NewWindowRequestedEventHandler *self,
                                        ICoreWebView2 *sender, ICoreWebView2NewWindowRequestedEventArgs *args) {
    (void)self; (void)sender;
    ICoreWebView2NewWindowRequestedEventArgs_put_Handled(args, TRUE);
    return S_OK;
}
CALLBACK_OBJECT(ICoreWebView2NewWindowRequestedEventHandler, popup, popup_callback);

static HRESULT STDMETHODCALLTYPE web_message(ICoreWebView2WebMessageReceivedEventHandler *self,
                                              ICoreWebView2 *sender, ICoreWebView2WebMessageReceivedEventArgs *args) {
    (void)self; (void)sender;
    LPWSTR from = NULL, message = NULL;
    if (SUCCEEDED(ICoreWebView2WebMessageReceivedEventArgs_get_Source(args, &from)) &&
        from && !wcscmp(from, url) &&
        SUCCEEDED(ICoreWebView2WebMessageReceivedEventArgs_TryGetWebMessageAsString(args, &message)) &&
        message && !wcscmp(message, L"choose-folder")) PostMessageW(window, WM_PICK_FOLDER, 0, 0);
    CoTaskMemFree(from);
    CoTaskMemFree(message);
    return S_OK;
}
CALLBACK_OBJECT(ICoreWebView2WebMessageReceivedEventHandler, web_message, message_callback);

static HRESULT STDMETHODCALLTYPE got_controller(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *self,
                                                 HRESULT result, ICoreWebView2Controller *value) {
    (void)self;
    if (quitting || external) return S_OK;
    if (FAILED(result) || !value) { fallback(); return S_OK; }
    controller = value;
    ICoreWebView2Controller_AddRef(controller);
    if (FAILED(ICoreWebView2Controller_get_CoreWebView2(controller, &web)) || !web) {
        fallback(); return S_OK;
    }
    ICoreWebView2Settings *settings = NULL;
    if (SUCCEEDED(ICoreWebView2_get_Settings(web, &settings))) {
        ICoreWebView2Settings_put_IsStatusBarEnabled(settings, FALSE);
        ICoreWebView2Settings_put_AreDevToolsEnabled(settings, FALSE);
        ICoreWebView2Settings_put_IsWebMessageEnabled(settings, TRUE);
        ICoreWebView2Settings_Release(settings);
    }
    size_web();
    ICoreWebView2Controller_put_IsVisible(controller, TRUE);
    if (FAILED(ICoreWebView2_add_NavigationStarting(web, &nav_callback, &nav_token)) ||
        FAILED(ICoreWebView2_add_NewWindowRequested(web, &popup_callback, &popup_token)) ||
        FAILED(ICoreWebView2_add_WebMessageReceived(web, &message_callback, &message_token)) ||
        FAILED(ICoreWebView2_Navigate(web, url))) fallback();
    return S_OK;
}
CALLBACK_OBJECT(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler, got_controller, controller_callback);

static HRESULT STDMETHODCALLTYPE got_environment(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *self,
                                                 HRESULT result, ICoreWebView2Environment *env) {
    (void)self;
    if (!quitting && !external && (FAILED(result) || !env ||
        FAILED(ICoreWebView2Environment_CreateCoreWebView2Controller(env, window, &controller_callback)))) fallback();
    return S_OK;
}
CALLBACK_OBJECT(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler, got_environment, env_callback);

static void start_view(void) {
    static WCHAR dll[CAP];
    if (FAILED(SHGetFolderPathW(NULL, CSIDL_LOCAL_APPDATA, NULL, SHGFP_TYPE_CURRENT, cache))) {
        fallback(); return;
    }
    wcscat(cache, L"\\Shiying\\WebView2");
    SHCreateDirectoryExW(NULL, cache, NULL);
    if (swprintf(dll, CAP, L"%ls\\WebView2Loader.dll", root) < 0) { fallback(); return; }
    loader = LoadLibraryExW(dll, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!loader) { fallback(); return; }
    typedef HRESULT (STDAPICALLTYPE *CreateEnv)(PCWSTR, PCWSTR, ICoreWebView2EnvironmentOptions *,
        ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *);
    CreateEnv create = (CreateEnv)GetProcAddress(loader, "CreateCoreWebView2EnvironmentWithOptions");
    if (!create || FAILED(create(NULL, cache, NULL, &env_callback))) fallback();
}

static void tick(void) {
    if (quitting) return;
    if (!process || WaitForSingleObject(process, 0) == WAIT_OBJECT_0 ||
        (!url[0] && GetTickCount64() - started > 45000)) {
        KillTimer(window, TIMER);
        MessageBoxW(window, L"下载服务没有正常运行。请将压缩包完整解压到可写目录，运行 SelfCheck.cmd 检查组件，然后重试。",
                    L"拾影", MB_ICONERROR | MB_OK);
        DestroyWindow(window);
        return;
    }
    if (url[0]) {
        if (!controller && !external && GetTickCount64() - started > 60000) fallback();
        return;
    }
    static char line[128] = {0};
    static DWORD pos = 0;
    DWORD available = 0, got;
    if (!PeekNamedPipe(output, NULL, 0, NULL, &available, NULL) || !available) return;
    if (pos >= sizeof(line) - 1 ||
        !ReadFile(output, line + pos, min(available, (DWORD)sizeof(line)-1-pos), &got, NULL)) return;
    pos += got;
    char *newline = strchr(line, '\n');
    if (!newline) return;
    *newline = 0;
    if (newline != line && newline[-1] == '\r') newline[-1] = 0;
    static const char prefix[] = "http://127.0.0.1:";
    if (strncmp(line, prefix, sizeof(prefix)-1) != 0) return;
    char *end = NULL;
    unsigned long port = strtoul(line + sizeof(prefix)-1, &end, 10);
    if (port == 0 || port > 65535 || !end || *end) return;
    swprintf(url, 128, L"http://127.0.0.1:%lu/", port);
    SetTimer(window, TIMER, 800, NULL);
    start_view();
}

static LRESULT CALLBACK main_proc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
    switch (msg) {
    case WM_TIMER: if (w == TIMER) tick(); return 0;
    case WM_SIZE: if (w != SIZE_MINIMIZED && window) size_web(); return 0;
    case WM_DPICHANGED: {
        const RECT *r = (RECT *)l;
        SetWindowPos(hwnd, NULL, r->left, r->top, r->right-r->left, r->bottom-r->top, SWP_NOZORDER | SWP_NOACTIVATE);
        return 0;
    }
    case WM_SETFOCUS:
        if (controller) ICoreWebView2Controller_MoveFocus(controller, COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
        return 0;
    case WM_GETMINMAXINFO: {
        MINMAXINFO *m = (MINMAXINFO *)l;
        m->ptMinTrackSize.x = external ? 500 : 720;
        m->ptMinTrackSize.y = external ? 320 : 540;
        return 0;
    }
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(hwnd, &ps);
        RECT r; GetClientRect(hwnd, &r);
        HFONT previous = SelectObject(dc, GetStockObject(DEFAULT_GUI_FONT));
        SetTextColor(dc, RGB(60,65,74));
        SetBkMode(dc, TRANSPARENT);
        if (external) {
            r.top = r.bottom/2 - 80;
            DrawTextW(dc, L"内置窗口不可用。若浏览器未自动打开，请将下方地址复制到浏览器。\n请保持本窗口打开，关闭后未完成的任务将暂停。",
                      -1, &r, DT_CENTER | DT_NOPREFIX);
        } else {
            DrawTextW(dc, L"正在启动拾影…", -1, &r, DT_SINGLELINE | DT_CENTER | DT_VCENTER | DT_NOPREFIX);
        }
        SelectObject(dc, previous);
        EndPaint(hwnd, &ps);
        return 0;
    }
    case WM_COMMAND:
        if (LOWORD(w) == REOPEN && external) ShellExecuteW(hwnd, L"open", url, NULL, NULL, SW_SHOWNORMAL);
        return 0;
    case WM_PICK_FOLDER: choose_folder(); return 0;
    case WM_USE_BROWSER: show_browser(); return 0;
    case WM_DESTROY:
        quitting = TRUE;
        KillTimer(hwnd, TIMER);
        close_view();
        stop_engine();
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, w, l);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE prev, LPWSTR args, int show) {
    (void)prev; (void)args;
    SetDllDirectoryW(L"");
    HANDLE single = CreateMutexW(NULL, FALSE, L"Local\\ShiyingDesktop-v2");
    if (single && GetLastError() == ERROR_ALREADY_EXISTS) {
        HWND existing = FindWindowW(CLASS_NAME, NULL);
        if (existing) { ShowWindow(existing, SW_RESTORE); SetForegroundWindow(existing); }
        CloseHandle(single);
        return 0;
    }
    DWORD len = GetModuleFileNameW(NULL, root, CAP);
    if (len == 0 || len >= CAP || !wcsrchr(root, L'\\')) return 1;
    *wcsrchr(root, L'\\') = 0;
    if (FAILED(OleInitialize(NULL))) return 1;
    WNDCLASSEXW wc = {0};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = main_proc;
    wc.hInstance = instance;
    wc.hCursor = LoadCursorW(NULL, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    wc.lpszClassName = CLASS_NAME;
    wc.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(101));
    wc.hIconSm = wc.hIcon;
    if (!RegisterClassExW(&wc)) return 1;
    RECT work;
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0);
    int width = min(work.right - work.left, MulDiv(1220, GetDpiForSystem(), 96));
    int height = min(work.bottom - work.top, MulDiv(935, GetDpiForSystem(), 96));
    window = CreateWindowExW(0, CLASS_NAME, L"拾影 · Shiying", WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
        (work.left + work.right - width) / 2, (work.top + work.bottom - height) / 2,
        width, height, NULL, NULL, instance, NULL);
    if (!window) return 1;
    ShowWindow(window, show);
    UpdateWindow(window);
    if (!start_engine()) {
        MessageBoxW(window, L"启动引擎失败。请完整解压所有文件后，再双击 Shiying.exe。", L"拾影", MB_OK | MB_ICONERROR);
        DestroyWindow(window);
        return 1;
    }
    started = GetTickCount64();
    SetTimer(window, TIMER, 60, NULL);
    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    OleUninitialize();
    close_handle(&single);
    return 0;
}
