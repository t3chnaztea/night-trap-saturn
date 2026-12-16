#ifndef NIGHT_TRAP_MOVIE_H
#define NIGHT_TRAP_MOVIE_H

#include "disc.h"

void movie_init(void);
void movie_prompt(bool swap);
bool movie_enter(const disc_file_t *file, unsigned first, unsigned start,
                 unsigned stop, bool still, unsigned now);
bool movie_service(unsigned now);
void movie_prefetch(const disc_file_t *file, unsigned first, unsigned start, unsigned at, unsigned now);
#ifdef NIGHT_TRAP_GAME
bool movie_finished(void);
bool movie_enter_linear(const disc_file_t *file, unsigned first, unsigned start, unsigned stop);
enum { EFFECT_CHANGE, EFFECT_MISS, EFFECT_DENIED };
bool movie_load_effects(void);
void movie_effect(unsigned effect);
void movie_ambience(unsigned room);
void movie_stop_effects(void);
void movie_pause_voice(void);
void movie_resume_voice(void);
bool movie_voice(const disc_file_t *file);
#endif
void movie_vblank(unsigned now);
void movie_cancel(void);

#endif
