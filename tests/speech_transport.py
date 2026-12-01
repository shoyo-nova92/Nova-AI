"""Compiled client HTTP tests. Optional second argument: Postman /speech URL.
Otherwise start the same contract-derived mock locally. Audio is synthetic.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave

binary = str(Path(sys.argv[1]).resolve())
server = None
if len(sys.argv) > 2:
    base = sys.argv[2].rstrip('/')
else:
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    mock = Path(__file__).resolve().parent / 'fixtures/speech_mock.js'
    server = subprocess.Popen([shutil.which('node'), str(mock)], env={**os.environ, 'PORT': str(port)},
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

def control(method='GET'):
    with urllib.request.urlopen(urllib.request.Request(base + '/requests', method=method), timeout=3) as response:
        return json.load(response)

def run(mode, query='', text='Hello नमस्ते. Nova is ready.', output=None, overrides=None):
    env = {**os.environ, 'OPENROUTER_API_KEY': 'simulation-only',
           'NOVA_TTS_ENDPOINT': base + '/api/v1/audio/speech' + query,
           'NOVA_TTS_CACHE': '0', 'NOVA_TTS_PLAYBACK': '0', 'NOVA_TTS_FALLBACK': 'none',
           'NOVA_TTS_ENABLED': '1', 'NOVA_TTS_MODEL': 'heygen/heygen-voice-1-turbo:free',
           'NOVA_TTS_CLOUD_PROGRESS': '0',
           'NOVA_TTS_VOICE': 'nadine'}
    env.update(overrides or {})
    return subprocess.run([binary, mode] + ([str(output)] if output else []), input=text,
                          encoding='utf-8', capture_output=True, env=env, timeout=15)

try:
    for attempt in range(80):
        try:
            control(); break
        except (OSError, urllib.error.URLError):
            time.sleep(.05)
    else:
        raise AssertionError('Local speech mock did not start')
    checks = 0
    with tempfile.TemporaryDirectory(prefix='nova-speech-test-') as temporary:
        for rate in (44100, 48000):
            control('DELETE')
            target = Path(temporary) / f'{rate}.wav'
            result = run('--synthesize', f'?rate={rate}', output=target)
            assert result.returncode == 0, result.stdout + result.stderr
            with wave.open(str(target), 'rb') as audio:
                assert (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (rate, 1, 2)
                assert audio.getnframes() == rate // 10
            sent = control()
            assert len(sent) == 1 and sent[0]['authorized']
            assert sent[0]['body'] == {'model':'heygen/heygen-voice-1-turbo:free', 'voice':'nadine',
                                       'input':'Hello नमस्ते. Nova is ready.', 'response_format':'pcm'}
            checks += 1
        for query, category in [('?status=401','authentication'), ('?status=402','credits'),
                                ('?status=429','daily_quota'), ('?status=503','provider'),
                                ('?shape=json','invalid_audio'), ('?shape=empty','invalid_audio'),
                                ('?shape=odd','invalid_audio')]:
            target = Path(temporary) / 'should-not-exist.wav'
            result = run('--synthesize', query, output=target)
            assert result.returncode == 2, result.stdout
            response = json.loads(result.stdout)
            assert response['category'] == category and not target.exists(), response
            if category == 'daily_quota':
                assert 1 <= response['retry_after'] <= 120
            checks += 1
        control('DELETE')
        result = run('--queue-probe', overrides={'NOVA_TTS_CLOUD_PROGRESS':'1'})
        assert result.returncode == 0 and 'IDLE=1' in result.stdout, result.stdout
        inputs = [item['body']['input'] for item in control()]
        assert inputs == ['Earlier progress','Task complete. The requested work is done.'], inputs
        checks += 1
        control('DELETE')
        result = run('--progress-probe')
        inputs = [item['body']['input'] for item in control()]
        assert result.returncode == 0 and inputs == ["Today's summary is ready"], inputs
        checks += 1
        for status in (401, 402, 404, 503):
            control('DELETE')
            result = run('--cooldown-probe', f'?status={status}')
            assert result.returncode == 0 and len(control()) == 1, (status, result.stdout, control())
            checks += 1
        control('DELETE')
        started = time.monotonic()
        result = run('--interrupt-probe', overrides={'NOVA_TTS_CLOUD_PROGRESS':'1'})
        assert result.returncode == 0 and time.monotonic() - started < 3, result.stdout
        checks += 1
        control('DELETE')
        result = run('--cooldown-probe', '?status=429')
        assert result.returncode == 0 and len(control()) == 1, result.stdout
        checks += 1
        control('DELETE')
        cache = Path(temporary) / 'cache'
        overrides = {'NOVA_TTS_CACHE':'1', 'NOVA_TTS_CACHE_DIR':str(cache)}
        for _ in range(2):
            result = run('--speak', '?rate=48000', overrides=overrides)
            assert result.returncode == 0 and 'unavailable' not in result.stdout, result.stdout
        assert len(control()) == 1, 'Second identical reply should reuse the cached audio'
        saved = list(cache.glob('*.wav'))
        assert len(saved) == 1
        with wave.open(str(saved[0]), 'rb') as audio:
            assert audio.getframerate() == 48000
        checks += 1
    print(f'{checks} speech HTTP checks passed (synthetic audio, no live provider calls).')
finally:
    if server:
        server.terminate()
        server.communicate(timeout=5)
