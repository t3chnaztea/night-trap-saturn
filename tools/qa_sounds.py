"""Check source-timed A1 sound effects against normal Beetle stereo output."""
import array
import hashlib
import heapq
import math
import struct

from sga import iter_chunks


def dot(left, right):
    # Python 3.12 introduced sumprod. Keep the Python 3.11 QA entry point.
    if hasattr(math, "sumprod"):
        return math.sumprod(left, right)
    return sum(a*b for a,b in zip(left,right))


def waveform(packet):
    pcm=array.array("b")
    rates=set()
    for chunk in iter_chunks(packet):
        if chunk.kind!=0xa1: continue
        rates.add(int.from_bytes(chunk.data[4:6],"big")&4095)
        payload=chunk.data[8:]
        if payload and payload[-1]==0: payload=payload[:-1]
        pcm.extend((x&127) if x&128 else -x for x in payload)
    if len(rates)!=1 or not pcm: raise ValueError("invalid source A1 effect")
    # RE-1's RF5C164 sample clock is 12.5 MHz / 384. Its source rate
    # register is in 1/2048 steps. Round to the nearest SCSP pitch.
    nominal=rates.pop()*12_500_000/(384*2048)
    step=round(nominal*4096/44100)
    if step>=2048: step=2*round(nominal*2048/44100)
    src=array.array("h")
    for phase in range(0,(len(pcm)-1)*4096,step):
        index,fraction=divmod(phase,4096)
        frac=fraction>>6
        src.append(pcm[index]*(64-frac)+pcm[index+1]*frac)
    return src,round(44100*step/4096,3)


def correlate(raw,window):
    # Rank positions using scattered samples. Recheck full windows at the
    # best candidate positions so tightly spaced high notes stay distinct.
    stride=19
    sparse=window[::stride]

    def rank(start,reference,spacing):
        obs=raw[start:start+len(window):spacing]
        n=len(obs)
        numerator=n*dot(reference,obs)-sum(reference)*sum(obs)
        variance=(n*dot(reference,reference)-sum(reference)**2)*(n*dot(obs,obs)-sum(obs)**2)
        return numerator/math.sqrt(variance) if variance>0 else 0

    starts=range(len(raw)-len(window)+1)
    if not starts: raise ValueError("audio capture shorter than source window")
    candidates=heapq.nlargest(16,starts,key=lambda j:rank(j,sparse,stride))
    best=max(candidates,key=lambda j:rank(j,window,1))
    return best,rank(best,window,1)


def verify(path,windows,read_source):
    fields={}
    with path.open("rb") as fp:
        while hdr:=fp.read(8):
            field,pairs=struct.unpack("=II",hdr)
            stereo=array.array("h")
            stereo.frombytes(fp.read(pairs*4))
            if len(stereo)!=2*pairs: raise ValueError("truncated stereo field")
            fields[field]=array.array("h",((x+y)//2 for x,y in zip(stereo[::2],stereo[1::2])))
    matches={}
    for name,(begin,end,room) in windows.items():
        packet=read_source(name+".SGA")
        signal,rate=waveform(packet)
        observed=array.array("h")
        for field in range(begin,end+1): observed.extend(fields[field])
        width=min(1500,len(signal)//7)
        starts=list(range(0,len(signal)-width,width))
        evidence=[]
        for i in range(3):
            region=starts[(len(starts)*i)//3:(len(starts)*(i+1))//3]
            off=max(region,key=lambda j:dot(signal[j:j+width],signal[j:j+width]))
            found,r=correlate(observed,signal[off:off+width])
            evidence.append({"source_offset":off,"observed_offset":found,"correlation":round(r,5)})
        origins=[w["observed_offset"]-w["source_offset"] for w in evidence]
        deltas=[abs(p-origins[0]) for p in origins]
        if name in ("CRICK2","FROG2"):
            period=len(signal)
            deltas=[min(d%period,(-d)%period) for d in deltas]
        if min(w["correlation"] for w in evidence)<0.75 or max(deltas)>50:
            raise ValueError(f"{name} mixed output mismatched its source: {evidence}, offsets {deltas}")
        matches[name]={"fields":[begin,end],"room":room,"source_sha256":hashlib.sha256(packet).hexdigest(),
                       "rate_hz":rate,"max_origin_disagreement_samples":max(deltas),"windows":evidence}
    return matches
