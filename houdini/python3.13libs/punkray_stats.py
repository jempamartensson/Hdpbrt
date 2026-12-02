# Copyright 2026 Jens Mårtensson. Part of Punk Ray.
# SPDX-License-Identifier: Apache-2.0
#
# husk's verbose callback for Punk Ray (UsdRenderers.json "husk.verbose_callback",
# GPUPLAN L11.1). husk runs it with: <verbosity code> <mode: start|active|end>
# <JSON>, where the JSON's "render_stats" is HdPunkRayRenderDelegate::GetRenderStats.
# Module globals persist between calls within one husk run.
#
#   -V 1: a line when a frame starts and a summary when it ends
#   -V 2 and up: also stage changes and progress (every 10 %, or every
#                30 s when progress is slow)
#   -V 3 and up: also pbrt's statistics (rays, geometry, BVH, memory)
import json
import sys
import time


def _mem(n):
    for scale, unit in ((1 << 30, 'GiB'), (1 << 20, 'MiB'), (1 << 10, 'KiB')):
        if n >= scale:
            return '%.1f %s' % (n / scale, unit)
    return '%d B' % n


def _time(s):
    if s < 60:
        return '%.1f s' % s
    m, s = divmod(int(s), 60)
    return '%d:%02d:%02d' % (m // 60, m % 60, s)


class State:
    def __init__(self):
        self.reset()

    def reset(self):
        self.stage = None
        self.shown_percent = -100.0
        self.shown_time = 0.0

    def say(self, msg):
        print('[%s] %s' % (time.strftime('%H:%M:%S'), msg), flush=True)

    def run(self, argv):
        level = int(argv[1][0]) if argv[1][:1].isdigit() else 1
        mode = argv[2]
        info = json.loads(argv[3])
        rs = info.get('render_stats', {})
        pct = float(rs.get('percent_complete', 0.0))
        stage = rs.get('render_stage_label', '')
        elapsed = float(rs.get('system_time', {}).get('wallclock', 0.0))
        if mode == 'start':
            self.reset()
            if level >= 1:
                # No device here: it is only known once the render has started
                # (the end line has it).
                self.say('Punk Ray: frame %s, %s spp' % (
                    info.get('frame', '?'), rs.get('samples_per_pixel', '?')))
            return
        if mode == 'end':
            if level >= 1:
                peak = rs.get('system_memory', {}).get('peak')
                ttfp = rs.get('time_to_first_pixel')
                device = rs.get('engine') or rs.get('pbrt:device', '').split(' ')[0]
                self.say('Punk Ray: %s%s, %s%s%s' % (
                    stage.lower(), ' on %s' % device if device else '',
                    rs.get('renderProgressAnnotation') or _time(elapsed),
                    ', first pixel %s' % _time(ttfp) if ttfp is not None else '',
                    ', peak memory %s' % _mem(peak) if peak else ''))
                if level >= 3:
                    for cat, entries in sorted(rs.get('statistics', {}).items()):
                        print('    %s' % cat, flush=True)
                        for title, value in sorted(entries.items()):
                            print('      %-40s %s' % (title, value), flush=True)
                problems = rs.get('problems', [])
                if problems:
                    self.say('Punk Ray: %d problem%s:' % (rs.get('problem_count', len(problems)),
                                                          '' if len(problems) == 1 else 's'))
                    for p in problems:
                        print('    ' + p, flush=True)
            return
        if level < 2:
            return
        if stage != self.stage:
            self.stage = stage
            self.say('Punk Ray: %s' % stage)
        if stage == 'Rendering' and (pct - self.shown_percent >= 10.0 or
                                     elapsed - self.shown_time >= 30.0):
            self.shown_percent, self.shown_time = pct, elapsed
            self.say('Punk Ray: %3.0f%%  %s' % (pct, rs.get('renderProgressAnnotation', '')))


if 'punkray_state' not in globals():
    punkray_state = State()

if __name__ == '__main__':
    punkray_state.run(sys.argv)
