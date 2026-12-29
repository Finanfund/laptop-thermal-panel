"""Window-close classification is intentionally not persisted in the public build."""
WM_SYSCOMMAND, SC_RESTORE, WM_CLOSE, WM_ENDSESSION = 0x112,0xf120,0x10,0x16
WM_NCLBUTTONDOWN, WM_QUERYENDSESSION, WM_SYSKEYDOWN = 0xa1,0x11,0x104
class CloseTrace:
    def observe(self,*args): pass
    def record(self,*args): pass
    def request(self,*args): pass
