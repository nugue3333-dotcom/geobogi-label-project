#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include <stdio.h>
typedef int (__cdecl *PythonMain)(int, wchar_t **);
static int failure(const wchar_t *what) {
    wchar_t line[800];
    swprintf(line, 800, L"%ls\n\n압축을 모두 풀고 실행 파일과 app, runtime, tools 폴더를 함께 두세요.", what);
    MessageBoxW(NULL,line,L"채움LAB R5.9  |  실행 점검",MB_ICONERROR|MB_OK);
    return 2;
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE previous,PWSTR args,int show) {
    wchar_t exe[32768],dir[32768],runtime[32768],python[32768],target[32768];
    DWORD n=GetModuleFileNameW(NULL,exe,32768);
    if(!n || n>=32500) return failure(L"실행 경로를 확인하세요.");
    wcscpy(dir,exe);
    wchar_t *end=wcsrchr(dir,L'\\');
    if(!end) return failure(L"설치 위치를 확인하세요.");
    *end=0;
    swprintf(runtime,32768,L"%ls\\runtime",dir);
    swprintf(python,32768,L"%ls\\python312.dll",runtime);
    swprintf(target,32768,L"%ls\\app\\start_r5.py",dir);
    if(!SetCurrentDirectoryW(dir) || GetFileAttributesW(target)==INVALID_FILE_ATTRIBUTES)
        return failure(L"도안 프로그램 파일을 찾을 수 없습니다.");
    if(!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32|LOAD_LIBRARY_SEARCH_USER_DIRS)
       || !AddDllDirectory(runtime))
        return failure(L"Windows 10 이상 64비트 환경을 확인하세요.");
    HMODULE lib=LoadLibraryExW(python,NULL,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if(!lib) return failure(L"내장 Python 3.12를 불러오지 못했습니다.");
    PythonMain run=(PythonMain)(void*)GetProcAddress(lib,"Py_Main");
    if(!run) return failure(L"내장 Python 진입점을 찾지 못했습니다.");
    wchar_t *argv[]={exe,L"-I",L"-B",L"-X",L"utf8",target,NULL,NULL};
    int argc=6;
    if(!wcscmp(args,L"--check")) argv[argc++]=L"--check";
    if(!wcscmp(args,L"--gemini")) argv[argc++]=L"--gemini";
    if(!wcscmp(args,L"--demo")) argv[argc++]=L"--demo";
    if(!wcscmp(args,L"--hri-demo")) argv[argc++]=L"--hri-demo";
    if(!wcscmp(args,L"--compare")) argv[argc++]=L"--compare";
    if(!wcscmp(args,L"--field")) argv[argc++]=L"--field";
    if(!wcscmp(args,L"--device")) argv[argc++]=L"--device";
    if(!wcscmp(args,L"--bench")) argv[argc++]=L"--bench";
    if(!wcscmp(args,L"--relay")) argv[argc++]=L"--relay";
    if(!wcscmp(args,L"--migration")) argv[argc++]=L"--migration";
    int rc=run(argc,argv);
    if(rc && rc!=3) return failure(L"시험본을 시작하지 못했습니다. R5_Check.cmd로 구성 요소를 확인하세요.");
    return rc;
}
