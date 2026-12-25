# SPDX-License-Identifier: Apache-2.0
"""Replay one fictional card against a hand-written transition table."""
import hashlib
import json
import sys
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from compiler import codegen_py, ir
from compiler.interp import call, load_module

ACTIONS = ('register', 'hide', 'relist', 'edit@1', 'edit@2')
CARDS = ('—', 'Atlas', 'Atlas North', 'Atlas North 2')
# Each row: stored phase and revision, reader result, then one target per action.
TABLE = {
    '-':  ((0, 0), 0, ('V1', '-',  '-',  '-',  '-')),
    'V1': ((1, 1), 1, ('V1', 'H1', 'V1', 'V2', 'V1')),
    'H1': ((2, 1), 0, ('H1', 'H1', 'V1', 'H2', 'H1')),
    'V2': ((1, 2), 2, ('V2', 'H2', 'V2', 'V2', 'V3')),
    'H2': ((2, 2), 0, ('H2', 'H2', 'V2', 'H2', 'H3')),
    'V3': ((1, 3), 3, ('V3', 'H3', 'V3', 'V3', 'V3')),
    'H3': ((2, 3), 0, ('H3', 'H3', 'V3', 'H3', 'H3')),
}


def backends(source):
    module = load_module(source)
    ir.lower_module(module, {})
    generated = {}
    exec(compile(codegen_py.generate_python(module, {}), '<generated>', 'exec'), generated)
    return {'interpreter': lambda name, *args: call(module, name, *args),
            'generated': lambda name, *args: generated[name](*args)}


def step(run, state, action):
    phase, revision = state
    return (run('next_phase', phase, action), run('next_revision', revision, action))


def replay(run):
    # Breadth first, including every prefix. No sampling or hidden seed.
    queue = deque([('-', (0, 0), ())])
    visited = set()
    traces = hashlib.sha256()
    count = 0
    while queue:
        label, state, path = queue.popleft()
        expected, reader, targets = TABLE[label]
        if state != expected:
            raise AssertionError((path, 'expected', expected, 'actual', state))
        actual = run('lookup', *state)
        if reader != actual:
            raise AssertionError((path, 'expected lookup', reader, 'actual', actual))
        traces.update(f'{path}|{state}|{actual}\n'.encode())
        count += 1
        if len(path) == 5:
            continue
        for action, name in enumerate(ACTIONS):
            visited.add((label, name))
            queue.append((targets[action], step(run, state, action), path + (name,)))
    if len(visited) != len(TABLE) * len(ACTIONS) or count != 3906:
        raise AssertionError('incomplete transition coverage')
    return dict(edges=len(visited), prefixes=count, trace_sha256=traces.hexdigest())


def negative_controls(source):
    # Each faulty model must compile and fail at the first divergent path.
    mutations = [
        ('phase == 1 { revision }', 'phase >= 1 { revision }', ('register', 'hide')),
        ('action == revision + 2', 'revision >= 1 && revision < 3', ('register', 'edit@2')),
        ('else { phase }', 'else { 1 }', ('register', 'hide', 'register')),
        ('action == 2 { 1 }', 'action == 2 { phase }', ('register', 'hide', 'relist')),
        ('phase == 1 { revision }', 'phase == 1 { 1 }', ('register', 'edit@1')),
    ]
    for before, after, shortest in mutations:
        if source.count(before) != 1:
            raise ValueError(before)
        for backend, run in backends(source.replace(before, after)).items():
            try:
                replay(run)
            except AssertionError as error:
                if error.args[0][0] != shortest:
                    raise
            else:
                raise AssertionError((backend, 'missed mutation', after))
    return len(mutations)


def main():
    source = (HERE / 'lifecycle.crust').read_bytes()
    report = {'model_sha256': hashlib.sha256(source).hexdigest(),
              'fixture_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    engines = backends(source.decode())
    for backend, run in engines.items():
        report[backend] = replay(run)
    report['mutations_detected_per_backend'] = negative_controls(source.decode())
    run = engines['interpreter']
    state = (0, 0)
    for name in ('register', 'hide', 'hide', 'edit@1', 'edit@1', 'relist'):
        state = step(run, state, ACTIONS.index(name))
        print(f"{name:10} stored v{state[1]}   reader: {CARDS[run('lookup', *state)]}")
    print(json.dumps(report, indent=2, sort_keys=True))
    if '--record' in sys.argv:
        (HERE / 'receipt.json').write_text(json.dumps(report, indent=2, sort_keys=True) + chr(10))
    elif report != json.loads((HERE / 'receipt.json').read_text()):
        raise ValueError('receipt mismatch')


if __name__ == '__main__':
    main()
