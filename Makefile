ifeq ($(strip $(YAUL_INSTALL_ROOT)),)
  $(error Run bash tools/build.sh)
endif
include $(YAUL_INSTALL_ROOT)/share/build.pre.mk

SH_PROGRAM:= night-trap
MILESTONE ?= m1
SH_SRCS:= src/main.c
SH_BUILD_DIR:= build/saturn
SH_OUTPUT_DIR:= build/iso
SH_CFLAGS+= -Os -ffile-prefix-map=$(CURDIR)=.
IMAGE_DIRECTORY:= build/m1-cd
AUDIO_TRACKS_DIRECTORY:= build/m1-audio

IP_VERSION:= V0.001
IP_RELEASE_DATE:= 20261205
IP_AREAS:= JTUBKAEL
IP_PERIPHERALS:= J
IP_TITLE:= NIGHT TRAP M1
IP_MASTER_STACK_ADDR:= 0x06004000
IP_SLAVE_STACK_ADDR:= 0x06001E00
IP_1ST_READ_ADDR:= 0x06004000
IP_1ST_READ_SIZE:= 0

ifneq ($(MILESTONE),m1)
SH_SRCS:= src/player.c src/sga.c $(wildcard src/disc*.c src/sound*.c) build/cd-block/cd-block_cmds.c
SH_CFLAGS+= -O2 -Isrc
SH_BUILD_DIR:= build/$(MILESTONE)/saturn
SH_OUTPUT_DIR:= build/$(MILESTONE)/iso
IP_TITLE:= NIGHT TRAP M2
IP_VERSION:= V0.002
ifneq ($(MILESTONE),m2)
SH_SRCS:= src/rooms.c src/movie.c src/disc.c src/sound.c src/sga.c build/cd-block/cd-block_cmds.c
IMAGE_1ST_READ_BIN:= 0.BIN
IP_TITLE:= NIGHT TRAP CAMERAS
IP_VERSION:= $(if $(filter m3,$(MILESTONE)),V0.003,V0.004)
ifneq ($(filter m5 m6,$(MILESTONE)),)
SH_SRCS+= src/gameplay.c src/hud.c src/ui_assets.c src/backup.c
SH_CFLAGS+= -DNIGHT_TRAP_GAME
IP_TITLE:= NIGHT TRAP
IP_VERSION:= $(if $(filter m5,$(MILESTONE)),V0.005,V0.006)
endif
endif
endif

include $(YAUL_INSTALL_ROOT)/share/build.post.iso-cue.mk
