/* Runs the Nitro MODAL, compiled by Bitwig's own compiler to LLVM IR, outside Bitwig, so
 * it can be compared with the Rust MODAL sample by sample (tools/offline/compare.py).
 * One frame per process call: Bitwig's compile settings here are block size 1.
 *
 * usage: modal-nitro-<sr> <input.f32> <events.txt> <output.f32>  (as tools/rust-ref) */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef float v2f __attribute__((ext_vector_type(2)));
typedef struct { v2f *in; float *ctl[9]; } AudioIn;
typedef struct { v2f *out; } AudioOut;

long __NCmodal_sizeof(void);
void __NCmodal_ctor(void *self, void *mono, void *shm);
int __NCmodal_process(void *self, AudioIn *in, int64_t compressed, AudioOut *out,
                      int64_t *out_compressed, void *ev_in, void *ev_out);

static float *read_f32(const char *path, long *count) {
    FILE *f = fopen(path, "rb");
    if (!f) { perror(path); exit(1); }
    fseek(f, 0, SEEK_END);
    long bytes = ftell(f);
    fseek(f, 0, SEEK_SET);
    float *data = malloc(bytes);
    if (fread(data, 1, bytes, f) != (size_t)bytes) { perror(path); exit(1); }
    fclose(f);
    *count = bytes / 4;
    return data;
}

int main(int argc, char **argv) {
    if (argc != 4) { fprintf(stderr, "usage: %s input.f32 events.txt output.f32\n", argv[0]); return 2; }
    long n;
    float *input = read_f32(argv[1], &n);
    long frames = n / 2;

    long cap = 4096, count = 0;
    long *ev_frame = malloc(cap * sizeof(long));
    float (*ev_val)[9] = malloc(cap * sizeof *ev_val);
    FILE *ef = fopen(argv[2], "r");
    if (!ef) { perror(argv[2]); return 1; }
    char line[1024];
    while (fgets(line, sizeof line, ef)) {
        float v[10];
        if (sscanf(line, "%f %f %f %f %f %f %f %f %f %f", &v[0], &v[1], &v[2], &v[3], &v[4],
                   &v[5], &v[6], &v[7], &v[8], &v[9]) != 10) continue;
        ev_frame[count] = (long)v[0];
        memcpy(ev_val[count], v + 1, sizeof ev_val[count]);
        count++;
    }
    fclose(ef);

    long size = __NCmodal_sizeof();
    void *self = aligned_alloc(32, ((size + 31) / 32) * 32);
    memset(self, 0, ((size + 31) / 32) * 32);
    __NCmodal_ctor(self, NULL, NULL);

    v2f *x = aligned_alloc(32, 32), *y = aligned_alloc(32, 32);
    float *ctl = aligned_alloc(32, 9 * 32);
    AudioIn ain = { x };
    for (int c = 0; c < 9; c++) ain.ctl[c] = ctl + c * 8;
    AudioOut aout = { y };
    float *output = malloc(n * sizeof(float));
    long next = 0;
    float cur[9];
    memcpy(cur, ev_val[0], sizeof cur);
    for (long i = 0; i < frames; i++) {
        while (next < count && ev_frame[next] <= i) memcpy(cur, ev_val[next++], sizeof cur);
        for (int c = 0; c < 9; c++) ain.ctl[c][0] = cur[c];
        *x = (v2f){ input[2 * i], input[2 * i + 1] };
        int64_t oc = 0;
        __NCmodal_process(self, &ain, 0, &aout, &oc, NULL, NULL);
        output[2 * i] = (*y)[0];
        output[2 * i + 1] = (*y)[1];
    }
    FILE *of = fopen(argv[3], "wb");
    fwrite(output, sizeof(float), n, of);
    fclose(of);
    return 0;
}
