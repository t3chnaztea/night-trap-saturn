#!/usr/bin/env python3
"""Run the real checkpoint code against a two-file in-memory Saturn BIOS stub."""
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ABI = r"""
#pragma once
#include <stdint.h>
#include <stddef.h>
typedef struct {char filename[12], comment[11]; uint8_t language; uint32_t date,data_size,blocks;} bup_directory_t;
typedef int bup_stub_t;
extern bup_stub_t *__bup_stub;
enum { BUP_DEVICE_INTERNAL, BUP_LANG_ENGLISH=1, BUP_WRITE_MODE_OVERWRITE=0,
       BUP_OK=0,BUP_NON=1,BUP_NOT_ENOUGH_MEMORY=4,BUP_NOT_FOUND=5,BUP_NO_MATCH=7,BUP_BROKEN=8 };
typedef struct { unsigned year,month,day,hour,minute; } bup_date_t;
typedef struct { unsigned year,month,day,hours,minutes; } smpc_time_dec_t;
void bios_init(void *,void *,void *);
#define MEMORY_READ(bits,addr) ((addr)==0x06000358 ? (uintptr_t)bios_init : (uintptr_t)0)
void smpc_smc_resdisa_call(void);
void smpc_smc_resenab_call(void);
int bup_partition_select(int,int);
int bup_dir(int,const char *,int,bup_directory_t *);
int bup_read(int,const char *,void *);
int bup_write(int,bup_directory_t *,const void *,int);
int bup_verify(int,const char *,const void *);
int smpc_rtc_time_get(void);
void smpc_rtc_time_bcd_from(int,smpc_time_dec_t *);
uint32_t bup_date_set(const bup_date_t *);
"""
CASES = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "backup.h"
#include "bup.h"
bup_stub_t *__bup_stub;
static struct { bup_directory_t dir; unsigned char data[528]; } files[2];
static int failure, reads;
static int num(const char *s){return s[10]=='B';}
void bios_init(void *a,void *b,void *c){assert(a&&b&&backup_busy());uint16_t *v=c;v[0]=v[1]=1;}
void smpc_smc_resdisa_call(void){assert(backup_busy());}
void smpc_smc_resenab_call(void){assert(backup_busy());}
int bup_partition_select(int a,int b){assert(a==0&&b==0&&backup_busy());return 0;}
int bup_dir(int a,const char *s,int slots,bup_directory_t *d){
    assert(!a&&slots==1&&backup_busy()); *d=files[num(s)].dir; return d->data_size!=0;}
int bup_read(int a,const char *s,void *p){
    assert(!a&&backup_busy()); int n=num(s); ++reads;
    assert(files[n].dir.data_size<=sizeof files[n].data);
    memcpy(p,files[n].data,files[n].dir.data_size);return 0;}
int bup_write(int a,bup_directory_t *d,const void *p,int mode){
    assert(!a&&!mode&&backup_busy());int n=num(d->filename);
    if(failure==1)return BUP_NOT_ENOUGH_MEMORY;
    files[n].dir=*d;memcpy(files[n].data,p,d->data_size);
    if(failure==2){files[n].data[20]^=1;return BUP_BROKEN;}return 0;}
int bup_verify(int a,const char *s,const void *p){
    assert(!a&&backup_busy());int n=num(s);return memcmp(files[n].data,p,files[n].dir.data_size)!=0;}
int smpc_rtc_time_get(void){return 0;}
void smpc_rtc_time_bcd_from(int a,smpc_time_dec_t *p){(void)a;memset(p,0,sizeof *p);}
uint32_t bup_date_set(const bup_date_t *p){(void)p;return 0;}
int main(void){
    uint8_t src[512],dst[512];size_t size;
    for(unsigned i=0;i<512;i++)src[i]=(uint8_t)i;
    assert(backup_init()==0 && !backup_busy());
    assert(backup_load(1,dst,512,&size)==BUP_NOT_FOUND&&size==0);
    assert(backup_write(1,src,513)==BUP_BROKEN && !files[0].dir.data_size);
    assert(backup_write(1,src,512)==0);
    failure=1;assert(backup_write(1,src,127)==BUP_NOT_ENOUGH_MEMORY);
    assert(backup_load(1,dst,512,&size)==0&&size==512&&!memcmp(src,dst,size));
    failure=2;assert(backup_write(1,src,127)==BUP_BROKEN);
    assert(backup_load(1,dst,512,&size)==0&&size==512);
    failure=0;assert(backup_write(1,src,127)==0);
    assert(backup_load(1,dst,512,&size)==0&&size==127);
    assert(backup_load(1,dst,126,&size)==BUP_BROKEN&&size==0);
    assert(backup_load(2,dst,512,&size)==BUP_NOT_FOUND);
    files[1].dir.data_size=999;reads=0;
    assert(backup_load(1,dst,512,&size)==0&&size==512&&reads==1);
    assert(!backup_busy());
    puts("PASS: host backup RAM fixture preserved the previous checkpoint across full storage, corruption and interrupted writes");
}
"""


def main():
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        path = Path(tmp)
        (path / "bup.h").write_text(ABI)
        (path / "yaul.h").write_text('#include "bup.h"\n')
        (path / "case.c").write_text(CASES)
        env = {**os.environ, "TMPDIR": tmp}
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", tmp,
                        "-I", ROOT / "src", ROOT / "src/backup.c", path / "case.c",
                        "-o", path / "case"], check=True, env=env)
        subprocess.run([path / "case"], check=True)


if __name__ == "__main__":
    main()
