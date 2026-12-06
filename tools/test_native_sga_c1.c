/* Host-only differential oracle. Feed framed C1 chunks on stdin. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <libavcodec/avcodec.h>
#include <libavutil/intreadwrite.h>
#include "../src/sga.h"

int main(int argc, char **argv)
{
    const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_SGA_VIDEO);
    AVCodecContext *ctx = avcodec_alloc_context3(codec);
    AVFrame *f = av_frame_alloc();
    AVPacket *pkt = av_packet_alloc();
    if (!codec || !ctx || !f || !pkt)
        return 1;
    if (argc != 3) return 1;
    int width = atoi(argv[1]), height = atoi(argv[2]);
    if (width <= 0 || width > 320 || height <= 0 || height > 224) return 1;
    ctx->width = width;
    ctx->height = height;
    if (avcodec_open2(ctx, codec, NULL) < 0)
        return 1;
    uint16_t native[320 * 224];
    uint8_t header[4];
    unsigned count = 0;
    while (fread(header, 1, 4, stdin) == 4) {
        int size = AV_RB16(header + 2);
        if (av_new_packet(pkt, size + 4) < 0)
            return 1;
        memcpy(pkt->data, header, 4);
        if (fread(pkt->data + 4, 1, size, stdin) != (size_t)size ||
            !sga_decode_c1(native, width, width, height, pkt->data + 4, size) ||
            avcodec_send_packet(ctx, pkt) < 0 || avcodec_receive_frame(ctx, f) < 0 ||
            f->format != AV_PIX_FMT_PAL8 || f->width != width || f->height != height)
            return 1;
        for (int y = 0; y < f->height; ++y) {
            for (int x = 0; x < f->width; ++x) {
                unsigned i = f->data[0][y * f->linesize[0] + x];
                uint32_t rgb = AV_RN32(f->data[1] + 4 * i);
                uint16_t want = 0x8000 | ((rgb >> 19) & 31) |
                    ((rgb >> 11) & 31) << 5 | ((rgb >> 3) & 31) << 10;
                if (native[y * width + x] != want) {
                    fprintf(stderr, "C1 frame %u pixel %d,%d: %04x vs %04x\n",
                            count, x, y, native[y * width + x], want);
                    return 1;
                }
            }
        }
        av_frame_unref(f);
        av_packet_unref(pkt);
        ++count;
    }
    av_packet_free(&pkt);
    av_frame_free(&f);
    avcodec_free_context(&ctx);
    return count && feof(stdin) ? 0 : 1;
}
