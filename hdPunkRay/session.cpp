// Copyright 2026 Jens Mårtensson. Part of Punk Ray (HdPunkRay).
// SPDX-License-Identifier: Apache-2.0

#include "session.h"
#include <algorithm>
#include <limits>

#include <arpa/inet.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

namespace punkray {

static double _Now()
{
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}

PbrtSession::PbrtSession()
{
    _listenFd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (_listenFd < 0) {
        perror("hdPunkRay: socket");
        return;
    }
    int one = 1;
    setsockopt(_listenFd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    if (bind(_listenFd, (sockaddr *)&addr, sizeof(addr)) != 0 ||
        listen(_listenFd, 4) != 0) {
        perror("hdPunkRay: bind/listen");
        close(_listenFd);
        _listenFd = -1;
        return;
    }
    socklen_t len = sizeof(addr);
    getsockname(_listenFd, (sockaddr *)&addr, &len);
    _port = ntohs(addr.sin_port);
    _thread = std::thread([this]() { _ServerLoop(); });
}

PbrtSession::~PbrtSession()
{
    Stop();
    {
        std::lock_guard<std::mutex> lock(_procMutex);
        _Kill(&_active);
        _Kill(&_spare);
        _pid = 0;
    }
    _quit = true;
    if (_thread.joinable())
        _thread.join();
    if (_listenFd >= 0)
        close(_listenFd);
}

double PbrtSession::ElapsedSeconds() const
{
    if (_startTime <= 0)
        return 0.0;
    if (_finished.load() && _endTime.load() == 0)
        _endTime = _Now();
    const double end = _endTime.load();
    return (end > 0 ? end : _Now()) - _startTime;
}

void PbrtSession::_ResetStats()
{
    std::lock_guard<std::mutex> lock(_statsMutex);
    _stats.clear();
    _endTime = 0;
    _firstPixel = -1;
}

std::map<std::string, std::string> PbrtSession::Stats() const
{
    std::lock_guard<std::mutex> lock(_statsMutex);
    return _stats;
}

bool PbrtSession::Memory(size_t *current, size_t *peak) const
{
    std::lock_guard<std::mutex> lock(_statsMutex);
    const pid_t pid = _pid.load();
    if (pid > 0) {
        // VmRSS/VmHWM in kB; a finished process keeps the last values.
        if (FILE *f = fopen(("/proc/" + std::to_string(pid) + "/status").c_str(), "r")) {
            char line[256];
            size_t kb;
            while (fgets(line, sizeof(line), f)) {
                if (sscanf(line, "VmRSS: %zu kB", &kb) == 1)
                    _memCurrent = kb * 1024;
                else if (sscanf(line, "VmHWM: %zu kB", &kb) == 1)
                    _memPeak = std::max(_memPeak, kb * 1024);
            }
            fclose(f);
        }
    }
    *current = _memCurrent;
    *peak = _memPeak;
    return _memPeak > 0;
}

pid_t PbrtSession::_Spawn(const std::vector<std::string> &args, int stdinFd,
                          const std::string &logFile)
{
    std::vector<char *> argv;
    for (auto &a : args)
        argv.push_back(const_cast<char *>(a.c_str()));
    argv.push_back(nullptr);

    // Environment: the host's library path (Houdini/Blender bundled libs) must
    // not leak into pbrt, which links the system OpenEXR.
    std::vector<std::string> envs;
    for (char **e = environ; e && *e; ++e) {
        if (strncmp(*e, "LD_LIBRARY_PATH=", 16) == 0 ||
            strncmp(*e, "LD_PRELOAD=", 11) == 0 ||
            strncmp(*e, "PBRT_PARENT_PID=", 16) == 0)
            continue;
        envs.emplace_back(*e);
    }
    envs.push_back("PBRT_PARENT_PID=" + std::to_string(getpid()));
    std::vector<char *> envp;
    for (auto &e : envs)
        envp.push_back(const_cast<char *>(e.c_str()));
    envp.push_back(nullptr);

    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_addopen(&fa, 1, logFile.c_str(),
                                     O_WRONLY | O_CREAT | O_TRUNC, 0644);
    posix_spawn_file_actions_adddup2(&fa, 1, 2);
    if (stdinFd >= 0)
        posix_spawn_file_actions_adddup2(&fa, stdinFd, 0);
    else
        posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0);

    posix_spawnattr_t attr;
    posix_spawnattr_init(&attr);
    // Reset signal mask and default handlers so pbrt can be killed cleanly.
    sigset_t none, all;
    sigemptyset(&none);
    sigfillset(&all);
    posix_spawnattr_setsigmask(&attr, &none);
    posix_spawnattr_setsigdefault(&attr, &all);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF);

    pid_t pid = 0;
    int rc = posix_spawn(&pid, args[0].c_str(), &fa, &attr, argv.data(), envp.data());
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);
    if (rc != 0) {
        fprintf(stderr, "hdPunkRay: failed to start %s: %s\n", args[0].c_str(), strerror(rc));
        return 0;
    }
    return pid;
}

PbrtSession::Proc PbrtSession::_SpawnServe(const std::vector<std::string> &args,
                                           const std::string &key,
                                           const std::string &logFile)
{
    Proc p;
    int fds[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, fds) != 0)
        return p;
    std::vector<std::string> serveArgs = args;
    serveArgs.push_back("--serve");
    serveArgs.push_back("--persistent");
    p.pid = _Spawn(serveArgs, fds[1], logFile);
    close(fds[1]);
    if (p.pid <= 0) {
        close(fds[0]);
        p.pid = 0;
        return p;
    }
    p.fd = fds[0];
    p.key = key;
    p.log = logFile;
    return p;
}

void PbrtSession::_Kill(Proc *p)
{
    if (p->pid > 0) {
        kill(p->pid, SIGKILL);
        int status = 0;
        waitpid(p->pid, &status, 0);
    }
    if (p->fd >= 0)
        close(p->fd);
    *p = Proc();
}


bool PbrtSession::_Send(const Proc &p, const std::string &line)
{
    const std::string l = line + "\n";
    return p.fd >= 0 && send(p.fd, l.data(), l.size(), MSG_NOSIGNAL) == (ssize_t)l.size();
}

std::string PbrtSession::_WaitReply(const std::vector<std::string> &prefixes, double timeout)
{
    const double end = _Now() + timeout;
    std::unique_lock<std::mutex> lock(_replyMutex);
    while (true) {
        while (!_replies.empty()) {
            std::string r = _replies.front();
            _replies.pop_front();
            for (const std::string &pre : prefixes)
                if (r.compare(0, pre.size(), pre) == 0)
                    return r;
        }
        if (_Now() >= end || _quit)
            return {};
        if (_active.pid <= 0)
            return {};  // it exited (_Reap)
        _replyCondition.wait_for(lock, std::chrono::milliseconds(10));
    }
}

bool PbrtSession::Start(const std::string &pbrtExe, const std::string &sceneFile,
                        const std::string &outputPfm, const std::string &logFile,
                        int width, int height, int nThreads,
                        const std::vector<std::string> &extraArgs, bool persistent,
                        bool warmSpare)
{
    Stop();
    if (_listenFd < 0)
        return false;

    {
        std::lock_guard<std::mutex> lock(_imageMutex);
        _width = width;
        _height = height;
        _image.assign(size_t(width) * height * 3, 0.f);
        _depth.assign(size_t(width) * height, std::numeric_limits<float>::infinity());
        _primIds.assign(size_t(width) * height, -1.f);
        _instanceIds.assign(size_t(width) * height, -1.f);
        _alpha.assign(size_t(width) * height, 1.f);
        _hasData = false;
        _hasDepth = false;
        _hasIds = false;
        _hasAlpha = false;
        _aovs.clear();
        _displayTitle = outputPfm;
    }
    _outputPfm = outputPfm;
    _logFile = logFile;
    unlink(outputPfm.c_str());

    std::string display = "127.0.0.1:" + std::to_string(_port);
    std::vector<std::string> args = {pbrtExe, "--display-server", display,
                                     "--display-stats"};
    if (nThreads > 0) {
        args.push_back("--nthreads");
        args.push_back(std::to_string(nThreads));
    }
    for (const std::string &a : extraArgs)
        args.push_back(a);
    std::string key;
    for (const std::string &a : args)
        key += a + '\n';
    const std::string logDir = logFile.substr(0, logFile.find_last_of('/'));
    const std::string renderLine = "render\t" + logFile + "\t" + sceneFile;

    std::unique_lock<std::mutex> lock(_procMutex);
    if (!persistent || !warmSpare || _spare.key != key)
        _Kill(&_spare);
    if (_active.pid > 0 && (!persistent || _active.fd < 0 || _active.key != key))
        _Kill(&_active);

    // GPUPLAN L4 B: the persistent pbrt keeps its world for a camera-only change.
    if (_active.pid > 0) {
        {
            std::lock_guard<std::mutex> rl(_replyMutex);
            _replies.clear();
        }
        if (FILE *f = fopen(logFile.c_str(), "wb"))  // pbrt appends this render's log
            fclose(f);
        bool sent = _Send(_active, renderLine);
        lock.unlock();
        std::string r = sent ? _WaitReply({"accepted", "declined"}, 5.0) : "";
        lock.lock();
        if (r == "accepted" && _active.pid > 0) {
            _failed = false;
            _ResetStats();
            _startTime = _Now();
            _pid = _active.pid;
            _finished = false;
            return true;
        }
        // Declined (it exits) or no answer: a new process takes the scene.
        _Kill(&_active);
        _pid = 0;
        _finished = true;
    }

    if (persistent) {
        bool took = false;
        if (warmSpare && _spare.pid > 0) {
            int status = 0;
            if (waitpid(_spare.pid, &status, WNOHANG) == 0) {
                // The render's log starts with what the spare printed while
                // starting (the GPU line the render stats read).
                FILE *in = fopen(_spare.log.c_str(), "rb");
                FILE *out = fopen(logFile.c_str(), "wb");
                if (in && out) {
                    char buf[8192];
                    size_t n;
                    while ((n = fread(buf, 1, sizeof(buf), in)) > 0)
                        fwrite(buf, 1, n, out);
                }
                if (in)
                    fclose(in);
                if (out)
                    fclose(out);
                unlink(_spare.log.c_str());
                _active = _spare;
                _active.log = logFile;
                _spare = Proc();
                took = true;
            } else {
                _spare.pid = 0;  // it died (now reaped)
                _Kill(&_spare);
            }
        }
        if (!took)
            _active = _SpawnServe(args, key, logFile);
        _replyBuffer.clear();
        {
            std::lock_guard<std::mutex> rl(_replyMutex);
            _replies.clear();
        }
        if (_active.pid > 0 && !_Send(_active, renderLine))
            _Kill(&_active);
    } else {
        std::vector<std::string> coldArgs = args;
        coldArgs.push_back(sceneFile);
        _active.pid = _Spawn(coldArgs, -1, logFile);
        _active.key = key;
        _active.log = logFile;
    }
    if (_active.pid <= 0) {
        _active = Proc();
        _failed = true;
        _finished = true;
        return false;
    }
    _failed = false;
    _finished = false;
    _ResetStats();
    {
        std::lock_guard<std::mutex> sl(_statsMutex);
        _memCurrent = _memPeak = 0;  // a new process
    }
    _startTime = _Now();
    _pid = _active.pid;
    // L4 A: the next process starts initializing now.
    if (persistent && warmSpare && _spare.pid <= 0)
        _spare = _SpawnServe(args, key,
                             logDir + "/pbrt_spare_" + std::to_string(++_spareCount) + ".log");
    return true;
}

void PbrtSession::Stop()
{
    std::unique_lock<std::mutex> lock(_procMutex);
    if (_active.pid > 0 && !_finished.load()) {
        if (_active.fd >= 0) {
            // A persistent pbrt stops between tiles/passes and keeps its world.
            bool sent = _Send(_active, "stop");
            lock.unlock();
            std::string r = sent ? _WaitReply({"done"}, 2.0) : "";
            lock.lock();
            if (r.empty())
                _Kill(&_active);
        } else
            _Kill(&_active);
    }
    _finished = true;
}

void PbrtSession::_ReportFailure(int status)
{
    _failed = true;
    fprintf(stderr, "hdPunkRay: pbrt failed (status %d); see %s\n", status, _logFile.c_str());
    // Echo the end of the log so the error shows up in the host console.
    if (FILE *f = fopen(_logFile.c_str(), "rb")) {
        fseek(f, 0, SEEK_END);
        long size = ftell(f);
        fseek(f, size > 2000 ? size - 2000 : 0, SEEK_SET);
        char buf[2001];
        size_t n = fread(buf, 1, 2000, f);
        buf[n] = 0;
        fprintf(stderr, "%s\n", buf);
        fclose(f);
    }
}

// A line from the active (serve) process: "done<TAB>ok" brings the image.
void PbrtSession::_HandleReply(const std::string &line)
{
    if (line.compare(0, 5, "done\t") == 0 && !_finished.load()) {
        if (line == "done\tok" && !_LoadPfm(_outputPfm))
            _ReportFailure(0);
        _finished = true;
    }
    std::lock_guard<std::mutex> lock(_replyMutex);
    _replies.push_back(line);
    _replyCondition.notify_all();
}

void PbrtSession::_Reap(bool block)
{
    std::lock_guard<std::mutex> lock(_procMutex);
    pid_t pid = _active.pid;
    if (pid <= 0)
        return;
    int status = 0;
    pid_t r = waitpid(pid, &status, block ? 0 : WNOHANG);
    if (r != pid)
        return;
    _active.pid = 0;  // reaped
    const bool serve = _active.fd >= 0;
    _Kill(&_active);
    _pid = 0;
    {
        std::lock_guard<std::mutex> rl(_replyMutex);
        _replyCondition.notify_all();
    }
    if (_finished.load())
        return;  // a persistent pbrt that declined, or was stopped
    bool ok = !serve && WIFEXITED(status) && WEXITSTATUS(status) == 0;
    if (ok)
        ok = _LoadPfm(_outputPfm);
    if (!ok)
        _ReportFailure(status);
    _finished = true;
}

bool PbrtSession::_LoadPfm(const std::string &path)
{
    FILE *f = fopen(path.c_str(), "rb");
    if (!f)
        return false;
    char magic[3] = {0};
    int w = 0, h = 0;
    float scale = 0;
    bool ok = fscanf(f, "%2s %d %d %f", magic, &w, &h, &scale) == 4 &&
              strcmp(magic, "PF") == 0 && w > 0 && h > 0;
    if (ok)
        fgetc(f);  // single whitespace after header
    std::vector<float> data;
    if (ok) {
        data.resize(size_t(w) * h * 3);
        ok = fread(data.data(), sizeof(float), data.size(), f) == data.size();
    }
    fclose(f);
    if (!ok)
        return false;
    if (scale > 0) {  // big endian
        for (float &v : data) {
            uint32_t u;
            memcpy(&u, &v, 4);
            u = __builtin_bswap32(u);
            memcpy(&v, &u, 4);
        }
    }
    std::lock_guard<std::mutex> lock(_imageMutex);
    if (w != _width || h != _height)
        return false;
    // PFM rows go bottom to top.
    for (int y = 0; y < h; ++y)
        memcpy(&_image[size_t(y) * w * 3], &data[size_t(h - 1 - y) * w * 3],
               sizeof(float) * w * 3);
    _hasData = true;
    ++_version;
    return true;
}

bool PbrtSession::Snapshot(std::vector<float> *out, int *width, int *height,
                           uint64_t *version, std::vector<float> *depth,
                           std::vector<float> *primIds,
                           std::vector<float> *instanceIds,
                           std::vector<float> *alpha) const
{
    std::lock_guard<std::mutex> lock(_imageMutex);
    if (!_hasData || *version == _version)
        return false;
    *out = _image;
    if (depth) {
        if (_hasDepth)
            *depth = _depth;
        else
            depth->clear();
    }
    if (primIds) {
        if (_hasIds)
            *primIds = _primIds;
        else
            primIds->clear();
    }
    if (instanceIds) {
        if (_hasIds)
            *instanceIds = _instanceIds;
        else
            instanceIds->clear();
    }
    if (alpha) {
        if (_hasAlpha)
            *alpha = _alpha;
        else
            alpha->clear();
    }
    *width = _width;
    *height = _height;
    *version = _version;
    return true;
}

void PbrtSession::SnapshotAovs(std::map<std::string, std::vector<float>> *aovs) const
{
    std::lock_guard<std::mutex> lock(_imageMutex);
    *aovs = _aovs;
}

// --- display server -------------------------------------------------------

static bool _ReadString(const uint8_t *&p, const uint8_t *end, std::string *s)
{
    const uint8_t *z = (const uint8_t *)memchr(p, 0, end - p);
    if (!z)
        return false;
    s->assign((const char *)p, z - p);
    p = z + 1;
    return true;
}

template <typename T>
static bool _Read(const uint8_t *&p, const uint8_t *end, T *v)
{
    if (end - p < (ptrdiff_t)sizeof(T))
        return false;
    memcpy(v, p, sizeof(T));
    p += sizeof(T);
    return true;
}

void PbrtSession::_HandleMessage(const std::vector<uint8_t> &msg)
{
    const uint8_t *p = msg.data() + 4, *end = msg.data() + msg.size();
    uint8_t type = 0, grab = 0;
    if (!_Read(p, end, &type))
        return;
    if (type == 100) {  // Punk Ray stats (GPUPLAN L11.1): "pid" first
        std::vector<std::string> f;
        std::string s;
        while (_ReadString(p, end, &s))
            f.push_back(s);
        if (f.size() < 2 || f[0] != "pid" || (pid_t)atoi(f[1].c_str()) != _pid.load() ||
            _finished.load())
            return;
        std::lock_guard<std::mutex> lock(_statsMutex);
        for (size_t i = 2; i + 1 < f.size(); i += 2)
            _stats[f[i]] = f[i + 1];
        return;
    }
    if (type != 3 /* UpdateImage */)
        return;
    std::string title, channel;
    if (!_Read(p, end, &grab) || !_ReadString(p, end, &title) ||
        !_ReadString(p, end, &channel))
        return;
    // Title is "<film filename> (<pid>)": ignore stale processes.
    size_t open = title.rfind('(');
    if (open == std::string::npos)
        return;
    pid_t pid = (pid_t)atoi(title.c_str() + open + 1);
    if (pid != _pid.load() || _finished.load())
        return;
    {
        // A persistent pbrt keeps its pid: the film file names the render.
        std::lock_guard<std::mutex> lock(_imageMutex);
        if (title.compare(0, _displayTitle.size(), _displayTitle) != 0)
            return;
    }
    int c = channel == "R"   ? 0
            : channel == "G" ? 1
            : channel == "B" ? 2
            : channel == "Z" ? 3
            : channel == "primId"     ? 4
            : channel == "instanceId" ? 5
            : channel == "A"          ? 6
            : channel.compare(0, 4, "aov:") == 0 ? 7
                                      : -1;
    if (c < 0)
        return;
    int x, y, w, h;
    if (!_Read(p, end, &x) || !_Read(p, end, &y) || !_Read(p, end, &w) ||
        !_Read(p, end, &h))
        return;
    if ((size_t)(end - p) < size_t(w) * h * sizeof(float))
        return;
    if (_firstPixel.load() < 0)
        _firstPixel = ElapsedSeconds();
    std::lock_guard<std::mutex> lock(_imageMutex);
    if (x < 0 || y < 0 || x + w > _width || y + h > _height)
        return;
    std::vector<float> *aov = nullptr;
    if (c == 7) {
        aov = &_aovs[channel.substr(4)];
        if (aov->size() != size_t(_width) * _height)
            aov->assign(size_t(_width) * _height, 0.f);
    }
    const float *v = (const float *)p;  // may be unaligned; copy per value
    for (int j = 0; j < h; ++j)
        for (int i = 0; i < w; ++i) {
            float f;
            memcpy(&f, (const uint8_t *)v + (size_t(j) * w + i) * 4, 4);
            const size_t pix = size_t(y + j) * _width + (x + i);
            if (c == 3)
                _depth[pix] = f;
            else if (c == 4)
                _primIds[pix] = f;
            else if (c == 5)
                _instanceIds[pix] = f;
            else if (c == 6)
                _alpha[pix] = f;
            else if (c == 7)
                (*aov)[pix] = f;
            else
                _image[pix * 3 + c] = f;
        }
    if (c >= 3) {
        if (c == 3)
            _hasDepth = true;
        else if (c == 6)
            _hasAlpha = true;
        else if (c == 4 || c == 5)
            _hasIds = true;
        return;  // the RGB channels bump the version
    }
    _hasData = true;
    ++_version;
}

void PbrtSession::_ServerLoop()
{
    int conn = -1;
    std::vector<uint8_t> buf;
    // Reads what the display connection has (all of it, up to EOF or EAGAIN,
    // with drain).
    auto readDisplay = [&](bool drain) {
        while (conn >= 0) {
            uint8_t tmp[1 << 16];
            ssize_t got = recv(conn, tmp, sizeof(tmp), drain ? MSG_DONTWAIT : 0);
            if (got < 0 && drain && (errno == EAGAIN || errno == EWOULDBLOCK))
                return;
            if (got <= 0) {
                close(conn);
                conn = -1;
                buf.clear();
                return;
            }
            buf.insert(buf.end(), tmp, tmp + got);
            size_t off = 0;
            while (buf.size() - off >= 4) {
                int32_t len;
                memcpy(&len, &buf[off], 4);
                if (len < 5 || len > (1 << 28)) {  // garbage: drop connection
                    close(conn);
                    conn = -1;
                    off = buf.size();
                    break;
                }
                if (buf.size() - off < (size_t)len)
                    break;
                std::vector<uint8_t> msg(buf.begin() + off, buf.begin() + off + len);
                _HandleMessage(msg);
                off += len;
            }
            if (conn >= 0)
                buf.erase(buf.begin(), buf.begin() + std::min(off, buf.size()));
            if (!drain)
                return;
        }
    };
    while (!_quit) {
        int ctrl;
        {
            std::lock_guard<std::mutex> lock(_procMutex);
            ctrl = _active.fd;
        }
        pollfd fds[3];
        int n = 0, connIndex = -1, ctrlIndex = -1;
        fds[n++] = {_listenFd, POLLIN, 0};
        if (conn >= 0) {
            connIndex = n;
            fds[n++] = {conn, POLLIN, 0};
        }
        if (ctrl >= 0) {
            ctrlIndex = n;
            fds[n++] = {ctrl, POLLIN, 0};
        }
        // While pbrt renders, look for its end every 10 ms (its final image is
        // read then; at 100 ms a restart waited up to 0.1 s for it).
        int r = poll(fds, n, !_finished.load() ? 10 : 100);
        if (r > 0 && (fds[0].revents & POLLIN)) {
            int c = accept4(_listenFd, nullptr, nullptr, SOCK_CLOEXEC);
            if (c >= 0) {
                if (conn >= 0)
                    close(conn);
                conn = c;
                buf.clear();
            }
        }
        if (r > 0 && connIndex >= 0 && (fds[connIndex].revents & (POLLIN | POLLHUP | POLLERR)))
            readDisplay(false);
        if (r > 0 && ctrlIndex >= 0 && (fds[ctrlIndex].revents & POLLIN)) {
            std::lock_guard<std::mutex> lock(_procMutex);
            char tmp[4096];
            ssize_t got = _active.fd == ctrl ? recv(ctrl, tmp, sizeof(tmp), MSG_DONTWAIT) : -1;
            if (got > 0) {
                _replyBuffer.append(tmp, got);
                size_t nl;
                while ((nl = _replyBuffer.find('\n')) != std::string::npos) {
                    std::string line = _replyBuffer.substr(0, nl);
                    _replyBuffer.erase(0, nl + 1);
                    // pbrt closed the display before "done": take its last pixels.
                    if (line.compare(0, 4, "done") == 0)
                        readDisplay(true);
                    _HandleReply(line);
                }
            }
        }
        if (_pid.load() > 0)
            _Reap(false);
    }
    if (conn >= 0)
        close(conn);
}

} // namespace punkray
