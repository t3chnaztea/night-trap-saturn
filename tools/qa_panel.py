"""Read the visible RE-1 panel by matching artwork from the owned source disc."""
from dataclasses import dataclass
import struct


def crop(rgb, x, y, w, h, stride=320):
    return b"".join(rgb[(row*stride+x)*3:(row*stride+x+w)*3] for row in range(y,y+h))


def image(packet, palette_packet=None):
    """Independently expand the C1 bit planes into Saturn display colors."""
    w,h=packet[10:12]
    palette=packet[12+w*h*32:]
    # The control panel keeps its Genesis palette active while its floor
    # plan is on screen. The plan still supplies its own tile bank selectors.
    color_planes=palette
    if palette_packet is not None:
        pw,ph=palette_packet[10:12]
        color_planes=palette_packet[12+pw*ph*32:]
    colors=[]
    for bank in range(4):
        for index in range(16):
            channels=[]
            for channel in range(3):
                pos=bank*18+channel*6
                bits=struct.unpack_from(">3H",color_planes,pos)
                level=sum(((plane>>index)&1)<<i for i,plane in enumerate(bits))
                channels.append((level*36)&248)
            colors.append(bytes(channels))
    # RE-1 NT.BIN $405c..$406c writes these active bank-zero entries.
    colors[0]=colors[2]=bytes(3)
    colors[3]=bytes([216])*3
    width=w*8
    pixels=bytearray(width*h*8*3)
    opaque=bytearray(width*h*8)
    for n in range(w*h):
        bank=(palette[72+n//4]>>(6-2*(n%4)))&3
        for i in range(64):
            value=packet[12+n*32+i//2]
            index=(value&15) if i%2 else (value>>4)
            at=(n//w*8+i//8)*width+n%w*8+i%8
            pixels[at*3:at*3+3]=bytes(3) if palette_packet is not None and index==0 else colors[bank*16+index]
            opaque[at]=bool(index)
    return pixels,opaque


@dataclass(frozen=True)
class HUD:
    mode: str
    second: int = -1
    room: int = -1
    caught: int = -1
    possible: int = -1
    color: int = -1
    red: bool = False
    cursor: int = -1
    meter_band: str = ""


class Panel:
    def __init__(self,program,packet,plan):
        self.program=program
        atlas,self.opaque=image(packet)
        self.atlas=atlas
        self.base=bytearray(atlas)
        for n,visible in enumerate(self.opaque):
            if not visible: self.base[3*n:3*n+3]=bytes(3)
        plan,_=image(plan,packet)
        self.map=bytes(plan)
        self.digits={}
        for x,y in [(x,160) for x in (264,272,288,296)]+[(x,y) for x in (240,248) for y in (192,200)]:
            first=207 if y==160 else 240
            patterns={}
            for n in range(10):
                canvas=self.base.copy()
                self.tile(canvas,x,y,first+n)
                patterns[crop(canvas,x,y,8,8)]=n
            if x in (264,240):
                patterns[crop(self.base,x,y,8,8)]=0
            self.digits[x,y]=patterns
        self.codes={}
        for n in range(6):
            canvas=self.base.copy()
            recipe=self.ptr(0x78d2+4*n)
            for i in range(5): self.tile(canvas,216+8*i,160,self.word(recipe+2*i))
            self.codes[crop(canvas,216,160,40,8)]=n
        canvas=self.base.copy()
        for i in range(5): self.tile(canvas,216+8*i,160,self.word(0x786c+2*i))
        self.codes[crop(canvas,216,160,40,8)]=-2
        self.rooms={}
        self.map_labels=set()
        self.cursors={}
        self.maps={}
        for room in range(2,10):
            canvas=self.base.copy()
            # The original room text draws over the mini-map outline.
            x,y=self.position(room,0x7ef8)
            self.sprite(canvas,x,y,self.ptr(0x7aa0+4*(room-2)))
            pause=canvas.copy()
            self.sprite(pause,136,199,self.ptr(0x7994+4*8))
            self.map_labels.add(crop(pause,136,199,56,8))
            self.sprite(canvas,136,199,self.ptr(0x7994+4*(room-2)))
            self.rooms[crop(canvas,136,199,56,8)]=room
            x,y=self.position(room,0x7eb8)
            # Only opaque pixels belong to the cursor. The outline of the tuned
            # room can occupy the same thumbnail.
            mark=bytearray(320*224*3)
            self.tile(mark,x,y,0xfa)
            self.cursors[room]=[(i,bytes(mark[i:i+3])) for i in range(3*(y*320+x),3*((y+7)*320+x+8),3)
                                if any(mark[i:i+3])]
            canvas=bytearray(320*224*3)
            for i in range(136):
                start=((8+i)*320+24)*3
                canvas[start:start+272*3]=plan[i*272*3:(i+1)*272*3]
            x,y=self.position(room,0x7f18)
            self.sprite(canvas,x,y,self.ptr(0x7b86+4*(room-2)))
            self.maps[room]=crop(canvas,24,8,272,136)
        self.map_sample=crop(self.map,0,0,32,8,272)
        self.meters={}
        for level in range(48):
            canvas=self.base.copy()
            for i in range(7):
                self.tile(canvas,200+8*i,176,program[0x7800+(level&~7)+i])
            shades=0x7830 if level<24 else 0x7838 if level<40 else 0x7840
            self.tile(canvas,208+(level&~7),176,program[shades+level%8])
            key=crop(canvas,200,176,56,8)
            self.meters.setdefault(key,level)
        self.modals={}
        for id,mode in [(3,"lost"),(5,"override"),(6,"team"),(8,"swap"),(9,"remove"),(10,"no-checkpoint")]:
            at=self.ptr(0x85c0+4*id)
            left,top,w,h=struct.unpack_from(">4H",program,at)
            canvas=bytearray(320*224*3)
            for i in range(w*h):
                self.tile(canvas,(left+i%w)*8,(top+i//w)*8,self.word(at+10+i*2))
            # Discriminate on the two interior text rows. Transparent exterior
            # tiles can reveal the camera panel underneath the team messages.
            rows=[]
            for y in range(top*8,(top+h)*8):
                for x in range(left*8,(left+w)*8):
                    i=(y*320+x)*3
                    if any(canvas[i:i+3]):
                        rows.append((i,bytes(canvas[i:i+3])))
            self.modals[mode]=rows[::max(1,len(rows)//120)]
        canvas=bytearray(320*224*3)
        for i,c in enumerate("PRESS START"): self.tile(canvas,116+8*i,192,ord(c))
        self.press_start=crop(canvas,116,192,88,8)

    def word(self,offset):
        return struct.unpack_from(">H",self.program,offset)[0]

    def ptr(self,offset):
        return struct.unpack_from(">I",self.program,offset)[0]-0xff0800

    def position(self,room,table):
        x,y=struct.unpack_from(">2H",self.program,table+4*(room-2))
        return x-4,219-y

    def tile(self,canvas,x,y,name):
        tile=(name&2047)-32
        if name&0x8000 or tile<0: return
        sx=(3+tile%32)*8
        sy=(1+tile//32)*8
        for dy in range(8):
            for dx in range(8):
                source=(sy+(7-dy if name&4096 else dy))*320+sx+(7-dx if name&2048 else dx)
                dest=3*((y+dy)*320+x+dx)
                if self.opaque[source]:
                    canvas[dest:dest+3]=self.atlas[3*source:3*source+3]

    def sprite(self,canvas,x,y,offset):
        while self.word(offset):
            left=x
            while name:=self.word(offset):
                self.tile(canvas,left,y,name)
                left+=8
                offset+=2
            offset+=2
            y+=8

    def read(self,frame):
        def digits(x,y):
            return self.digits[x,y].get(crop(frame,x,y,8,8),-1)
        clock=[digits(x,160) for x in (264,272,288,296)]
        if min(clock)<0:
            for mode in ("remove","swap","lost","no-checkpoint"):
                if all(frame[i:i+3]==p for i,p in self.modals[mode]): return HUD(mode)
            if crop(frame,116,192,88,8)==self.press_start: return HUD("start")
            return None
        for mode in ("override","team"):
            if all(frame[i:i+3]==p for i,p in self.modals[mode]):
                return HUD(mode,clock[0]*600+clock[1]*60+clock[2]*10+clock[3])
        def score(y):
            tens,units=digits(240,y),digits(248,y)
            return tens*10+units if min(tens,units)>=0 else -1
        label=crop(frame,136,199,56,8)
        room=self.rooms.get(label,-1)
        color=self.codes.get(crop(frame,216,160,40,8),-1)
        level=self.meters.get(crop(frame,200,176,56,8),-1)
        cursor=next((r for r,pattern in self.cursors.items() if all(frame[i:i+3]==v for i,v in pattern)),-1)
        mode="pause" if label in self.map_labels and crop(frame,24,8,32,8)==self.map_sample and cursor in self.maps and crop(frame,24,8,272,136)==self.maps[cursor] else "play"
        return HUD(mode,clock[0]*600+clock[1]*60+clock[2]*10+clock[3],room,
                   score(200),score(192),color,level>=40,cursor,
                   "" if level<0 else "green" if level<24 else "yellow" if level<40 else "red")
