typedef struct stream FILE;
extern int memfd_create(const char *, unsigned);
extern FILE *fdopen(int, const char *);
extern int fflush(FILE *);
extern long pread(int, void *, __SIZE_TYPE__, long);
extern int close(int);
extern int malloc_info(int, FILE *);
extern int fclose(FILE *);
extern char *strstr(const char *, const char *);
extern int fork(void);
extern long ptrace(int, ...);
extern int *__errno(void);
extern void _exit(int) __attribute__((noreturn));
extern int waitpid(int, int *, int);

int Java_dev_corvette_va48check_Check_traceSelf(void *env, void *cls) {
    int child = fork();
    if (child < 0) return -1;
    if (!child) {
        long rc = ptrace(0, 0L, 0L, 0L);
        _exit(rc == 0 ? 0 : *__errno());
    }
    int status;
    if (waitpid(child, &status, 0) != child || (status & 255)) return -2;
    return (status >> 8) & 255;
}

int Java_dev_corvette_va48check_Check_allocator(void *env, void *cls) {
    char xml[128] = {0};
    int fd = memfd_create("allocator-check", 1);
    if (fd < 0) return -1;
    FILE *stream = fdopen(fd, "w");
    if (!stream) { close(fd); return -2; }
    int rc = malloc_info(0, stream);
    int result = 0;
    if (rc == 0 && fflush(stream) == 0 && pread(fd, xml, sizeof(xml)-1, 0) > 0) {
        if (strstr(xml, "version=\"jemalloc-1\"")) result = 1;
        if (strstr(xml, "version=\"scudo-")) result = 2;
    }
    fclose(stream);
    return result;
}
