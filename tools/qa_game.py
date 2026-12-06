#!/usr/bin/env python3
"""Script normal Saturn controls using the rendered HUD. Keep a receipt for each route."""
import argparse
import array
from contextlib import ExitStack
from dataclasses import dataclass
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile

from qa_rooms import ROOT, original_m4, track_file
from qa_m2 import sha, mix_reference
from sga import iter_chunks
from sga_video import Decoder
from timeline import trap_rows

# Fingerprint of the room and capture credit for each of Hopkins's 83 FAQ
# moves, including the four code observations. Facts are stored as byte pairs.
FAQ_MOVES = "df56f517214246c39580ab755d1c380d24c976ea721694ce1cc6e0a4aa0e8b33"
START = 8
LEFT, RIGHT, UP = 64, 128, 16
A, B, C = 1, 256, 2048  # Beetle maps libretro B, A, R1 onto Saturn A, B, C.
BREAK = 48360
NAMES = ("GREEN","RED","YELLOW","PURPLE","ORANGE","BLUE")
COLORS = (0x93e4,0x8cff,0x83ff,0xe99f,0x825f,0xfd48)
# The original NT.BIN calls for four code announcements. These colors are
# the fixed-seed profile's expected draws in that order.
ANNOUNCE = ((20400,6,1),(32364,4,2),(49020,6,4),(51308,4,1))
APPLY = ((21600,1),(33000,2),(50160,4),(51564,1))
DIGITS = [(14,17,19,21,25,17,14),(4,12,4,4,4,4,14),(14,17,1,2,4,8,31),
          (30,1,1,14,1,1,30),(2,6,10,18,31,2,2),(31,16,16,30,1,1,30),
          (14,16,16,30,17,17,14),(31,1,2,4,8,8,8),(14,17,17,14,17,17,14),
          (14,17,17,15,1,1,14)]
LETTERS = {"S":(15,16,16,14,1,1,30), "D":(30,17,17,17,17,17,30),
           "P":(30,17,17,30,16,16,16), "I":(14,4,4,4,4,4,14),
           "G":(14,17,16,23,17,17,15), "M":(17,27,21,21,17,17,17),
           "N":(17,25,25,21,19,19,17), "A":(14,17,17,31,17,17,17), "T":(31,4,4,4,4,4,4)}
MODES = {"S":"title","A":"play","D":"map","P":"pause","I":"swap","G":"lost","M":"won","N":"no-checkpoint"}
COLOR555 = bytes(i & 248 for i in range(256))


def glyph(rows):
    return sum(bits << (5*(6-y)) for y,bits in enumerate(rows))


GLYPHS = {glyph(rows):n for n,rows in enumerate(DIGITS)}
ALPHABET = {glyph(rows):c for c,rows in LETTERS.items()}


def rgb(word):
    return ((word&31)<<19) | (((word>>5)&31)<<11) | (((word>>10)&31)<<3)


@dataclass(frozen=True)
class HUD:
    mode: str
    second: int
    room: int
    caught: int
    possible: int
    color: int
    red: bool


def parse_hud(words):
    if len(words) < 15:
        return None
    room, color, red = int(words[3]),int(words[4],16),int(words[5])
    letters = [ALPHABET.get(int(s,16)) for s in words[6].split("/")]
    mode = MODES.get(letters[0])
    if mode == "title" and letters[1] == "A":
        mode = "save-failed"
    values = [GLYPHS.get(int(x,16)) for x in words[7:15]]
    colors = tuple(rgb(c) for c in COLORS)
    if mode is None or None in values or color not in colors or room not in range(2,10):
        return None
    mm,ss,caught,possible = [a*10+b for a,b in zip(values[::2],values[1::2])]
    return HUD(mode, mm*60+ss, room,caught,possible, colors.index(color),bool(red))


class Session:
    def __init__(self, host, content, folder, core, bios, checkpoint=None):
        folder.mkdir()
        self.folder = folder
        if checkpoint is not None:
            shutil.copyfile(checkpoint,folder/"backup-in.srm")
        self.log = (folder/"core.log").open("w")
        self.trace = (folder/"inputs.tsv").open("w")
        self.process = subprocess.Popen(["nice",host,core,content,bios.parent,folder,"115000","0","0","game"],
                                        cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.log, text=True, bufsize=1)
        self.field = -1
        self.state = self.digest = None
        self.last_change = 0
        self.voice = False
        self.proof = False

    @property
    def tick(self):
        return self.state.second*60 + min(59,self.field-self.last_change)

    def step(self, mask=0, flags=0):
        if self.voice: flags |= 16
        if self.proof: flags |= 1
        self.process.stdin.write(f"{mask:x} {flags}\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        words = line.split()
        self.field += 1
        if len(words)<3 or words[0]!="hud" or int(words[1])!=self.field or int(words[2],16)!=mask:
            raise ValueError(f"lost normal controller/video stream at field {self.field}: {line[:120]!r}")
        state = parse_hud(words)
        if state and (not self.state or state.second!=self.state.second or state.mode!=self.state.mode):
            self.last_change = self.field
        if mask or state != self.state:
            print(self.field,mask,state,sep="\t",file=self.trace,flush=True)
        self.state = state
        self.digest = words[15] if len(words)>15 else None
        return state

    def until(self, predicate, limit, description):
        for _ in range(limit):
            if self.state and predicate(self.state):
                return
            self.step()
        raise ValueError(f"field {self.field}: {description}; last visible HUD {self.state}")

    def pulse(self, button):
        for _ in range(4): self.step(button)
        for _ in range(4): self.step()

    def select(self, room, color):
        for _ in range(12):
            s = self.state
            if not s or s.mode not in ("map","play"):
                raise ValueError(f"field {self.field}: camera control unavailable: {s}")
            if s.room == room and s.color == color:
                return
            button = 0
            if (s.room-2)//4 != (room-2)//4:
                button |= UP
            dx = ((room-2)%4 - (s.room-2)%4) % 4
            if dx: button |= LEFT if dx==3 else RIGHT
            if s.color != color: button |= C
            self.pulse(button)
        raise ValueError(f"camera {room} or color {color} did not appear: {self.state}")

    def finish(self):
        self.process.stdin.write("0 4\n")
        self.process.stdin.flush()
        self.process.communicate(timeout=30)
        if self.process.returncode:
            raise ValueError(f"emulator cleanup failed with status {self.process.returncode}")

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait()
        self.trace.close()
        self.log.close()
        self.process.stdin.close()
        self.process.stdout.close()


def data(spans, name):
    disc,sector,size=spans[name]
    return disc.read(sector,size)


def movie_hash(pic,w,h):
    if w>320 or h>176: raise ValueError("proof crop exceeds the video viewport")
    pic=pic.translate(COLOR555)
    side=bytes((320-w)//2*3)
    pad=bytes(320*3*((176-h)//2))
    digest=hashlib.sha256(pad)
    for y in range(h):
        digest.update(side+pic[y*w*3:(y+1)*w*3]+side)
    digest.update(pad)
    return digest.hexdigest()


def clip_proofs(spans, name, count=50):
    decoded=Decoder()
    hashes=set()
    for c in iter_chunks(data(spans,name)):
        if c.kind!=0x81: continue
        pic=decoded.decode(c)
        hashes.add(movie_hash(pic,*decoded.size))
        count-=1
        if not count: break
    if not hashes: raise ValueError(f"no RGB proof in {name}")
    return hashes


def get_moves(spans):
    traps=[t for t in trap_rows(data(spans,"NTTS.BIN"),data(spans,"NT.BIN")) if t["perfect"]]
    moves=[(t["cut_tick"],t["room"],t["count"],t) for t in traps]
    moves.extend((tick,room,0,None) for tick,room,_ in ANNOUNCE)
    moves.sort()
    if len(moves)!=83 or sum(m[2] for m in moves)!=95 or hashlib.sha256(
            bytes(v for _,room,count,_ in moves for v in (count,room))).hexdigest()!=FAQ_MOVES:
        raise ValueError("generated moves differ from the 83-move FAQ room and credit sequence")
    return moves


def begin_game(session, spans, receipt, *, resume=None, ui=False):
    session.until(lambda h:h.mode=="title", 1800, "title HUD did not render")
    if session.state.second != 0 and resume is None:
        raise ValueError(f"title clock already at {session.state.second}s; expected fixed seed 1")
    session.pulse(START)
    session.until(lambda h:h.mode=="play",300,"START did not enter gameplay")
    if resume:
        for attr in ("second","room","caught","possible","color"):
            if getattr(session.state,attr)!=resume[attr]:
                raise ValueError(f"disc 2 restored incorrect {attr}: {session.state}")
        return
    if session.state.room!=8 or session.state.caught!=0 or session.state.color!=5:
        raise ValueError(f"unexpected opening HUD: {session.state}")
    if ui:
        session.pulse(A)
        session.until(lambda h:h.mode=="map",30,"map did not open")
        packet=data(spans,"FLORPLAN.BIN")
        size=struct.unpack_from(">H",packet,2)[0]
        with tempfile.NamedTemporaryFile(dir=session.folder) as still:
            still.write(packet[:size+4])
            still.flush()
            picture=subprocess.check_output(["nice","ffmpeg","-v","error","-f","sga","-i",still.name,
                                             "-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","pipe:1"])
        if len(picture)!=272*136*3: raise ValueError("invalid original floor plan")
        digest=hashlib.sha256(picture.translate(COLOR555)).hexdigest()
        for _ in range(15):
            session.step(flags=32)
            if session.digest==digest: break
        else: raise ValueError("map scanout differs from original floor plan")
        receipt["map_sha256"]=digest
        session.select(2,5)
        session.pulse(A)
        session.until(lambda h:h.mode=="play" and h.room==2,30,"map did not close on chosen room")
        session.step(flags=32)
        if session.digest==digest: raise ValueError("floor plan still covers gameplay after closing map")
        session.pulse(START)
        session.until(lambda h:h.mode=="pause",30,"pause prompt missing")
        stopped=session.state
        for _ in range(145):
            if session.step()!=stopped: raise ValueError("HUD clock or state changed during pause")
        session.pulse(START)
        session.until(lambda h:h.mode=="play",30,"START did not resume")
        session.until(lambda h:h.second>stopped.second,150,"resumed clock did not advance")


def swap(session, receipt):
    state=session.state
    if not state or state.mode!="swap" or state.second!=BREAK//60:
        raise ValueError(f"expected saved-checkpoint prompt at 13:26, got {state}")
    receipt["checkpoint"]={k:getattr(state,k) for k in ("room","color","second","possible","caught")}
    session.step(flags=2|8)
    checkpoint=session.folder/"backup-out.srm"
    if checkpoint.stat().st_size!=32768 or not any(tag in checkpoint.read_bytes()
            for tag in (b"NIGHTTRAP0A",b"NIGHTTRAP0B")):
        raise ValueError("BIOS backup RAM did not contain a Night Trap record")
    receipt["checkpoint_sha256"]=sha(checkpoint)
    for _ in range(300): session.step()
    session.pulse(START)
    session.until(lambda h:h.mode=="play",360,"disc 2 did not resume")
    after=session.state
    if (after.caught,after.possible,after.room,after.color)!=(state.caught,state.possible,state.room,state.color):
        raise ValueError("disc change lost live game state")


def wait_tick(session, tick, receipt):
    remaining=max(600,tick-(session.state.second*60)+900)
    for _ in range(remaining):
        h=session.state
        if h and h.mode=="swap":
            swap(session,receipt)
        elif h and h.mode=="play":
            if session.tick>=tick: return
            session.step()
        else:
            raise ValueError(f"before tick {tick}: unexpected visible HUD {h} at field {session.field}")
    raise ValueError(f"clock failed to reach {tick}: {session.state}")


def template_match(raw, template):
    # Anchor using a loud central window. Validate independently at two
    # other source positions. Other mixed audio is allowed at normal gain.
    length=len(template)
    if len(raw)<length//2 or length<5000:
        raise ValueError("insufficient audio for code word")
    width=1100
    positions=range(length//8, 5*length//8, width)
    start=max(positions,key=lambda p:sum(v*v for v in template[p:p+width:8]))
    def correlation(pos,origin,stride):
        ref=template[pos:pos+width:stride]
        obs=raw[origin+pos:origin+pos+width:stride]
        if len(obs)!=len(ref): return 0.
        numerator=sum(x*y for x,y in zip(ref,obs))
        denom=sum(x*x for x in ref)*sum(y*y for y in obs)
        return numerator/math.sqrt(denom) if denom else 0.
    offsets=range(-start, len(raw)-start-width)
    rough=max(offsets,key=lambda offset:correlation(start,offset,19))
    origin=max(range(rough-4,rough+5),key=lambda offset:correlation(start,offset,5))
    # Use every voiced 25 ms window with enough nonzero source signal.
    good=[]
    for pos in range(width,length-width,width):
        if origin+pos<0 or origin+pos+width>len(raw): continue
        if max(map(abs,template[pos:pos+width:4]))<1500: continue
        good.append(correlation(pos,origin,4))
    if len(good)<3 or statistics.median(good)<0.80:
        raise ValueError(f"spoken code did not match owned word (voiced windows {len(good)}, correlations {good[:10]})")
    return round(statistics.median(good),4),origin


def check_words(session,spans,voice_rows):
    if not voice_rows: return
    ranges=[(e["first_field"],e["last_field"],array.array("h")) for e in voice_rows]
    with (session.folder/"voices.raw").open("rb") as fp:
        while header:=fp.read(8):
            field,count=struct.unpack("=II",header)
            pcm=array.array("h")
            pcm.frombytes(fp.read(count*4))
            if len(pcm)!=count*2: raise ValueError("short sampled audio field")
            for start,end,samples in ranges:
                if start<=field<=end:
                    samples.extend(pcm[::2])
                    break
    for (_,_,samples),record in zip(ranges,voice_rows):
        source=array.array("b")
        for c in iter_chunks(data(spans,record["file"])):
            if c.kind==0xa1:
                payload=c.data[8:]
                if payload[-1]==0: payload=payload[:-1]
                source.extend((s&127) if s&128 else -s for s in payload)
        template=mix_reference(source)
        if "pause_fields" not in record:
            record["median_window_correlation"]=template_match(samples,template)[0]
            continue
        # Use disjoint source fragments. A clue that restarts from sample zero
        # can match both fragments, but their relative origins reveal the replay.
        begin,end=record["pause_fields"]
        pairs_per_field=len(samples)/(record["last_field"]-record["first_field"]+1)
        index=lambda field:round((field-record["first_field"])*pairs_per_field)
        head=len(template)//4
        tail=len(template)*3//5
        head_corr,head_origin=template_match(samples[:index(begin)],template[:head])
        tail_corr,tail_origin=template_match(samples[index(end):],template[tail:3*len(template)//4])
        lost=(index(end)+tail_origin-tail-head_origin)/pairs_per_field-(end-begin)
        if abs(lost)>5:
            raise ValueError(f"resumed speech shifted by {lost:.1f} fields")
        quiet=samples[index(begin+10):index(end-10)]
        if not quiet or max(map(abs,quiet))>8:
            raise ValueError("speech or camera audio continued while paused")
        record.update(before_pause_correlation=head_corr,after_resume_correlation=tail_corr,
                      resume_offset_error_fields=round(lost,2),paused_peak=max(map(abs,quiet)))


def run_route(session,spans,moves,profile,receipt):
    checkpoint=receipt.get("checkpoint") if profile=="restore" else None
    begin_game(session,spans,receipt,resume=checkpoint,ui=profile in ("smoke","perfect"))
    score=session.state.caught
    evidence=[]
    receipt["moves"]=evidence
    words=[]
    for cut,room,count,trap in moves:
        if checkpoint and cut<BREAK: continue
        if profile=="miss" and trap and trap["subject"]=="Lisa":
            wait_tick(session,trap["close_tick"]+12,receipt)
            before=0
            for _ in range(2500):
                if session.state and session.state.mode=="lost": break
                before=session.tick
                session.step()
            if session.state.mode!="lost" or abs(before-trap["failure_tick"])>5:
                raise ValueError(f"Lisa failure should occur at tick {trap['failure_tick']}, observed {before}, {session.state}")
            proof=clip_proofs(spans,"13100010.SGA")
            for _ in range(200):
                session.step(flags=1)
                if session.digest in proof: break
            else: raise ValueError("Lisa loss film missing from screen")
            receipt.update(missed="Lisa",observed_loss_tick=before,loss_film="13100010.SGA")
            check_words(session,spans,words)
            return
        wait_tick(session,max(0,cut-130),receipt)
        color=next((c for t,c in reversed(APPLY) if t<=cut),5)
        session.select(room,color)
        if trap is None:
            wait_tick(session,cut-20,receipt)
            session.voice=True
            start=session.field+1
            pause_fields=None
            if profile=="miss" and cut==ANNOUNCE[0][0]:
                wait_tick(session,cut+54,receipt)
                paused=session.field+1
                session.pulse(START)
                session.until(lambda h:h.mode=="pause",30,"spoken cue did not pause")
                stopped=session.state
                for _ in range(90):
                    if session.step()!=stopped: raise ValueError("clock moved during spoken cue pause")
                resumed=session.field+1
                session.pulse(START)
                session.until(lambda h:h.mode=="play",30,"spoken cue did not resume")
                pause_fields=(paused,resumed)
            wait_tick(session,cut+126,receipt)
            session.voice=False
            i=next(i for i,(t,_,_) in enumerate(ANNOUNCE) if t==cut)
            filename=f"{i+2}{NAMES[ANNOUNCE[i][2]]}.SGA"
            record={"move":"listen","tick":cut,"room":room,"file":filename,
                    "first_field":start,"last_field":session.field}
            if pause_fields: record["pause_fields"]=pause_fields
            words.append(record); evidence.append(record)
            continue
        wait_tick(session,trap["open_tick"]+8,receipt)
        session.until(lambda h:h.mode=="play" and h.room==room and h.red and h.color==color,
                      max(1,trap["close_tick"]-session.tick-4),f"no red meter in room {room} for {trap['filename']}")
        pressed=session.tick
        session.pulse(B)
        score+=count
        # Check an independently decoded branch picture as well as its HUD
        # credit. This also proves the non-scoring rescues and ending choices.
        proof=clip_proofs(spans,trap["filename"],38)
        wait_tick(session,cut,receipt)
        for _ in range(95):
            session.step(flags=1)
            if session.digest in proof and session.state and session.state.caught==score: break
        else:
            raise ValueError(f"no {trap['filename']} capture with score {score} at tick {cut}; HUD {session.state}")
        evidence.append({"move":"trap","room":room,"press_tick":pressed,"open_tick":trap["open_tick"],
                         "cut_tick":cut,"branch":trap["filename"],"scanout_sha256":session.digest,"caught":score})
        if profile=="smoke" and len(evidence)==3: return
        if profile=="restore" and len(evidence)>=2 and cut>50160:
            check_words(session,spans,words)
            return
    if profile!="perfect": raise ValueError(f"route did not reach required {profile} stop")
    if len(evidence)!=83 or score!=95: raise ValueError("incomplete perfect route")
    for _ in range(2200):
        if session.state and session.state.mode=="won": break
        session.step()
    if session.state.mode!="won" or session.state.caught!=95 or session.state.possible!=95:
        raise ValueError(f"missing good ending at 95/95: {session.state}")
    check_words(session,spans,words)
    receipt["score"]=[session.state.caught,session.state.possible]
    receipt["ending"]="MISSION COMPLETE"
    receipt["credits"]=verify_credits(session,spans)


def credit_hashes(spans,name,low,high,work):
    # FFmpeg independently decodes the C1 palettes and tiles. Restrict stdout
    # to selected frames so a full raw credits movie never reaches storage.
    with tempfile.TemporaryDirectory(dir=work) as temp:
        clip=Path(temp)/name
        clip.write_bytes(data(spans,name))
        expr=f"select=between(n\\,{low}\\,{high})"
        command=["nice","ffmpeg","-nostdin","-v","error","-threads","1","-i",clip,
                 "-map","0:v:0","-vf",expr,"-fps_mode","passthrough","-frames:v",str(high-low+1),
                 "-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
        output=subprocess.check_output(command)
    size=168*104*3
    if len(output)!=size*(high-low+1):
        raise ValueError(f"missing independent C1 frames in {name}")
    return {movie_hash(output[i:i+size],168,104) for i in range(0,len(output),size)}


def verify_credits(session,spans):
    origin=session.field
    clips=(("26000010.SGA",93600,clip_proofs(spans,"26000010.SGA",50)),
           ("28101210.SGA",101424,credit_hashes(spans,"28101210.SGA",8,60,session.folder)),
           ("28371410.SGA",103048,credit_hashes(spans,"28371410.SGA",8,60,session.folder)))
    captures={}
    for name,start,proof in clips:
        while session.field < origin+start-93600:
            session.step()
        observed={}
        for _ in range(350):
            session.step(flags=1)
            if session.state is None or session.state.mode!="won":
                raise ValueError(f"good-ending HUD lost during {name}")
            if session.digest in proof: observed.setdefault(session.digest,session.field)
            if len(observed)>=3: break
        if len(observed)<3:
            raise ValueError(f"{name}: fewer than three distinct source credit frames rendered")
        captures[name]=observed
    while session.field < origin+108948-93600+90:
        session.step()
    stable=set()
    for _ in range(60):
        session.step(flags=1)
        stable.add(session.digest)
        if not session.state or session.state.mode!="won": raise ValueError("end-of-credits HUD unstable")
    if len(stable)!=1: raise ValueError("end-of-credits raster did not settle")
    session.pulse(START)
    session.until(lambda h:h.mode=="title",120,"ending did not return to title after credits")
    return {"clips":captures,"final_stable_body_sha256":stable.pop()}


def verify_opening(s,spans,receipt):
    s.until(lambda h:h.mode=="title",1800,"opening HUD missing")
    pictures={}
    for name,limit in (("DPWORLDD.SGA",350),("00000011.SGA",600)):
        proof=clip_proofs(spans,name,60)
        seen={}
        for _ in range(limit):
            s.step(flags=1)
            if s.state and s.state.mode=="title" and s.digest in proof:
                seen.setdefault(s.digest,s.field)
                if len(seen)==5: break
        else: raise ValueError(f"failed to display original title sequence {name}")
        pictures[name]=seen
    s.pulse(START)
    s.until(lambda h:h.mode=="play" and h.room==8,180,"briefing could not be skipped")
    receipt["opening_pictures"]=pictures


def execute(cues,profile,folder,receipt):
    core_dir=ROOT/".deps/beetle-saturn"
    header=core_dir/"libretro-common/include/libretro.h"
    core=core_dir/"mednafen_saturn_libretro.dylib"
    source=ROOT/"tools/emulator_test.c"
    bios=ROOT/"assets/private/mpr-17933.bin"
    host=folder/"host"
    receipt["inputs"]={p.name:sha(p) for p in (core,header,bios,source,Path(__file__),ROOT/"tools/timeline.py")}
    receipt["saturn_discs"]=[{"cue":sha(c),"bin":sha(track_file(c))} for c in cues]
    subprocess.run(["nice","cc","-std=gnu11","-O2","-Werror","-Wall","-Wextra","-I",header.parent,
                    source,"-o",host],check=True,env={**os.environ,"TMPDIR":str(folder)})
    with ExitStack() as stack:
        owned=[]
        for number in (1,2):
            paths=list((ROOT/f"assets/private/32x/disc{number}").glob("*.cue"))
            if len(paths)!=1: raise ValueError(f"missing original disc {number} CUE")
            owned.append(paths[0])
        spans,receipt["source_tracks"]=original_m4(stack,owned)
        moves=get_moves(spans)
        playlist=folder/"game.m3u"
        playlist.write_text("".join(f"{cue}\n" for cue in cues))
        s=Session(host,playlist,folder/"run",core,bios)
        stack.callback(s.close)
        if profile=="opening":
            verify_opening(s,spans,receipt)
            s.finish()
            empty=Session(host,cues[1],folder/"empty-backup",core,bios)
            stack.callback(empty.close)
            empty.until(lambda h:h.mode=="title",1800,"disc 2 title missing")
            empty.pulse(START)
            empty.until(lambda h:h.mode=="no-checkpoint",300,"missing disc 2 checkpoint warning")
            receipt["empty_backup_warning_field"]=empty.field
            empty.finish()
            return
        run_route(s,spans,moves,profile,receipt)
        s.finish()
        receipt["input_trace_sha256"]=sha(s.folder/"inputs.tsv")
        if profile=="perfect":
            restored={"checkpoint":receipt["checkpoint"]}
            cold=Session(host,cues[1],folder/"cold-boot",core,bios,s.folder/"backup-out.srm")
            stack.callback(cold.close)
            run_route(cold,spans,moves,"restore",restored)
            cold.finish()
            receipt["cold_boot"]=restored


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=("opening","smoke","miss","perfect"))
    parser.add_argument("--cue",type=Path,required=True)
    parser.add_argument("--disc2",type=Path,required=True)
    args=parser.parse_args()
    qa=ROOT/"build/qa"
    qa.mkdir(parents=True,exist_ok=True)
    with (qa/"emulator.lock").open("a") as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: sys.exit("FAIL: game QA emulator already running")
        folder=Path(tempfile.mkdtemp(prefix=f"game-{args.profile}-",dir=qa))
        receipt={"evidence":"emulator","profile":args.profile}
        try:
            execute([args.cue.resolve(),args.disc2.resolve()],args.profile,folder,receipt)
        except (OSError,ValueError,EOFError,subprocess.SubprocessError) as err:
            receipt["result"]=f"FAIL: {args.profile} game route: {err}"
        else:
            receipt["result"]={"opening":"PASS: original logo and briefing played and empty disc-two backup prompted for disc one",
                               "smoke":"PASS: map, pause and first three traps in the Saturn emulator",
                               "miss":"PASS: missing Lisa triggered the source-timed loss film in the Saturn emulator",
                               "perfect":"PASS: 83 moves reached the good ending at 95/95 and restored the disc-break save after a cold boot"}[args.profile]
        receipt["path"]=str(folder.relative_to(ROOT))
        (folder/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
        print(receipt["path"]);print(receipt["result"])
        return int(receipt["result"].startswith("FAIL:"))


if __name__=="__main__":
    sys.exit(main())
