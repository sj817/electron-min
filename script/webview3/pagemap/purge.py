"""Simulate memory pressure: write the modified page list to the pagefile,
then drop the standby list, so pages that were trimmed from working sets can
only come back from disk (hard faults). Needs an elevated (admin) process.

  python purge.py
"""
import ctypes
import sys
from ctypes import wintypes as wt

ntdll = ctypes.WinDLL('ntdll')
advapi = ctypes.WinDLL('advapi32', use_last_error=True)
k32 = ctypes.WinDLL('kernel32', use_last_error=True)

k32.GetCurrentProcess.restype = wt.HANDLE
advapi.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p]
advapi.AdjustTokenPrivileges.argtypes = [wt.HANDLE, wt.BOOL, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p]
ntdll.NtSetSystemInformation.argtypes = [ctypes.c_int, ctypes.c_void_p, wt.ULONG]

SystemMemoryListInformation = 80
MemoryFlushModifiedList = 3
MemoryPurgeStandbyList = 4


class LUID(ctypes.Structure):
  _fields_ = [('LowPart', wt.DWORD), ('HighPart', wt.LONG)]


class TOKEN_PRIVILEGES(ctypes.Structure):
  _fields_ = [('PrivilegeCount', wt.DWORD), ('Luid', LUID), ('Attributes', wt.DWORD)]


def enable(name):
  token = wt.HANDLE()
  if not advapi.OpenProcessToken(k32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(token)):
    raise ctypes.WinError(ctypes.get_last_error())
  luid = LUID()
  if not advapi.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
    raise ctypes.WinError(ctypes.get_last_error())
  tp = TOKEN_PRIVILEGES(1, luid, 0x2)
  advapi.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
  if ctypes.get_last_error():
    raise SystemExit(f'cannot enable {name} (run elevated)')


def command(cmd):
  value = ctypes.c_int(cmd)
  status = ntdll.NtSetSystemInformation(SystemMemoryListInformation, ctypes.byref(value), ctypes.sizeof(value))
  if status:
    raise SystemExit(f'NtSetSystemInformation({cmd}) failed: {status & 0xffffffff:#x}')


def main():
  enable('SeProfileSingleProcessPrivilege')
  command(MemoryFlushModifiedList)
  command(MemoryPurgeStandbyList)
  print('flushed modified list, purged standby list')


if __name__ == '__main__':
  sys.exit(main())
