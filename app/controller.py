import socket, queue, threading, time, logging, os
from logging.handlers import RotatingFileHandler
import system_integration as system
import haylou_protocol as p
from presence import connected_s40

log = logging.getLogger('s40')
log.setLevel(logging.INFO)
os.makedirs(os.path.dirname(system.CONFIG_PATH), exist_ok=True)
handler = RotatingFileHandler(os.path.join(os.path.dirname(system.CONFIG_PATH),'conexao.log'),
                              maxBytes=500000, backupCount=2, encoding='utf8')
handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
log.addHandler(handler)

def presets(cfg):
    return [(key,True) for key in ('multi','game') if cfg.get('auto_'+key,True)]

class RfcommWorker:
    def __init__(self,status,batt,mode,game,on_multi,on_wind,addr,on_device,arrival,report):
        self.status,self.on_batt,self.mode,self.game = status,batt,mode,game
        self.multi,self.wind,self.addr,self.save = on_multi,on_wind,addr,on_device
        self.arrival,self.report = arrival,report
        self.q = queue.Queue()
        self.retry = threading.Event()
        self.online = False
        self.sn = 15
        self.multi_request=None

    def send(self,key,val=None):
        if key=='force_reconnect':
            self.retry.set()
        elif self.online:
            self.q.put((key,val))

    def write(self,s,key,val):
        self.sn = sn = self.sn%254+1
        if key=='eq_hw':
            method,data,_ = val
            frame = (p.build_set_eq_preset if method=='basic' else p.build_send_eq_market)(data,sn)
        else:
            frame = getattr(p,'build_set_'+key)(val,sn)
        if key=='multi': self.multi_request=(sn,bool(val))
        s.sendall(frame)
        log.info('sent %s', key)
        if key in ('game','multi'):
            self.report(key,bool(val),False)
        time.sleep(.38)

    def receive(self,frame):
        if len(frame)<11: return
        if frame[4]==8 and len(frame)==12 and self.multi_request:
            sn,value=self.multi_request
            if frame[8]==sn and frame[7]==0:
                self.multi_request=None
                log.info('multi acknowledged %s',value)
                self.report('multi',value,True)
        if frame[4] in (2,14):
            battery = p.parse_battery(frame)
            if battery is not None: self.on_batt(battery)
        if frame[4] in (9,14):
            mode = p.parse_anc_mode(frame)
            if mode is not None: self.mode(mode)
        game = p.parse_game_mode(frame)
        if game is not None:
            log.info('game readback %s',game)
            self.game(game)
            self.report('game',game,True)
        wind = p.parse_attr(frame,p.ORD_WIND)
        if wind in (0,1): self.wind(bool(wind))

    def session(self,s,addr):
        s.settimeout(8)
        s.connect((addr,10))
        self.multi_request=None
        s.settimeout(1)
        for key,val in presets(system.load_config()):
            self.write(s,key,val)
        self.online=True
        self.status('ready')
        buf=b''
        poll=check=miss=0
        while not self.retry.is_set():
            now=time.monotonic()
            if now>=check:
                miss = 0 if connected_s40(addr) else miss+1
                if miss>=2: return False
                check=now+1.5
            if not self.q.empty():
                self.write(s,*self.q.get())
                poll=0
            if now>=poll:
                s.sendall(p.build_get_battery())
                time.sleep(.12)
                s.sendall(p.build_get_all())
                poll=now+35
            s.settimeout(.25)
            try: chunk=s.recv(2048)
            except TimeoutError: continue
            if not chunk: raise ConnectionError()
            buf+=chunk
            while p.FOOTER in buf:
                packet,_,buf=buf.partition(p.FOOTER)
                start=packet.find(p.HEADER)
                if start>=0: self.receive(packet[start:]+p.FOOTER)
            if len(buf)>16384: buf=b''
        return True

    def run(self):
        active=False
        delay=1
        while True:
            try:
                self.retry.clear()
                addr=connected_s40(self.addr)
                if not addr:
                    active=False
                    delay=1
                    self.status('idle')
                    self.retry.wait(1.6)
                    continue
                if not active:
                    active=True
                    log.info('Bluetooth connected')
                    if not self.addr:
                        self.save(addr,'HAYLOU S40')
                        self.addr=addr
                    if system.load_config().get('open_on_connect',True): self.arrival()
                self.status('link')
                with socket.socket(32,socket.SOCK_STREAM,3) as s:
                    active=self.session(s,addr)
                delay=1
            except Exception as exc:
                log.warning('retry %s %s',type(exc).__name__,getattr(exc,'errno',''))
                self.online=False
                self.status('retry')
                self.retry.wait(delay)
                delay=min(8,delay*2)
            finally:
                self.online=False
                while not self.q.empty(): self.q.get()
