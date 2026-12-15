#!/usr/bin/env python3
"""Minimal TapSync/NML Force95 serial protocol (reverse engineered from official NML driver 1.2.46)."""
import os, sys, termios, fcntl, struct, select, time, subprocess, re

IOSSIOSPEED = 0x80045402
BAUD = 1152000
FRAME_PROTOCOL = 0x50
FRAME_SENSOR = 0x53
FRAME_TOUCH = 0x54
FRAME_NAMES = {0x50: 'Protocol', 0x53: 'Sensor', 0x54: 'Touch'}

def read_varint(b, i):
    val = 0; shift = 0
    while True:
        x = b[i]; i += 1
        val |= (x & 0x7f) << shift
        if not (x & 0x80): return val, i
        shift += 7

def varint(n):
    out = bytearray()
    while True:
        x = n & 0x7f; n >>= 7
        if n: out.append(x | 0x80)
        else: out.append(x); return bytes(out)

def field_key(num, wt): return varint((num << 3) | wt)
def f_varint(num, val): return field_key(num, 0) + varint(val)
def f_bytes(num, data): return field_key(num, 2) + varint(len(data)) + data

def decode_fields(b):
    """Return list of (field_no, wire_type, value)."""
    out = []; i = 0
    while i < len(b):
        key, i = read_varint(b, i); fn = key >> 3; wt = key & 7
        if wt == 0: val, i = read_varint(b, i)
        elif wt == 2:
            ln, i = read_varint(b, i); val = b[i:i+ln]; i += ln
        elif wt == 5: val = struct.unpack_from('<I', b, i)[0]; i += 4
        elif wt == 1: val = struct.unpack_from('<Q', b, i)[0]; i += 8
        else: raise ValueError('unsupported wire type %d' % wt)
        out.append((fn, wt, val))
    return out

def get_field(b, num):
    for fn, wt, val in decode_fields(b):
        if fn == num: return val
    return None

def get_fields(b, num):
    return [val for fn, wt, val in decode_fields(b) if fn == num]

def packed_u32(b):
    out = []; i = 0
    while i < len(b):
        v, i = read_varint(b, i); out.append(v)
    return out

def make_frame(ftype, payload):
    body = bytes([ftype]) + struct.pack('<i', len(payload)) + payload
    ck = 0
    for x in body: ck ^= x
    return body + bytes([ck])

def _linux_find_force_port():
    import glob
    cands = sorted(glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*'))
    for p in cands:
        cur = os.path.realpath('/sys/class/tty/%s/device' % os.path.basename(p))
        for _ in range(6):
            try:
                v = open(os.path.join(cur, 'idVendor')).read().strip().lower()
                pid = open(os.path.join(cur, 'idProduct')).read().strip().lower()
                if v == '0483' and pid == '5740': return p
            except Exception: pass
            cur = os.path.dirname(cur)
    for p in cands:
        try:
            out = subprocess.run(['udevadm', 'info', '-q', 'property', '-n', p], capture_output=True, text=True).stdout
            if 'ID_VENDOR_ID=0483' in out and 'ID_MODEL_ID=5740' in out: return p
        except Exception: pass
    if len(cands) == 1: return cands[0]
    return None


def find_force_port():
    """Return the CDC callout device of the NML Force Sensor (VID 0483/PID 5740)."""
    env = os.environ.get('NML_FORCE_PORT')
    if env: return env
    if sys.platform.startswith('linux'):
        return _linux_find_force_port()
    try:
        out = subprocess.run(['ioreg','-r','-c','IOUSBHostDevice','-l','-w','0'], capture_output=True, text=True).stdout
        lines = out.splitlines()
        for i, line in enumerate(lines):
            if 'Force Sensor' not in line: continue
            for j in range(i, min(i + 1200, len(lines))):
                m = re.search(r'"IOCalloutDevice" = "([^"]+)"', lines[j])
                if m: return m.group(1)
                if j > i and '<class IOUSBHostDevice' in lines[j]: break
    except Exception: pass
    cands = sorted(d for d in os.listdir('/dev') if d.startswith('cu.usbmodem'))
    if len(cands) == 1: return '/dev/' + cands[0]
    return None

class NmlDevice:
    def __init__(self, port=None, verbose=False):
        self.verbose = verbose
        deadline = time.time() + 8.0
        last_err = None
        while True:
            self.port = port or find_force_port()
            if self.port:
                try:
                    self.fd = os.open(self.port, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
                    break
                except OSError as e:
                    last_err = e; self.fd = None
            if time.time() >= deadline:
                raise RuntimeError('No Force Sensor serial port found' + (' (%r)' % last_err if last_err else ''))
            time.sleep(0.25)  # tolerate USB re-enumeration windows
        self.buf = b''
        self.xid = 0
        self.sensor_frames = []
        self.other_messages = []
        self._configure()

    def _configure(self):
        if sys.platform.startswith('linux'):
            return self._configure_linux()
        a = termios.tcgetattr(self.fd)
        a[0] = 0; a[1] = 0; a[3] = 0
        a[2] = (a[2] & ~(termios.PARENB | termios.CSTOPB | termios.CSIZE)) | termios.CS8 | termios.CREAD | termios.CLOCAL
        a[6][termios.VMIN] = 0; a[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        fcntl.ioctl(self.fd, IOSSIOSPEED, struct.pack('I', BAUD))
        fcntl.ioctl(self.fd, termios.TIOCMBIS, struct.pack('I', termios.TIOCM_DTR | termios.TIOCM_RTS))
        time.sleep(0.05)
        termios.tcflush(self.fd, termios.TCIOFLUSH)


    def _configure_linux(self):
        a = termios.tcgetattr(self.fd)
        a[0] = 0; a[1] = 0; a[3] = 0
        a[2] = (a[2] & ~(termios.PARENB | termios.CSTOPB | termios.CSIZE)) | termios.CS8 | termios.CREAD | termios.CLOCAL
        a[6][termios.VMIN] = 0; a[6][termios.VTIME] = 0
        b = getattr(termios, 'B1152000', None)
        if b is not None:
            a[4] = b; a[5] = b
            termios.tcsetattr(self.fd, termios.TCSANOW, a)
        else:
            termios.tcsetattr(self.fd, termios.TCSANOW, a)
            self._set_baud_linux2(BAUD)
        fcntl.ioctl(self.fd, getattr(termios, 'TIOCMBIS', 0x5416),
                    struct.pack('I', getattr(termios, 'TIOCM_DTR', 0x002) | getattr(termios, 'TIOCM_RTS', 0x004)))
        time.sleep(0.05); termios.tcflush(self.fd, termios.TCIOFLUSH)

    def _set_baud_linux2(self, baud):
        # Linux termios2 ioctl with BOTHER for arbitrary baud (e.g. 1152000)
        TCGETS2 = 0x802C542A; TCSETS2 = 0x402C542B
        CBAUD = getattr(termios, 'CBAUD', 0x100F); BOTHER = getattr(termios, 'BOTHER', 0x1000)
        buf = bytearray(44)
        fcntl.ioctl(self.fd, TCGETS2, buf)
        iflag, oflag, cflag, lflag = struct.unpack_from('IIII', buf, 0)
        line = buf[16]; cc = bytes(buf[17:36])
        cflag = (cflag & ~(CBAUD | termios.PARENB | termios.CSTOPB | termios.CSIZE)) | BOTHER | termios.CS8 | termios.CREAD | termios.CLOCAL
        fcntl.ioctl(self.fd, TCSETS2, struct.pack('IIIIB19sII', iflag, oflag, cflag, lflag, line, cc, baud, baud))

    def close(self):
        try: os.close(self.fd)
        except Exception: pass

    def __enter__(self): return self
    def __exit__(self, *a): self.close()

    def _pump(self, timeout):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r: return False
        try: d = os.read(self.fd, 262144)
        except BlockingIOError: return False
        if not d: return False
        self.buf += d
        self._drain()
        return True

    def _drain(self):
        frames = []
        while len(self.buf) >= 6:
            if self.buf[0] not in FRAME_NAMES:
                idx = next((i for i, c in enumerate(self.buf) if c in FRAME_NAMES), None)
                if idx is None: self.buf = b''; break
                self.buf = self.buf[idx:]
            ln = struct.unpack('<i', self.buf[1:5])[0]
            if ln < 0 or ln > 262144: self.buf = self.buf[1:]; continue
            total = 6 + ln
            if len(self.buf) < total: break
            pkt = self.buf[:total]; self.buf = self.buf[total:]
            ck = 0
            for x in pkt[:-1]: ck ^= x
            if ck != pkt[-1]: continue
            frames.append((pkt[0], pkt[5:-1]))
        for ft, payload in frames:
            if ft == FRAME_SENSOR: self.sensor_frames.append(payload)
            elif ft == FRAME_PROTOCOL: self.other_messages.append(payload)
        return frames

    def _next_xid(self):
        self.xid = (self.xid + 1) or 1
        return self.xid

    def send_raw(self, payload):
        data = make_frame(FRAME_PROTOCOL, payload)
        view = memoryview(data); sent = 0
        while sent < len(data):
            try: n = os.write(self.fd, view[sent:])
            except BlockingIOError:
                select.select([], [self.fd], [], 0.5); continue
            if n <= 0: raise IOError('serial write returned %d' % n)
            sent += n
        return sent

    def message(self, msg_type, field_no, sub=b'', xid=None):
        if xid is None: xid = self._next_xid()
        payload = f_varint(1, msg_type) + f_varint(2, xid)
        if sub is not None: payload += f_bytes(field_no, sub)
        self.send_raw(payload)
        return xid

    def wait_for_xid(self, xid, timeout=2.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for i, m in enumerate(self.other_messages):
                f = decode_fields(m)
                fx = next((v for n,w,v in f if n == 2), None)
                if fx == xid:
                    return self.other_messages.pop(i)
            self._pump(min(0.05, max(0.001, deadline - time.time())))
        return None

    def request(self, field_no, sub=b'', timeout=2.0, start_type=0):
        xid = self.message(start_type, field_no, sub)
        resp = self.wait_for_xid(xid, timeout)
        if resp is None: raise TimeoutError('no response for request field %d (xid %d)' % (field_no, xid))
        return resp

    def handshake(self, timeout=3.0):
        xid = self._next_xid()
        payload = f_varint(1, 0) + f_varint(2, xid) + f_bytes(3, b'')
        self.send_raw(payload)
        resp = self.wait_for_xid(xid, timeout)
        if resp is None: raise TimeoutError('handshake timed out')
        return resp

def pt_type(resp):
    v = get_field(resp, 1)
    return 0 if v is None else v

def pt_xid(resp): return get_field(resp, 2)

def pt_payload(resp, field_no): return get_field(resp, field_no)

def pt_summary(resp, limit=40):
    """Short human summary of a PTMessage prototype payload."""
    f = decode_fields(resp)
    out = ['type=%s xid=%s' % (pt_type(resp), pt_xid(resp))]
    for n, w, v in f:
        if n in (1, 2): continue
        if w == 2: out.append('field%d len=%d' % (n, len(v)))
        else: out.append('field%d=%s' % (n, v))
    return ' '.join(out[:limit])
