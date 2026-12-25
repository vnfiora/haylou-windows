"""Detect only connected, paired Classic Bluetooth S40 devices without an inquiry."""
import ctypes as c
from ctypes import wintypes as w

class Search(c.Structure):
    _fields_ = [('size',w.DWORD),('authenticated',w.BOOL),('remembered',w.BOOL),
                ('unknown',w.BOOL),('connected',w.BOOL),('inquiry',w.BOOL),
                ('timeout',c.c_ubyte),('radio',w.HANDLE)]

class Device(c.Structure):
    _fields_ = [('size',w.DWORD),('addr',c.c_ulonglong),('kind',w.DWORD),
                ('connected',w.BOOL),('remembered',w.BOOL),('authenticated',w.BOOL),
                ('seen',w.WORD*8),('used',w.WORD*8),('name',w.WCHAR*248)]

def connected_s40(preferred=None):
    api = c.WinDLL('bthprops.cpl', use_last_error=True)
    first = api.BluetoothFindFirstDevice
    first.argtypes = (c.POINTER(Search),c.POINTER(Device))
    first.restype = w.HANDLE
    api.BluetoothFindNextDevice.argtypes = (w.HANDLE,c.POINTER(Device))
    api.BluetoothFindDeviceClose.argtypes = (w.HANDLE,)
    options = Search(c.sizeof(Search),False,False,False,True,False,0,None)
    info = Device(c.sizeof(Device))
    handle = first(c.byref(options),c.byref(info))
    if not handle:
        return None
    try:
        while True:
            address = info.addr.to_bytes(8,'big')[-6:].hex(':').upper()
            paired = info.authenticated or info.remembered
            matches = address == preferred.upper() if preferred else info.name.strip().upper() == 'HAYLOU S40'
            if info.connected and paired and matches:
                return address
            if not api.BluetoothFindNextDevice(handle,c.byref(info)):
                return None
    finally:
        api.BluetoothFindDeviceClose(handle)

