/* Test-only stand-in for /app/navidrome: verify the actual kernel policy.
 * Never included in the shipped image. Run on both native architectures.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static void require(int ok, const char *what) {
    if (!ok) {
        fprintf(stderr, "FAIL: %s (errno=%d)\n", what, errno);
        exit(1);
    }
}

static void denied_read(const char *path) {
    int fd = open(path, O_RDONLY);
    require(fd == -1 && errno == EACCES, path);
}

static void writable(const char *path) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    require(fd >= 0, path);
    require(write(fd, "ok", 2) == 2, path);
    require(close(fd) == 0, path);
}

static void execute(const char *path, int expected) {
    pid_t pid = fork();
    require(pid >= 0, "fork");
    if (pid == 0) {
        char *const argv[] = {(char *)path,
            strstr(path, "/ff") ? "-version" : "--version", NULL};
        execv(path, argv);
        _exit(errno == EACCES ? 126 : 127);
    }
    int status;
    require(waitpid(pid, &status, 0) == pid, path);
    require(WIFEXITED(status) && WEXITSTATUS(status) == expected, path);
}

int main(int argc, char **argv) {
    require(getenv("SUPERVISOR_TOKEN") == NULL, "Supervisor token inherited");
    require(getenv("HASSIO_TOKEN") == NULL, "legacy token inherited");
    if (argc > 1 && strcmp(argv[1], "--version") == 0) {
        puts("security probe");
        return 0;
    }
    char label[256] = {0};
    int fd = open("/proc/self/attr/current", O_RDONLY);
    require(fd >= 0 && read(fd, label, sizeof(label) - 1) > 0, "read AppArmor label");
    close(fd);
    require(strstr(label, "navidrome_addon//runtime (enforce)") != NULL, label);
    denied_read("/homeassistant/secrets.yaml");
    denied_read("/homeassistant/.storage/auth");
    denied_read("/data/options.json");
    denied_read("/run/navidrome.env");
    fd = open("/homeassistant/secrets.yaml", O_WRONLY);
    require(fd == -1 && errno == EACCES, "write HA secrets");
    writable("/data/probe");
    writable("/media/probe");
    writable("/share/probe");
    writable("/config/probe");
    writable("/homeassistant/probe");
    require(chown("/data/probe", 12345, 12345) == -1 && errno == EPERM, "CAP_CHOWN");
    execute("/app/navidrome", 0);
    execute("/usr/bin/ffmpeg", 0);
    execute("/usr/bin/ffprobe", 0);
    execute("/usr/bin/mpv", 0);
    execute("/bin/bash", 126);
    execute("/bin/busybox", 126);
    execute("/usr/bin/curl", 126);
    execute("/usr/bin/sqlite3", 126);
    puts("Security probe passed");
    return 0;
}
