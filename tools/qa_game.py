#!/usr/bin/env python3
"""Script normal Saturn controls using the rendered HUD. Keep a receipt for each route."""
import argparse
import array
from contextlib import ExitStack
import fcntl
import hashlib
import json
import math
import mmap
import os
from pathlib import Path
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile

from qa_panel import Panel, crop
from qa_sounds import verify as verify_sounds
from qa_rooms import ROOT, original_m4, track_file
from qa_m2 import sha, mix_reference
from sga import iter_chunks
from sga_video import Decoder
from timeline import trap_rows

# Fingerprint of the room and capture credit for each of Hopkins's 83 FAQ
# moves, including the four code observations. Facts are stored as byte pairs.
FAQ_MOVES = "df56f517214246c39580ab755d1c380d24c976ea721694ce1cc6e0a4aa0e8b33"
START = 8
LEFT, RIGHT, UP, DOWN = 64, 128, 16, 32
A, B, C = 1, 256, 2048  # Beetle maps libretro B, A, R1 onto Saturn A, B, C.
BREAK = 48360
NAMES = ("GREEN","RED","YELLOW","PURPLE","ORANGE","BLUE")
# The original NT.BIN calls for four code announcements. These colors are
# the fixed-seed profile's expected draws in that order.
ANNOUNCE = ((20400,6,1),(32364,4,2),(49020,6,4),(51308,4,1))
APPLY = ((21600,1),(33000,2),(50160,4),(51564,1))
COLOR555 = bytes(i & 248 for i in range(256))
CAMERA = (24,8,272,136)
LOGO = (16,24,288,176)
CINEMA = (16,32,288,160)
CREDITS = (76,60,168,104)


class Session:
    def __init__(self, host, content, folder, core, bios, panel, checkpoint=None, screenshots=False):
        folder.mkdir()
        self.folder = folder
        self.panel = panel
        self.proof_box = CAMERA
        self.last_panel = None
        display = folder/"display.rgb"
        with display.open("w+b") as shared:
            shared.truncate(320*224*3)
            self.display=mmap.mmap(shared.fileno(),0,access=mmap.ACCESS_READ)
        self.screenshots = screenshots
        self.shots = {}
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
        active = words[3:] == ["display"]
        state = self.panel.read(self.display) if active else None
        if state and state.mode=="play" and state.room>=2 and state.caught>=0:
            self.last_panel=state
        if state and (not self.state or state.second!=self.state.second):
            self.last_change = self.field
        if mask or state != self.state:
            print(self.field,mask,state,sep="\t",file=self.trace,flush=True)
        self.state = state
        self.digest = hashlib.sha256(crop(self.display,*self.proof_box)).hexdigest() if active and flags&1 else None
        if self.screenshots and state:
            if state.mode in ("team","override"): self.photo(state.mode)
            if state.mode=="play":
                if state.meter_band and state.second>0: self.photo(f"meter-{state.meter_band}")
                if state.color>=0 and state.second>0: self.photo(f"code-{NAMES[state.color].lower()}")
                if "tuning-static" not in self.shots:
                    # RE-1 repeats its 32x32 monochrome noise tile across the viewport.
                    tile=crop(self.display,24,8,32,32)
                    noise=bytes([200])*3
                    lit=tile[::3].count(200)
                    if (150<lit<900 and tile==crop(self.display,56,8,32,32) and
                        {tile[p:p+3] for p in range(0,len(tile),3)}=={bytes(3),noise}):
                        self.photo("tuning-static")
        return state

    def photo(self, name):
        if not self.screenshots or name in self.shots:
            return
        self.process.stdin.write("0 64\n")
        self.process.stdin.flush()
        expected = f"snapshot {self.field}"
        if self.process.stdout.readline().strip() != expected:
            raise ValueError(f"could not photograph {name} at field {self.field}")
        path = self.folder / f"{name}.ppm"
        (self.folder / f"snapshot-{self.field}.ppm").rename(path)
        self.shots[name] = {"field": self.field, "file": str(path.relative_to(self.folder.parent)),
                            "sha256": sha(path)}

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
        grid=((2,3,6,4),(9,8,7,5))
        locations={r:(x,y) for y,row in enumerate(grid) for x,r in enumerate(row)}
        for _ in range(30):
            s=self.state
            if not s or s.mode not in ("pause","play") or s.cursor not in locations:
                raise ValueError(f"field {self.field}: camera control unavailable: {s}")
            if s.cursor==room and (s.room==room or s.mode=="pause") and s.color==color:
                return
            x,y=locations[s.cursor]
            tx,ty=locations[room]
            button=0
            if y!=ty: button=UP if ty<y else DOWN
            elif x!=tx: button=LEFT if (tx-x)%4==3 else RIGHT
            elif s.mode=="play" and s.room!=room: button=A
            if s.color>=0 and s.color!=color and s.mode=="play": button|=C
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
        self.display.close()
        self.trace.close()
        self.log.close()
        self.process.stdin.close()
        self.process.stdout.close()


def data(spans, name):
    disc,sector,size=spans[name]
    return disc.read(sector,size)


def movie_hash(pic,w,h):
    if len(pic)!=w*h*3: raise ValueError("proof size differs from decoded frame")
    return hashlib.sha256(pic.translate(COLOR555)).hexdigest()


def clip_proofs(spans, name, count=50, first=0):
    decoded=Decoder()
    hashes=set()
    for n,c in enumerate(c for c in iter_chunks(data(spans,name)) if c.kind==0x81):
        pic=decoded.decode(c)
        if n<first: continue
        if any(pic): hashes.add(movie_hash(pic,*decoded.size))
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


def photograph_source(session,spans,name,clip,first,count,limit,room=None):
    if not session.screenshots: return
    proof=clip_proofs(spans,clip,count,first)
    for _ in range(limit):
        session.step(flags=1)
        if session.digest in proof and (room is None or session.state and session.state.room==room):
            session.photo(name)
            session.shots[name]["source_frame_sha256"]=session.digest
            return
    raise ValueError(f"missing screenshot of {clip} source frames {first}..{first+count-1}")


def begin_game(session, spans, receipt, *, resume=None, ui=False):
    if resume:
        session.until(lambda h:h.mode=="start",1800,"disc 2 start screen did not render")
    else:
        # The port seeds its voice choices from elapsed title time. Press Start
        # on the first authenticated logo field for the fixed four-voice route.
        session.proof_box=LOGO
        proof=clip_proofs(spans,"DPWORLDD.SGA",5)
        for _ in range(1800):
            session.step(flags=1)
            if session.digest in proof: break
        else: raise ValueError("opening logo did not render")
        session.photo("01-logo")
    first_press=session.field
    session.pulse(START)
    if not resume:
        session.proof_box=CINEMA
        proof=clip_proofs(spans,"00000011.SGA",16)
        for _ in range(180):
            session.step(flags=1)
            if session.state and session.state.mode=="play":
                raise ValueError("pre-title Start skipped the briefing")
            if session.digest in proof: break
        else: raise ValueError("pre-title Start did not reach the source briefing")
        # RE-1 opens the controller at tick 20 of the briefing.
        while session.field<first_press+32: session.step()
        session.pulse(START)
    session.proof_box=CAMERA
    session.until(lambda h:h.mode=="play",300,"START did not enter gameplay")
    if resume:
        for attr in ("second","room","caught","possible","color"):
            if getattr(session.state,attr)!=resume[attr]:
                raise ValueError(f"disc 2 restored incorrect {attr}: {session.state}")
        session.photo("restored-game")
        return
    if session.state.room!=5 or session.state.caught!=0 or session.state.color!=5:
        raise ValueError(f"unexpected opening HUD: {session.state}")
    photograph_source(session,spans,"04-panel","NTSTILLA.SGA",30,1,150,room=5)
    if ui:
        session.pulse(START)
        session.until(lambda h:h.mode=="pause",45,"pause map did not open")
        before=session.state
        receipt["map_sha256"]=hashlib.sha256(crop(session.display,*CAMERA)).hexdigest()
        session.photo("05-floor-plan")
        for _ in range(145):
            if session.step()!=before: raise ValueError("HUD clock or state changed during pause")
        session.select(2,5)
        session.photo("06-camera-cursor")
        session.pulse(A)
        session.until(lambda h:h.mode=="play" and h.room==2,45,"A did not resume on chosen room")
        session.until(lambda h:h.second>before.second,150,"resumed clock did not advance")


def swap(session, receipt):
    state=session.last_panel
    if not state or session.state.mode!="remove" or not BREAK//60-1<=state.second<=BREAK//60:
        raise ValueError(f"expected saved-checkpoint prompt at 13:26, last panel {state}")
    session.photo("10-remove-disc")
    session.pulse(START)
    session.until(lambda h:h.mode=="swap",480,"disc 1 still mounted but insert-disc prompt missing")
    session.photo("10-disc-prompt")
    receipt["checkpoint"]={k:getattr(state,k) for k in ("room","color","possible","caught")}
    receipt["checkpoint"]["second"]=BREAK//60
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
    remaining=max(600,tick-(session.last_panel.second*60)+900)
    for _ in range(remaining):
        h=session.state
        if h and h.mode=="remove":
            swap(session,receipt)
        elif h and h.mode in ("play","override","team"):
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
            before=session.tick
            for _ in range(2500):
                if session.state is None: break
                before=session.tick
                if before>trap["failure_tick"]+15: break
                session.step()
            if abs(before-trap["failure_tick"])>5:
                raise ValueError(f"Lisa failure expected at {trap['failure_tick']}, last panel tick {before}")
            session.proof_box=CINEMA
            proof=clip_proofs(spans,"13100010.SGA")
            for _ in range(200):
                session.step(flags=1)
                if session.digest in proof: break
            else: raise ValueError("Lisa loss film missing from screen")
            session.photo("loss-film")
            receipt.update(missed="Lisa",observed_loss_tick=before,loss_film="13100010.SGA",
                           loss_film_sha256=session.digest)
            session.until(lambda h:h.mode=="lost",4500,"disconnect prompt missing after Lisa loss film")
            session.photo("disconnect")
            receipt["disc1_credits"],_=first_credit(session,spans,True)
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
        session.photo("07-red-meter")
        pressed=session.tick
        session.pulse(B)
        score+=count
        # Check an independently decoded branch picture as well as its HUD
        # credit. This also proves the non-scoring rescues and ending choices.
        proof=clip_proofs(spans,trap["filename"],38)
        wait_tick(session,cut,receipt)
        cut_field=session.field
        for _ in range(95):
            session.step(flags=1)
            if (session.digest in proof and session.state and session.state.room==room and
                    session.state.caught==score): break
        else:
            raise ValueError(f"no {trap['filename']} capture with score {score} at tick {cut}; HUD {session.state}")
        if session.screenshots:
            name=f"room-{room}"
            if name not in session.shots:
                session.photo(name)
                session.shots[name].update(source=trap["filename"],source_frame_sha256=session.digest)
        session.photo("08-capture")
        if color!=5: session.photo("09-access-code")
        evidence.append({"move":"trap","room":room,"press_tick":pressed,"open_tick":trap["open_tick"],
                         "cut_tick":cut,"branch":trap["filename"],"scanout_sha256":session.digest,"caught":score,
                         "capture_delay_fields":session.field-cut_field})
        if profile=="smoke" and len(evidence)==3:
            # Use the real C/B controls after the successful route. The wrong
            # code must display the original DENIED tiles and leave score intact.
            wait_tick(session,pressed+110,receipt)
            session.select(room,0)
            session.pulse(B)
            session.until(lambda h:h.color==-2 and h.caught==score,150,"wrong code did not show DENIED")
            session.photo("access-denied")
            receipt["access_denied_field"]=session.field
            return
        if profile=="restore" and len(evidence)>=2 and cut>50160:
            check_words(session,spans,words)
            return
    if profile!="perfect": raise ValueError(f"route did not reach required {profile} stop")
    if len(evidence)!=83 or score!=95: raise ValueError("incomplete perfect route")
    photograph_source(session,spans,"11-good-ending","25381671.SGA",60,8,360,room=7)
    for _ in range(2200):
        if session.state is None: break
        session.step()
    else: raise ValueError("good ending did not start")
    panel=session.last_panel
    if (panel.caught,panel.possible)!=(95,95):
        raise ValueError(f"final visible score expected 95/95: {panel}")
    check_words(session,spans,words)
    receipt["score"]=[panel.caught,panel.possible]
    receipt["credits"]=verify_credits(session,spans)
    receipt["ending"]="good"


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


def first_credit(session,spans,disconnected):
    shutdown=session.field
    session.proof_box=CINEMA
    proof=clip_proofs(spans,"26000010.SGA",50)
    observed={}
    for offset in range(1,600):
        # A Start press during shutdown must leave the timer running.
        session.step(START if offset==220 else 0,flags=1)
        if disconnected and offset<375 and (not session.state or session.state.mode!="lost"):
            raise ValueError(f"disconnect ended after just {offset} fields")
        if session.digest in proof:
            if offset<380: raise ValueError(f"credits visible after only {offset} shutdown fields")
            observed.setdefault(session.digest,session.field)
        if len(observed)==3: break
    else: raise ValueError("first three original credit pictures missing after 384-field shutdown")
    session.photo("loss-credits" if disconnected else "closing-cast")
    return observed,shutdown+384


def verify_credits(session,spans):
    first,origin=first_credit(session,spans,False)
    clips=(("28101210.SGA",101424,credit_hashes(spans,"28101210.SGA",8,60,session.folder)),
           ("28202610.SGA",102052,credit_hashes(spans,"28202610.SGA",8,60,session.folder)),
           ("28371410.SGA",103048,credit_hashes(spans,"28371410.SGA",8,60,session.folder)))
    captures={"26000010.SGA":first}
    for name,start,proof in clips:
        session.proof_box=CREDITS
        while session.field < origin+start-93600:
            session.step()
        observed={}
        for _ in range(350):
            session.step(flags=1)
            if session.state: raise ValueError(f"game HUD covers credits during {name}")
            if session.digest in proof: observed.setdefault(session.digest,session.field)
            if len(observed)>=3: break
        if len(observed)<3:
            raise ValueError(f"{name}: fewer than three distinct source credit frames rendered")
        session.photo("12-credits" if start==101424 else f"credits-{name[:8]}")
        captures[name]=observed
    while session.field < origin+108948-93600+90:
        session.step()
    session.until(lambda h:h.mode=="start",300,"missing final Start prompt")
    session.proof_box=(0,0,320,224)
    stable=set()
    for _ in range(60):
        session.step(flags=1)
        stable.add(session.digest)
        if not session.state or session.state.mode!="start": raise ValueError("end-of-credits HUD unstable")
    if len(stable)!=1: raise ValueError("end-of-credits raster did not settle")
    session.photo("13-final-screen")
    session.pulse(START)
    session.pulse(START)
    session.until(lambda h:h.mode=="play" and h.second==BREAK//60,450,"ending did not return through title to disc 2")
    return {"clips":captures,"final_stable_body_sha256":stable.pop()}


def verify_opening(s,spans,receipt):
    pictures={}
    sequence=(("DPWORLDD.SGA",LOGO,1800,"01-logo"),("59392800.SGA",CINEMA,700,"02-title"),
              ("00000011.SGA",CINEMA,2200,"03-cast-card"))
    for name,box,limit,photo in sequence:
        proof=clip_proofs(spans,name,90)
        s.proof_box=box
        seen={}
        for _ in range(limit):
            s.step(flags=1)
            if s.digest in proof and s.state is None:
                seen.setdefault(s.digest,s.field)
                if len(seen)==5: break
        else: raise ValueError(f"failed to display original title sequence {name}")
        if name=="DPWORLDD.SGA": photograph_source(s,spans,photo,name,64,5,350)
        elif name=="59392800.SGA": photograph_source(s,spans,photo,name,300,8,1600)
        else: s.photo(photo)
        pictures[name]=seen
    # The NT.BIN timeline begins in the briefing. Eight seconds of the film
    # must also advance the panel clock when the player takes the controls.
    for _ in range(480):
        s.step()
        if s.state: raise ValueError("briefing returned to the panel before player input")
    s.pulse(A)
    s.until(lambda h:h.mode=="play" and h.room==5,180,"briefing could not be skipped with A")
    if not 8<=s.state.second<=10:
        raise ValueError(f"briefing time did not carry into the driveway: {s.state}")
    receipt["briefing_skip_clock_seconds"]=s.state.second
    s.proof_box=CAMERA
    photograph_source(s,spans,"04-panel","NTSTILLA.SGA",30,1,150,room=5)
    receipt["opening_pictures"]=pictures


def sound_route(s,spans,moves,receipt):
    begin_game(s,spans,receipt)
    s.voice=True
    windows={}
    def hold(name,fields):
        first=s.field+1
        for _ in range(fields): s.step()
        windows[name]=(first,s.field,s.state.room)
    hold("FROG2",190)
    s.select(9,5)
    hold("CRICK2",190)
    first=s.field+1
    s.pulse(C)
    for _ in range(18): s.step()
    windows["CHANGE"]=(first,s.field,s.state.room)
    first=s.field+1
    s.pulse(B)
    s.until(lambda h:h.color==-2,45,"wrong code lacked DENIED artwork")
    for _ in range(45): s.step()
    windows["DENIED"]=(first,s.field,s.state.room)
    s.select(2,5)
    cut=next(t for t,room,_,trap in moves if room==2 and trap)
    wait_tick(s,cut-18,receipt)
    first=s.field+1
    wait_tick(s,cut+45,receipt)
    windows["MISS"]=(first,s.field,s.state.room)
    s.voice=False
    s.finish()
    receipt["samples"]=verify_sounds(s.folder/"voices.raw",windows,lambda n:data(spans,n))
    receipt["pcm_sha256"]=sha(s.folder/"voices.raw")


def execute(cues,profile,folder,receipt,screenshots=False):
    core_dir=ROOT/".deps/beetle-saturn"
    header=core_dir/"libretro-common/include/libretro.h"
    # NIGHT_TRAP_CORE selects a test core, such as the slow-seek build
    # from tools/beetle-slow-seek.patch.
    core=Path(os.environ.get("NIGHT_TRAP_CORE") or core_dir/"mednafen_saturn_libretro.dylib")
    source=ROOT/"tools/emulator_test.c"
    bios=ROOT/"assets/private/mpr-17933.bin"
    host=folder/"host"
    receipt["inputs"]={p.name:sha(p) for p in (core,header,bios,source,Path(__file__),Path(__file__).with_name("qa_panel.py"),Path(__file__).with_name("qa_sounds.py"),ROOT/"tools/timeline.py")}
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
        panel=Panel(data(spans,"NT.BIN"),data(spans,"CTLPANEL.BIN"),data(spans,"FLORPLAN.BIN"))
        playlist=folder/"game.m3u"
        playlist.write_text("".join(f"{cue}\n" for cue in cues))
        s=Session(host,playlist,folder/"run",core,bios,panel,screenshots=screenshots)
        stack.callback(s.close)
        if screenshots: receipt["screenshots"] = s.shots
        if profile=="sounds":
            sound_route(s,spans,moves,receipt)
            return
        if profile=="opening":
            verify_opening(s,spans,receipt)
            s.finish()
            if screenshots:
                briefing=Session(host,playlist,folder/"spoken-briefing",core,bios,panel,screenshots=True)
                stack.callback(briefing.close)
                receipt["spoken_briefing_screenshots"]=briefing.shots
                briefing.proof_box=LOGO
                photograph_source(briefing,spans,"logo-before-briefing","DPWORLDD.SGA",0,5,1800)
                briefing.pulse(START)
                briefing.proof_box=CINEMA
                photograph_source(briefing,spans,"03-briefing","00000011.SGA",525,8,2400)
                briefing.finish()
            empty=Session(host,cues[1],folder/"empty-backup",core,bios,panel,screenshots=screenshots)
            stack.callback(empty.close)
            if screenshots: receipt["disc2_screenshots"] = empty.shots
            empty.until(lambda h:h.mode=="start",1800,"disc 2 title missing")
            empty.pulse(START)
            empty.until(lambda h:h.mode=="no-checkpoint",300,"missing disc 2 checkpoint warning")
            empty.photo("14-cold-disc-2")
            receipt["empty_backup_warning_field"]=empty.field
            empty.finish()
            return
        run_route(s,spans,moves,profile,receipt)
        s.finish()
        receipt["input_trace_sha256"]=sha(s.folder/"inputs.tsv")
        if profile=="perfect":
            restored={"checkpoint":receipt["checkpoint"]}
            cold=Session(host,cues[1],folder/"cold-boot",core,bios,panel,s.folder/"backup-out.srm",screenshots=screenshots)
            stack.callback(cold.close)
            if screenshots: restored["screenshots"] = cold.shots
            run_route(cold,spans,moves,"restore",restored)
            cold.finish()
            receipt["cold_boot"]=restored


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",choices=("opening","smoke","miss","perfect","sounds"))
    parser.add_argument("--cue",type=Path,required=True)
    parser.add_argument("--disc2",type=Path,required=True)
    parser.add_argument("--screenshots",action="store_true",help="save named 320x224 PPM frames in the receipt folder")
    args=parser.parse_args()
    qa=ROOT/"build/qa"
    qa.mkdir(parents=True,exist_ok=True)
    with (qa/"emulator.lock").open("a") as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: sys.exit("FAIL: game QA emulator already running")
        folder=Path(tempfile.mkdtemp(prefix=f"game-{args.profile}-",dir=qa))
        receipt={"evidence":"emulator","profile":args.profile}
        try:
            execute([args.cue.resolve(),args.disc2.resolve()],args.profile,folder,receipt,args.screenshots)
        except (OSError,ValueError,EOFError,subprocess.SubprocessError) as err:
            receipt["result"]=f"FAIL: {args.profile} game route: {err}"
        else:
            receipt["result"]={"sounds":"PASS: CHANGE, DENIED, MISS and both camera ambience loops matched their original PCM",
                               "opening":"PASS: original logo and briefing played and empty disc-two backup prompted for disc one",
                               "smoke":"PASS: map, pause and first three traps in the Saturn emulator",
                               "miss":"PASS: missing Lisa triggered the source-timed loss film in the Saturn emulator",
                               "perfect":"PASS: 83 moves reached the good ending at 95/95 and restored the disc-break save after a cold boot"}[args.profile]
        receipt["path"]=str(folder.relative_to(ROOT))
        (folder/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
        print(receipt["path"]);print(receipt["result"])
        return int(receipt["result"].startswith("FAIL:"))


if __name__=="__main__":
    sys.exit(main())
